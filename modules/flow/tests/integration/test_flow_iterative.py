"""``linear_solver: iterative`` for a flow (ADR 0077): the answers of the direct solver.

The order of convergence with it is in ``test_flow_mms.py``. Also runs under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: {regions}
  boundaries: {boundaries}
  source: {source}
mesh: {{max_size: {size} m}}
materials: {materials}
physics:
  flow:
    type: laminar_flow
    options: {{inertia: "{inertia}"}}
{extra}    boundary_conditions: {conditions}
studies:
  main: {{steps: [{{{step}, solver: {{linear_solver: {solver}}}}}]}}
output: {{formats: []}}
"""
ONE = (
    "{{m: {{regions: fluid, "
    "properties: {{density: {rho} kg/m^3, dynamic_viscosity: {mu} Pa*s}}}}}}"
)
STEADY = "type: stationary"
BDF2 = "type: transient, scheme: bdf2, span: {end: 0.4 s, step: 0.1 s}"
ADAPTIVE = (
    "type: transient, scheme: backward_euler, adaptive: {tolerance: 0.05}, "
    "span: {end: 0.4 s, step: 0.1 s}"
)
REST = "    initial: {velocity: 0 m/s}\n"
AIR = ONE.format(rho=1.2, mu=1.8e-5)

DUCT = {
    "space": "3d",
    "regions": "[fluid]",
    "boundaries": "[inlet, outlet, walls]",
    "source": (
        "{primitive: box, size: [2 m, 1 m, 1 m], "
        "sides: {inlet: xmin, outlet: xmax, walls: [ymin, ymax, zmin, zmax]}}"
    ),
    "size": 0.25,
    "materials": ONE.format(rho=100, mu=1),
    "conditions": (
        "[{type: wall, boundaries: walls}, "
        "{type: inlet_velocity, boundaries: inlet, normal_velocity: 1 m/s}, "
        "{type: outlet, boundaries: outlet}]"
    ),
}
RAMP = DUCT["conditions"].replace("1 m/s", '{expression: "1[m/s^2]*t"}')  # type: ignore[attr-defined]
CUBE = {
    "space": "3d",
    "regions": "[fluid]",
    "boundaries": "[lid, walls]",
    "source": (
        "{primitive: box, size: [1 m, 1 m, 1 m], "
        "sides: {lid: zmax, walls: [xmin, xmax, ymin, ymax, zmin]}}"
    ),
    "size": 0.25,
    "materials": ONE.format(rho=100, mu=1),
    "conditions": (
        "[{type: wall, boundaries: walls}, {type: wall, boundaries: lid, wall_velocity_x: 1 m/s}]"
    ),
}
PIPE = {
    "space": "2d_axisymmetric",
    "regions": "[fluid]",
    "boundaries": "[axis, wall, inlet, outlet]",
    "source": (
        "{primitive: rectangle, size: [1 cm, 4 cm], "
        "sides: {axis: xmin, wall: xmax, inlet: ymin, outlet: ymax}}"
    ),
    "size": 0.0015,
    # air: the entries of the continuity equation are much smaller than in the other cases
    "materials": AIR,
    "conditions": (
        "[{type: wall, boundaries: wall}, {type: symmetry, boundaries: axis}, "
        "{type: inlet_velocity, boundaries: inlet, normal_velocity: 5 cm/s}, "
        "{type: outlet, boundaries: outlet}]"
    ),
}
LAYERS = {
    "space": "2d",
    "regions": "[oil, water]",
    "boundaries": "[inlet, outlet, walls]",
    "source": (
        "{shapes: {a: {primitive: rectangle, size: [2 cm, 1 cm]}, "
        "b: {primitive: rectangle, size: [2 cm, 1 cm], origin: [2 cm, 0 cm]}}, "
        "regions: {oil: a, water: b}, boundaries: {inlet: a.xmin, outlet: b.xmax, "
        "walls: [a.ymin, a.ymax, b.ymin, b.ymax]}}"
    ),
    "size": 0.001,
    "materials": (
        "{o: {regions: oil, properties: {density: 900 kg/m^3, dynamic_viscosity: 0.05 Pa*s}}, "
        "w: {regions: water, properties: {density: 1000 kg/m^3, dynamic_viscosity: 1 mPa*s}}}"
    ),
    "conditions": (
        "[{type: wall, boundaries: walls}, "
        "{type: inlet_velocity, boundaries: inlet, normal_velocity: 5 mm/s}, "
        "{type: outlet, boundaries: outlet}]"
    ),
}
CASES: dict[str, dict[str, Any]] = {
    "stokes_open": {**DUCT, "inertia": "false"},
    "stokes_closed": {**CUBE, "inertia": "false"},
    "steady_open": DUCT,
    "steady_closed": CUBE,
    "bdf2_open": {**DUCT, "step": BDF2, "extra": REST},
    "bdf2_closed": {**CUBE, "step": BDF2, "extra": REST},
    "unsteady_stokes": {**DUCT, "inertia": "false", "step": BDF2, "extra": REST},
    "adaptive": {**DUCT, "conditions": RAMP, "step": ADAPTIVE, "extra": REST},
    "axisymmetric_air": PIPE,
    "two_materials": LAYERS,
}


def _model(name: str, solver: str, **parts: Any) -> str:
    given = {"inertia": "true", "extra": "", "step": STEADY, **parts}
    return MODEL.format(name=name, solver=solver, **given)


@pytest.fixture
def fields(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Return the last solution of each field of a run."""
    from omphys.infrastructure.fenicsx import fields as module

    kept: dict[str, Any] = {}
    build = module.FieldRecord.__init__

    def keeping(record: Any, *args: Any, **named: Any) -> None:
        build(record, *args, **named)
        kept[record.name] = record.function

    monkeypatch.setattr(module.FieldRecord, "__init__", keeping)
    return kept


def _norm(function: Any) -> float:
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    square = fem.assemble_scalar(fem.form(ufl.inner(function, function) * ufl.dx))
    return math.sqrt(function.function_space.mesh.comm.allreduce(square, op=MPI.SUM))


@pytest.mark.parametrize("case", CASES)
def test_the_answer_of_the_direct_solver(
    case: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    fields: dict[str, Any],
) -> None:
    solved = {}
    for solver in ("direct", "iterative"):
        name = f"{case}_{solver}"
        report = run(write_model(name, _model(name, solver, **CASES[case])), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        solved[solver] = dict(fields)
        notes = [n for n in report.result.info.get("notes", ()) if "iterative linear" in n]
        assert len(notes) == (solver == "iterative")
        print(case, solver, notes)
    for name, tolerance in (("velocity", 1e-6), ("pressure", 1e-6)):
        exact, found = solved["direct"][name], solved["iterative"][name]
        size = _norm(exact)
        found.x.array[:] -= exact.x.array
        print(case, name, f"{_norm(found) / size:.2e}")
        assert _norm(found) <= tolerance * size


def test_developed_flow_in_a_square_duct(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The flow of a pressure gradient G through a square of side a, White (2006), eq. 3-48."""
    ends = (
        "[{type: wall, boundaries: walls}, {type: outlet, boundaries: inlet, pressure: 2 Pa}, "
        "{type: outlet, boundaries: outlet}]"
    )
    parts = {**DUCT, "conditions": ends, "size": 0.125}
    path = write_model("duct", _model("duct", "iterative", **parts))
    report = run(path, shared_dir / "duct")
    assert report.ok and report.result is not None, [str(p) for p in report.problems]
    [flow] = [
        q.value
        for q in report.result.boundary_quantities
        if q.name == "volumetric_flow" and str(q.boundary) == "outlet"
    ]
    series = sum(math.tanh(n * math.pi / 2) / n**5 for n in range(1, 200, 2))
    exact = (1 - 192 / math.pi**5 * series) / 12  # G = 1 Pa/m, a = 1 m, 1 Pa s
    print(f"duct: {flow} m^3/s, exact {exact}")
    assert flow == pytest.approx(exact, rel=1e-3)


def test_heat_carried_in_a_later_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The heat reads the velocity of the step before, whichever solver found it."""
    heat = """\
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: inlet, temperature: 20 degC}
      - {type: temperature, boundaries: walls, temperature: 60 degC}
    sources:
      - {type: advection, velocity_x: {expression: velocity_x},
         velocity_y: {expression: velocity_y}, velocity_z: {expression: velocity_z}}
studies:
"""
    found = {}
    for solver in ("direct", "iterative"):
        text = _model(f"heat_{solver}", solver, **DUCT)
        text = text.replace("studies:\n", heat)
        carried = "thermal_conductivity: 100 W/(m*K), heat_capacity: 4 J/(kg*K)"
        text = text.replace("Pa*s}", f"Pa*s, {carried}}}")
        text = text.replace("{type: stationary,", "{type: stationary, physics: [flow],")
        text = text.replace("}}]}", "}}, {type: stationary, physics: [heat]}]}")
        report = run(write_model(f"heat_{solver}", text), shared_dir / f"heat_{solver}")
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        found[solver] = [
            q.value for q in report.result.boundary_quantities if str(q.physics) == "heat"
        ]
    print(found)
    assert found["direct"] and max(map(abs, found["direct"])) > 1.0
    assert found["iterative"] == pytest.approx(found["direct"], rel=1e-6, abs=1e-6)


def test_an_adaptive_step_after_a_library_error(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One that LAPACK broke off leaves nothing of its solvers for the step that replaces it."""
    from mpi4py import MPI
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx import saddle

    given = saddle._Preconditioner.apply
    calls: list[int] = []

    def once(parts: Any, pc: Any, r: Any, z: Any) -> None:
        calls.append(1)
        if len(calls) == 40:
            raise PETSc.Error(76)
        given(parts, pc, r, z)

    monkeypatch.setattr(saddle._Preconditioner, "apply", once)
    text = _model("broken", "iterative", **CASES["adaptive"])
    report = run(write_model("broken", text), shared_dir / "broken")
    assert report.ok, [str(p) for p in report.problems]
    assert len(calls) > 40
    if MPI.COMM_WORLD.rank == 0:
        assert report.manifest["engine"]["time_steps_failed"] == 1


def test_a_solver_that_gives_up_says_so(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No result, and what to do, when a linear system does not reach its tolerance."""
    from omphys.infrastructure.fenicsx import saddle

    monkeypatch.setattr(saddle, "MAX_ITERATIONS", 3)
    for name, inertia in (("linear", "false"), ("newton", "true")):
        text = _model(name, "iterative", **{**CUBE, "inertia": inertia})
        report = run(write_model(name, text), shared_dir / name)
        assert not report.ok
        said = " ".join(str(p) for p in report.problems)
        print(said)
        assert "the iterative solver of the flow gave up after 3 iterations" in said
        assert "no result is given" in said
        assert "linear_solver: direct" in said
        assert "singular" not in said


def test_newton_that_does_not_converge_names_the_way_out(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _model("few", "iterative", **CUBE)
    text = text.replace("iterative}", "iterative, max_iterations: 1}")
    report = run(write_model("few", text), shared_dir / "few")
    assert not report.ok
    said = " ".join(str(p) for p in report.problems)
    print(said)
    assert "linear_solver: iterative has no continuation" in said
    assert "transient step" in said


def test_a_large_3d_flow_points_to_the_iterative_solver(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only with the direct solver, in 3D, from the limit on, where the other one is taken."""
    from omphys.infrastructure.fenicsx import fields as module

    def advice(name: str, solver: str, **parts: Any) -> list[str]:
        text = _model(name, solver, **{**parts, "inertia": "false"})
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        return [n for n in report.result.info.get("notes", ()) if "unknowns in 3D" in n]

    assert advice("small", "direct", **CUBE) == []
    monkeypatch.setattr(module, "LARGE_3D", 100)
    [note] = advice("large", "direct", **CUBE)
    print(note)
    assert note.startswith("physics flow: ") and "linear_solver: iterative" in note
    assert advice("chosen", "iterative", **CUBE) == []
    assert advice("plane", "direct", **LAYERS) == []
    periodic = CUBE["conditions"].replace("boundaries: walls", "boundaries: rest")
    sides = "sides: {lid: zmax, left: xmin, right: xmax, rest: [ymin, ymax, zmin]}}"
    joined = {
        **CUBE,
        "boundaries": "[lid, left, right, rest]",
        "source": "{primitive: box, size: [1 m, 1 m, 1 m], " + sides,
        "conditions": periodic,
        "size": (
            "0.25 m}\nconstraints: {x: {type: periodic, source: left, target: right, "
            "translation: [1 m, 0 m, 0 m]}}\n#"
        ),
    }
    assert advice("periodic", "direct", **joined) == []

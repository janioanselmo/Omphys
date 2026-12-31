"""``linear_solver: iterative`` for a monolithic group with a flow (ADR 0080).

The answers of the direct solver, field by field, and what the run says when it gives up. Also
runs under ``mpirun -n 2``.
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
geometry: {geometry}
mesh: {{max_size: {size} m}}
materials: {materials}
physics:
  flow:
    type: laminar_flow
    initial: {{{start}}}
    sources:
      - type: body_force
        force_density_{up}: {{expression: "{lift}"}}
    boundary_conditions: {flow}
{others}studies:
  main:
    steps:
      - {{{step}, coupling_strategy: monolithic, solver: {{linear_solver: {solver}{more}}}}}
output: {{formats: []}}
"""
CARRIED = (
    "{type: advection, velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"
)
CARRIED_3D = f"{CARRIED}, velocity_z: {{expression: velocity_z}}}}"
STEADY = "type: stationary"
BDF2 = "type: transient, scheme: bdf2, span: {end: 0.04 s, step: 0.01 s}"
ADAPTIVE = (
    "type: transient, scheme: backward_euler, adaptive: {tolerance: 0.05}, "
    "span: {end: 0.04 s, step: 0.01 s}"
)
HEAT = """\
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: 0.5 K}}
    sources: [{carried}]
    boundary_conditions:
      - {{type: temperature, boundaries: {warm}, temperature: 1 K}}
      - {{type: temperature, boundaries: {cold}, temperature: 0 K}}
"""
SPECIES = """\
  species:
    type: species_transport
    field: c
    initial: {{c: 0 mol/m^3}}
    sources: [{carried}]
    boundary_conditions:
      - {{type: concentration, boundaries: {warm}, concentration: 0 mol/m^3}}
      - {{type: concentration, boundaries: {cold}, concentration: 1 mol/m^3}}
"""
AIR = (
    "{air: {regions: air, properties: {density: 1 kg/m^3, dynamic_viscosity: %s, "
    "thermal_conductivity: 1 W/(m*K), heat_capacity: 1 J/(kg*K), diffusivity: 0.5 m^2/s}}%s}"
)
CUBE: dict[str, Any] = {
    "geometry": (
        "{space: 3d, regions: [air], boundaries: [warm, cold, rest], "
        "source: {primitive: box, size: [1 m, 1 m, 1 m], "
        "sides: {warm: xmin, cold: xmax, rest: [ymin, ymax, zmin, zmax]}}}"
    ),
    "size": 0.25,
    "materials": AIR % ("0.71 Pa*s", ""),
    "up": "z",
    "lift": "7100[N/m^3]*(temperature/1[K] - 0.5)",
    "flow": "[{type: wall, boundaries: [warm, cold, rest]}]",
    "others": HEAT.format(carried=CARRIED_3D, warm="warm", cold="cold"),
}
THINNER_WHEN_WARM = AIR % ('{expression: "0.71[Pa*s]*exp(-temperature/1[K])"}', "")
BOTH = "7100[N/m^3]*(temperature/1[K] - 0.5) - 1000[N/m^3]*c/1[mol/m^3]"
CHANNEL: dict[str, Any] = {  # open, from a cold inlet, over a warm floor
    "geometry": (
        "{space: 2d, regions: [air], boundaries: [cold, outlet, warm, top], "
        "source: {primitive: rectangle, size: [3 m, 1 m], "
        "sides: {cold: xmin, outlet: xmax, warm: ymin, top: ymax}}}"
    ),
    "size": 0.15,
    "materials": AIR % ("0.71 Pa*s", ""),
    "up": "y",
    "lift": "1000[N/m^3]*temperature/1[K]",
    "flow": (
        "[{type: wall, boundaries: [warm, top]}, {type: outlet, boundaries: outlet}, "
        "{type: inlet_velocity, boundaries: cold, normal_velocity: 10 m/s}]"
    ),
    "others": HEAT.format(carried=f"{CARRIED}}}", warm="warm", cold="cold"),
}
WALLED: dict[str, Any] = {  # a cavity beside a solid wall that conducts: heat on both, flow on one
    "geometry": (
        "{space: 2d, regions: [air, brick], boundaries: [warm, cold, ends, edges], "
        "source: {shapes: {a: {primitive: rectangle, size: [1 m, 1 m]}, "
        "b: {primitive: rectangle, size: [0.3 m, 1 m], origin: [1 m, 0 m]}}, "
        "regions: {air: a, brick: b}, boundaries: {warm: a.xmin, cold: b.xmax, "
        "ends: [a.ymin, a.ymax], edges: [b.ymin, b.ymax]}}, "
        "interfaces: {between: {between: [air, brick]}}}"
    ),
    "size": 0.08,
    "materials": AIR
    % (
        "0.71 Pa*s",
        ", brick: {regions: brick, properties: {density: 1 kg/m^3, heat_capacity: 1 J/(kg*K), "
        "thermal_conductivity: 5 W/(m*K)}}",
    ),
    "up": "y",
    "lift": "7100[N/m^3]*(temperature/1[K] - 0.5)",
    "flow": "[{type: wall, boundaries: [warm, between, ends]}]\n    regions: [air]",
    "others": HEAT.format(carried=f"{CARRIED}, regions: [air]}}", warm="warm", cold="cold"),
}
WITH_SPECIES = CUBE["others"] + SPECIES.format(carried=CARRIED_3D, warm="warm", cold="cold")
CASES: dict[str, dict[str, Any]] = {
    "closed": CUBE,
    "closed_bdf2": {**CUBE, "step": BDF2},
    "species": {**CUBE, "others": WITH_SPECIES, "lift": BOTH},
    "viscosity_of_the_temperature": {**CUBE, "materials": THINNER_WHEN_WARM},
    "open": CHANNEL,
    "open_bdf2": {**CHANNEL, "step": BDF2},
    "open_adaptive": {  # moving from the start: a step cannot be judged against rest
        **CHANNEL,
        "step": ADAPTIVE,
        "start": "velocity_x: 10 m/s, velocity_y: 0 m/s",
    },
    "solid_wall": WALLED,
}


def _model(name: str, solver: str, **parts: Any) -> str:
    return MODEL.format(
        name=name,
        solver=solver,
        **{"step": STEADY, "more": "", "start": "velocity: 0 m/s", **parts},
    )


@pytest.fixture
def solutions(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Return the last unknowns of each physics of a run: by label, and further ones by field."""
    from omphys.infrastructure.fenicsx import coupled, fields

    kept: dict[str, Any] = {}
    member, record = coupled.MemberResult.__init__, fields.FieldRecord.__init__

    def keep_member(result: Any, *args: Any, **named: Any) -> None:
        member(result, *args, **named)
        kept[str(result.setup.label)] = result.solution

    def keep_record(result: Any, *args: Any, **named: Any) -> None:
        record(result, *args, **named)
        kept[result.name] = result.function

    monkeypatch.setattr(coupled.MemberResult, "__init__", keep_member)
    monkeypatch.setattr(fields.FieldRecord, "__init__", keep_record)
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
    solutions: dict[str, Any],
) -> None:
    solved = {}
    for solver in ("direct", "iterative"):
        name = f"{case}_{solver}"
        report = run(write_model(name, _model(name, solver, **CASES[case])), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        solved[solver] = dict(solutions)
        [entry] = report.manifest["engine"]["coupling"]
        assert entry["strategy"] == "monolithic"
        assert entry["linear_solver"]["type"] == solver
        notes = [n for n in report.result.info.get("notes", ()) if "iterative linear" in n]
        assert len(notes) == (solver == "iterative")
        print(case, solver, entry["iterations"], entry["linear_solver"], notes)
    assert {"flow", "pressure", "heat"} <= set(solved["direct"])
    differences = {}
    for name, exact in solved["direct"].items():
        found, size = solved["iterative"][name], _norm(exact)
        assert size > 0
        found.x.array[:] -= exact.x.array
        differences[name] = _norm(found) / size
    print(case, {name: f"{value:.1e}" for name, value in differences.items()})
    assert all(value <= 1e-6 for value in differences.values()), differences


def test_a_solver_that_gives_up_says_so(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No result, and what to do, when a linear system does not reach its tolerance."""
    from omphys.infrastructure.fenicsx import saddle

    monkeypatch.setattr(saddle, "MAX_ITERATIONS", 3)
    report = run(
        write_model("gives_up", _model("gives_up", "iterative", **CUBE)), shared_dir / "g"
    )
    assert not report.ok
    said = " ".join(str(p) for p in report.problems)
    print(said)
    assert "the iterative solver of the flow gave up after 3 iterations" in said
    assert "no result is given" in said
    assert "linear_solver: direct" in said


def test_newton_that_does_not_converge_names_the_way_out(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _model("few", "iterative", **{**CUBE, "more": ", max_iterations: 1"})
    report = run(write_model("few", text), shared_dir / "few")
    assert not report.ok
    said = " ".join(str(p) for p in report.problems)
    print(said)
    assert "linear_solver: iterative has no continuation" in said
    assert "transient step" in said


def test_a_large_3d_group_points_to_the_iterative_solver(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only with the direct solver, in 3D, from the limit on, where the other one is taken."""
    from omphys.infrastructure.fenicsx import fields as module

    def advice(name: str, solver: str, **parts: Any) -> list[str]:
        text = _model(name, solver, **parts)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        return [n for n in report.result.info.get("notes", ()) if "unknowns in 3D" in n]

    assert advice("small", "direct", **CUBE) == []
    monkeypatch.setattr(module, "LARGE_3D_GROUP", 100)
    [note] = advice("large", "direct", **CUBE)
    print(note)
    assert note.startswith("physics ") and "(monolithic)" in note
    assert "flow" in note and "heat" in note and "linear_solver: iterative" in note
    assert advice("chosen", "iterative", **CUBE) == []
    assert advice("plane", "direct", **CHANNEL) == []
    # a species that only reads the flow is solved apart, which the iterative solver does not take
    carried = SPECIES.format(carried=CARRIED_3D, warm="warm", cold="cold")
    assert advice("reader", "direct", **{**CUBE, "others": CUBE["others"] + carried}) == []

"""A fluid in two separate parts, with a solid between them: one pressure level each.

- **At rest** under gravity, in cavities of different height, stationary and transient: the
  hydrostatic pressure of each part, with zero mean over it or with the value of
  ``pressure_point`` in one of them.
- **One part closed, the other open**: hydrostatic pressure beside Poiseuille flow.
- **Velocities that balance in all, but not in each part**, are refused.
- **Convection on both sides of a wall that conducts**: the segregated and the monolithic
  group give one pressure, with zero mean over each part.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import RunReport, run

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]
Rows = list[dict[str, str]]
Read = Callable[[Path], Rows]

MODEL = """\
schema_version: 1
name: two_parts
geometry:
  space: 2d
  regions: [left, slab, right]
  boundaries: [hot, cold, left_ends, right_ends, slab_ends]
  interfaces: {in_left: {between: [left, slab]}, in_right: {between: [slab, right]}}
  source:
    shapes:
      l: {primitive: rectangle, size: [1 m, 1 m]}
      s: {primitive: rectangle, size: [0.25 m, 1 m], origin: [1 m, 0 m]}
      r: {primitive: rectangle, size: [1 m, 0.5 m], origin: [1.25 m, 0 m]}
    regions: {left: l, slab: s, right: r}
    boundaries:
      hot: l.xmin
      cold: r.xmax
      left_ends: [l.ymin, l.ymax]
      right_ends: [r.ymin, r.ymax]
      slab_ends: [s.ymin, s.ymax, s.xmax]
mesh: {max_size: 0.25 m}
materials:
  m:
    regions: [left, slab, right]
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 0.71 Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    regions: [left, right]
    initial: {velocity: 0 m/s}
    sources: [FORCE]
    boundary_conditions:
      - {type: wall, boundaries: [hot, in_left, left_ends, right_ends]}
CONDITIONS
HEAT
probes:
  left: {line: {from: [0 m, 0 m], to: [1 m, 1 m], points: 9}}
  right: {line: {from: [1.25 m, 0 m], to: [2.25 m, 0.5 m], points: 9}}
studies:
  main: {steps: [{STEP}]}
"""
WEIGHT = "{type: body_force, regions: [REGIONS], force_density_y: -8 N/m^3}"
CLOSED = "      - {type: wall, boundaries: [in_right, cold]}"
POINT = """
      - {type: pressure_point, boundaries: cold, point_x: 2.25 m, point_y: 0.5 m, pressure: 7 Pa}\
"""


def _model(
    force: str, conditions: str = CLOSED, step: str = "type: stationary", heat: str = ""
) -> str:
    text = MODEL.replace("FORCE", force).replace("CONDITIONS", conditions)
    return text.replace("STEP", step).replace("HEAT", heat)


def _integral(function: Any, expression: Callable[[Any, Any], Any]) -> float:
    """Integral of ``expression(function, x)`` over the fluid, all the processes."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = function.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 4})
    local = fem.assemble_scalar(fem.form(expression(function, x) * dx))
    return float(mesh.comm.allreduce(local, op=MPI.SUM))


def _check(rows: Rows, left: Callable[[float], float], right: Callable[..., float]) -> None:
    """Compare the pressure on the diagonal of each part with ``left(y)`` and ``right(x, y)``.

    At every instant written; both are exact on any mesh.
    """
    assert len(rows) >= 18
    for row in rows:
        x, y = float(row["x [m]"]), float(row["y [m]"])
        expected = left(y) if x < 1.1 else right(x, y)
        assert float(row["pressure [Pa]"]) == pytest.approx(expected, abs=1e-8), (x, y)


def _notes(report: RunReport) -> str:
    assert report.result is not None
    return " ".join(report.result.info.get("notes", []))


@pytest.mark.parametrize("case", ["stationary", "transient", "point"])
def test_each_part_at_rest_has_its_own_level(
    case: str, solve: Solve, shared_dir: Path, probe_rows: Read
) -> None:
    step = "type: stationary"
    if case == "transient":
        step = "type: transient, scheme: bdf2, span: {end: 0.2 s, step: 0.1 s}"
    text = _model(
        WEIGHT.replace("REGIONS", "left, right"), CLOSED + POINT * (case == "point"), step
    )
    report, _ = solve(case, text)
    top = 7.0 if case == "point" else -2.0  # Pa, on the roof of the right part
    print(case, _notes(report))
    rows = probe_rows(shared_dir / case / "main_flow_pressure_probes.csv")
    if case == "transient":
        rows = [row for row in rows if float(row["time [s]"]) > 0]
    _check(rows, lambda y: 8 * (0.5 - y), lambda x, y: top + 8 * (0.5 - y))
    assert "2 separate parts" in _notes(report)
    assert ("in 1 of them (left)" if case == "point" else "(left; right)") in _notes(report)


def test_a_closed_part_beside_an_open_one(
    solve: Solve, shared_dir: Path, probe_rows: Read
) -> None:
    parabola = '{expression: "4[m/s]*(y/0.5[m])*(1 - y/0.5[m])"}'
    conditions = f"""\
      - {{type: inlet_velocity, boundaries: in_right, velocity_x: {parabola}}}
      - {{type: outlet, boundaries: cold}}"""
    report, _ = solve("open", _model(WEIGHT.replace("REGIONS", "left"), conditions))
    slope = 8 * 0.71 / 0.5**2  # Pa/m, of a largest velocity of 1 m/s
    print(_notes(report))
    rows = probe_rows(shared_dir / "open" / "main_flow_pressure_probes.csv")
    _check(rows, lambda y: 8 * (0.5 - y), lambda x, y: slope * (2.25 - x))
    assert "in 1 of them (left)" in _notes(report)


def test_a_net_flow_out_of_one_part_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """As much enters one part as leaves the other, so the sum over all says nothing."""
    through = "- {type: inlet_velocity, boundaries: SIDE, velocity_x: SPEED m/s}"
    conditions = "\n".join(
        "      " + through.replace("SIDE", side).replace("SPEED", speed)
        for side, speed in (("hot", "1"), ("cold", "2"))
    )
    text = _model("", conditions + "\n      - {type: wall, boundaries: in_right}")
    text = text.replace("[hot, in_left, ", "[in_left, ")
    report = run(write_model("net", text), shared_dir / "net")
    assert not report.ok
    message = " ".join(str(p) for p in report.problems)
    print(message)
    assert "one part of the fluid (" in message
    assert "net flow" in message


HEAT = """\
  heat:
    type: heat_transfer
    sources:
      - type: advection
        regions: [left, right]
        velocity_x: {expression: velocity_x}
        velocity_y: {expression: velocity_y}
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 1 K}
      - {type: temperature, boundaries: cold, temperature: 0 K}"""
LIFT = (
    "{type: body_force, force_density_y: "
    '{expression: "3000[N/m^3]*(temperature/1[K] - 0.5) - 8[N/m^3]"}}'
)


def test_convection_on_both_sides_of_a_wall(solve: Solve, monkeypatch: pytest.MonkeyPatch) -> None:
    import ufl

    from omphys.infrastructure.fenicsx import fields, fields_block

    attach, norms = fields.attach_constant, []

    def noting(*args: Any, **named: Any) -> Any:
        kernel, vectors = attach(*args, **named)
        norms.append([vector.norm() for vector in vectors])
        return kernel, vectors

    for module in (fields, fields_block):
        monkeypatch.setattr(module, "attach_constant", noting)
    found = []
    for strategy, how in (
        ("segregated", "coupling: {tolerance: 1e-9, max_iterations: 60}"),
        ("monolithic", "coupling_strategy: monolithic, solver: {relative_tolerance: 1e-9}"),
    ):
        report, solved = solve(strategy, _model(LIFT, step=f"type: stationary, {how}", heat=HEAT))
        assert report.result is not None
        [entry] = report.manifest["engine"]["coupling"]
        assert entry["strategy"] == strategy
        means = [
            _integral(
                solved["pressure"],
                lambda p, x, side=side: p * ufl.conditional(ufl.lt(side * (x[0] - 1.1), 0), 1, 0),
            )
            for side in (1, -1)
        ]
        ranges = {f.name: (f.minimum, f.maximum) for f in report.result.fields}
        print(strategy, entry["iterations"], ranges, means)
        assert max(map(abs, means)) < 1e-9 * ranges["pressure"][1]
        found.append(ranges)
    # one null vector for each part, on every number of processes
    assert len(norms) >= 2
    for each in norms:
        assert each == pytest.approx([1, 1])
    segregated, monolithic = found
    assert segregated["velocity"][1] > 1
    for name, limits in segregated.items():
        assert monolithic[name] == pytest.approx(limits, rel=1e-6, abs=1e-7), name

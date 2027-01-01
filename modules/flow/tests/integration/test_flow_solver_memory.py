"""A slow fluid of low viscosity in a wide cavity: the first factorisation fails (``direct``).

MUMPS runs out of the memory it estimated, because the velocity and the pressure differ by many
orders of magnitude; the solver then scales the two alike. Without inertia the velocity does not
depend on the viscosity and the pressure is proportional to it: the cavity with 1e-5 Pa s against
the same one with 100 Pa s, which needs nothing. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from omphys.infrastructure.fenicsx import direct
from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

SPEED = 1.0e-9  # m/s: a Reynolds number of 0.01 with the low viscosity
SIZE = 100.0  # m
MODEL = f"""\
schema_version: 1
name: cavity
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{SIZE} m, {SIZE} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: CELL m}}
MOREmaterials:
  m: {{regions: fluid, properties: {{density: 1 kg/m^3, dynamic_viscosity: MU Pa*s}}}}
physics:
  flow:
    type: laminar_flow
    options: {{inertia: "INERTIA"}}
    initial: {{velocity: 0 m/s}}
    boundary_conditions:
      - {{type: wall, boundaries: SIDES}}
      - {{type: wall, boundaries: top, wall_velocity_x: {{expression: "LID"}}}}
POINT
studies:
  main: {{steps: [STEP]}}
"""


def _model(viscosity: float, **changes: str) -> str:
    values = {
        "CELL": "17",
        "MORE": "",
        "INERTIA": "false",
        "SIDES": "[left, right, bottom]",
        "LID": f"{SPEED!r}[m/s]",
        "POINT": "",
        "STEP": "{type: stationary}",
    } | changes
    text = MODEL.replace("MU", repr(viscosity))
    for name, value in values.items():
        text = text.replace(name, value)
    return text


def _numbers(report: RunReport, viscosity: float) -> dict[str, float]:
    """Ranges of the fields and forces of the walls, over what the lid and the size give."""
    assert report.result is not None
    unit = {"velocity": SPEED, "pressure": SPEED * viscosity / SIZE}
    found = {}
    for f in report.result.fields:
        found[f"{f.name} min"] = f.minimum / unit[f.name]
        found[f"{f.name} max"] = f.maximum / unit[f.name]
    for q in report.result.boundary_quantities:
        if q.name.startswith("force"):
            found[f"{q.name} {q.boundary}"] = q.value / (SPEED * viscosity)
    return found


def _notes(report: RunReport) -> list[str]:
    return [n for n in report.manifest["engine"].get("notes", []) if "MUMPS" in n]


@pytest.mark.parametrize(("inertia", "cell"), [("false", "17"), ("true", "17"), ("false", "1.1")])
def test_a_wide_cavity(solve: Solve, inertia: str, cell: str) -> None:
    """The finest has 91 cells a side; by hand, up to 200 (362 000 unknowns), within 1e-10."""
    found = []
    for viscosity in (100.0, 1.0e-5):
        report, _ = solve(
            f"{inertia}_{viscosity:g}", _model(viscosity, INERTIA=inertia, CELL=cell)
        )
        found.append(_numbers(report, viscosity))
        notes = _notes(report)
        assert len(notes) == (viscosity < 1)
        assert all("repeated with the fields scaled to the same size" in n for n in notes)
    print(f"cavities, inertia {inertia}: {found}")
    assert found[1] == pytest.approx(found[0], abs=1e-9 if inertia == "false" else 1e-1)
    assert found[1]["velocity max"] == pytest.approx(1.0, rel=1e-12)  # that of the lid


CASES = {
    "free level": {},
    "pressure point": {
        "POINT": "      - {type: pressure_point, boundaries: bottom, point_x: 0 m, point_y: 0 m, "
        "pressure: 3e-15 Pa}"
    },
    "periodic": {
        "MORE": "constraints:\n  sides: {type: periodic, source: left, target: right, "
        "translation: [100 m, 0 m]}\n",
        "SIDES": "bottom",
        "LID": f"{SPEED!r}[m/s]*(1 + sin(pi*x/50[m]))",
    },
    "transient": {
        "STEP": "{type: transient, scheme: backward_euler, span: {end: 3e9 s, step: 1e9 s}}"
    },
    "newton": {"INERTIA": "true"},
}


@pytest.mark.parametrize("case", CASES)
def test_scaled_or_with_more_memory(
    solve: Solve, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Both ways past the failure give the same fields, forces and level of the pressure."""
    text = _model(1.0e-5, CELL="10", **CASES[case])
    scaled, _ = solve("scaled", text)
    [note] = _notes(scaled)
    assert "scaled to the same size" in note
    monkeypatch.setattr(direct, "block_scales", lambda matrix, sizes: [1.0] * len(sizes))
    larger, _ = solve("larger", text)
    [note] = _notes(larger)
    assert "with a margin of up to" in note
    found, expected = _numbers(scaled, 1.0e-5), _numbers(larger, 1.0e-5)
    print(f"{case}: largest difference {max(abs(found[k] - expected[k]) for k in found)}, {found}")
    assert found == pytest.approx(expected, rel=1e-8, abs=1e-8)


GROUP = f"""\
schema_version: 1
name: carried
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{SIZE} m, {SIZE} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 5 m}}
materials:
  m:
    regions: fluid
    properties:
      density: DENSITY kg/m^3
      dynamic_viscosity: VISCOSITY Pa*s
      thermal_conductivity: 0.6 W/(m*K)
      heat_capacity: CAPACITY J/(kg*K)
physics:
  flow:
    type: laminar_flow
    sources:
      - type: body_force
        force_density_y: {{expression: "LIFT[N/m^3]*(temperature/1[K] - 300)"}}
    boundary_conditions:
      - {{type: wall, boundaries: [left, right, bottom]}}
      - {{type: wall, boundaries: top, wall_velocity_x: {SPEED!r} m/s}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: 300 K}}
    sources:
      - type: advection
        velocity_x: {{expression: velocity_x}}
        velocity_y: {{expression: velocity_y}}
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: 310 K}}
      - {{type: temperature, boundaries: right, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary, coupling_strategy: monolithic}}]}}
"""


def _group(times: float) -> str:
    """The same Reynolds, Peclet and Grashof numbers, with a pressure ``times`` as large."""
    values = {
        "DENSITY": times,
        "VISCOSITY": 1e-5 * times,
        "CAPACITY": 4000 / times,
        "LIFT": 1e-18 * times,
    }
    text = GROUP
    for name, value in values.items():
        text = text.replace(name, repr(value))
    return text


def test_a_monolithic_group(solve: Solve, monkeypatch: pytest.MonkeyPatch) -> None:
    """Newton's matrix of velocity, pressure and temperature is scaled.

    The same flow with a viscosity of 100 Pa s, which needs nothing, is the reference.
    """
    fields, given = [], direct.block_scales

    def recorded(matrix: Any, sizes: Any) -> list[float]:
        fields.append(len(sizes))
        return given(matrix, sizes)

    monkeypatch.setattr(direct, "block_scales", recorded)
    times = 1e7
    plain, _ = solve("plain", _group(times))
    assert not _notes(plain)
    scaled, _ = solve("scaled", _group(1.0))
    assert fields == [2, 3]  # the first guess of the flow alone, then the group
    [note] = _notes(scaled)
    assert "2 factorisation(s)" in note and "scaled to the same size" in note
    assert scaled.result is not None and plain.result is not None
    for a, b in zip(scaled.result.fields, plain.result.fields, strict=True):
        unit = times if a.name == "pressure" else 1.0
        expected = (b.minimum / unit, b.maximum / unit)
        size = max(abs(value) for value in expected)
        differences = [(a.minimum - expected[0]) / size, (a.maximum - expected[1]) / size]
        print(f"group, {a.name}: {differences}")
        assert differences == pytest.approx([0.0, 0.0], abs=1e-7)


def _wide(size: float, times: float = 1.0, **changes: float) -> str:
    """The group in a cavity of ``size`` m with 1e-6 Pa s, ten cells a side; as ``_group``."""
    values = {
        "DENSITY": times,
        "VISCOSITY": 1e-6 * times,
        "CAPACITY": 4000 / times,
        "LIFT": 1e-15 / size**2 * times,
    } | changes
    text = GROUP.replace(f"{SIZE} m, {SIZE} m", f"{size!r} m, {size!r} m")
    text = text.replace("max_size: 5 m", f"max_size: {size / 10!r} m")
    for name, value in values.items():
        text = text.replace(name, repr(value))
    return text


def _counted(monkeypatch: pytest.MonkeyPatch) -> tuple[list[int], list[list[float]]]:
    """Return the fields of every linear solve and the scales given to a matrix, as they come."""
    solves: list[int] = []
    scales: list[list[float]] = []
    after, given = direct._Retry.after, direct.block_scales

    def counted(self: Any, *arguments: Any) -> None:
        solves.append(len(self._sizes))
        after(self, *arguments)

    def recorded(matrix: Any, sizes: Any) -> list[float]:
        scales.append(given(matrix, sizes))
        return scales[-1]

    monkeypatch.setattr(direct._Retry, "after", counted)
    monkeypatch.setattr(direct, "block_scales", recorded)
    return solves, scales


def test_many_delayed_pivots(solve: Solve, monkeypatch: pytest.MonkeyPatch) -> None:
    """Newton's method does not stall on linear solutions spoilt by delayed pivots.

    The factorisations of the group work, yet as they are Newton's method spends its 25
    iterations and starts again. The equivalent flow with 100 Pa s needs nothing.
    """
    times = 1e8
    plain, _ = solve("plain", _wide(1000.0, times))
    solves, _ = _counted(monkeypatch)
    found, _ = solve("scaled", _wide(1000.0))
    print(f"wide group: {solves.count(3)} linear solves, {_notes(found)}")
    assert solves.count(3) <= 5
    assert any("put off many pivots" in note for note in _notes(found))
    assert found.result is not None and plain.result is not None
    for a, b in zip(found.result.fields, plain.result.fields, strict=True):
        unit = times if a.name == "pressure" else 1.0
        size = max(abs(b.minimum), abs(b.maximum))
        differences = [a.minimum - b.minimum / unit, a.maximum - b.maximum / unit]
        assert [d * unit / size for d in differences] == pytest.approx([0.0, 0.0], abs=1e-9)


@pytest.mark.parametrize(
    ("size", "cells"),
    [(1000.0, 9.5), (300.0, 11.5), (300.0, 13.0), (300.0, 16.0), (3000.0, 20.0)],
)
def test_the_level_of_the_pressure_is_not_round_off(
    solve: Solve, monkeypatch: pytest.MonkeyPatch, size: float, cells: float
) -> None:
    """The linear systems of a closed group are solved to round-off, on every mesh.

    The cavity is closed, so its pressure is known up to a constant and one number on the
    diagonal holds it. Where that was a one, 1e7 to 1e8 times below the entries it is added to,
    those of 300 m left up to 1e-2 of the load in the first equations of the velocity, and any of
    them took 28 to 31 linear solves in some runs with two processes. That of 3 km took 8 to 11
    with the right number, while the solver shifted the pressure away from the zero that holds it.
    """
    from mpi4py import MPI

    solves, _ = _counted(monkeypatch)
    left: list[float] = []
    after = direct._Retry.after

    def size_of(vector: Any, rows: int) -> float:
        own = vector.getArray(readonly=True)[:rows]
        return float(MPI.COMM_WORLD.allreduce(float(own @ own)) ** 0.5)

    def measured(self: Any, solver: Any, b: Any, x: Any) -> None:
        after(self, solver, b, x)
        if len(self._sizes) == 3 and not left:  # the first: the others start at round-off
            matrix = solver.getOperators()[0] if self._scaled is None else self._scaled.given
            rest = b.duplicate()
            matrix.mult(x, rest)
            rest.aypx(-1.0, b)
            left.append(size_of(rest, self._sizes[0]) / size_of(b, self._sizes[0]))

    monkeypatch.setattr(direct._Retry, "after", measured)
    text = _wide(size).replace(f"max_size: {size / 10!r} m", f"max_size: {size / cells!r} m")
    solve("closed", text)
    print(f"closed group, {size:g} m, {cells} cells: {solves.count(3)} solves, {left}")
    assert solves.count(3) <= 5
    assert left[0] < 1e-7


def test_an_ordinary_group_is_not_scaled(solve: Solve, monkeypatch: pytest.MonkeyPatch) -> None:
    """A size and a viscosity as usual: no scaling, and the same bits as without the criterion."""
    import numpy as np
    from mpi4py import MPI

    text = _wide(1.0, DENSITY=1.0, VISCOSITY=1.0, LIFT=1e-9)
    _, scales = _counted(monkeypatch)
    report, fields = solve("ordinary", text)
    found = {name: f.x.array.copy() for name, f in fields.items()}
    assert not scales and not _notes(report)
    monkeypatch.setattr(direct, "_DELAYED", float("inf"))
    _, fields = solve("without", text)
    assert set(found) == set(fields) >= {"velocity", "pressure", "temperature"}
    if MPI.COMM_WORLD.size == 1:  # several processes add up in the order the messages come
        assert all(np.array_equal(found[name], f.x.array) for name, f in fields.items())


CUBE = f"""\
schema_version: 1
name: cube
geometry:
  space: 3d
  regions: [fluid]
  boundaries: [sides, top]
  source:
    primitive: box
    size: [{SIZE} m, {SIZE} m, {SIZE} m]
    sides: {{sides: [xmin, xmax, ymin, ymax, zmin], top: zmax}}
mesh: {{max_size: 34 m}}
materials:
  m: {{regions: fluid, properties: {{density: 1 kg/m^3, dynamic_viscosity: MU Pa*s}}}}
physics:
  flow:
    type: laminar_flow
    options: {{inertia: "false"}}
    boundary_conditions:
      - {{type: wall, boundaries: sides}}
      - {{type: wall, boundaries: top, wall_velocity_x: {SPEED!r} m/s}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_a_cube(solve: Solve) -> None:
    """In 3D the low viscosity gives the flow of the high one, which needs nothing."""
    found = []
    for viscosity in (100.0, 1.0e-5):
        report, _ = solve(f"cube_{viscosity:g}", CUBE.replace("MU", repr(viscosity)))
        found.append(_numbers(report, viscosity))
        notes = _notes(report)
        assert len(notes) == (viscosity < 1)
        assert all("repeated with the fields scaled to the same size" in n for n in notes)
    largest = max(abs(v) for v in found[0].values())
    print(f"cube: {max(abs(found[1][k] - found[0][k]) for k in found[0]) / largest}")
    assert found[1] == pytest.approx(found[0], abs=1e-9 * largest)

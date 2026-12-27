r"""Floating conductors in transient steps: the potential of each instant (ADR 0049).

Electrostatics has no time derivative, so each instant is a stationary problem with the data
of that instant; there is no order in time to measure.

- **Series capacitors, 1D**: a metal plate with the charge ``Q(t)`` between a dielectric next to
  an electrode at ``U(t)``, with a space charge ``rho(t)``, and one next to a grounded electrode:

  ``V_f = (Q + C1 U + rho d1 s) / (C1 + C2)``,

  ``C1`` with or without a thin layer in series and ``s`` the mean over the charged region of
  the potential with the plate at 1 V and no charge. P1 and P2; ``Q`` as an expression and as a
  table; the potential at a probe on the plate, the charge of its two faces and the sum of all
  charges, ``-rho d1``, at every instant.
- **Constant data**: the numbers of the stationary step, to the last bit.
- **Two conductors, 2D**, with a potential, a space charge and a surface charge that vary in
  space and time, and corners shared with the fixed boundaries: potentials and charges equal,
  at every instant, to those of a stationary step with the data of that instant.
- **Spheres** (axisymmetric) and **plates** (3D) with ``Q(t)``.
- **An event** (ADR 0043) that changes the space charge during the step.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
TIMES = (0.0, 0.25, 0.5, 0.75, 1.0)  # s
TRANSIENT = "transient, span: {end: 1 s, step: 0.25 s}"


def _run(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _notes(result: Any) -> dict[float | None, dict[str, tuple[float, float]]]:
    """Potential (V) and charge of each floating conductor, by instant (``None``: no instant)."""
    pattern = re.compile(
        r"floating conductor \((.*)\) at (\S+) V, charge (\S+) \S+( at t = (\S+) s)?$"
    )
    found: dict[float | None, dict[str, tuple[float, float]]] = {}
    for note in result.info["notes"]:
        if m := pattern.search(note):
            instant = None if m[5] is None else float(m[5])
            found.setdefault(instant, {})[m[1]] = (float(m[2]), float(m[3]))
    return found


def _charges(path: Path) -> dict[float, dict[str, float]]:
    """Charge on each outer boundary at each instant, from the boundary series."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: dict[float, dict[str, float]] = {}
    for row in comm.bcast(rows, root=0):
        if row["quantity"] == "charge" and not row["from"]:
            found.setdefault(float(row["time [s]"]), {})[row["boundary"]] = float(row["value"])
    return found


PLATE = """\
schema_version: 1
name: plate
geometry:
  space: 1d
  regions: [first, second, metal, third]
  boundaries: [left, right]
  interfaces:
    joint: {{between: [first, second]}}
    face_1: {{between: [second, metal]}}
    face_2: {{between: [metal, third]}}
  source:
    primitive: interval
    layers: {{first: 2 mm, second: 3 mm, metal: 1 mm, third: 4 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.5 mm}}
materials:
  a: {{regions: first, properties: {{relative_permittivity: 2}}}}
  b: {{regions: second, properties: {{relative_permittivity: 5}}}}
  c: {{regions: third, properties: {{relative_permittivity: 4}}}}
physics:
  es:
    type: electrostatics
    regions: [first, second, third]
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: left, electric_potential: {potential}}}
      - {{type: ground, boundaries: right}}
      - {{type: floating_potential, boundaries: [face_1, face_2], charge: {charge}}}
{layer}
    sources:
      - {{type: space_charge_density, regions: first, space_charge_density: {density}}}
studies:
  main: {{steps: [{{type: {step}}}]}}
probes:
  plate: {{point: [6 mm]}}
output: {{boundary_series: true}}
"""
LAYER = (
    "      - {type: thin_dielectric_layer, boundaries: joint, thickness: 50 um, "
    "relative_permittivity: 3}"
)
D1, D2, D3, FILM = 2e-3, 3e-3, 4e-3, 50e-6  # m


def _plate(**given: Any) -> str:
    values = {
        "degree": 1,
        "potential": '{expression: "2[V] + 8[V/s]*t"}',
        "charge": '{expression: "3e-8[C]*cos(3*t/1[s])"}',
        "density": '{expression: "1e-5[C/m^3]*(1 + t/1[s])"}',
        "layer": "",
        "step": TRANSIENT,
    }
    return PLATE.format(**{**values, **given})


def _exact(film: bool, u: float, q: float, rho: float) -> tuple[float, float]:
    """Potential of the plate (V) and the capacitance per area on its left (F/m^2)."""
    series = D1 / 2 + (FILM / 3 if film else 0.0) + D2 / 5  # m
    c_1, c_2 = EPS0 / series, EPS0 * 4 / D3
    share = D1 / 2 / 2 / series
    return (q + c_1 * u + rho * D1 * share) / (c_1 + c_2), c_1


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("film", [False, True], ids=["bare", "layer"])
@pytest.mark.parametrize("table", [False, True], ids=["expression", "table"])
def test_a_charged_plate_follows_the_series_at_every_instant(
    table: bool,
    film: bool,
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    given: dict[str, Any] = {"degree": degree, "layer": LAYER if film else ""}
    if table:
        given["charge"] = "{table: {time: [0 s, 0.5 s, 1 s], value: [0 nC, 40 nC, -20 nC]}}"
    out = shared_dir / "out"
    result = _run(write_model("plate", _plate(**given)), out)

    def charge(t: float) -> float:
        if table:
            return 80e-9 * t if t <= 0.5 else 40e-9 - 120e-9 * (t - 0.5)
        return 3e-8 * math.cos(3 * t)

    def potential(t: float) -> float:
        return _exact(film, 2 + 8 * t, charge(t), 1e-5 * (1 + t))[0]

    scale = EPS0 * 4 / D3 * 10  # C/m^2
    [rows, found] = [
        probe_rows(out / "main_es_probes.csv"),
        _charges(out / "main_es_boundaries.csv"),
    ]
    at_plate = {float(r["time [s]"]): float(r["electric_potential [V]"]) for r in rows}
    assert sorted(at_plate) == sorted(found) == pytest.approx(TIMES)
    worst = [0.0, 0.0, 0.0]
    for t in TIMES:
        faces = found[t]["face_1"] + found[t]["face_2"]
        total = sum(found[t].values()) + 1e-5 * (1 + t) * D1  # Gauss
        errors = (at_plate[t] / potential(t) - 1, (faces - charge(t)) / scale, total / scale)
        worst = [max(a, abs(b)) for a, b in zip(worst, errors, strict=True)]
    print(f"P{degree} {given}: V_f {worst[0]:.1e}, Q {worst[1]:.1e}, Gauss {worst[2]:.1e}")
    assert max(worst) < 1e-10
    notes = _notes(result)
    assert sorted(notes) == [0.0, 1.0]  # type: ignore[type-var]
    for t in (0.0, 1.0):
        [(v, q)] = notes[t].values()
        assert v == pytest.approx(potential(t), rel=1e-10)
        assert q == pytest.approx(charge(t), rel=1e-12)


@pytest.mark.parametrize("film", [False, True], ids=["bare", "layer"])
def test_constant_data_give_the_stationary_step(
    film: bool, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    given = {
        "potential": "10 V",
        "charge": "3e-8 C",
        "density": "1e-5 C/m^3",
        "layer": LAYER if film else "",
    }
    steady = _run(write_model("steady", _plate(**given, step="stationary")), shared_dir / "a")
    moving = _run(write_model("moving", _plate(**given)), shared_dir / "b")
    assert _notes(steady) == _notes(moving)
    [(potential, charge)] = _notes(steady)[None].values()
    assert potential == pytest.approx(_exact(film, 10.0, 3e-8, 1e-5)[0], rel=1e-10)
    assert charge == 3e-8
    expected = {q.boundary: q.value for q in steady.boundary_quantities if q.sides is None}
    for values in _charges(shared_dir / "b" / "main_es_boundaries.csv").values():
        for name, value in values.items():
            assert value == pytest.approx(expected[name], rel=1e-10)


def test_an_event_changes_the_space_charge(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """The plate follows a global variable that the space charge reads."""
    text = _plate(density='{expression: "rho0"}') + (
        "global_variables: {rho0: {unit: C/m^3, initial: 1e-5 C/m^3}}\n"
        "events: {more: {physics: es, at: {times: [0.5 s]}, set: rho0, "
        'value: "4e-5[C/m^3]", probe: plate}}\n'
    )
    _run(write_model("event", text), shared_dir / "out")
    rows = probe_rows(shared_dir / "out" / "main_es_probes.csv")
    assert len(rows) == len(TIMES)
    for row in rows:
        t = float(row["time [s]"])
        rho = 4e-5 if t > 0.5 else 1e-5
        exact = _exact(False, 2 + 8 * t, 3e-8 * math.cos(3 * t), rho)[0]
        assert float(row["electric_potential [V]"]) == pytest.approx(exact, rel=1e-10)


BOX = """\
schema_version: 1
name: box
geometry:
  space: 2d
  regions: [low, high]
  boundaries: [west, east, south, north]
  interfaces: {joint: {between: [low, high]}}
  source:
    shapes:
      a: {primitive: rectangle, origin: [0 m, 0 m], size: [1 m, 0.4 m]}
      b: {primitive: rectangle, origin: [0 m, 0.4 m], size: [1 m, 0.6 m]}
    regions: {low: a, high: b}
    boundaries: {west: [a.xmin, b.xmin], east: [a.xmax, b.xmax], south: a.ymin, north: b.ymax}
mesh: {max_size: 0.1 m}
materials:
  a: {regions: low, properties: {relative_permittivity: 2}}
  b:
    regions: high
    properties: {relative_permittivity: {expression: "1 + x*y/1[m^2]"}}
physics:
  es:
    type: electrostatics
    discretization: {degree: 2}
    boundary_conditions:
      - type: electric_potential
        boundaries: south
        electric_potential: {expression: "3[V]*(1 + x/1[m])*cos(NOW/1[s])"}
      - {type: electric_potential, boundaries: north, electric_potential: -1 V}
      - type: floating_potential
        boundaries: west
        charge: {expression: "2e-11[C]*sin(NOW/1[s])"}
      - {type: floating_potential, boundaries: east, charge: 1e-11 C}
      - type: LAST
    sources:
      - type: space_charge_density
        regions: high
        space_charge_density: {expression: "1e-10[C/m^3]*exp(-NOW/1[s])*x/1[m]"}
studies:
  main: {steps: [{type: STEP}]}
output: {boundary_series: true}
"""
SHEET = """\
surface_charge_density
        boundaries: joint
        surface_charge_density: {expression: "5e-11[C/m^2]*(NOW/1[s])^2"}"""
THIN = (
    "{type: thin_dielectric_layer, boundaries: joint, thickness: 5 cm, relative_permittivity: 3}"
)


@pytest.mark.parametrize("film", [False, True], ids=["sheet", "layer"])
def test_two_conductors_equal_a_stationary_step_at_each_instant(
    film: bool, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = BOX.replace("type: LAST", THIN) if film else BOX.replace("LAST", SHEET)
    moving = text.replace("NOW", "t").replace("STEP", "transient, span: {end: 2 s, step: 1 s}")
    result = _run(write_model("moving", moving), shared_dir / "moving")
    found = _charges(shared_dir / "moving" / "main_es_boundaries.csv")
    notes = _notes(result)
    assert sorted(notes) == [0.0, 2.0]  # type: ignore[type-var]
    worst = [0.0, 0.0]
    for t in (0.0, 1.0, 2.0):
        name = f"at_{t:g}"
        steady = text.replace("NOW", f"{t!r}[s]").replace("STEP", "stationary")
        at = _run(write_model(name, steady), shared_dir / name)
        expected = {q.boundary: q.value for q in at.boundary_quantities if q.sides is None}
        scale = max(map(abs, expected.values()))
        for side, value in found[t].items():
            worst[1] = max(worst[1], abs(value - expected[side]) / scale)
        assert found[t]["west"] == pytest.approx(2e-11 * math.sin(t), abs=1e-10 * scale)
        assert found[t]["east"] == pytest.approx(1e-11, abs=1e-10 * scale)
        if t in notes:
            for side, (potential, _) in _notes(at)[None].items():
                worst[0] = max(worst[0], abs(notes[t][side][0] / potential - 1))
    print(f"two conductors, {'layer' if film else 'sheet'}: V_f {worst[0]:.1e}, Q {worst[1]:.1e}")
    assert max(worst) < 1e-10


SPHERES = """\
schema_version: 1
name: spheres
geometry:
  space: 2d_axisymmetric
  regions: [shell]
  boundaries: [inner, outer]
  source:
    primitive: disk
    inner_radius: 1 mm
    radius: 3 mm
    sides: {inner: inner, outer: outer}
mesh: {max_size: 0.1 mm}
materials:
  a: {regions: shell, properties: {relative_permittivity: 2}}
physics:
  es:
    type: electrostatics
    discretization: {degree: 2}
    boundary_conditions:
      - {type: floating_potential, boundaries: inner, charge: {expression: "1e-12[C/s]*t"}}
      - {type: electric_potential, boundaries: outer,
         electric_potential: {expression: "5[V/s]*t"}}
studies:
  main: {steps: [{type: transient, span: {start: 1 s, end: 2 s, step: 0.5 s}}]}
output: {boundary_series: true}
"""


def test_a_sphere_being_charged(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    result = _run(write_model("spheres", SPHERES), shared_dir / "out")
    elastance = (1 / 1e-3 - 1 / 3e-3) / (4 * math.pi * 2 * EPS0)  # V/C
    notes = _notes(result)
    assert sorted(notes) == [1.0, 2.0]  # type: ignore[type-var]
    for t, conductors in notes.items():
        assert t is not None
        [(potential, _)] = conductors.values()
        exact = 5 * t + 1e-12 * t * elastance
        print(f"sphere at {t} s: V_f/exact - 1 = {potential / exact - 1:.2e}")
        assert potential == pytest.approx(exact, rel=1e-3)
    for t, values in _charges(shared_dir / "out" / "main_es_boundaries.csv").items():
        assert values["inner"] == pytest.approx(1e-12 * t, rel=1e-9)
        assert values["outer"] == pytest.approx(-1e-12 * t, rel=1e-9)


BLOCK = """\
schema_version: 1
name: block
geometry:
  space: 3d
  regions: [slab]
  boundaries: [top, bottom]
  source: {primitive: box, size: [2 mm, 1 mm, 1 mm], sides: {bottom: zmin, top: zmax}}
mesh: {max_size: 0.4 mm}
materials:
  a: {regions: slab, properties: {relative_permittivity: 3}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
      - {type: floating_potential, boundaries: top, charge: {expression: "1e-12[C]*(1 + t/1[s])"}}
      - {type: ground, boundaries: bottom}
studies:
  main: {steps: [{type: transient, span: {end: 1 s, step: 0.5 s}}]}
"""


def test_a_plate_being_charged_in_3d(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    notes = _notes(_run(write_model("block", BLOCK), shared_dir / "out"))
    capacitance = 3 * EPS0 * 2e-6 / 1e-3  # F
    assert sorted(notes) == [0.0, 1.0]  # type: ignore[type-var]
    for t, conductors in notes.items():
        assert t is not None
        assert conductors["top"][0] == pytest.approx(1e-12 * (1 + t) / capacitance, rel=1e-10)

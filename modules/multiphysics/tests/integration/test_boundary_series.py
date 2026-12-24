r"""Boundary quantities at every output instant (``output.boundary_series``; CLAUDE.md, rule 6).

- **Slab** (1D, two layers of one material), empty or cold at t = 0, one face held at a
  value and the other at zero: the flow through the far face is the permeation curve
  :math:`J(t) = J_\infty [1 + 2 \sum (-1)^m \exp(-m^2 \pi^2 D t / L^2)]`. Backward Euler
  follows it at first order at the output instants. Crank-Nicolson follows it at second
  order **at the instants the file gives**, the middles of the steps, and only at first
  order if the values are read at the output instants.
- **Conservation**, step by step and to round-off: value times interval, added over the
  faces, is minus the change of the stored quantity (also of each layer, with the
  interface; across a contact; with Joule heat in a coupled group, both strategies).
  With adaptive steps the rows are the last half-steps: the integral of the series is
  that change to the accuracy of the scheme.
- The last row is the manifest's end value, bit for bit, unless an event or a lagged
  state variable changes the coefficients at the end of the step: the row is then the one
  that balances the step. Nothing is written at t = 0 except for a quasi-static physics,
  which is solved there.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]

LENGTH, K, CAPACITY = 0.01, 15.0, 4.0e6  # m, W/(m K), J/(m^3 K)
RISE = 100.0  # K

SLAB = """\
schema_version: 1
name: slab
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [left, right]
  interfaces: {{middle: {{between: [first, second]}}}}
  source:
    primitive: interval
    layers: {{first: 4 mm, second: 6 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: {size} mm}}
materials:
  m:
    regions: [first, second]
    properties:
      thermal_conductivity: 15 W/(m*K)
      density: 8000 kg/m^3
      heat_capacity: 500 J/(kg*K)
      electrical_conductivity: 1e4 S/m
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: {left}}}
      - {{type: temperature, boundaries: right, temperature: 300 K}}
{conditions}
    initial: {{temperature: 300 K}}
{more}
studies:
  main:
{coupling}
    steps:
      - {{type: transient, span: {{end: 20 s, step: {step} s}}, scheme: {scheme}{settings}}}
output:
  formats: []
  boundary_series: true
  region_integrals:
    stored: {{expression: "4e6[J/(m^3*K)]*(temperature - 300[K])"}}
"""


def _slab(**changes: Any) -> str:
    values = {
        "size": 1.0,
        "left": "400 K",
        "conditions": "",
        "more": "",
        "coupling": "",
        "step": 0.5,
        "scheme": "backward_euler",
        "settings": "",
    }
    return SLAB.format(**{**values, **changes})


def _csv(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV file read on rank 0, given to every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: list[dict[str, str]] = comm.bcast(rows, root=0)
    return found


Key = tuple[str, str, str]
"""Quantity, boundary and, on an interface, the region the flow leaves."""


def _solve(
    write_model: Write, out: Path, text: str, label: str = "heat", *, same_end: bool = True
) -> tuple[Any, Any]:
    """Run a model; return the report and the series of ``label``, checked against each other.

    Each series is a list of (time, output, interval or None, value). The manifest holds the
    numbers of the file, and the last of each is the end value of ``boundary_quantities``
    (not checked with ``same_end=False``).
    """
    report = run(write_model(out.name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    [name] = [f for f in report.manifest["files"] if str(f).endswith(f"_{label}_boundaries.csv")]
    series: dict[Key, list[tuple[float, float, float | None, float]]] = {}
    for row in _csv(out / Path(name).name):
        interval = float(row["interval [s]"]) if row["interval [s]"] else None
        series.setdefault((row["quantity"], row["boundary"], row["from"]), []).append(
            (float(row["time [s]"]), float(row["output [s]"]), interval, float(row["value"]))
        )
    entries = {
        (e["name"], e["boundary"], e.get("from", "")): e
        for e in report.manifest["boundary_series"]
        if e["physics"] == label
    }
    ends = {
        (q["name"], q["boundary"], q.get("from", "")): (q["time"], q["value"])
        for q in report.manifest["boundary_quantities"]
        if q["physics"] == label
    }
    assert set(entries) == set(series) == set(ends)
    for key, rows in series.items():
        entry = entries[key]
        assert entry["times_s"] == [r[0] for r in rows]
        assert entry["outputs_s"] == [r[1] for r in rows]
        assert entry["values"] == [r[3] for r in rows]
        assert entry.get("intervals_s", [None] * len(rows)) == [r[2] for r in rows]
        if same_end:
            assert (rows[-1][0], rows[-1][3]) == ends[key], key
    return report, series


def _stored(out: Path, region: str = "") -> dict[float, float]:
    """Stored heat of a region (all of them by default) at each output instant."""
    rows = _csv(out / "main_heat_regions.csv")
    return {float(r["time [s]"]): float(r["value"]) for r in rows if r["region"] == region}


def _curve(t: float, steady: float, diffusivity: float) -> float:
    rate = math.pi**2 * diffusivity / LENGTH**2
    return steady * (1 + 2 * sum((-1) ** m * math.exp(-(m**2) * rate * t) for m in range(1, 60)))


def _error(rows: Any, column: int, start: float = 4.0) -> float:
    """Largest error over the steady flow, reading the values at the times of ``column``."""
    steady = K * RISE / LENGTH
    return max(
        abs(row[3] - _curve(row[column], steady, K / CAPACITY)) / steady
        for row in rows
        if row[1] >= start
    )


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_the_permeation_curve_at_the_order_of_the_scheme(
    scheme: str, write_model: Write, shared_dir: Path
) -> None:
    errors, misread = [], []
    for step in (0.5, 0.25):
        out = shared_dir / f"step{step}"
        _, series = _solve(write_model, out, _slab(scheme=scheme, step=step, size=0.25))
        rows = series["heat_flow", "right", ""]
        assert [r[1] for r in rows] == pytest.approx(
            [step * k for k in range(1, round(20 / step) + 1)]
        )
        errors.append(_error(rows, 0))
        misread.append(_error(rows, 1))
        last = rows[-1]
        middle = last[1] - step / 2 if scheme == "crank_nicolson" else last[1]
        assert last[0] == pytest.approx(middle)
        assert last[2] == pytest.approx(step)
    print(f"{scheme}: errors {errors}, read at the output instants {misread}")
    order = math.log2(errors[0] / errors[1])
    if scheme == "backward_euler":
        assert errors == misread
        assert 0.8 < order < 1.2
        assert errors[1] < 0.03
    else:
        assert 1.7 < order < 2.3
        assert errors[1] < 0.003
        assert 0.8 < math.log2(misread[0] / misread[1]) < 1.2


def _balance(series: Any, stored: dict[float, float], keys: list[Key], skip: int = 0) -> float:
    """Largest imbalance of a step (flow times interval against the storage), relative."""
    instants = sorted(stored)
    worst = 0.0
    for index in range(skip, len(instants) - 1):
        left = 0.0
        for key in keys:
            _, output, interval, value = series[key][index]
            assert output == instants[index + 1]
            left += value * interval
        change = stored[instants[index + 1]] - stored[instants[index]]
        worst = max(worst, abs(left + change))
    return worst / max(map(abs, stored.values()))


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_each_step_is_balanced(scheme: str, write_model: Write, shared_dir: Path) -> None:
    out = shared_dir / "balance"
    _, series = _solve(write_model, out, _slab(scheme=scheme))
    skip = 2 if scheme == "crank_nicolson" else 0  # two halves: the file has the second
    faces = {side: ("heat_flow", side, "") for side in ("left", "right")}
    inner = {region: ("heat_flow", "middle", region) for region in ("first", "second")}
    for region, keys in (
        ("", list(faces.values())),
        ("first", [faces["left"], inner["first"]]),
        ("second", [faces["right"], inner["second"]]),
    ):
        assert _balance(series, _stored(out, region), keys, skip) < 1e-11, region
    if skip:
        assert [r[2] for r in series[faces["left"]][:3]] == pytest.approx([0.25, 0.25, 0.5])


def test_output_every_and_a_physics_without_series(write_model: Write, shared_dir: Path) -> None:
    text = _slab(settings=", output_every: 7")
    _, series = _solve(write_model, shared_dir / "sparse", text)
    rows = series["heat_flow", "left", ""]
    assert [r[1] for r in rows] == [3.5, 7.0, 10.5, 14.0, 17.5, 20.0]
    assert {r[2] for r in rows} == {0.5}  # each row is its own step's flow, not a mean since
    off = shared_dir / "off"
    report = run(write_model("off", text.replace("  boundary_series: true\n", "")), off)
    assert report.ok
    assert "boundary_series" not in report.manifest
    assert not (off / "main_heat_boundaries.csv").exists()


def test_adaptive_steps(write_model: Write, shared_dir: Path) -> None:
    """The face is heated smoothly, so the trapezoidal rule integrates the flow well."""
    out = shared_dir / "adaptive"
    left = '{expression: "300[K] + 100[K]*(1 - (1 + t/2[s])*exp(-t/2[s]))"}'
    settings = ", adaptive: {tolerance: 1e-5}"
    text = _slab(scheme="crank_nicolson", left=left, settings=settings)
    report, series = _solve(write_model, out, text)
    assert report.manifest["engine"]["time_steps"] > 40
    stored = _stored(out)
    total = 0.0
    for side in ("left", "right"):
        rows = series["heat_flow", side, ""]
        assert [r[1] for r in rows] == [0.5 * k for k in range(1, 41)]
        for time, output, interval, _ in rows:
            assert interval is not None and 0 < interval <= 0.25 * (1 + 1e-12)
            assert output - interval <= time <= output
        times = [0.0] + [r[0] for r in rows]  # no flow at the start: the slab is uniform
        values = [0.0] + [r[3] for r in rows]
        total += sum(
            (b - a) * (x + y) / 2
            for a, b, x, y in zip(times, times[1:], values, values[1:], strict=False)
        )
    assert total == pytest.approx(-stored[20.0], rel=2e-3)


CONTACT = "      - {type: thermal_contact, boundaries: middle, contact_resistance: 1e-4 m^2*K/W}\n"


def test_a_contact(write_model: Write, shared_dir: Path) -> None:
    out = shared_dir / "contact"
    text = _slab(conditions=CONTACT).split("  region_integrals")[0]
    _, series = _solve(write_model, out, text)
    leaves = series["heat_flow", "middle", "first"]
    enters = series["heat_flow", "middle", "second"]
    assert len(leaves) == 40
    for one, other in zip(leaves, enters, strict=True):
        assert one[2] == pytest.approx(0.5)
        assert one[3] == pytest.approx(-other[3], rel=1e-9)
    assert max(r[3] for r in leaves) > 1e4


JOULE = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - type: electric_potential
        boundaries: left
        electric_potential: {expression: "0.02[V/s]*t"}
      - {type: ground, boundaries: right}
couplings:
  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize("settings", ["", ", adaptive: {tolerance: 1e-4}"], ids=["fixed", "adapt"])
def test_a_coupled_group(
    strategy: str, settings: str, write_model: Write, shared_dir: Path
) -> None:
    out = shared_dir / "coupled"
    text = _slab(more=JOULE, coupling=f"    coupling_strategy: {strategy}", settings=settings)
    _, series = _solve(write_model, out, text)
    _, currents = _solve(write_model, out, text, "electric")
    entering = currents["current", "left", ""]
    assert [r[1] for r in entering] == [0.5 * k for k in range(41)]  # t = 0 is solved
    assert all(r[2] is None and r[0] == r[1] for r in entering)
    leaving = currents["current", "right", ""]
    for one, other in zip(entering, leaving, strict=True):
        assert other[3] == pytest.approx(1e4 * 0.02 * one[1] / LENGTH, rel=1e-9, abs=1e-9)
        assert one[3] == pytest.approx(-other[3], rel=1e-9, abs=1e-9)
    if settings:
        return
    stored = _stored(out)
    for index in range(40):
        left, right = (series["heat_flow", side, ""][index] for side in ("left", "right"))
        t = left[1]
        power = 0.02 * t * leaving[index + 1][3]
        change = stored[t] - stored[t - 0.5]
        assert left[2] is not None
        assert 0.5 * (power - left[3] - right[3]) == pytest.approx(change, abs=1e-6 * stored[20.0])


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_a_coupled_group_with_contacts(scheme: str, write_model: Write, shared_dir: Path) -> None:
    """Both fields jump at the interface: each step is balanced, the heat of the contact too."""
    out = shared_dir / "coupled_contact"
    joint = "{type: electrical_contact, boundaries: middle, contact_resistance: 1e-6 ohm*m^2}"
    joule = JOULE.replace("couplings:\n", f"      - {joint}\ncouplings:\n")
    text = _slab(more=joule, conditions=CONTACT, scheme=scheme)
    _, series = _solve(write_model, out, text)
    _, currents = _solve(write_model, out, text, "electric")
    entering, leaving = (currents["current", side, ""] for side in ("left", "right"))
    assert len(entering) == 41  # t = 0 is solved
    for one, other in zip(entering, leaving, strict=True):
        current = 0.02 * one[1] / (LENGTH / 1e4 + 1e-6)
        assert other[3] == pytest.approx(current, rel=1e-9, abs=1e-9)
        assert one[3] == pytest.approx(-other[3], rel=1e-9, abs=1e-9)
    stored = _stored(out)
    power = {row[1]: 0.02 * row[1] * row[3] for row in leaving}
    for index in range(2 if scheme == "crank_nicolson" else 0, 40):  # the first are two halves
        left, right = (series["heat_flow", side, ""][index] for side in ("left", "right"))
        end = left[1]
        assert left[2] == pytest.approx(0.5)
        given = power[end]
        if scheme == "crank_nicolson":
            given = (given + power[end - 0.5]) / 2
        change = stored[end] - stored[end - 0.5]
        assert 0.5 * (given - left[3] - right[3]) == pytest.approx(change, abs=1e-6 * stored[20.0])


EXCHANGE = """\
schema_version: 1
name: exchange
geometry:
  space: 1d
  regions: [plate]
  boundaries: [start, end]
  source: {primitive: interval, layers: {plate: 1 m}, sides: {start: xmin, end: xmax}}
mesh: {max_size: 0.05 m}
materials: {}
global_variables:
  k: {unit: 1/s, initial: 50 1/s}
physics:
  u:
    type: pde
    discretization: {degree: 2}
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/s
      coefficients: {damping: 1, diffusion: 0.05 m^2/s, source: {expression: "-k*(u - y)"}}
    boundary_conditions:
      - {type: dirichlet, boundaries: start, u: 1}
      - {type: dirichlet, boundaries: end, u: 0}
    initial: {u: 0}
state_variables:
  y: {physics: u, rate: "k*(u - y)", initial: 0, coupling: implicit}
studies:
  main:
    steps: [{type: transient, span: {end: 2 s, step: 0.1 s}, scheme: SCHEME}]
output:
  formats: []
  boundary_series: true
  region_integrals:
    total: {expression: "u + y", physics: u}
"""


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_a_stiff_exchange_solved_with_the_field(
    scheme: str, write_model: Write, shared_dir: Path
) -> None:
    """What enters is what the field and the variable gain, 5 times faster than the step."""
    out = shared_dir / "exchange"
    _, series = _solve(write_model, out, EXCHANGE.replace("SCHEME", scheme), "u")
    rows = _csv(out / "main_u_regions.csv")
    total = {float(r["time [s]"]): float(r["value"]) for r in rows if not r["region"]}
    skip = 2 if scheme == "crank_nicolson" else 0
    faces = [("flow", side, "") for side in ("start", "end")]
    assert _balance(series, total, faces, skip) < 1e-9


def test_a_quantity_that_reads_an_implicit_state(write_model: Write, shared_dir: Path) -> None:
    """The power of a contact whose resistance is a state: of the end of each step."""
    out = shared_dir / "aged_contact"
    joint = (
        "{type: electrical_contact, boundaries: middle, "
        'contact_resistance: {expression: "1e-6[ohm*m^2]*(1 + p)"}}'
    )
    joule = JOULE.replace("couplings:\n", f"      - {joint}\ncouplings:\n")
    state = """\
state_variables:
  p: {physics: heat, initial: 0, rate: "0.002[1/(K*s)]*(temperature - 250[K])", coupling: implicit}
"""
    text = _slab(more=joule + state)
    _solve(write_model, out, text)
    _, currents = _solve(write_model, out, text, "electric")
    [power] = [rows for (name, _, _), rows in currents.items() if name == "contact_power"]
    leaving = {r[1]: r[3] for r in currents["current", "right", ""]}
    for _, output, _, value in power[1:]:  # what the contact takes of U J is J^2 R
        current = leaving[output]
        expected = current * (0.02 * output - current * LENGTH / 1e4)
        assert value == pytest.approx(expected, rel=1e-6)


BAR = """\
schema_version: 1
name: bar
geometry:
  space: 2d
  regions: [bar]
  boundaries: [fixed, pulled, bottom, top]
  source:
    primitive: rectangle
    size: [100 mm, 10 mm]
    sides: {fixed: xmin, pulled: xmax, bottom: ymin, top: ymax}
mesh: {max_size: 5 mm}
materials:
  m:
    regions: bar
    properties: {youngs_modulus: 1 GPa, poissons_ratio: 0, density: 1000 kg/m^3}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    dynamics: dynamic
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: fixed, displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}
      - {type: traction, boundaries: pulled, traction_x: 1 kPa}
studies:
  main:
    steps: [{type: transient, span: {end: 200 us, step: 5 us}}]
output: {formats: [], boundary_series: true}
"""


def test_a_solid_with_inertia(write_model: Write, shared_dir: Path) -> None:
    """A bar pulled suddenly: its fixed end holds twice the load once the wave is reflected.

    The wave takes 0.1 ms to cross it (c = 1000 m/s); until then the support feels nothing.
    """
    _, series = _solve(write_model, shared_dir / "bar", BAR, "solid")
    rows = series["reaction_force_x", "fixed", ""]
    assert len(rows) == 40
    assert all(r[2] is None and r[0] == r[1] for r in rows)
    load = 1e3 * 0.01  # N/m
    early = [r[3] for r in rows if r[1] < 0.07e-3]
    late = [r[3] for r in rows if 0.14e-3 < r[1] < 0.19e-3]
    assert max(map(abs, early)) < 0.05 * load
    assert sum(late) / len(late) == pytest.approx(-2 * load, rel=0.05)


EVENT = """\
probes:
  face: {point: [0 mm]}
global_variables:
  supplied: {unit: W/m^2, initial: 1000 W/m^2}
events:
  switched_off: {physics: heat, at: {times: [5 s]}, set: supplied, value: "0[W/m^2]", probe: face}
"""


def test_an_event_changes_the_flow_only_after_its_instant(
    write_model: Write, shared_dir: Path
) -> None:
    """The step that ends at the event was solved with the old flux, and so is its row."""
    out = shared_dir / "event"
    text = _slab(more=EVENT).replace(
        "{type: temperature, boundaries: left, temperature: 400 K}",
        '{type: heat_flux, boundaries: left, heat_flux: {expression: "supplied"}}',
    )
    _, series = _solve(write_model, out, text)
    for _, output, _, value in series["heat_flow", "left", ""]:
        assert value == pytest.approx(-1000.0 if output <= 5.0 else 0.0, rel=1e-9, abs=1e-9)
    faces = [("heat_flow", side, "") for side in ("left", "right")]
    assert _balance(series, _stored(out), faces) < 1e-9


STATE = """\
state_variables:
  p:
    physics: heat
    initial: 1
    rate: "-0.02[1/(K*s)]*(temperature - 295[K])*p"
    coupling: explicit
"""


@pytest.mark.parametrize("change", ["event", "lagged state"])
def test_a_change_at_the_end_reaches_only_the_end_value(
    change: str, write_model: Write, shared_dir: Path
) -> None:
    """The last row balances the last step; ``boundary_quantities`` has the new coefficients.

    The rate of the state reads the temperature: the step is solved with a prediction of the
    state from the old temperature, corrected afterwards with the new one.
    """
    out = shared_dir / "late"
    more = EVENT.replace("5 s", "20 s") if change == "event" else STATE
    flux = "supplied" if change == "event" else "1000[W/m^2]*p"
    text = _slab(more=more).replace(
        "{type: temperature, boundaries: left, temperature: 400 K}",
        '{type: heat_flux, boundaries: left, heat_flux: {expression: "FLUX"}}',
    )
    report, series = _solve(write_model, out, text.replace("FLUX", flux), same_end=False)
    last = series["heat_flow", "left", ""][-1][3]
    [end] = [
        q["value"]
        for q in report.manifest["boundary_quantities"]
        if (q["name"], q["boundary"]) == ("heat_flow", "left")
    ]
    print(f"{change}: last row {last}, end value {end}")
    faces = [("heat_flow", side, "") for side in ("left", "right")]
    assert _balance(series, _stored(out), faces) < 1e-9
    if change == "event":
        assert last == pytest.approx(-1000.0, rel=1e-9)
        assert end == pytest.approx(0.0, abs=1e-6)
    else:
        assert last < 0 and 1e-6 < abs(end / last - 1) < 0.05

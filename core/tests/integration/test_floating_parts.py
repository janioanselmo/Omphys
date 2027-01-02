"""The level of a region that only far weaker surroundings hold (ADR 0089).

A metal inside an insulator, and what is like it. Everything holds under ``mpirun -n 2``.

- **Right**, at every contrast, where the problem is linear: against the series of resistances in
  1D, for each physics with a scalar field, direct and iterative, stationary and in time; with a
  source in the metal, a film, a contact, a part inside a part, periodic sides; and, for the order
  of convergence, a metal ring between two cylinders.
- **As it was**, to the last bit, where the round-off does not matter.
- **Never in silence** where it cannot be corrected: Newton's method and coupled groups.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from contextlib import suppress
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

LINE = """schema_version: 1
name: line
geometry:
  space: 1d
  regions: [a, metal, b]
  boundaries: [left, right]
  INTERFACES
  source:
    primitive: interval
    layers: {a: 1 mm, metal: 1 mm, b: 2 mm}
    sides: {left: xmin, right: xmax}
mesh: {max_size: SIZE}
"""
ENDS = {
    "electric_currents": (
        "{type: electric_potential, boundaries: left, electric_potential: 1 V}",
        "{type: ground, boundaries: right}",
    ),
    "heat_transfer": (
        "{type: temperature, boundaries: left, temperature: 301 K}",
        "{type: temperature, boundaries: right, temperature: 300 K}",
    ),
    "species_transport": (
        "{type: concentration, boundaries: left, concentration: 1 mol/m^3}",
        "{type: concentration, boundaries: right, concentration: 0 mol/m^3}",
    ),
    "pde": (
        "{type: dirichlet, boundaries: left, u: 1 V}",
        "{type: dirichlet, boundaries: right, u: 0 V}",
    ),
}
ENDS["electrostatics"] = ENDS["electric_currents"]
PROPERTY = {
    "electric_currents": ("electrical_conductivity", "S/m", 1e-12),
    "electrostatics": ("relative_permittivity", "", 1.0),
    "heat_transfer": ("thermal_conductivity", "W/(m*K)", 1e-2),
    "species_transport": ("diffusivity", "m^2/s", 1e-14),
}
STEADY = "{type: stationary}"
NOTE = "was lost in the round-off of the matrix"

Solve = Callable[..., tuple[Any, float]]


@pytest.fixture
def solve(tmp_path: Path) -> Solve:
    """Run a model; return the report and the field in the middle of the metal."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    folder = Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))
    count = [0]

    def solved(text: str, at: str = "1.5 mm", label: str = "p") -> tuple[Any, float]:
        count[0] += 1
        file = folder / f"m{count[0]}.yaml"
        if comm.rank == 0:
            file.write_text(f"{text}probes: {{metal: {{point: [{at}]}}}}\n", encoding="utf-8")
        comm.barrier()
        report = run(file, folder / file.stem)
        print(report.problems)
        value = None
        if comm.rank == 0 and report.ok:
            rows = (folder / file.stem / f"main_{label}_probes.csv").read_text("utf-8")
            value = float(rows.split(",")[-1])
        value = comm.bcast(value, root=0)
        return report, math.nan if value is None else value

    return solved


def _line(
    kind: str,
    contrast: float,
    step: str = STEADY,
    size: str = "0.02 mm",
    more: str = "",
    interfaces: str = "",
    properties: str = "",
) -> str:
    """Return a model of the three layers: 1, 1 and 2 mm, the one in the middle of metal."""
    head = LINE.replace("SIZE", size).replace("INTERFACES", interfaces)
    left, right = ENDS[kind]
    if kind == "pde":
        body = f"""physics:
  p:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: V
      source_unit: A/m^3
      coefficients: {{diffusion: 1e-12 S/m}}
      by_region: [{{regions: metal, coefficients: {{diffusion: {1e-12 * contrast!r} S/m}}}}]
"""
    else:
        name, unit, base = PROPERTY[kind]
        inside = f"{name}: {base * contrast!r} {unit}".strip()
        body = f"""materials:
  i: {{regions: [a, b], properties: {{{name}: {base!r} {unit}{properties}}}}}
  m: {{regions: metal, properties: {{{inside}{properties}}}}}
physics:
  p:
    type: {kind}
"""
    return f"""{head}{body}    boundary_conditions:
      - {left}
      - {right}
{more}studies: {{main: {{steps: [{step}]}}}}
"""


def _notes(report: Any) -> str:
    return "\n".join(str(note) for note in report.result.info.get("notes", []))


@pytest.mark.parametrize("contrast", [1e10, 1e14, 6e19])
@pytest.mark.parametrize("kind", sorted(ENDS))
def test_a_metal_in_an_insulator_gets_its_level(solve: Solve, kind: str, contrast: float) -> None:
    """Two thirds: 1 mm of insulator on one side and 2 mm on the other. It was 0 from 1e16."""
    report, found = solve(_line(kind, contrast))
    assert report.ok, report.problems
    offset = 300.0 if kind == "heat_transfer" else 0.0
    assert found - offset == pytest.approx(2 / 3, abs=1e-6)
    if contrast > 1e12:  # below it the error is small in some, and corrected without a word
        assert NOTE in _notes(report) and "in metal" in _notes(report)


def test_a_finer_mesh_does_not_spoil_it(solve: Solve) -> None:
    _, found = solve(_line("electric_currents", 1e10, size="0.002 mm"))
    assert found == pytest.approx(2 / 3, abs=1e-8)


def test_the_iterative_solver_too(solve: Solve) -> None:
    step = "{type: stationary, solver: {linear_solver: iterative}}"
    report, found = solve(_line("electric_currents", 1e12, step))
    assert report.ok, report.problems
    assert found == pytest.approx(2 / 3, abs=1e-6)


def test_the_currents_through_the_ends_balance(solve: Solve) -> None:
    """1 V over 3 mm of insulator of 1e-12 S/m."""
    report, _ = solve(_line("electric_currents", 6e19))
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    assert flows["left"] == pytest.approx(-1e-12 / 3e-3, rel=1e-9)
    assert flows["right"] == pytest.approx(1e-12 / 3e-3, rel=1e-9)


def test_a_source_in_the_metal_counts(solve: Solve) -> None:
    """Q W/m^2 leave by 1 mm and by 2 mm of insulator: T = 300 + 2/3 + Q (2/3 mm) / k."""
    source = "    sources:\n      - {type: heat_source, regions: metal, power_density: 1 kW/m^3}\n"
    _, found = solve(_line("heat_transfer", 1e14, more=source))
    rise = 1e3 * 1e-3 * (2 / 3 * 1e-3) / 1e-2
    assert found == pytest.approx(300 + 2 / 3 + rise, abs=1e-6)


@pytest.mark.parametrize("contrast", [1e6, 1.0])
def test_where_round_off_does_not_matter_the_solution_is_the_same(
    solve: Solve, contrast: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    from omphys.infrastructure.fenicsx import backend

    report, found = solve(_line("electric_currents", contrast))
    monkeypatch.setattr(backend, "floating_parts", lambda *args, **kwargs: None)
    _, before = solve(_line("electric_currents", contrast))
    assert found == before
    assert NOTE not in _notes(report)


def test_a_metal_on_an_electrode_is_left_alone(
    solve: Solve, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its own conductance holds it: nothing to measure."""
    from omphys.infrastructure.fenicsx import floating_parts as module

    found: list[Any] = []
    plain = module.weakly_held

    def watched(*args: Any) -> Any:
        found.append(plain(*args))
        return found[-1]

    monkeypatch.setattr(module, "weakly_held", watched)
    text = (
        _line("electric_currents", 1e18)
        .replace("{a: 1 mm, metal: 1 mm, b: 2 mm}", "{metal: 1 mm, a: 1 mm, b: 2 mm}")
        .replace("regions: [a, metal, b]", "regions: [metal, a, b]")
    )
    _, value = solve(text, "0.5 mm")
    assert value == pytest.approx(1.0, abs=1e-12)
    assert found == [[]]


def test_a_film_far_weaker_than_the_body(solve: Solve) -> None:
    """The whole body floats: films of 2 and 1 times 1e-9 W/(m^2 K) hold 100 W/(m K)."""
    text = LINE.replace("SIZE", "0.02 mm").replace("INTERFACES", "")
    film = (
        "{{type: convection, boundaries: {}, heat_transfer_coefficient: {} W/(m^2*K), "
        "external_temperature: {} K}}"
    )
    _, found = solve(
        f"""{text}materials:
  m: {{regions: [a, metal, b], properties: {{thermal_conductivity: 100 W/(m*K)}}}}
physics:
  p:
    type: heat_transfer
    boundary_conditions:
      - {film.format("left", 2e-9, 301)}
      - {film.format("right", 1e-9, 300)}
studies: {{main: {{steps: [{STEADY}]}}}}
"""
    )
    assert found == pytest.approx(300 + 2 / 3, abs=1e-6)


def test_a_field_broken_on_a_contact(solve: Solve) -> None:
    """The contact adds the resistance of one more millimetre: 2 mm against 2 mm."""
    contact = (
        "      - {type: electrical_contact, boundaries: joint, contact_resistance: 1e9 ohm*m^2}\n"
    )
    interfaces = "interfaces: {joint: {between: [a, metal]}}"
    report, found = solve(_line("electric_currents", 6e19, more=contact, interfaces=interfaces))
    assert report.ok, report.problems
    assert found == pytest.approx(0.5, abs=1e-6)
    assert "in metal" in _notes(report)


def test_a_part_inside_a_part(solve: Solve) -> None:
    """A metal in a poor conductor in an insulator: each has a level of its own to lose."""
    text = (
        _line("electric_currents", 1e10)
        .replace("regions: [a, metal, b]", "regions: [a, s, metal, t, b]")
        .replace("layers: {a: 1 mm,", "layers: {a: 1 mm, s: 1 mm,")
        .replace("metal: 1 mm, b: 2 mm}", "metal: 1 mm, t: 1 mm, b: 2 mm}")
        .replace(
            "materials:\n",
            "materials:\n  s: {regions: [s, t], properties: {electrical_conductivity: 1 S/m}}\n",
        )
        .replace("conductivity: 0.01 S/m", "conductivity: 1e13 S/m")
    )
    for at in ("1.5 mm", "2.5 mm", "3.5 mm"):
        _, found = solve(text, at)
        assert found == pytest.approx(2 / 3, abs=1e-6)


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_in_time(solve: Solve, scheme: str) -> None:
    """A heat that is stored: against the same model with a contrast that loses nothing."""
    stored = ", density: 1 kg/m^3, heat_capacity: 1000 J/(kg*K)"
    step = f"{{type: transient, scheme: {scheme}, span: {{start: 0 s, end: 0.2 s, step: 0.02 s}}}}"
    start = "    initial: {temperature: 300 K}\n"
    found = [
        solve(_line("heat_transfer", c, step, more=start, properties=stored))[1]
        for c in (1e6, 1e14)
    ]
    assert found[1] == pytest.approx(found[0], abs=2e-6)
    assert 300.01 < found[0] < 300.66  # on its way


def test_currents_solved_at_each_instant(solve: Solve) -> None:
    """The potential starts at zero, where there is nothing to lose, and grows."""
    text = _line(
        "electric_currents",
        6e19,
        "{type: transient, span: {start: 0 s, end: 2 s, step: 1 s}}",
    ).replace("electric_potential: 1 V", 'electric_potential: {expression: "1[V]*t/2[s]"}')
    _, found = solve(text)
    assert found == pytest.approx(2 / 3, abs=1e-6)


PERIODIC = """schema_version: 1
name: cell
geometry:
  space: 2d
  regions: [a, metal]
  boundaries: [left, right, top, bottom]
  source:
    shapes:
      o: {primitive: rectangle, size: [4 mm, 3 mm]}
      w: {primitive: rectangle, size: [1 mm, 1 mm], origin: [1 mm, 2 mm]}
      v: {primitive: rectangle, size: [1 mm, 1 mm], origin: [1 mm, 0 mm]}
    regions: {a: {difference: [o, w, v]}, metal: {union: [w, v]}}
    boundaries: {left: o.xmin, right: o.xmax, top: o.ymax, bottom: o.ymin}
mesh: {max_size: 0.3 mm}
constraints:
  up: {type: periodic, source: bottom, target: top, translation: [0 mm, 3 mm]}
materials:
  i: {regions: a, properties: {electrical_conductivity: 1e-12 S/m}}
  m: {regions: metal, properties: {electrical_conductivity: SIGMA S/m}}
physics:
  p:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: left, electric_potential: 1 V}
      - {type: ground, boundaries: right}
studies: {main: {steps: [{type: stationary}]}}
"""


def test_a_metal_across_a_periodic_side(solve: Solve) -> None:
    """Its two halves are one part, joined only by the periodic condition."""
    _, right = solve(PERIODIC.replace("SIGMA", "1e-6"), "1.5 mm, 0.5 mm")
    for at in ("1.5 mm, 0.5 mm", "1.5 mm, 2.5 mm"):
        report, found = solve(PERIODIC.replace("SIGMA", "6e7"), at)
        assert found == pytest.approx(right, abs=2e-6)
    assert NOTE in _notes(report)


RING = """schema_version: 1
name: ring
geometry:
  space: 2d_axisymmetric
  regions: [a, metal, b]
  boundaries: [inner, outer]
  source:
    shapes:
      i: {primitive: rectangle, size: [1 mm, 1 mm], origin: [1 mm, 0 mm]}
      m: {primitive: rectangle, size: [1 mm, 1 mm], origin: [2 mm, 0 mm]}
      o: {primitive: rectangle, size: [2 mm, 1 mm], origin: [3 mm, 0 mm]}
    regions: {a: i, metal: m, b: o}
    boundaries: {inner: i.xmin, outer: o.xmax}
mesh: {max_size: SIZE}
materials:
  i: {regions: [a, b], properties: {electrical_conductivity: 1e-12 S/m}}
  m: {regions: metal, properties: {electrical_conductivity: 6e7 S/m}}
physics:
  p:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: inner, electric_potential: 1 V}
      - {type: ground, boundaries: outer}
studies: {main: {steps: [{type: stationary}]}}
"""


def test_the_level_converges_with_the_mesh(solve: Solve) -> None:
    """A floating ring between cylinders: V = ln(5/3) / (ln(2/1) + ln(5/3)), of order h^2."""
    exact = math.log(5 / 3) / (math.log(2) + math.log(5 / 3))
    errors = [
        abs(solve(RING.replace("SIZE", size), "2.5 mm, 0.5 mm")[1] - exact)
        for size in ("0.5 mm", "0.25 mm", "0.125 mm")
    ]
    print("ring", errors)
    assert errors[-1] < 3e-4
    for coarse, fine in pairwise(errors):
        assert math.log2(coarse / fine) > 1.6


def _newton(contrast: float, search: str) -> str:
    step = f"{{type: stationary, solver: {{line_search: {search}}}}}"
    return _line("electric_currents", contrast, step).replace(
        "electrical_conductivity: 1e-12 S/m",
        "electrical_conductivity: {expression: '1e-12[S/m]*(1 + electric_potential/1e9[V])'}",
    )


def test_newtons_method_is_right_or_names_the_region(solve: Solve) -> None:
    _, found = solve(_newton(1e12, "basic"))  # whole steps repair the level by themselves
    assert found == pytest.approx(2 / 3, abs=1e-5)
    report, _ = solve(_newton(6e19, "basic"))
    assert not report.ok
    said = str(report.problems[0])
    assert "only far weaker surroundings hold the electric_potential in metal" in said


HEATED = """  q:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 300 K}
couplings:
  j: {type: joule_heating, physics: {electric: p, heat: q}}
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize("contrast", [1e12, 6e19])
def test_a_coupled_group_is_never_wrong_in_silence(
    solve: Solve, strategy: str, contrast: float
) -> None:
    text = (
        _line(
            "electric_currents",
            contrast,
            more=HEATED,
            properties=", thermal_conductivity: 1 W/(m*K)",
        )
        .replace(
            "electrical_conductivity: 1e-12 S/m",
            "electrical_conductivity: "
            "{expression: '1e-12[S/m]*(1 + (temperature - 300[K])/1000[K])'}",
        )
        .replace("{main: {steps", f"{{main: {{coupling_strategy: {strategy}, steps")
    )
    report, found = solve(text)
    if report.ok:
        assert found == pytest.approx(2 / 3, abs=1e-3)
    else:
        said = str(report.problems[0])
        assert "electric_potential in metal" in said
        assert "Give that region a property closer" in said


@pytest.mark.parametrize("failed", ["p", "q"])
def test_only_the_physics_that_failed_is_blamed(
    solve: Solve, failed: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The contrast is that of ``p``: it says nothing of a solve of ``q`` that failed."""
    from omphys.infrastructure.fenicsx import coupled
    from omphys.infrastructure.fenicsx.nonlinear import NewtonFailedError

    given = coupled._Member.solve

    def refused(member: coupled._Member, relaxation: float) -> None:
        with suppress(NewtonFailedError):  # as the contrast may make that of ``p``
            given(member, relaxation)
        if member.label == failed:
            raise NewtonFailedError("Newton's method did not converge")

    monkeypatch.setattr(coupled._Member, "solve", refused)
    text = _line(
        "electric_currents",
        1e12,
        more=HEATED,
        properties=", thermal_conductivity: 1 W/(m*K)",
    ).replace(
        "electrical_conductivity: 1e-12 S/m",
        "electrical_conductivity: {expression: '1e-12[S/m]*(1 + (temperature - 300[K])/1000[K])'}",
    )
    text = text.replace("{main: {steps", "{main: {coupling_strategy: segregated, steps")
    report, _ = solve(text)
    said = str(report.problems[0])
    assert f"physics {failed}: Newton's method did not converge" in said
    assert ("surroundings hold the electric_potential in metal" in said) is (failed == "p")


def test_more_pieces_than_are_measured_say_so(
    solve: Solve, monkeypatch: pytest.MonkeyPatch
) -> None:
    from omphys.infrastructure.fenicsx import floating_parts as module

    monkeypatch.setattr(module, "MOST_PARTS", 0)
    report, _ = solve(_line("electric_currents", 1e12))
    assert "hold 1 separate pieces" in _notes(report)


@pytest.mark.parametrize(
    "step",
    [STEADY, "{type: transient, span: {start: 0 s, end: 3 s, step: 1 s}}"],
    ids=["stationary", "transient"],
)
def test_newtons_method_with_nothing_to_solve(solve: Solve, step: str) -> None:
    """It starts from the solution and builds no matrix."""
    text = _line(
        "heat_transfer",
        1e12,
        step,
        more="    initial: {temperature: 300 K}\n",
        properties=", density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)",
    )
    law = "{expression: '0.01[W/(m*K)]*(1 + (temperature - 300[K])/1000[K])'}"
    text = text.replace("temperature: 301 K", "temperature: 300 K")
    text = text.replace("thermal_conductivity: 0.01 W/(m*K)", f"thermal_conductivity: {law}")
    report, found = solve(text)
    assert report.ok, report.problems
    assert found == pytest.approx(300, abs=1e-9)
    assert "weaker surroundings" not in _notes(report)


@pytest.mark.parametrize(
    "span",
    [
        "scheme: crank_nicolson, span: {end: 200 s, step: 8 s}",
        "span: {end: 200 s, step: 0.1 s}",
        "span: {end: 200 s, step: 10 s}, adaptive: {tolerance: 1e-4, initial_step: 0.1 s}",
    ],
    ids=["coarse", "long", "adaptive"],
)
def test_a_uniform_body_that_cools_raises_no_alarm(solve: Solve, span: str) -> None:
    """Newton's tolerance adds up over the steps, next to a range that is always tiny."""
    film = (
        "{type: convection, boundaries: right, heat_transfer_coefficient: 100 W/(m^2*K), "
        "external_temperature: 300 K}"
    )
    head = (
        LINE.replace("SIZE", "1 mm")
        .replace("INTERFACES", "")
        .replace("1 mm, metal: 1 mm, b: 2", "4 mm, metal: 2 mm, b: 4")
    )
    report, found = solve(
        f"""{head}materials:
  m:
    regions: [a, metal, b]
    properties:
      thermal_conductivity: 1e8 W/(m*K)
      density: {{table: {{temperature: [300 K, 500 K], value: [1000 kg/m^3, 900 kg/m^3]}}}}
      heat_capacity:
        table: {{temperature: [300 K, 500 K], value: [500 J/(kg*K), 1500 J/(kg*K)]}}
physics:
  p:
    type: heat_transfer
    initial: {{temperature: 500 K}}
    boundary_conditions: [{film}]
studies:
  main: {{steps: [{{type: transient, {span}}}]}}
"""
    )
    assert report.ok, report.problems
    assert 300 < found < 400
    assert "surroundings" not in _notes(report)

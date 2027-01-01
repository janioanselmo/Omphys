"""Exchange of a species with an immobile form of it, ``immobile_exchange`` (ADR 0061).

- Closed box, uniform: ``c + c_t`` constant, ``c_t`` against the closed form of
  ``y' = k (T - y)(n - y) - p y`` (orders 1 and 2 in time), also far stiffer than the step.
- Closed box, not uniform: the amounts the run reports are constant, on a coarse mesh; inflow
  against storage with advection and SUPG; the steady flow through sites that are full.
- MMS in space (P1 -> 2, P2 -> 3) and in time (backward Euler 1, Crank-Nicolson 2).
- Fast exchange, few sites taken: the effective diffusivity ``D / (1 + k n / p)``.
- Several exchanges, regions, a stationary step (equilibrium), a group of two species.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]

MODEL = """\
schema_version: 1
name: {name}
geometry:
  {geometry}
mesh: {{max_size: {size} m}}
materials:
  m: {{regions: {regions}, properties: {{diffusivity: {diffusivity} m^2/s}}}}
physics:
  s:
    type: species_transport
    field: c
    discretization: {{degree: {degree}}}
    boundary_conditions: {conditions}
    sources: [{sources}]
    initial: {{c: {initial}}}
studies: {{main: {{steps: [{steps}]}}}}
output:
  formats: []
  region_integrals: {{{integrals}}}
  region_aggregates: all
"""
BAR = (
    "{space: 1d, regions: [bar], boundaries: [left, right], source: "
    "{primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}}"
)
TWO = (
    "{space: 1d, regions: [a, b], boundaries: [left, right], source: {primitive: interval, "
    "layers: {a: 0.5 m, b: 0.5 m}, sides: {left: xmin, right: xmax}}}"
)


def _exchange(n: float, k: float, p: float, extra: str = "") -> str:
    return (
        f"{{type: immobile_exchange, capacity: {n} mol/m^3, capture_constant: "
        f"{k!r} m^3/(mol*s), release_constant: {p!r} 1/s{extra}}}"
    )


def _span(end: float, step: float, scheme: str = "backward_euler", more: str = "") -> str:
    return (
        f"{{type: transient, span: {{end: {end!r} s, step: {step!r} s}}, scheme: {scheme}{more}}}"
    )


def _text(**given: Any) -> str:
    defaults: dict[str, Any] = {
        "name": "exchange",
        "geometry": BAR,
        "size": 0.25,
        "regions": "[bar]",
        "diffusivity": 1e-3,
        "degree": 1,
        "conditions": "[]",
        "initial": "2 mol/m^3",
        "integrals": "",
    }
    values = {**defaults, **given}
    return MODEL.format(**values).replace("geometry:\n  {", "geometry: {")


def _run(write: Write, name: str, folder: Path, **given: Any) -> Any:
    path = write(name, _text(**given))
    report = run(path, folder / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _amounts(result: Any, step: int = 1, region: str | None = None) -> dict[str, float]:
    """Region quantities of a step at its end, by name."""
    return {
        q.name: q.value
        for q in result.region_quantities
        if q.step == step and q.region == region and q.physics == "s"
    }


def _held(total: float, n: float, k: float, p: float, t: float) -> float:
    """c_t(t) in a uniform closed box, from zero: a Riccati equation."""
    b = k * (total + n) + p
    root = math.sqrt(b * b - 4 * k * k * total * n)
    low, high = (b - root) / (2 * k), (b + root) / (2 * k)
    decay = math.exp(-root * t)
    return low * high * (1 - decay) / (high - low * decay)


def test_closed_box_follows_the_closed_form(shared_dir: Path, write_model: Write) -> None:
    n, k, p, end = 3.0, 0.8, 0.3, 1.0
    exact = _held(2.0, n, k, p, end)
    for scheme, order in (("backward_euler", 1), ("crank_nicolson", 2)):
        errors = []
        for count in (10, 20, 40):
            result = _run(
                write_model,
                f"box_{scheme}_{count}",
                shared_dir,
                sources=_exchange(n, k, p),
                steps=_span(end, end / count, scheme),
            )
            found = _amounts(result)
            assert found["c_amount"] + found["c_immobile_amount"] == pytest.approx(2, abs=1e-8)
            assert found["c_total_amount"] == pytest.approx(2, abs=1e-8)
            errors.append(abs(found["c_immobile_mean"] - exact))
        rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
        print(f"closed box, {scheme}: errors {errors}, orders {rates}")
        assert rates[-1] == pytest.approx(order, abs=0.12)
        assert errors[-1] < (2e-2 if order == 1 else 4e-4)


@pytest.mark.filterwarnings("error:.*Newton's method:RuntimeWarning")  # it is at round-off
@pytest.mark.parametrize("factor", [1e2, 1e8])
def test_a_stiff_exchange_reaches_equilibrium_and_conserves(
    shared_dir: Path, write_model: Write, factor: float
) -> None:
    n, k, p = 3.0, 0.8 * factor, 0.3 * factor
    result = _run(
        write_model,
        f"stiff_{factor:g}",
        shared_dir,
        sources=_exchange(n, k, p),
        steps=_span(5.0, 0.5),
    )
    found = _amounts(result)
    print(f"stiff box, k dt {k / 2:g}: {found}")
    # The rate is the difference of two large terms, k c (n - c_t) and p c_t, equal at
    # equilibrium: each of the 10 steps may round it by eps k c (n - c_t), whatever Newton's
    # tolerance (measured: 1.8e-15 at k = 80 and no change at k = 8e7 with 1e-12).
    c, held = found["c_mean"], found["c_immobile_mean"]
    rounding = 10 * 0.5 * sys.float_info.epsilon * k * c * (n - held)
    assert found["c_total_amount"] == pytest.approx(2, rel=1e-9, abs=2e-9 + rounding)
    assert found["c_immobile_mean"] == pytest.approx(_held(2.0, n, k, p, 5.0), rel=1e-6)


def test_an_irreversible_exchange_fills_and_empties(shared_dir: Path, write_model: Write) -> None:
    """No release: 2 mol/m^3 into 1.5 mol/m^3 of sites, and into 3 mol/m^3 of them."""
    for n, held in ((1.5, 1.5), (3.0, 2.0)):
        result = _run(
            write_model,
            f"irreversible_{held:g}",
            shared_dir,
            sources=_exchange(n, 1e4, 0.0),
            steps=_span(10.0, 0.5),
        )
        found = _amounts(result)
        assert found["c_total_amount"] == pytest.approx(2, rel=1e-9)
        assert found["c_immobile_mean"] == pytest.approx(held, rel=1e-4)
        assert found["c_min"] >= -1e-9


@pytest.mark.parametrize("degree", [1, 2])
def test_a_box_that_is_not_uniform_keeps_its_matter(
    shared_dir: Path, write_model: Write, degree: int
) -> None:
    """A coarse mesh, a saturating rate and many steps: nothing is lost."""
    result = _run(
        write_model,
        f"wave_{degree}",
        shared_dir,
        size=0.1,
        degree=degree,
        diffusivity=0.02,
        initial='{expression: "(1 + cos(pi*x/1[m]))*1[mol/m^3]"}',
        sources=_exchange(1.5, 400.0, 100.0),
        steps=_span(5.0, 0.1),
    )
    total = _amounts(result)["c_total_amount"]
    print(f"box with a gradient, P{degree}: total {total}")
    assert total == pytest.approx(1.0, rel=1e-8)
    assert not [note for note in result.info["notes"] if "WARNING" in note]


def test_filled_sites_let_the_steady_flow_through(shared_dir: Path, write_model: Write) -> None:
    """Permeation long after breakthrough: D c0 / L on both faces, on ten coarse cells.

    A rate read from interpolated values would take (exact - interpolated) c_t / dt in every
    step for ever.
    """
    result = _run(
        write_model,
        "permeation",
        shared_dir,
        size=0.1,
        diffusivity=0.1,
        conditions="[{type: concentration, boundaries: left, concentration: 1 mol/m^3}, "
        "{type: concentration, boundaries: right, concentration: 0 mol/m^3}]",
        initial="0 mol/m^3",
        sources=_exchange(2.0, 1e4, 1e3),
        steps=_span(400.0, 2.0),
    )
    flows = {
        str(q.boundary): q.value for q in result.boundary_quantities if q.name == "molar_flow"
    }
    print(f"permeation: flows {flows}, exact 0.1")
    assert flows["right"] == pytest.approx(0.1, rel=1e-7)
    assert flows["left"] == pytest.approx(-0.1, rel=1e-7)


def test_inflow_is_what_the_medium_gains_with_advection_and_supg(
    shared_dir: Path, write_model: Write
) -> None:
    """Backward Euler, axisymmetric: the gain is the sum of the flows in, SUPG on."""
    geometry = (
        "{space: 2d_axisymmetric, regions: [bar], boundaries: [bottom, top], source: "
        "{primitive: rectangle, size: [0.5 m, 1 m], sides: {bottom: ymin, top: ymax}}}"
    )
    for degree in (1, 2):
        result = _run(
            write_model,
            f"column_{degree}",
            shared_dir,
            geometry=geometry,
            size=0.1,
            degree=degree,
            diffusivity=0.02,
            conditions="[{type: concentration, boundaries: bottom, concentration: 1 mol/m^3}, "
            "{type: outflow, boundaries: top}]",
            initial="0 mol/m^3",
            sources="{type: advection, velocity_z: 0.1 m/s}, " + _exchange(2.0, 5.0, 1.0),
            steps=_span(0.5, 0.5),
        )
        found = _amounts(result)
        flows = [q.value for q in result.boundary_quantities if q.name == "molar_flow"]
        gap = abs(1 + 0.5 * sum(flows) / found["c_total_amount"])
        print(f"column, P{degree}: |1 - inflow / gain| {gap}")
        assert found["c_immobile_amount"] > 0.5 * found["c_amount"]
        # P2: the vertices of a triangle have no weight, their share of 2 pi r dx is left out
        assert gap < (1e-9 if degree == 1 else 5e-3)


# ------------------------------------------------------------------ manufactured solution


def _manufactured(shape: str, laplacian: float, g: str, rate: str) -> dict[str, str]:
    """Expressions of c = 2 + s g, c_t = 1 + s g/2 with s the shape and rate = dg/dt.

    The capture constant is the one that makes c_t exact at every point and instant.
    """
    c = f"(2 + {shape}*{g})"
    held = f"(1 + 0.5*{shape}*{g})"
    return {
        "c": f"{c}*1[mol/m^3]",
        "held": f"{held}*1[mol/m^3]",
        "k": f"(0.5*{shape}*{rate} + 0.5*{held})/({c}*(4 - {held}))*1[m^3/(mol*s)]",
        "source": f"(1.5*{shape}*{rate} + 0.1*{laplacian!r}*{shape}*{g})*1[mol/(m^3*s)]",
        "start": f"(2 + {shape}*{g.replace('t/1[s]', '0')})*1[mol/m^3]",
        "held_start": f"(1 + 0.5*{shape}*{g.replace('t/1[s]', '0')})*1[mol/m^3]",
    }


def _mms_errors(write: Write, name: str, folder: Path, e: dict[str, str], **given: Any) -> Any:
    exchange = (
        "{type: immobile_exchange, field: held, capacity: 4 mol/m^3, release_constant: 0.5 1/s, "
        f'capture_constant: {{expression: "{e["k"]}"}}, '
        f'initial_concentration: {{expression: "{e["held_start"]}"}}}}'
    )
    exact = f'{{expression: "{e["c"]}"}}'
    result = _run(
        write,
        name,
        folder,
        diffusivity=0.1,
        conditions=f"[{{type: concentration, boundaries: left, concentration: {exact}}}]",
        initial=f'{{expression: "{e["start"]}"}}',
        sources=f'{{type: species_source, production_rate: {{expression: "{e["source"]}"}}}}, '
        + exchange,
        integrals=f'ec: {{expression: "(c - {e["c"]})^2", physics: s}}, '
        f'eh: {{expression: "(held - {e["held"]})^2", physics: s}}',
        **given,
    )
    found = _amounts(result)
    return math.sqrt(found["ec"]), math.sqrt(found["eh"])


@pytest.mark.parametrize("degree", [1, 2])
def test_mms_in_space(shared_dir: Path, write_model: Write, degree: int) -> None:
    """Linear in time, where backward Euler is exact: only the error in space is left."""
    e = _manufactured("cos(pi*x/1[m])", math.pi**2, "(0.5 + 0.4*(t/1[s]))", "0.4")
    errors = [
        _mms_errors(
            write_model,
            f"space_{degree}_{size}",
            shared_dir,
            e,
            size=size,
            degree=degree,
            steps=_span(1.0, 0.25),
        )
        for size in (0.2, 0.1, 0.05)
    ]
    for index, what in enumerate(("c", "c_t")):
        rates = [math.log2(a[index] / b[index]) for a, b in itertools.pairwise(errors)]
        print(f"MMS in space, P{degree}, {what}: {[x[index] for x in errors]}, orders {rates}")
        assert rates[-1] > degree + 0.8


@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1), ("crank_nicolson", 2)])
def test_mms_in_time(shared_dir: Path, write_model: Write, scheme: str, order: int) -> None:
    e = _manufactured(
        "cos(pi*x/1[m])", math.pi**2, "(1 - 0.5*exp(-3*(t/1[s])))", "(1.5*exp(-3*(t/1[s])))"
    )
    errors = [
        _mms_errors(
            write_model,
            f"time_{scheme}_{count}",
            shared_dir,
            e,
            size=0.02,
            degree=2,
            steps=_span(1.0, 1 / count, scheme),
        )
        for count in (10, 20, 40)
    ]
    for index, what in enumerate(("c", "c_t")):
        rates = [math.log2(a[index] / b[index]) for a, b in itertools.pairwise(errors)]
        print(f"MMS in time, {scheme}, {what}: {[x[index] for x in errors]}, orders {rates}")
        assert rates[-1] == pytest.approx(order, abs=0.15)


# ------------------------------------------------------------------ limits and combinations


def test_a_fast_exchange_divides_the_diffusivity(shared_dir: Path, write_model: Write) -> None:
    """Few sites taken: a cosine decays at D pi^2 / (1 + k n / p), 4 times slower here."""
    n, k, p, d = 1e6, 3.0, 1e6, 0.1
    amplitude, end = 0.5, 2.0
    result = _run(
        write_model,
        "effective",
        shared_dir,
        size=0.05,
        degree=2,
        diffusivity=d,
        initial='{expression: "(1 + 0.5*cos(pi*x/1[m]))*1[mol/m^3]"}',
        sources=_exchange(
            n,
            k,
            p,
            ', initial_concentration: {expression: "3*(1 + 0.5*cos(pi*x/1[m]))*1[mol/m^3]"}',
        ),
        steps=_span(end, 0.04),
        integrals='wave: {expression: "2*c*cos(pi*x/1[m])"}',
    )
    found = _amounts(result)["wave"]
    rate = -math.log(found / amplitude) / end
    step = 0.04
    exact = math.log(1 + d * math.pi**2 / 4 * step) / step  # of backward Euler
    print(f"effective decay rate {rate}, exact {exact}")
    assert rate == pytest.approx(exact, rel=1e-4)


def test_two_exchanges_in_their_regions(shared_dir: Path, write_model: Write) -> None:
    """Two kinds of site in one region, none in the other."""
    first = _exchange(3.0, 0.8, 0.3, ", regions: a, field: weak")
    second = _exchange(1.0, 40.0, 0.5, ", regions: a, field: strong")
    result = _run(
        write_model,
        "two",
        shared_dir,
        geometry=TWO,
        regions="[a, b]",
        diffusivity=1.0,
        sources=f"{first}, {second}",
        steps=_span(200.0, 4.0),
        integrals='sum: {expression: "c + weak + strong"}',
    )
    found, inside = _amounts(result), _amounts(result, region="a")
    outside = _amounts(result, region="b")
    c = found["c_mean"]
    print(f"two exchanges: {found}")
    assert found["c_total_amount"] == pytest.approx(2, rel=1e-8)
    assert found["sum"] == pytest.approx(2, rel=1e-8)
    assert inside["weak_mean"] == pytest.approx(3 * 0.8 * c / (0.8 * c + 0.3), rel=1e-6)
    assert inside["strong_mean"] == pytest.approx(40 * c / (40 * c + 0.5), rel=1e-6)
    assert outside["weak_amount"] == outside["strong_amount"] == 0


def test_a_stationary_step_is_at_equilibrium_and_starts_the_next(
    shared_dir: Path, write_model: Write
) -> None:
    """c = 1 + x: the sites hold k c n / (k c + p); then a transient step changes nothing."""
    ends = (
        "[{type: concentration, boundaries: left, concentration: 1 mol/m^3}, "
        "{type: concentration, boundaries: right, concentration: 2 mol/m^3}]"
    )
    result = _run(
        write_model,
        "steady",
        shared_dir,
        size=0.02,
        degree=2,
        conditions=ends,
        sources=_exchange(3.0, 0.8, 0.4),
        steps=f"{{type: stationary}}, {_span(5.0, 0.5)}",
        integrals='both: {expression: "c + c_immobile"}',
    )
    held = 3 * (1 - 0.5 * math.log(2.5 / 1.5))  # integral of 3 c / (c + 1/2), c from 1 to 2
    for step in (1, 2):
        found = _amounts(result, step)
        print(f"steady, step {step}: held {found['c_immobile_amount']}, exact {held}")
        assert found["c_immobile_amount"] == pytest.approx(held, rel=1e-6)
        assert found["c_total_amount"] == pytest.approx(1.5 + held, rel=1e-6)
        assert found["both"] == pytest.approx(1.5 + held, rel=1e-6)
        assert found["c_immobile_max"] == pytest.approx(3 * 2 / 2.5, rel=1e-9)
    assert [note for note in result.info["notes"] if "stationary step: c_immobile" in note]


def test_a_stationary_equation_that_reads_the_immobile_form_is_refused(
    shared_dir: Path, write_model: Write
) -> None:
    source = '{type: species_source, production_rate: {expression: "c_immobile/1[s]"}}'
    path = write_model(
        "refused",
        _text(
            conditions="[{type: concentration, boundaries: left, concentration: 1 mol/m^3}]",
            sources=f"{source}, {_exchange(3.0, 0.8, 0.4)}",
            steps="{type: stationary}",
        ),
    )
    report = run(path, shared_dir / "refused")
    assert not report.ok
    [problem] = report.problems
    assert "c_immobile: an equation reads it in a stationary step" in str(problem)


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_two_species_that_feed_each_other(
    shared_dir: Path, write_model: Write, strategy: str
) -> None:
    """A <-> B with an exchange each, in a group: everything is kept, at equilibrium."""
    text = _text(
        sources='{type: species_source, production_rate: {expression: "(d - 2*c)/1[s]"}}, '
        + _exchange(3.0, 0.8, 0.3),
        steps=_span(60.0, 1.0),
    )
    other = (
        "  other:\n    type: species_transport\n    field: d\n    sources:\n"
        '      - {type: species_source, production_rate: {expression: "(2*c - d)/1[s]"}}\n'
        f"      - {_exchange(1.0, 5.0, 1.0)}\n"
        "    initial: {d: 1 mol/m^3}\nstudies:"
    )
    text = text.replace("studies:", other, 1).replace(
        "{main: {", f"{{main: {{coupling_strategy: {strategy}, "
    )
    report = run(write_model(f"group_{strategy}", text), shared_dir / strategy)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    totals = {
        q.physics: q.value
        for q in report.result.region_quantities
        if q.region is None and q.name in ("c_total_amount", "d_total_amount")
    }
    means = {q.name: q.value for q in report.result.region_quantities if q.region is None}
    c, d = means["c_mean"], means["d_mean"]
    print(f"group, {strategy}: {totals}, c {c}, d {d}")
    assert sum(totals.values()) == pytest.approx(3, rel=1e-5)  # the loop's tolerance
    assert d == pytest.approx(2 * c, rel=1e-6)
    assert means["c_immobile_mean"] == pytest.approx(3 * 0.8 * c / (0.8 * c + 0.3), rel=1e-6)
    assert means["d_immobile_mean"] == pytest.approx(5 * d / (5 * d + 1), rel=1e-6)


def test_a_stationary_group_is_at_equilibrium(shared_dir: Path, write_model: Write) -> None:
    text = _text(
        conditions="[{type: concentration, boundaries: left, concentration: 1 mol/m^3}]",
        sources='{type: species_source, production_rate: {expression: "(d - 2*c)/1[s]"}}, '
        + _exchange(3.0, 0.8, 0.3),
        steps="{type: stationary}",
        diffusivity=10.0,
    )
    other = (
        "  other:\n    type: species_transport\n    field: d\n    sources:\n"
        '      - {type: species_source, production_rate: {expression: "(2*c - d)/1[s]"}}\n'
        f"      - {_exchange(1.0, 5.0, 1.0)}\nstudies:"
    )
    text = text.replace("studies:", other, 1)
    report = run(write_model("steady_group", text), shared_dir / "steady_group")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    means = {q.name: q.value for q in report.result.region_quantities if q.region is None}
    assert means["c_immobile_mean"] == pytest.approx(2.4 / 1.1, rel=1e-6)
    assert means["d_immobile_mean"] == pytest.approx(10 / 11, rel=1e-6)

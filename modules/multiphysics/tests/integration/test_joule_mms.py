"""Coupled method of manufactured solutions for Joule heating (CLAUDE.md, rule 6; ADR 0018).

Electric currents and heat transfer, two-way coupled: the conductivity is tabulated
in the temperature (linear, so the table is exact), sigma(T) = sigma0 (1 + beta
(T - T0)), and the Joule source sigma |grad V|^2 heats the material. With
X = x / 1 m, Y = y / 1 m, the manufactured fields are

    V = b X^2,    T = T0 + a sin(pi X) sin(pi Y) g(t)

(no ``sin(pi Y)`` in 1D; g = 1 when stationary, exp(t / tau) in time). The
current source and the heat source that make them exact are written in the
model file as expressions, so the whole path (``omphys run``, the segregated
fixed point or the monolithic Newton's method, the quasi-static electric physics
inside each time step of the heat physics) is what is measured; every test runs
with both strategies. The error is the largest difference from
the exact temperature at fixed points off the nodes (pointwise, rate p + 1).

- Space (2D, stationary): P1 -> 2, P2 -> 3.
- Time (1D, P2 on a fine mesh): backward Euler -> 1, Crank-Nicolson -> 2.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

T0, A, B, BETA, TAU = 300.0, 10.0, 1.0, 0.01, 0.5  # K, K, V, 1/K, s
# sigma0 = 1 S/m, k = 1 W/(m K), rho c = 1 J/(m^3 K).

X, Y = "(x/1[m])", "(y/1[m])"

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [low, high{others}]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{low: xmin, high: xmax{other_sides}}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: body
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity:
        table: {{temperature: [250 K, 350 K], value: [0.5 S/m, 1.5 S/m]}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: ground, boundaries: low}}
      - {{type: electric_potential, boundaries: high, electric_potential: 1 V}}
    sources:
      - type: current_source
        regions: body
        current_source: {{expression: "{current}"}}
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: [low, high{others}], temperature: 300 K}}
    sources:
      - type: heat_source
        regions: body
        power_density: {{expression: "{heat}"}}
{initial}couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - {step}
probes:
{probes}
"""

PLANE_POINTS = [(0.13 + 0.25 * i, 0.17 + 0.25 * j) for i in range(4) for j in range(4)]
LINE_POINTS = [0.13 + 0.1 * i for i in range(9)]

STRATEGIES = ("segregated", "monolithic")
# Tight enough that both strategies give the same discrete solution (ADR 0018, item 3).
COUPLED = (
    "coupling_strategy: {strategy}, coupling: {{tolerance: 1e-11, max_iterations: 50}}, "
    "solver: {{relative_tolerance: 1e-12}}"
)


def _sources(space: str, transient: bool) -> tuple[str, str]:
    """Current source (A/m^3) and heat source (W/m^3) of the manufactured fields."""
    shape = f"sin(pi*{X})" + (f"*sin(pi*{Y})" if space == "2d" else "")
    slope = f"pi*{X}*cos(pi*{X})" + (f"*sin(pi*{Y})" if space == "2d" else "")
    g = "exp(t/0.5[s])" if transient else "1"
    laplace = 2 * math.pi**2 if space == "2d" else math.pi**2  # -lap(T) = laplace a s g
    current = f"-2*(1 + {BETA * A}*{shape}*{g} + {BETA * A}*{slope}*{g})*1[A/m^3]"
    storage = f"{A / TAU}*{shape}*{g} + " if transient else ""
    heat = (
        f"({storage}{laplace * A!r}*{shape}*{g} - 4*(1 + {BETA * A}*{shape}*{g})*{X}^2)*1[W/m^3]"
    )
    return current, heat


def _exact(point: tuple[float, ...], t: float, transient: bool) -> float:
    shape = math.sin(math.pi * point[0])
    if len(point) > 1:
        shape *= math.sin(math.pi * point[1])
    return T0 + A * shape * (math.exp(t / TAU) if transient else 1.0)


def _error(
    path: Path,
    out: Path,
    points: list[tuple[float, ...]],
    transient: bool,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[float, dict[str, object]]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = probe_rows(out / "main_heat_probes.csv")
    last = max(float(r["time [s]"]) for r in rows)
    error = 0.0
    for row in rows:
        if float(row["time [s]"]) != last:
            continue
        point = points[int(row["probe"].removeprefix("p"))]
        error = max(error, abs(float(row["temperature [K]"]) - _exact(point, last, transient)))
    entry: dict[str, object] = report.result.info["coupling"][0]
    return error, entry


def _probes(points: list[tuple[float, ...]]) -> str:
    return "\n".join(
        f"  p{i}: {{point: [{', '.join(f'{c} m' for c in point)}]}}"
        for i, point in enumerate(points)
    )


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize(("degree", "divisions"), [(1, (8, 16, 32)), (2, (4, 8, 16))])
def test_coupled_convergence_in_space(
    strategy: str,
    degree: int,
    divisions: tuple[int, ...],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    import numpy as np

    current, heat = _sources("2d", transient=False)
    points: list[tuple[float, ...]] = list(PLANE_POINTS)
    errors, iterations = [], []
    for n in divisions:
        name = f"mms_space_{strategy}_p{degree}_{n}"
        text = MODEL.format(
            name=name,
            space="2d",
            primitive="rectangle",
            size="[1 m, 1 m]",
            others=", sides",
            other_sides=", sides: [ymin, ymax]",
            max_size=1 / n,
            degree=degree,
            current=current,
            heat=heat,
            initial="",
            step="{type: stationary, " + COUPLED.format(strategy=strategy) + "}",
            probes=_probes(points),
        )
        error, entry = _error(
            write_model(name, text), shared_dir / name, points, False, probe_rows
        )
        errors.append(error)
        iterations.append(entry["iterations"])
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(
        f"coupled MMS space {strategy} P{degree}: rate {rate:.2f}, errors {errors}, "
        f"iters {iterations}"
    )
    assert rate == pytest.approx(degree + 1, abs=0.3), (rate, errors)


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1), ("crank_nicolson", 2)])
def test_coupled_convergence_in_time(
    strategy: str,
    scheme: str,
    order: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    import numpy as np

    current, heat = _sources("1d", transient=True)
    points: list[tuple[float, ...]] = [(p,) for p in LINE_POINTS]
    steps = (0.05, 0.025, 0.0125)
    errors, iterations = [], []
    for dt in steps:
        name = f"mms_time_{strategy}_{scheme}_{round(1 / dt)}"
        text = MODEL.format(
            name=name,
            space="1d",
            primitive="interval",
            size="[1 m]",
            others="",
            other_sides="",
            max_size=0.005,
            degree=2,
            current=current,
            heat=heat,
            initial=(
                '    initial: {temperature: {expression: "300[K] + 10[K]*sin(pi*x/1[m])"}}\n'
            ),
            step=(
                f"{{type: transient, scheme: {scheme}, span: {{end: 0.4 s, step: {dt} s}}, "
                + COUPLED.format(strategy=strategy)
                + "}"
            ),
            probes=_probes(points),
        )
        error, entry = _error(write_model(name, text), shared_dir / name, points, True, probe_rows)
        errors.append(error)
        iterations.append((entry["iterations"], entry["max_iterations_per_solve"]))
    rate = np.polyfit(np.log(np.array(steps)), np.log(errors), 1)[0]
    print(
        f"coupled MMS time {strategy} {scheme}: rate {rate:.2f}, errors {errors}, "
        f"iters {iterations}"
    )
    assert rate == pytest.approx(order, abs=0.2), (rate, errors)

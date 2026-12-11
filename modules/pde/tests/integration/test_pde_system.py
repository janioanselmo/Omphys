r"""Systems of ``pde`` physics through coupling (ADR 0026, PR 7; CLAUDE.md rule 6).

**Coupled MMS.** Two equations, each reading the other's field *and its
gradient* in its coefficients, in 2D (``X = x / 1 m``, ``Y = y / 1 m``):

.. math::

    -\nabla \cdot ((1 + w^2) \nabla u) + \nabla w \cdot \nabla u + u &= f_u \\
    \nabla \cdot (-\nabla w + \tfrac12 \nabla u) + (1 + u^2) w &= f_w

(``convection: diff(w, ·)`` and ``conservative_source: 0.5 diff(u, ·)``) with
the manufactured solution :math:`u = \sin \pi X \sin \pi Y`, :math:`w = X e^Y`,
so :math:`\Delta u = -2\pi^2 u`, :math:`\Delta w = w` and, with
:math:`G = \nabla w \cdot \nabla u`,

.. math::

    f_u = 2\pi^2 (1 + w^2) u + (1 - 2w) G + u, \qquad f_w = u^2 w - \pi^2 u,

written by hand from the strong form into the model file. Solved through
``omphys run`` segregated and monolithic; the error is the largest pointwise
difference of both fields from the exact ones at points off the nodes: rates
p + 1 (P1 -> 2, P2 -> 3).

**Analytic: Soret equilibrium.** A temperature solved by ``heat_transfer``
(linear in a bar, ``T(0) = 300 K``, ``T(L) = 400 K``) drives a concentration
through ``conservative_convection: D_T diff(temperature, x)``: the flux is
``-D c' - D_T T' c``; with ``c(0) = c_0`` and zero flux at ``x = L`` it is zero
everywhere, so ``c = c_0 exp(-(D_T / D)(T - T(0)))``.

**Joule heating into a pde.** The heat equation written as a ``pde``
(``source_unit: W/m^3``) bound to the ``heat`` role of ``joule_heating``
(section 6's residual-dimension rule): a wire with both ends at ``T_0`` has
``T = T_0 + sigma E^2 x (L - x) / (2 k)``, quadratic, so P2 is exact.

Every test also runs under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

X, Y = "(x/1[m])", "(y/1[m])"
U = f"sin(pi*{X})*sin(pi*{Y})"
W = f"{X}*exp({Y})"
G = f"(exp({Y})*pi*cos(pi*{X})*sin(pi*{Y}) + {X}*exp({Y})*pi*sin(pi*{X})*cos(pi*{Y}))"
F_U = f"(2*pi^2*(1 + ({W})^2)*{U} + (1 - 2*{W})*{G} + {U})*1[1/m^2]"
F_W = f"(({U})^2*{W} - pi^2*{U})*1[1/m^2]"

SYSTEM = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [body]
  boundaries: [walls]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{walls: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: {max_size} m}}
materials: {{}}
physics:
  u:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients:
        diffusion: {{expression: "1 + w^2"}}
        convection: [{{expression: "diff(w, x)"}}, {{expression: "diff(w, y)"}}]
        absorption: 1 1/m^2
        source: {{expression: "{f_u}"}}
    boundary_conditions: [{{type: dirichlet, boundaries: walls, u: 0}}]
  w:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients:
        diffusion: 1
        conservative_source: [{{expression: "0.5*diff(u, x)"}}, {{expression: "0.5*diff(u, y)"}}]
        absorption: {{expression: "(1 + u^2)*1[1/m^2]"}}
        source: {{expression: "{f_w}"}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: walls, w: {{expression: "{w}"}}}}
studies:
  main:
    steps:
      - {{type: stationary, coupling_strategy: {strategy}, coupling: {{tolerance: 1e-11, \
max_iterations: 60}}, solver: {{relative_tolerance: 1e-12}}}}
probes:
{probes}
"""

POINTS = [(0.025 + 0.05 * i, 0.025 + 0.05 * j) for i in range(20) for j in range(20)]


def _exact(point: tuple[float, ...]) -> dict[str, float]:
    x, y = point
    return {
        "u": math.sin(math.pi * x) * math.sin(math.pi * y),
        "w": x * math.exp(y),
    }


def _probes(points: list[tuple[float, ...]]) -> str:
    return "\n".join(
        f"  p{i}: {{point: [{', '.join(f'{c} m' for c in point)}]}}"
        for i, point in enumerate(points)
    )


def _values(folder: Path, label: str, field: str) -> dict[int, float]:
    """Probe values of a field at the last instant, by probe index, on every process."""
    import csv

    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with (folder / f"main_{label}_probes.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: list[dict[str, str]] = comm.bcast(rows, root=0)
    last = max(float(r["time [s]"]) for r in found)
    [column] = [c for c in found[0] if c.startswith(f"{field} [")]
    return {
        int(r["probe"].removeprefix("p")): float(r[column])
        for r in found
        if float(r["time [s]"]) == last
    }


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize(("degree", "divisions"), [(1, (8, 16, 32)), (2, (8, 16, 32))])
def test_two_equations_coupled_through_fields_and_gradients_converge(
    strategy: str,
    degree: int,
    divisions: tuple[int, ...],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import numpy as np

    errors: dict[str, list[float]] = {"u": [], "w": []}
    iterations = []
    for n in divisions:
        name = f"system_{strategy}_p{degree}_{n}"
        text = SYSTEM.format(
            name=name,
            max_size=1 / n,
            degree=degree,
            f_u=F_U,
            f_w=F_W,
            w=W,
            strategy=strategy,
            probes=_probes(list(POINTS)),
        )
        out = shared_dir / name
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        [entry] = report.result.info["coupling"]
        iterations.append(entry["iterations"])
        for field in ("u", "w"):
            values = _values(out, field, field)
            squares = [(values[i] - _exact(p)[field]) ** 2 for i, p in enumerate(POINTS)]
            errors[field].append(math.sqrt(sum(squares) / len(squares)))
    for field, found in errors.items():
        rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(found), 1)[0]
        print(
            f"pde system {strategy} P{degree} {field}: rate {rate:.2f}, errors {found}, "
            f"iterations {iterations}"
        )
        assert rate == pytest.approx(degree + 1, abs=0.3), (field, rate, found)


SORET = """\
schema_version: 1
name: soret
geometry:
  space: 1d
  regions: [bar]
  boundaries: [cold, hot]
  source: {{primitive: interval, size: [1 m], sides: {{cold: xmin, hot: xmax}}}}
mesh: {{max_size: 0.02 m}}
materials:
  m: {{regions: bar, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
  solute:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: c
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
        diffusion: 1e-9 m^2/s
        conservative_convection: [{{expression: "1e-11[m^2/(s*K)]*diff(temperature, x)"}}]
    boundary_conditions: [{{type: dirichlet, boundaries: cold, c: 1 mol/m^3}}]
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
{probes}
"""


def test_a_concentration_driven_by_the_gradient_of_a_heat_solution(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    points = [(0.03 + 0.1 * i,) for i in range(10)]
    out = shared_dir / "soret"
    report = run(write_model("soret", SORET.format(probes=_probes(points))), out)
    assert report.ok, [str(p) for p in report.problems]
    values = _values(out, "solute", "c")
    soret = 1e-11 / 1e-9  # D_T / D, 1/K
    worst = 0.0
    for i, (x,) in enumerate(points):
        exact = math.exp(-soret * 100.0 * x)  # T - T(0) = 100 K * x / L
        worst = max(worst, abs(values[i] - exact) / exact)
    print(f"Soret equilibrium: largest relative error {worst:.3e}")
    assert worst < 1e-6


JOULE = """\
schema_version: 1
name: joule_pde
geometry:
  space: 1d
  regions: [wire]
  boundaries: [terminal, ground_end]
  source: {{primitive: interval, size: [10 cm], sides: {{terminal: xmin, ground_end: xmax}}}}
mesh: {{max_size: 1 cm}}
materials:
  m: {{regions: wire, properties: {{electrical_conductivity: 1e6 S/m}}}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 10 mV}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: temperature
      unit: K
      source_unit: W/m^3
      coefficients: {{diffusion: 50 W/(m*K)}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: [terminal, ground_end], temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
{probes}
"""


def test_joule_heating_writes_into_a_pde_heat_equation(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    pytest.importorskip("omphys_multiphysics")
    points = [(0.0137 + 0.01 * i,) for i in range(9)]
    out = shared_dir / "joule_pde"
    report = run(write_model("joule_pde", JOULE.format(probes=_probes(points))), out)
    assert report.ok, [str(p) for p in report.problems]
    values = _values(out, "heat", "temperature")
    sigma, k, length, voltage = 1e6, 50.0, 0.1, 0.01
    q = sigma * (voltage / length) ** 2  # W/m^3
    worst = 0.0
    for i, (x,) in enumerate(points):
        rise = q * x * (length - x) / (2 * k)
        worst = max(worst, abs(values[i] - 300.0 - rise) / (q * length**2 / (8 * k)))
    print(f"Joule into a pde: largest error {worst:.3e} of the peak rise")
    assert worst < 1e-8

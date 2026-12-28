r"""Decay rates of a species carried by a flow (ADR 0051, note of 2026-12-27).

- 1D, washed out: ``c = 0`` at the inlet and an outflow (``c' = 0``):
  ``c = exp(v x / 2 D) sin(mu x / L)`` with ``tan(mu) = -2 D mu / (v L)`` and
  ``lambda = D (mu / L)^2 + v^2 / (4 D) + k``, ``k`` a first-order reaction. Rates ``h^(2p)``.
- A cylinder drawn out along its axis (axisymmetric; velocity ``-q r / 2`` along r and
  ``q z`` along z, divergence-free): ``c = R(r) Z(z)``, two 1D problems solved by power
  series. P2: ``h^4``.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import ModeSummary
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

D, K = 0.5, 0.7  # m^2/s, 1/s

MODEL = """\
schema_version: 1
name: {name}
geometry:
{geometry}
mesh: {{max_size: {h} m}}
materials:
  water: {{regions: body, properties: {{diffusivity: {d} m^2/s}}}}
physics:
  species:
    type: species_transport
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: concentration, boundaries: inlet, concentration: 0 mol/m^3}}
      - {{type: outflow, boundaries: outlet}}
    sources:
      - {{type: advection, {velocity}}}
      - {{type: reaction, rate_constant: {k} 1/s}}
studies:
  washout: {{steps: [{{type: eigenvalue, modes: 3}}]}}
"""

BAR = """\
  space: 1d
  regions: [body]
  boundaries: [inlet, outlet]
  source: {primitive: interval, size: [1 m], sides: {inlet: xmin, outlet: xmax}}"""
PIPE = """\
  space: 2d_axisymmetric
  regions: [body]
  boundaries: [inlet, outlet]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {inlet: [xmax, ymin], outlet: ymax}"""


def _modes(
    write_model: Callable[[str, str], Path],
    out: Path,
    name: str,
    geometry: str,
    velocity: str,
    h: float,
    degree: int,
) -> tuple[ModeSummary, ...]:
    text = MODEL.format(
        name=name, geometry=geometry, velocity=velocity, h=h, degree=degree, d=D, k=K
    )
    report = run(write_model(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == "non_symmetric"
    assert all(m.imaginary == 0 and not m.flag for m in report.result.modes)
    return report.result.modes


def _wash_out(velocity: float) -> list[float]:
    """The first three rates of the bar, by bisection on ``mu`` in ``((n - 1/2) pi, n pi)``."""
    rates = []
    for n in (1, 2, 3):
        low, high = (n - 0.5) * math.pi + 1e-9, n * math.pi
        for _ in range(200):
            mu = (low + high) / 2
            if math.tan(mu) + 2 * D * mu / velocity > 0:
                high = mu
            else:
                low = mu
        rates.append(D * low**2 + velocity**2 / (4 * D) + K)
    return rates


@pytest.mark.parametrize("degree", [1, 2])
def test_wash_out_of_a_bar(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    velocity = 5.0  # v L / D = 10
    exact = _wash_out(velocity)
    errors = []
    for cells in (20, 40, 80):
        modes = _modes(
            write_model,
            shared_dir,
            f"washout_{degree}_{cells}",
            BAR,
            f"velocity_x: {velocity} m/s",
            1 / cells,
            degree,
        )
        errors.append([abs(m.eigenvalue / e - 1) for m, e in zip(modes, exact, strict=True)])
    rates = [math.log2(errors[1][i] / errors[2][i]) for i in range(3)]
    print(f"wash-out P{degree}: exact {exact}, errors {errors}, rates {rates}")
    assert max(errors[-1]) < (1e-2 if degree == 1 else 1e-5)
    if degree == 1:  # the leading error of the second mode all but cancels: under 1e-4 throughout
        assert max(error[1] for error in errors) < 1e-4 and min(rates[0], rates[2]) > 1.8
    else:
        assert min(rates) > 3.8


def test_a_drawn_cylinder(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    """``c = R(r) Z(z)`` separates: ``-D (R''+R'/r) - q r R'/2`` and ``-D Z'' + q z Z'``."""
    q = 3.0  # 1/s
    inwards = f'velocity_r: {{expression: "-{q / 2}[1/s] * r"}}'
    velocity = f'{inwards}, velocity_z: {{expression: "{q}[1/s] * z"}}'
    exact = _separated(q)
    errors = []
    for h in (0.2, 0.1, 0.05):
        modes = _modes(write_model, shared_dir, f"pipe_{round(1000 * h)}", PIPE, velocity, h, 2)
        errors.append([abs(m.eigenvalue / e - 1) for m, e in zip(modes, exact, strict=True)])
    rates = [math.log2(errors[1][i] / errors[2][i]) for i in range(3)]
    print(f"drawn cylinder: exact {exact}, errors {errors}, rates {rates}")
    assert max(errors[-1]) < 1e-4 and min(rates) > 3.4


def _separated(q: float) -> list[float]:
    """The first three rates of the pipe: sums of those of two 1D problems (power series)."""

    def radial(rate: float) -> float:  # R(1), with R = sum a_n r^(2 n): D n^2 4 a_n = ...
        term, total = 1.0, 1.0
        for n in range(1, 80):
            term *= -(rate + q * (n - 1)) / (4 * D * n * n)
            total += term
        return total

    def axial(rate: float) -> float:  # Z'(1), with Z = sum a_n z^(2 n + 1), Z(0) = 0
        term, slope = 1.0, 1.0
        for n in range(1, 80):
            m = 2 * n - 1  # the power of the term before
            term *= (q * m - rate) / (D * (m + 1) * (m + 2))
            slope += (m + 2) * term
        return slope

    def zeros(f: Callable[[float], float]) -> list[float]:
        found = []
        step = 0.25
        low = -10.0
        while len(found) < 4:
            if f(low) * f(low + step) < 0:
                a, b = low, low + step
                for _ in range(100):
                    c = (a + b) / 2
                    a, b = (c, b) if f(c) * f(a) > 0 else (a, c)
                found.append((a + b) / 2)
            low += step
        return found

    return sorted(r + z + K for r in zeros(radial) for z in zeros(axial))[:3]


@pytest.mark.parametrize(("stabilised", "peclet"), [(0, 2), (1, 2), (1, 0.5)])
def test_cells_too_large_for_the_velocity_are_noted(
    stabilised: int, peclet: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    velocity = f"velocity_x: {peclet * 2 * D * 20} m/s, streamline_stabilization: {stabilised}"
    text = MODEL.format(name="coarse", geometry=BAR, velocity=velocity, h=0.05, degree=1, d=D, k=K)
    report = run(write_model("coarse", text), shared_dir / "coarse")
    assert report.ok, [str(p) for p in report.problems]
    notes = [n for n in report.manifest["engine"].get("notes", []) if "Péclet" in n]
    if peclet < 1:
        assert not notes
        return
    [note] = notes
    supg = "on (streamline_stabilization 1)" if stabilised else "off"
    assert f"largest cell Péclet number 2 (|u| h / 2D); SUPG {supg}: where it is above 1" in note
    assert "the decay rates may be far off" in note

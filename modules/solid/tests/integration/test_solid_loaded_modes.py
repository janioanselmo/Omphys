r"""Prestressed frequencies and buckling with a loaded roller, against exact solutions.

A uniaxial stress ``sigma_zz`` enters through an end that prescribes the tangential
displacement (its Poisson expansion) and carries the axial traction, in 3D and in
axisymmetry. The stress is uniform, and for ``u ~ trig(k z)`` its geometric stiffness is
``-sigma_zz k^2 u``, so the exact modes of the continuum are those of the free body with
``rho omega^2`` moved by it (ADR 0051, verification items 4 and 5):

- **Box between sliding walls**: standing waves ``u_x = A sin(a x) cos(b y) sin(c z)``...
  with ``rho omega^2 = (mu or lambda + 2 mu) |k|^2 + sum_j sigma_jj k_j^2`` (transverse,
  longitudinal). **Cylinder in a smooth sleeve**: the same with ``J_1(q r)``, ``J_1(q R) = 0``;
  the stress across the axis meets the hoop term.
- **Buckling of a plate in 3D** (faces free, loaded ends simply supported, no slenderness
  assumed): the critical stress is ``rho c^2``, ``c`` the phase velocity of the
  antisymmetric Rayleigh-Lamb wave with the wave number of the mode.
- **Axisymmetric buckling of a thick tube**: the same with the longitudinal
  Pochhammer-Chree wave of a hollow cylinder; a thin one gives the classical shell load.

Eigenvalues converge as ``h^(2p)``. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E, NU, RHO = 10.0, 0.3, 2.0  # Pa, dimensionless, kg/m^3
MU = E / (2 * (1 + NU))
LAM = E * NU / ((1 + NU) * (1 - 2 * NU))
P = 0.5  # Pa, the axial compression

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [{boundaries}]
  source: {{primitive: {primitive}, size: {size}, origin: {origin}, sides: {{{sides}}}}}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: body
    properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}, density: {rho} kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
studies:
  main:
    steps:
      - {{type: stationary}}
      - {step}
"""


def _held(boundary: str, axis: str, value: str = "0 m") -> str:
    return (
        f"{{type: prescribed_displacement, boundaries: {boundary}, displacement_{axis}: {value}}}"
    )


PUSHED = f"{{type: traction, boundaries: loaded, traction_z: {-P} Pa}}"


def _solve(
    write_model: Callable[[str, str], Path],
    out: Path,
    name: str,
    geometry: dict[str, str],
    conditions: list[str],
    h: float,
    degree: int,
    step: str,
) -> tuple[float, list[float]]:
    """Solve the prestress and the modes; return the mean cell size and the eigenvalues.

    Gmsh does not halve the cells of a coarse 3D mesh when ``max_size`` halves, so the rates
    use the size that the number of cells gives.
    """
    text = MODEL.format(
        name=name,
        h=h,
        degree=degree,
        e=E,
        nu=NU,
        rho=RHO,
        conditions="\n".join(f"      - {c}" for c in conditions),
        step=step,
        **geometry,
    )
    report = run(write_model(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    assert all(m.residual < 1e-6 and not m.flag for m in report.result.modes)
    dimension = 3 if geometry["space"] == "3d" else 2
    size = report.manifest["mesh"]["cells"] ** (-1 / dimension)
    return size, [m.eigenvalue for m in report.result.modes]


def _rate(sizes: list[float], errors: list[float]) -> float:
    return float(np.polyfit(np.log(sizes), np.log(errors), 1)[0])


def _root(f: Callable[[float], float], low: float, high: float) -> float:
    """Bisection on [low, high], where f changes sign."""
    assert f(low) * f(high) < 0
    for _ in range(200):
        middle = (low + high) / 2
        low, high = (middle, high) if f(middle) * f(low) > 0 else (low, middle)
    return (low + high) / 2


# ------------------------------------------------------------- frequencies under a load

BOX = (1.0, 0.8, 0.6)  # m
WALLED = -NU / (1 - NU) * P  # Pa, across the load, between the walls: sigma_xx = sigma_yy
SLEEVE, HALF = 1.0, 0.7  # m, radius and half length of the cylinder
J1_ZEROS = (3.8317059702075125, 7.015586669815619, 10.173468135062722)
"""Positive zeros of the Bessel function J_1."""


def _box_waves(count: int) -> list[float]:
    """The lowest ``omega^2`` of the box, in 1/s^2, each as many times as its polarisations."""
    found = []
    for m, n, half in product(range(4), range(4), range(4)):
        k2 = [(m * math.pi / BOX[0]) ** 2, (n * math.pi / BOX[1]) ** 2]
        k2.append(((half + 0.5) * math.pi / BOX[2]) ** 2)
        stress = WALLED * (k2[0] + k2[1]) - P * k2[2]
        found.append(((LAM + 2 * MU) * sum(k2) + stress) / RHO)
        found.extend([(MU * sum(k2) + stress) / RHO] * ((m > 0) + (n > 0)))
    return sorted(found)[:count]


def _sleeve_waves(count: int) -> list[float]:
    """The lowest ``omega^2`` of the axisymmetric modes of the cylinder, in 1/s^2."""
    found = []
    for q, half in product((0.0, *(z / SLEEVE for z in J1_ZEROS)), range(5)):
        k = (half + 0.5) * math.pi / HALF
        stress = WALLED * q**2 - P * k**2
        found.append(((LAM + 2 * MU) * (q**2 + k**2) + stress) / RHO)
        if q > 0:
            found.append((MU * (q**2 + k**2) + stress) / RHO)
    return sorted(found)[:count]


BETWEEN_WALLS = {
    "3d": (
        {
            "space": "3d",
            "boundaries": "x, y, middle, loaded",
            "primitive": "box",
            "size": f"[{BOX[0]} m, {BOX[1]} m, {BOX[2]} m]",
            "origin": "[0 m, 0 m, 0 m]",
            "sides": "x: [xmin, xmax], y: [ymin, ymax], middle: zmin, loaded: zmax",
        },
        [
            _held("x", "x"),
            _held("y", "y"),
            _held("middle", "z"),
            "{type: prescribed_displacement, boundaries: loaded, "
            "displacement_x: 0 m, displacement_y: 0 m}",
            PUSHED,
        ],
        _box_waves,
        {1: (0.2, 0.1, 0.05), 2: (0.2, 0.1, 0.067)},
    ),
    "axisymmetric": (
        {
            "space": "2d_axisymmetric",
            "boundaries": "walls, middle, loaded",
            "primitive": "rectangle",
            "size": f"[{SLEEVE} m, {HALF} m]",
            "origin": "[0 m, 0 m]",
            "sides": "walls: [xmin, xmax], middle: ymin, loaded: ymax",
        },
        [_held("walls", "r"), _held("middle", "z"), _held("loaded", "r"), PUSHED],
        _sleeve_waves,
        {1: (0.1, 0.05, 0.025), 2: (0.2, 0.1, 0.05)},
    ),
}


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("case", BETWEEN_WALLS)
def test_frequencies_under_a_loaded_roller(
    case: str, degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    geometry, conditions, waves, sizes = BETWEEN_WALLS[case]
    exact = waves(3)
    cells, errors = [], []
    for h in sizes[degree]:
        size, found = _solve(
            write_model,
            shared_dir,
            f"walls_{case}_{degree}_{round(1000 * h)}",
            geometry,
            conditions,
            h,
            degree,
            "{type: eigenfrequency, modes: 3, prestress: previous}",
        )
        cells.append(size)
        errors.append([abs(f / e - 1) for f, e in zip(found, exact, strict=True)])
    rates = [_rate(cells, [e[i] for e in errors]) for i in range(3)]
    print(f"prestressed omega^2 {case} P{degree}: exact {exact}, errors {errors}, rates {rates}")
    assert max(errors[-1]) < (2e-2 if degree == 1 else 5e-4)
    assert min(rates) > (1.8 if degree == 1 else 3.6)


# ------------------------------------------------------------------------------ buckling

THICKNESS, WIDTH, LENGTH = 0.3, 0.4, 1.0  # m, of the plate (half of the length is modelled)
INNER, OUTER = 0.8, 1.0  # m, radii of the tube
TUBE = 0.4  # m, half length of the tube


def _lamb(k: float) -> float:
    """``rho c^2 / P`` of the first antisymmetric Rayleigh-Lamb wave of number ``k``."""
    d = THICKNESS / 2

    def f(square: float) -> float:  # square: rho c^2 in Pa
        a = k * math.sqrt(1 - square / (LAM + 2 * MU))
        b = k * math.sqrt(1 - square / MU)
        return (k**2 + b**2) ** 2 * math.tanh(a * d) - 4 * k**2 * a * b * math.tanh(b * d)

    return _root(f, 1e-7 * MU, 0.8 * MU) / P


def _bessel(x: float) -> tuple[float, float, float, float]:
    """Return ``I_0, I_1, K_0, K_1`` at ``x > 0``, from their integrals (spectral trapezia)."""
    angle = 2 * math.pi * np.arange(400) / 400
    weight = np.exp(x * np.cos(angle))
    t = np.linspace(0, 12, 4001)
    decay = np.exp(-x * np.cosh(t))
    decay[0] /= 2
    step = float(t[1])
    return (
        float(weight.mean()),
        float((weight * np.cos(angle)).mean()),
        step * float(decay.sum()),
        step * float((decay * np.cosh(t)).sum()),
    )


def _pochhammer(k: float, inner: float, outer: float) -> float:
    """``rho c^2 / P`` of the first longitudinal wave of number ``k`` of a hollow cylinder.

    ``u = grad(f cos(k z)) + curl(g sin(k z) e_theta)``, ``f`` of ``I_0, K_0`` and ``g`` of
    ``I_1, K_1``; the determinant of ``sigma_rr = sigma_rz = 0`` on both radii vanishes.
    """

    def f(square: float) -> float:
        a = k * math.sqrt(1 - square / (LAM + 2 * MU))
        b = k * math.sqrt(1 - square / MU)
        rows = []
        for r in (inner, outer):
            i0, i1, k0, k1 = _bessel(a * r)
            normal, shear = [], []
            for value, slope in ((i0, a * i1), (k0, -a * k1)):
                laplacian = (a**2 - k**2) * value  # div u
                normal.append(LAM * laplacian + 2 * MU * (a**2 * value - slope / r))
                shear.append(-2 * k * MU * slope)
            i0, i1, k0, k1 = _bessel(b * r)
            for value, slope in ((i1, b * i0 - i1 / r), (k1, -b * k0 - k1 / r)):
                normal.append(-2 * k * MU * slope)
                shear.append((k**2 + b**2) * MU * value)
            rows += [normal, shear]
        matrix = np.array(rows)
        return float(np.linalg.det(matrix / np.abs(matrix).max(axis=0)))

    squares = np.linspace(1e-4, 0.99, 400) * MU
    values = [f(s) for s in squares]
    first = next(i for i in range(399) if values[i] * values[i + 1] < 0)
    return _root(f, float(squares[first]), float(squares[first + 1])) / P


PLATE_EXPANSION = NU * (1 + NU) * P / E  # strain across the plate, plane strain in y

SUPPORTED = {
    "3d": (
        {
            "space": "3d",
            "boundaries": "sides, middle, loaded",
            "primitive": "box",
            "size": f"[{THICKNESS} m, {WIDTH} m, {LENGTH / 2} m]",
            "origin": f"[{-THICKNESS / 2} m, 0 m, 0 m]",
            "sides": "sides: [ymin, ymax], middle: zmin, loaded: zmax",
        },
        [
            _held("sides", "y"),
            _held("middle", "z"),
            _held("loaded", "x", f'{{expression: "{PLATE_EXPANSION!r} * x"}}'),
            PUSHED,
        ],
        [_lamb((2 * i + 1) * math.pi / LENGTH) for i in range(2)],
        {1: (0.1, 0.05, 0.025), 2: (0.2, 0.1, 0.05)},
    ),
    "axisymmetric": (
        {
            "space": "2d_axisymmetric",
            "boundaries": "middle, loaded",
            "primitive": "rectangle",
            "size": f"[{OUTER - INNER} m, {TUBE} m]",
            "origin": f"[{INNER} m, 0 m]",
            "sides": "middle: ymin, loaded: ymax",
        },
        [
            _held("middle", "z"),
            _held("loaded", "r", f'{{expression: "{NU * P / E!r} * r"}}'),
            PUSHED,
        ],
        [_pochhammer((i + 0.5) * math.pi / TUBE, INNER, OUTER) for i in range(2)],
        {1: (0.05, 0.025, 0.0125), 2: (0.1, 0.05, 0.025)},
    ),
}


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("case", SUPPORTED)
def test_buckling_under_a_loaded_roller(
    case: str, degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    geometry, conditions, exact, sizes = SUPPORTED[case]
    cells, errors = [], []
    for h in sizes[degree]:
        size, found = _solve(
            write_model,
            shared_dir,
            f"buckling_{case}_{degree}_{round(1000 * h)}",
            geometry,
            conditions,
            h,
            degree,
            "{type: buckling, modes: 2}",
        )
        cells.append(size)
        errors.append([abs(f / e - 1) for f, e in zip(found, exact, strict=True)])
    rates = [_rate(cells, [e[i] for e in errors]) for i in range(2)]
    print(f"buckling {case} P{degree}: exact {exact}, errors {errors}, rates {rates}")
    assert max(errors[-1]) < (3e-2 if degree == 1 else 1e-3)
    assert min(rates) > (1.6 if degree == 1 else 3.5)


def test_the_exact_loads_reduce_to_the_classical_ones() -> None:
    """The reference itself: the Rayleigh-Lamb load is Euler's, the tube's that of a shell."""
    k = 0.01 / THICKNESS
    assert _lamb(k) * P == pytest.approx(E / (1 - NU**2) * 1e-4 / 12, rel=1e-3)
    radius, h = 1.0, 0.002
    k = (12 * (1 - NU**2)) ** 0.25 / math.sqrt(radius * h)
    shell = E * h / (radius * math.sqrt(3 * (1 - NU**2)))
    assert _pochhammer(k, radius - h / 2, radius + h / 2) * P == pytest.approx(shell, rel=2e-2)
    waves: list[Any] = [_box_waves(3), _sleeve_waves(3)]
    assert all(w == sorted(w) and w[0] > 0 for w in waves)

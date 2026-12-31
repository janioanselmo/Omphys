"""Exact and published answers of the cases that have one. NumPy only; SI units.

- ``ring``, ``beam``, ``membrane``: published values (thin ring, narrow beam, NAFEMS FV32).
- ``tube``: incompressible neo-Hookean tube with its length held (Rivlin), one quadrature.
- ``cylinder`` (compressible, large strains) and ``pulse`` (linear, in time): every point moves
  along the radius only, so the problem has one variable. The displacement is a sum of
  Legendre polynomials of the radius that makes the energy stationary (Ritz's method): to
  2e-12 with degree 30 (``cylinder``) and 1e-7 with degree 100 (``pulse``), against higher ones.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import solids

DEGREE = 30
MPA, MM = 1e6, 1e-3


# --- published ------------------------------------------------------------------------------


def ring() -> dict[str, float]:
    """Load factors of a long thin pipe pressed from outside, ``k E' I / R^3``.

    ``k = 3`` if the pressure stays normal to the wall, as that of a fluid (Levy 1884;
    Timoshenko and Gere, *Theory of Elastic Stability*, 1961, 7.3); ``k = 4`` if every force keeps
    its direction (Boresi 1955; Bodner 1958), which is what a linear ``buckling`` step solves.
    """
    a, b = solids.RING_RADII
    steel = solids.STEEL
    plane = steel.young / (1 - steel.poisson**2)
    unit = plane * (b - a) ** 3 / 12 / ((a + b) / 2) ** 3 / solids.RING_PRESSURE
    return {"factor_1": 4 * unit, "factor_following": 3 * unit}


def ring_fluid() -> dict[str, float]:
    """Load factor of the same pipe when the pressure follows the wall."""
    return {"factor_1": ring()["factor_following"]}


def shell_fluid() -> dict[str, float]:
    """Load factor of a thin pipe pressed from outside on its side, its ends kept round.

    Von Mises's formula (1914) for the pressure of a fluid, over the even numbers of waves ``n``,
    those of a quarter (Timoshenko and Gere, *Theory of Elastic Stability*, 1961, 11.5).
    """
    a, b = solids.RING_RADII
    steel, radius, wall = solids.STEEL, (a + b) / 2, b - a
    nu, along = steel.poisson, 2 * solids.SHELL_LENGTH / (math.pi * radius)

    def pressure(n: int) -> float:
        waves = 1 + (n * along) ** 2
        stretch = (1 - nu**2) / ((n**2 - 1) * waves**2)
        bend = (wall / radius) ** 2 / 12 * (n**2 - 1 + (2 * n**2 - 1 - nu) / waves)
        return steel.young * wall / (radius * (1 - nu**2)) * (stretch + bend)

    return {"factor_1": min(map(pressure, range(2, 20, 2))) / solids.RING_PRESSURE}


def beam() -> dict[str, float]:
    """Load factor of a narrow cantilever loaded at its end.

    ``F = 4.0126 sqrt(E I G J) / L^2`` (Prandtl 1899; Timoshenko and Gere, 6.3), ``I``
    sideways and ``J`` of a narrow rectangle, ``h t^3 / 3 (1 - 0.63 t / h)``.
    """
    length, t, height = solids.BEAM
    steel = solids.STEEL
    side = height * t**3 / 12
    torsion = height * t**3 / 3 * (1 - 0.63 * t / height)
    force = 4.0126 * math.sqrt(steel.young * side * steel.shear * torsion) / length**2
    return {"factor_1": force / (solids.BEAM_SHEAR * t * height)}


def membrane() -> dict[str, float]:
    """Target values of NAFEMS test FV32 (*The Standard NAFEMS Benchmarks*, TNSB Rev. 3, 1990)."""
    values = (44.623, 130.03, 162.70, 246.05, 379.90, 391.44)
    return {f"frequency_{n}": value for n, value in enumerate(values, start=1)}


# --- incompressible tube --------------------------------------------------------------------


def _gauss(low: float, high: float, count: int = 60) -> tuple[Any, Any]:
    x, w = np.polynomial.legendre.leggauss(count)
    return (low + high) / 2 + (high - low) / 2 * x, (high - low) / 2 * w


def _tube_pressure(bore: float, until: float | None = None) -> float:
    """Fall of the radial stress from the bore to the undeformed radius ``until``, MPa."""
    inner, outer = solids.TUBE_RADII
    r, w = _gauss(inner, until or outer)
    grown = bore**2 - inner**2
    now = np.sqrt(r * r + grown)
    around, along = now / r, r / now
    # d(sigma_rr)/d(now) = (sigma_hoop - sigma_rr) / now, and d(now) = r / now dr
    return float((w * solids.RUBBER.shear * (around**2 - along**2) / now * r / now).sum())


def tube() -> dict[str, float]:
    """Displacement and stresses of the incompressible tube at its full pressure."""
    inner, outer = solids.TUBE_RADII
    mu = solids.RUBBER.shear
    low, high = inner, 20 * inner
    for _ in range(100):
        middle = (low + high) / 2
        low, high = (
            (middle, high) if _tube_pressure(middle) < solids.TUBE_PRESSURE else (low, middle)
        )
    bore = (low + high) / 2
    grown = bore**2 - inner**2

    def stresses(radius: float) -> tuple[float, float, float]:
        around2 = (radius**2 + grown) / radius**2
        radial = -solids.TUBE_PRESSURE + (_tube_pressure(bore, radius) if radius > inner else 0)
        return radial, radial + mu * (around2 - 1 / around2), radial + mu * (1 - 1 / around2)

    found: dict[str, float] = {}
    for name, (radius, _) in solids.TUBE_POINTS.items():
        radial, hoop, axial = stresses(radius)
        found[f"u_{name}"] = (math.sqrt(radius**2 + grown) - radius) * MM
        found[f"hoop_{name}"] = hoop * MPA
        found[f"pressure_{name}"] = -(radial + hoop + axial) / 3 * MPA
    r, w = _gauss(inner, outer)
    # The plane end has as many mm^2 after as before: now d(now) = r dr
    axial_force = sum(wi * 2 * math.pi * ri * stresses(ri)[2] for ri, wi in zip(r, w, strict=True))
    found["force"] = float(axial_force) * MPA * MM**2
    return found


# --- one variable: the radius ---------------------------------------------------------------


class Radial:
    """Legendre polynomials of the radius, their derivatives and a quadrature."""

    def __init__(self, radii: tuple[float, float], degree: int = DEGREE) -> None:
        self.low, self.high = radii
        self.count = degree + 1
        self.r, self.w = _gauss(self.low, self.high, 3 * degree)
        self.values, self.slopes = self.at(self.r)

    def at(self, r: Any) -> tuple[Any, Any]:
        """Return the polynomials and their derivatives at the radii ``r`` (one row each)."""
        half = (self.high - self.low) / 2
        x = (np.atleast_1d(np.asarray(r, dtype=float)) - self.low) / half - 1
        basis = np.eye(self.count)
        value = np.polynomial.legendre.legval(x, basis)
        slope = np.polynomial.legendre.legval(x, np.polynomial.legendre.legder(basis)) / half
        return value.T, slope.T


def cylinder(degree: int = DEGREE) -> dict[str, float]:
    """Compressible neo-Hookean tube at its full pressure, by Newton's method in ten increments.

    Energy per unit of length over ``2 pi``: ``int psi(a, b, 1) R dR - p r(R_i)^2 / 2``, with the
    stretches ``a = 1 + u'`` and ``b = 1 + u / R``.
    """
    body = Radial(solids.TUBE_RADII, degree)
    mu, lam = solids.SOFT.shear, solids.SOFT.lame
    r, weight = body.r, body.w * body.r
    inner = body.at(solids.TUBE_RADII[0])[0][0]
    b_radial, b_hoop = body.slopes, body.values / r[:, None]
    q = np.zeros(body.count)

    def slopes(stretch: Any, log: Any) -> Any:
        return mu * (stretch - 1 / stretch) + lam * log / stretch

    for increment in range(1, 11):
        p = solids.CYLINDER_PRESSURE * increment / 10
        for _ in range(50):
            a, b = 1 + b_radial @ q, 1 + b_hoop @ q
            log = np.log(a * b)
            bore = solids.TUBE_RADII[0] + inner @ q
            force = b_radial.T @ (weight * slopes(a, log)) + b_hoop.T @ (weight * slopes(b, log))
            force -= p * bore * inner
            aa = mu * (1 + 1 / a**2) + lam * (1 - log) / a**2
            bb = mu * (1 + 1 / b**2) + lam * (1 - log) / b**2
            cross = b_radial.T @ ((weight * lam / (a * b))[:, None] * b_hoop)
            matrix = b_radial.T @ ((weight * aa)[:, None] * b_radial) + cross + cross.T
            matrix += b_hoop.T @ ((weight * bb)[:, None] * b_hoop) - p * np.outer(inner, inner)
            step = np.linalg.solve(matrix, force)
            q -= step
            if np.abs(step).max() < 1e-12 * np.abs(q).max():
                break
        else:
            raise RuntimeError("the exact solution of the compressible tube did not settle")
    found: dict[str, float] = {}
    for name, (radius, _) in solids.TUBE_POINTS.items():
        value, slope = body.at(radius)
        a, b = 1 + float(slope[0] @ q), 1 + float(value[0] @ q) / radius
        found[f"u_{name}"] = float(value[0] @ q) * MM
        found[f"hoop_{name}"] = (mu * (b * b - 1) + lam * math.log(a * b)) / (a * b) * MPA
    a, b = 1 + b_radial @ q, 1 + b_hoop @ q
    # Along the axis the stretch is 1: P_zz = lam ln J, per undeformed area
    found["force"] = float(2 * math.pi * (weight * lam * np.log(a * b)).sum()) * MPA * MM**2
    return found


def pulse(degree: int = 100) -> dict[str, float]:
    """Thick cylinder struck by ``p sin^2(pi t / T)``: modes along the radius, exact in time."""
    body = Radial(solids.PULSE_RADII, degree)
    steel = solids.STEEL
    weight = body.w * body.r
    normal, cross = steel.lame + 2 * steel.shear, steel.lame
    b_radial, b_hoop = body.slopes, body.values / body.r[:, None]
    stiffness = b_radial.T @ ((weight * normal)[:, None] * b_radial)
    stiffness += b_hoop.T @ ((weight * normal)[:, None] * b_hoop)
    mixed = b_radial.T @ ((weight * cross)[:, None] * b_hoop)
    stiffness += mixed + mixed.T
    density = steel.density * 1e-12  # t/mm^3, with MPa, mm and s
    mass = body.values.T @ ((weight * density)[:, None] * body.values)
    load = solids.PULSE_PRESSURE * solids.PULSE_RADII[0] * body.at(solids.PULSE_RADII[0])[0][0]
    lower = np.linalg.cholesky(mass)
    reduced = np.linalg.solve(lower, np.linalg.solve(lower, stiffness).T)
    squares, shapes = np.linalg.eigh((reduced + reduced.T) / 2)
    omega, shapes = np.sqrt(squares), np.linalg.solve(lower.T, shapes)
    push = shapes.T @ load
    other = 2 * math.pi / solids.PULSE_TIME

    def during(t: float) -> tuple[Any, Any]:
        """Amplitude and speed of each mode under ``(1 - cos(other t)) / 2``, from rest."""
        c, s = np.cos(omega * t), np.sin(omega * t)
        gap = omega**2 - other**2
        value = (1 - c) / omega**2 - (math.cos(other * t) - c) / gap
        speed = s / omega - (omega * s - other * math.sin(other * t)) / gap
        return push * value / 2, push * speed / 2

    found: dict[str, float] = {}
    for t in solids.PULSE_INSTANTS:
        if t <= solids.PULSE_TIME * (1 + 1e-12):
            amount = during(t)[0]
        else:
            value, speed = during(solids.PULSE_TIME)
            later = omega * (t - solids.PULSE_TIME)
            amount = value * np.cos(later) + speed / omega * np.sin(later)
        for name, (radius, _) in solids.PULSE_POINTS.items():
            found[f"u_{name}@{t:.6g}"] = float(body.at(radius)[0][0] @ shapes @ amount) * MM
    return found


CASES = {
    "ring": ring,
    "ring_fluid": ring_fluid,
    "shell_fluid": shell_fluid,
    "beam": beam,
    "membrane": membrane,
    "tube": tube,
    "cylinder": cylinder,
    "pulse": pulse,
}

if __name__ == "__main__":
    for case, answer in CASES.items():
        print(case, answer())

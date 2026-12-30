"""Exact solutions of the two parts of this case that have one; NumPy only.

``strip``: a long strip of two bonded steels, plane stress, a temperature given on each face,
every property following the temperature. Away from the free end the conduction is
one-dimensional (the integral of k dT is linear in each layer) and the strain along the strip is
a line, ``e0 + c y``; the two numbers follow from zero force and zero moment. This is Timoshenko's
bimetal strip ("Analysis of bi-metal thermostats", J. Opt. Soc. Am. 11, 233-255, 1925,
doi:10.1364/JOSA.11.000233) with a temperature that varies through it, by Gauss quadrature.

``cylinder``: a long cylinder of two bonded steels, plane strain, constant properties. In each
layer ``u = A r + B / r + (1 + nu) / (1 - nu) alpha I(r) / r``, ``I`` the integral of (T - T0) r dr
(Timoshenko and Goodier, Theory of Elasticity, 3rd ed., 1970, thermal stress in a long
cylinder); the four constants follow from the free surfaces and from the displacement and radial
stress shared by the layers.

Temperatures in degC, everything else in SI units.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import two_steels

MM = 1e-3


def strip() -> dict[str, float]:
    """Temperature, displacement and von Mises stress at the points of the strip."""
    nu, t0 = two_steels.POISSON, two_steels.STRESS_FREE
    low, high = two_steels.CARBON, two_steels.STAINLESS
    split = two_steels.STRIP_CARBON * MM
    total = split + two_steels.STRIP_STAINLESS * MM

    def flow(steel: two_steels.Steel, a: float, b: float) -> float:
        """Integral of k dT from ``a`` to ``b`` (W/m)."""
        c0, c1 = steel.conductivity
        return c0 * (b - a) + 0.5 * c1 * (b * b - a * a)

    # Temperature of the joint, by bisection: the same heat flux in both layers.
    cold, hot = two_steels.COOL, two_steels.HOT
    for _ in range(200):
        joint = 0.5 * (cold + hot)
        into, out = (
            flow(high, joint, two_steels.HOT) / (total - split),
            flow(low, two_steels.COOL, joint) / split,
        )
        cold, hot = (joint, hot) if into > out else (cold, joint)
    flux = flow(low, two_steels.COOL, joint) / split

    def temperature(y: float) -> float:
        steel, start, base = (low, two_steels.COOL, 0.0) if y <= split else (high, joint, split)
        c0, c1 = steel.conductivity
        k = c0 + c1 * start  # c1 d^2 / 2 + k d = flux (y - base), d = T - start
        rise = flux * (y - base)
        return start + 2 * rise / (k + math.sqrt(k * k + 2 * c1 * rise))

    def local(y: float) -> tuple[float, float]:
        """Young's modulus and thermal strain at height ``y``."""
        steel, t = (low if y <= split else high), temperature(y)
        (e0, e1), (a0, a1) = steel.young_at(), steel.expansion_at()
        return e0 + e1 * t, (a0 + a1 * t) * (t - t0)

    nodes, weights = np.polynomial.legendre.leggauss(40)

    def integral(f: object, a: float, b: float) -> float:
        half = 0.5 * (b - a)
        return half * sum(w * f(a + half * (1 + x)) for x, w in zip(nodes, weights, strict=True))  # type: ignore[operator]

    def through(f: object) -> float:
        return integral(f, 0.0, split) + integral(f, split, total)

    s0, s1, s2 = (through(lambda y, n=n: local(y)[0] * y**n) for n in range(3))
    n0, n1 = (through(lambda y, n=n: local(y)[0] * local(y)[1] * y**n) for n in range(2))
    e0, bend = np.linalg.solve([[s0, s1], [s1, s2]], [n0, n1])

    def across(y: float) -> float:
        """Strain through the thickness, from the zero stress there."""
        free = local(y)[1]
        return free - nu * (e0 + bend * y - free)

    def rise_to(y: float) -> float:
        below = integral(across, 0.0, min(y, split))
        return below + (integral(across, split, y) if y > split else 0.0)

    found: dict[str, float] = {"flux": flux}
    for name, (x, y) in two_steels.STRIP_POINTS.items():
        x, y = x * MM, y * MM
        found[f"T_{name}"] = temperature(y)
        young, free = local(y)
        found[f"vm_{name}"] = abs(young * (e0 + bend * y - free))
        if x:
            found[f"ux_{name}"] = x * (e0 + bend * y)
        # u_y is known up to a translation: relative to the middle of the bottom face.
        found[f"uy_{name}"] = rise_to(y) - 0.5 * bend * x * x
    return found


def cylinder() -> dict[str, float]:
    """Temperature, displacement and von Mises stress in the cylinder, and its axial force."""
    nu = two_steels.POISSON
    a, c, b = (r * MM for r in two_steels.CYLINDER_RADII)
    layers = ((a, c, two_steels.STAINLESS), (c, b, two_steels.CARBON))
    resistance = [math.log(r1 / r0) / steel.constants()[1] for r0, r1, steel in layers]
    flow = (two_steels.HOT - two_steels.COOL) / sum(resistance)  # W per metre, over 2 pi
    starts = (two_steels.HOT, two_steels.HOT - flow * resistance[0])
    grow = (1 + nu) / (1 - nu)

    def heated(n: int, r: float) -> tuple[float, float]:
        """T - T0 at ``r`` in layer ``n`` and the integral of (T - T0) r dr from its inside."""
        r0, k = layers[n][0], layers[n][2].constants()[1]
        rise, fall, log = starts[n] - two_steels.STRESS_FREE, flow / k, math.log(r / r0)
        area = 0.5 * (r * r - r0 * r0)
        return rise - fall * log, rise * area - fall * (0.5 * r * r * log - 0.5 * area)

    def state(n: int, r: float, p: float, q: float, on: float = 1.0) -> tuple[float, ...]:
        """``u``, radial, hoop and axial stress for constants ``p``, ``q``; ``on``: heated."""
        young, _, alpha = layers[n][2].constants()
        theta, area = heated(n, r)
        theta, area = on * theta, on * area
        u = p * r + q / r + grow * alpha * area / r
        slope = p - q / r**2 + grow * alpha * (theta - area / r**2)
        free = (1 + nu) * alpha * theta
        scale, hoop = young / ((1 + nu) * (1 - 2 * nu)), u / r
        radial = scale * ((1 - nu) * slope + nu * hoop - free)
        around = scale * ((1 - nu) * hoop + nu * slope - free)
        axial = scale * (nu * (slope + hoop) - free)
        return u, radial, around, axial

    # Rows: radial stress at the bore and outside; jump of u and of the radial stress at c.
    def rows(values: list[float], on: float) -> np.ndarray:
        p0, q0, p1, q1 = values
        in0, in1 = state(0, c, p0, q0, on), state(1, c, p1, q1, on)
        return np.array(
            [
                state(0, a, p0, q0, on)[1] / 1e9,
                state(1, b, p1, q1, on)[1] / 1e9,
                (in0[0] - in1[0]) * 1e3,
                (in0[1] - in1[1]) / 1e9,
            ]
        )

    units = (1.0, 1e-3, 1.0, 1e-3)  # sizes of the unknowns, for the conditioning
    matrix = np.column_stack(
        [rows([u if i == j else 0.0 for j in range(4)], 0.0) for i, u in enumerate(units)]
    )
    p0, q0, p1, q1 = np.linalg.solve(matrix, -rows([0.0] * 4, 1.0)) * np.array(units)
    constants = ((p0, q0), (p1, q1))
    found: dict[str, float] = {}
    for name, (r_mm, _) in two_steels.CYLINDER_POINTS.items():
        r = r_mm * MM
        n = 0 if r <= c else 1
        u, radial, around, axial = state(n, r, *constants[n])
        found[f"T_{name}"] = heated(n, r)[0] + two_steels.STRESS_FREE
        found[f"ur_{name}"] = u
        found[f"vm_{name}"] = math.sqrt(
            0.5 * ((radial - around) ** 2 + (around - axial) ** 2 + (axial - radial) ** 2)
        )
    nodes, weights = np.polynomial.legendre.leggauss(40)
    force = 0.0
    for n, (r0, r1, _) in enumerate(layers):
        half = 0.5 * (r1 - r0)
        for x, w in zip(nodes, weights, strict=True):
            r = r0 + half * (1 + x)
            force += half * w * 2 * math.pi * r * state(n, r, *constants[n])[3]
    found["reaction_z"] = -force  # of the support at the bottom, on the cylinder
    return found


if __name__ == "__main__":
    for title, values in (("strip", strip()), ("cylinder", cylinder())):
        print(title)
        for key, value in values.items():
            print(f"  {key:<20} {value:.12g}")

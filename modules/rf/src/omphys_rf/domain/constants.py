"""Constants of electromagnetism, and what a wave meets in a good conductor (ADR 0072)."""

from __future__ import annotations

import math

LIGHT_SPEED = 299_792_458.0
"""Speed of light in vacuum, in m/s (exact)."""
MU_0 = 1.256_637_061_27e-6
"""Magnetic constant, in H/m (CODATA 2022)."""
EPS_0 = 1 / (MU_0 * LIGHT_SPEED**2)
"""Electric constant, in F/m."""


def skin_depth(omega: float, conductivity: float, permeability: float = 1.0) -> float:
    """Return ``sqrt(2 / (omega mu sigma))`` in m, for rad/s and S/m."""
    return math.sqrt(2 / (omega * MU_0 * permeability * conductivity))


def surface_resistance(omega: float, conductivity: float, permeability: float = 1.0) -> float:
    """Return the real part of the surface impedance, ``sqrt(omega mu / (2 sigma))``, in ohm."""
    return 1 / (conductivity * skin_depth(omega, conductivity, permeability))

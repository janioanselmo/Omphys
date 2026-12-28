"""The problem of this case, for its two reference methods: sizes, materials and frequencies."""

from __future__ import annotations

import math

LIGHT_SPEED = 299_792_458.0  # m/s
WIDTH, HEIGHT = 22.86e-3, 10.16e-3  # m, WR-90
SLOT, WALL, DISTANCE = 4e-3, 2e-3, 20e-3  # m: height of the slot, wall, port to wall
FREQUENCIES = (8.5e9, 10e9, 12e9)  # Hz
CASES = {"air": 1 + 0j, "lossy": 4 - 1j}  # relative permittivity in the slot


def wavenumber(frequency: float) -> float:
    """Free-space wavenumber (rad/m)."""
    return 2 * math.pi * frequency / LIGHT_SPEED

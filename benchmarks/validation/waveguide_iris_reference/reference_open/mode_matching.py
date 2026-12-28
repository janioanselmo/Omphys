"""Iris in a rectangular guide by mode matching: a third method, neither mesh nor elements.

The slot runs across the whole height of the guide, so TE10 excites only TE_m0 modes, and the
symmetry of the centred slot leaves the odd ones. Both sides of the wall are expanded in the modes
of the guide and of the slot, and the tangential field is matched at its face; a magnetic and an
electric plane in the middle of the wall give the even and the odd solution. It is the solution of
``modules/rf/tests/integration/test_rf_ports.py``, with the number of modes as an argument.

Time factor ``exp(+j omega t)``. Only numpy::

    python mode_matching.py     # writes results_modes.json
"""

from __future__ import annotations

import cmath
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

LIGHT_SPEED = 299_792_458.0  # m/s
WIDTH, HEIGHT = 22.86e-3, 10.16e-3  # m, WR-90
SLOT, WALL = 12e-3, 2e-3  # m, width of the slot and thickness of the wall
DISTANCE = 15e-3  # m, from each port to the wall
FREQUENCIES = tuple(8.5e9 + 0.5e9 * i for i in range(8))  # Hz, 8.5 to 12 GHz
COUNTS = (50, 100, 200, 400, 800)  # modes in the slot


def beta(frequency: float) -> float:
    """Propagation constant of TE10 (rad/m)."""
    return math.sqrt((2 * math.pi * frequency / LIGHT_SPEED) ** 2 - (math.pi / WIDTH) ** 2)


def scattering(frequency: float, count: int) -> tuple[complex, complex]:
    """Return S11 and S21 at the ports, with ``count`` modes in the slot."""
    k0 = 2 * math.pi * frequency / LIGHT_SPEED
    m = 2 * np.arange(round(count * WIDTH / SLOT)) + 1  # as many per metre as in the slot
    n = 2 * np.arange(count) + 1
    km, kn = m * math.pi / WIDTH, n * math.pi / SLOT
    outside, inside = (np.sqrt(k.astype(complex) ** 2 - k0**2) for k in (km, kn))
    start, end = (WIDTH - SLOT) / 2, (WIDTH + SLOT) / 2
    # integral over the slot of sin(km y) sin(kn (y - start)), both of unit norm
    ends = np.sin(np.outer(km, [start, end])) @ np.array([1, 1])
    overlap = 2 / math.sqrt(WIDTH * SLOT) * ends[:, None] * kn / (kn**2 - km[:, None] ** 2)
    decay = np.exp(-inside * WALL)
    tanh = (1 - decay) / (1 + decay)  # of half the wall, with no overflow in high modes
    reflected = []
    for half in (tanh, 1 / tanh):
        matrix = overlap.T @ (outside[:, None] * overlap) + np.diag(inside * half)
        slot = np.linalg.solve(matrix, 2 * outside[0] * overlap[0])
        reflected.append(overlap[0] @ slot - 1)
    even, odd = reflected
    travel = cmath.exp(-2j * beta(frequency) * DISTANCE)
    return complex(even + odd) / 2 * travel, complex(even - odd) / 2 * travel


def main() -> None:
    """Write ``results_modes.json``."""
    runs = {}
    for count in COUNTS:
        points = {}
        for f in FREQUENCIES:
            s11, s21 = scattering(f, count)
            points[f"{f / 1e9:g}"] = {"s11": [s11.real, s11.imag], "s21": [s21.real, s21.imag]}
        runs[f"n{count}"] = {"modes": count, "s": points}
    data = {"method": "mode matching", "versions": tools.versions(("numpy",)), "runs": runs}
    tools.write_json(Path(__file__).resolve().parent / "results_modes.json", data)


if __name__ == "__main__":
    main()

"""S11 and S21 of the sweep beside those of a transmission line.

    python examples/rf/waveguide_window/compare.py

Standard library only. Each length of guide is a line for the TE10 mode, of phase constant
``beta``; the plug is a line between two lines of air.
"""

from __future__ import annotations

import cmath
import csv
import math
from pathlib import Path

LIGHT_SPEED = 299_792_458.0  # m/s
A = 22.86e-3  # m, width of the guide
BEFORE, D, AFTER = 12e-3, 12e-3, 12e-3  # m
PTFE = 2.1
SWEEP = Path(__file__).parent / "results" / "waveguide_window"


def beta(frequency: float, permittivity: float) -> float:
    """Phase constant of TE10, in rad/m, above its cut-off."""
    k = 2 * math.pi * frequency / LIGHT_SPEED * math.sqrt(permittivity)
    return math.sqrt(k**2 - (math.pi / A) ** 2)


def line(frequency: float) -> tuple[complex, complex]:
    """S11 and S21 of the plug, with the reference planes at the ports."""
    air, ptfe = beta(frequency, 1), beta(frequency, PTFE)
    r = (air - ptfe) / (air + ptfe)  # reflection of one face
    once = cmath.exp(-1j * ptfe * D)  # one way through the plug
    s11 = r * (1 - once**2) / (1 - r**2 * once**2)
    s21 = (1 - r**2) * once / (1 - r**2 * once**2)
    return (
        s11 * cmath.exp(-2j * air * BEFORE),
        s21 * cmath.exp(-1j * air * (BEFORE + AFTER)),
    )


def read(folder: Path = SWEEP) -> list[tuple[float, complex, complex]]:
    """Frequency (Hz), S11 and S21 of every point of the sweep."""
    points = []
    with (folder / "sweep.csv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            s11, s21 = (
                complex(
                    float(row[f"total.waves.s_{ij}_real [1]"]),
                    float(row[f"total.waves.s_{ij}_imag [1]"]),
                )
                for ij in ("11", "21")
            )
            points.append((float(row["f [1/s]"]), s11, s21))
    return points


def main() -> None:
    """Print the table."""
    print("  GHz   |S11|    line   |S21|    line   error of S11, S21")
    for frequency, s11, s21 in read():
        e11, e21 = line(frequency)
        print(
            f"{frequency / 1e9:5.2f}  {abs(s11):.4f}  {abs(e11):.4f}  "
            f"{abs(s21):.4f}  {abs(e21):.4f}  {abs(s11 - e11):.1e}, {abs(s21 - e21):.1e}"
        )


if __name__ == "__main__":
    main()

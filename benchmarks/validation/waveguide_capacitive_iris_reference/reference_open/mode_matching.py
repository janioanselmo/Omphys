r"""Iris across the width of a rectangular guide by mode matching: neither mesh nor elements.

The wall leaves a slot at the floor, of the whole width. Along the width the field keeps the
half-sine of TE10; over the height it does not, so TE_1n and TM_1n are both there, and a dielectric
in the slot couples them. With their transverse fields of unit norm and the admittances (times
:math:`j \omega \mu_0`)

.. math:: Y_{TE} = \gamma_n, \qquad Y_{TM} = -k_0^2 \varepsilon_r / \gamma_n, \qquad
          \gamma_n^2 = (\pi / a)^2 + (n \pi / h)^2 - k_0^2 \varepsilon_r,

the magnetic field is matched over the slot, at the face of the wall, for a magnetic and for an
electric plane in the middle of the wall. Time factor ``exp(+j omega t)``, S at the ports::

    python mode_matching.py     # writes results_modes.json; numpy only
"""

from __future__ import annotations

import cmath
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_reference_tools as tools
from problem import CASES, DISTANCE, FREQUENCIES, HEIGHT, SLOT, WALL, WIDTH, wavenumber

COUNTS = (50, 100, 200, 400)  # orders n in the slot, and in proportion in the guide
KY = math.pi / WIDTH


def _modes(height: float, count: int, k_squared: complex) -> tuple[Any, Any, Any]:
    """Orders over the height, propagation constants and admittances, TE_10.. then TM_11.."""
    kz = np.arange(count) * math.pi / height
    gamma = np.sqrt((KY**2 + kz**2 - k_squared).astype(complex))
    gamma = np.where(gamma.real < 0, -gamma, gamma)
    return kz, gamma, np.concatenate([gamma, -k_squared / gamma[1:]])


def _overlap(kg: Any, ks: Any, slot: float) -> Any:
    """Integrals over the slot of the transverse fields of the guide times those of the slot.

    TE is (-kz cos sin, ky sin cos) / kc and TM (ky cos sin, kz sin cos) / kc, along the width and
    the height, each factor of unit norm.
    """
    g, s = np.meshgrid(kg, ks, indexing="ij")
    norm = np.where(g == 0, 1, math.sqrt(2)) * np.where(s == 0, 1, math.sqrt(2))
    norm = norm / math.sqrt(HEIGHT * slot)

    def half(k: Any) -> Any:  # integral of cos(k z) over the slot
        return slot * np.sinc(k * slot / math.pi)

    cosines = norm * (half(g - s) + half(g + s)) / 2
    sines = norm * (half(g - s) - half(g + s)) / 2
    size = np.hypot(KY, g) * np.hypot(KY, s)
    te_te = (g * s * sines + KY**2 * cosines) / size
    te_tm = (-g * KY * sines + KY * s * cosines) / size
    tm_te = (-KY * s * sines + g * KY * cosines) / size
    tm_tm = (KY**2 * sines + g * s * cosines) / size
    return np.block([[te_te, te_tm[:, 1:]], [tm_te[1:], tm_tm[1:, 1:]]])


def scattering(
    frequency: float, permittivity: complex, count: int, slot: float = SLOT
) -> tuple[complex, complex]:
    """Return S11 and S21 at the ports, with ``count`` orders in the slot."""
    k0 = wavenumber(frequency)
    kg, gamma, outside = _modes(HEIGHT, round(count * HEIGHT / slot), k0**2)
    ks, inner, inside = _modes(slot, count, permittivity * k0**2)
    overlap = _overlap(kg, ks, slot)
    decay = np.exp(-np.concatenate([inner, inner[1:]]) * WALL)
    tanh = (1 - decay) / (1 + decay)  # of half the wall
    reflected = []
    for half in (tanh, 1 / tanh):
        matrix = overlap.T @ (outside[:, None] * overlap) + np.diag(inside * half)
        field = np.linalg.solve(matrix, 2 * outside[0] * overlap[0])
        reflected.append(overlap[0] @ field - 1)
    even, odd = reflected
    travel = cmath.exp(-2 * complex(gamma[0]) * DISTANCE)
    return complex(even + odd) / 2 * travel, complex(even - odd) / 2 * travel


def slab(frequency: float, permittivity: complex) -> tuple[complex, complex]:
    """Return S11 and S21 with no wall and the filling over the whole section, in closed form."""
    k0 = wavenumber(frequency)
    outside, inside = (cmath.sqrt(KY**2 - e * k0**2) for e in (1, permittivity))
    r = (outside - inside) / (outside + inside)
    turn = cmath.exp(-inside * WALL)
    travel = cmath.exp(-2 * outside * DISTANCE) / (1 - (r * turn) ** 2)
    return r * (1 - turn**2) * travel, (1 - r**2) * turn * travel


def checks() -> dict[str, float]:
    """Check what does not depend on the number of modes; every value is an error, near rounding.

    ``slab``: without the wall, against the closed form. ``power``: ``1 - |S11|^2 - |S21|^2``
    with the filling without losses. ``small_loss``: change of S over that of the permittivity,
    for losses of 1e-3 and 1e-5: relative difference of the two, which vanishes with them if the
    solution goes smoothly to the one without losses.
    """
    lossy, count = CASES["lossy"], 100
    found = {"slab": 0.0, "power": 0.0, "small_loss": 0.0}
    for f in FREQUENCIES:
        closed = slab(f, lossy)
        s = scattering(f, lossy, count, slot=HEIGHT)
        found["slab"] = max(found["slab"], *(abs(a - b) for a, b in zip(s, closed, strict=True)))
        bare = scattering(f, lossy.real, count)
        found["power"] = max(found["power"], abs(1 - sum(abs(v) ** 2 for v in bare)))
        slopes = [
            (scattering(f, lossy.real - 1j * loss, count)[0] - bare[0]) / loss
            for loss in (1e-3, 1e-5)
        ]
        found["small_loss"] = max(found["small_loss"], abs(slopes[0] - slopes[1]) / abs(slopes[1]))
    return found


def main() -> None:
    """Write ``results_modes.json``."""
    runs = {}
    for count in COUNTS:
        cases: dict[str, Any] = {}
        for case, permittivity in CASES.items():
            cases[case] = {}
            for f in FREQUENCIES:
                s = scattering(f, permittivity, count)
                cases[case][f"{f / 1e9:g}"] = {
                    p: [v.real, v.imag] for p, v in zip(("s11", "s21"), s, strict=True)
                }
        runs[f"n{count}"] = {"modes": count, "s": cases}
        print(count, cases, flush=True)
    data: dict[str, Any] = {
        "method": "mode matching",
        "versions": tools.versions(("numpy",)),
        "runs": runs,
    }
    data["checks"] = checks()
    print(data["checks"])
    tools.write_json(Path(__file__).resolve().parent / "results_modes.json", data)


if __name__ == "__main__":
    main()

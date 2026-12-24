"""Drag, lift and Strouhal number of DFG case 2D-2 from a run of model.yaml (README.md).

    omphys run model.yaml --output results
    python compare.py results/shedding_step2_flow_boundaries.csv

The numbers are those of the last whole periods of the lift from ``--since`` on.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np

SPEED, DIAMETER = 1.0, 0.1  # mean velocity (m/s) and diameter (m); the density is 1 kg/m^3
REFERENCE = {  # FeatFlow, level 6, step 1/200 s (the page is linked in README.md)
    "largest drag": 3.2200,
    "smallest drag": 3.1569,
    "largest lift": 0.9859,
    "smallest lift": -1.0206,
    "Strouhal number": 0.30188,
}
INTERVAL = {  # of the 1996 paper, as quoted in README.md
    "largest drag": (3.22, 3.24),
    "largest lift": (0.99, 1.01),
    "Strouhal number": (0.295, 0.305),
    "pressure difference": (2.46, 2.50),
}


def read(file: Path, boundary: str = "cylinder") -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the times (s), the drag and the lift coefficients on a boundary."""
    series: dict[str, dict[float, float]] = {"force_x": {}, "force_y": {}}
    with file.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["boundary"] == boundary and row["quantity"] in series:
                series[row["quantity"]][float(row["time [s]"])] = float(row["value"])
    times = np.array(sorted(series["force_x"]))
    drag, lift = (np.array([series[k][t] for t in times]) for k in ("force_x", "force_y"))
    factor = 2 / (SPEED**2 * DIAMETER)
    return times, factor * drag, factor * lift


def peak(times: np.ndarray, values: np.ndarray, k: int) -> tuple[float, float]:
    """Time and value of the parabola through a local extreme and its neighbours."""
    a, b, _ = np.polyfit(times[k - 1 : k + 2] - times[k], values[k - 1 : k + 2], 2)
    at = -b / (2 * a)
    return float(times[k] + at), float(values[k] + b * at / 2)


def extremes(times: np.ndarray, values: np.ndarray, sign: int) -> list[tuple[float, float]]:
    """Every local maximum (``sign`` 1) or minimum (-1)."""
    v = sign * values
    inner = np.flatnonzero((v[1:-1] > v[:-2]) & (v[1:-1] >= v[2:])) + 1
    return [peak(times, values, int(k)) for k in inner]


def measure(times: np.ndarray, drag: np.ndarray, lift: np.ndarray) -> dict[str, float]:
    """Return the quantities of :data:`REFERENCE` over the periods in ``times``."""
    lows = [t for t, _ in extremes(times, lift, -1)]
    period = (lows[-1] - lows[0]) / (len(lows) - 1)
    return {
        "largest drag": float(np.mean([v for _, v in extremes(times, drag, 1)])),
        "smallest drag": float(np.mean([v for _, v in extremes(times, drag, -1)])),
        "largest lift": float(np.mean([v for _, v in extremes(times, lift, 1)])),
        "smallest lift": float(np.mean([v for _, v in extremes(times, lift, -1)])),
        "Strouhal number": DIAMETER / (period * SPEED),
    }


def pressure_difference(file: Path, times: np.ndarray, lift: np.ndarray) -> float:
    """Mean pressure before the cylinder less that behind, in Pa, half-way between lift peaks."""
    probes: dict[str, dict[float, float]] = {}
    with file.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            values = probes.setdefault(row["probe"], {})
            values[float(row["time [s]"])] = float(row["pressure [Pa]"])
    at = np.array(sorted(probes["front"]))
    difference = np.array([probes["front"][t] - probes["back"][t] for t in at])
    peaks = np.array([t for t, _ in extremes(times, lift, 1)])
    return float(np.mean(np.interp((peaks[1:] + peaks[:-1]) / 2, at, difference)))


def main() -> None:
    """Print the comparison."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--since", type=float, default=None, help="s; default: the last 2 s")
    arguments = parser.parse_args()
    times, drag, lift = read(arguments.file)
    since = times[-1] - 2 if arguments.since is None else arguments.since
    lows = [(round(t, 3), round(v, 4)) for t, v in extremes(times, lift, -1)]
    print("minima of the lift:", lows)
    kept = times >= since
    found = measure(times[kept], drag[kept], lift[kept])
    pressures = arguments.file.with_name(
        arguments.file.name.replace("_boundaries.csv", "_pressure_probes.csv")
    )
    found["pressure difference"] = pressure_difference(pressures, times[kept], lift[kept])
    for name, value in found.items():
        line = f"{name:20s} {value:9.5f}"
        if name in REFERENCE:
            line += f"  FeatFlow {REFERENCE[name]:9.5f} ({value / REFERENCE[name] - 1:+.2%})"
        if name in INTERVAL:
            low, high = INTERVAL[name]
            line += f"  interval {low} to {high}: {'in' if low <= value <= high else 'OUT'}"
        print(line)


if __name__ == "__main__":
    main()

"""Drag, lift and Strouhal number of DFG case 2D-2 from a run of model.yaml (README.md).

    omphys run model.yaml --output results
    python compare.py results/shedding_step2_flow_boundaries.csv

The numbers are those of the last whole periods of the lift from ``--since`` on. The module holds
the published values and what measures a series, for run_study.py too.
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path

import numpy as np

DIAMETER = 0.1  # m; the density is 1 kg/m^3
REFERENCE = {
    # case 2D-2 by FeatFlow, 24/11/2014: level 6, steps of 1/1600 s; from the series (README.md)
    "largest drag": 3.22725,
    "smallest drag": 3.16468,
    "largest lift": 0.98658,
    "smallest lift": -1.02129,
    "Strouhal number": 0.30184,
    "pressure difference": 2.4852,
}
INTERVAL = {  # Schaefer and Turek (1996), table 4
    "largest drag": (3.22, 3.24),
    "largest lift": (0.99, 1.01),
    "Strouhal number": (0.295, 0.305),
    "pressure difference": (2.46, 2.50),
}
STEADY_REFERENCE = {  # case 2D-1 by FeatFlow
    "drag": 5.57953523384,
    "lift": 0.010618948146,
    "pressure difference": 0.11752016697,
}
STEADY_INTERVAL = {  # Schaefer and Turek (1996), table 3
    "drag": (5.57, 5.59),
    "lift": (0.0104, 0.0110),
    "recirculation length": (0.0842, 0.0852),
    "pressure difference": (0.1172, 0.1176),
}


def coefficients(force: np.ndarray, speed: float = 1.0) -> np.ndarray:
    """Coefficient of a force per metre on the cylinder, for a mean ``speed`` (m/s)."""
    return 2 * force / (speed**2 * DIAMETER)


def read(file: Path, boundary: str = "cylinder") -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the times (s), the drag and the lift coefficients on a boundary."""
    series: dict[str, dict[float, float]] = {"force_x": {}, "force_y": {}}
    with file.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["boundary"] == boundary and row["quantity"] in series:
                series[row["quantity"]][float(row["time [s]"])] = float(row["value"])
    times = np.array(sorted(series["force_x"]))
    drag, lift = (np.array([series[k][t] for t in times]) for k in ("force_x", "force_y"))
    return times, coefficients(drag), coefficients(lift)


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


def measure(
    times: np.ndarray, drag: np.ndarray, lift: np.ndarray, difference: np.ndarray
) -> dict[str, float]:
    """Return the quantities of :data:`REFERENCE`, as means over the whole periods in ``times``.

    The pressure ``difference`` is that half a period after each largest lift.
    """
    peaks = np.array([t for t, _ in extremes(times, lift, 1)])
    period = (peaks[-1] - peaks[0]) / (len(peaks) - 1)

    def mean(values: np.ndarray, sign: int) -> float:
        return float(np.mean([v for _, v in extremes(times, values, sign)]))

    return {
        "largest drag": mean(drag, 1),
        "smallest drag": mean(drag, -1),
        "largest lift": mean(lift, 1),
        "smallest lift": mean(lift, -1),
        "Strouhal number": float(DIAMETER / period),
        "pressure difference": float(
            np.mean(np.interp((peaks[1:] + peaks[:-1]) / 2, times, difference))
        ),
    }


def pressures(file: Path) -> tuple[np.ndarray, np.ndarray]:
    """Return the times (s) and the pressure before the cylinder less that behind it (Pa)."""
    probes: dict[str, dict[float, float]] = {}
    with file.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            values = probes.setdefault(row["probe"], {})
            values[float(row["time [s]"])] = float(row["pressure [Pa]"])
    at = np.array(sorted(probes["front"]))
    return at, np.array([probes["front"][t] - probes["back"][t] for t in at])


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
    probes = arguments.file.with_name(
        arguments.file.name.replace("_boundaries.csv", "_pressure_probes.csv")
    )
    difference = np.interp(times, *pressures(probes))
    found = measure(times[kept], drag[kept], lift[kept], difference[kept])
    for name, value in found.items():
        line = f"{name:20s} {value:9.5f}"
        if name in REFERENCE:
            line += f"  reference {REFERENCE[name]:9.5f} ({value / REFERENCE[name] - 1:+.2%})"
        if name in INTERVAL:
            low, high = INTERVAL[name]
            line += f"  interval {low} to {high}: {'in' if low <= value <= high else 'OUT'}"
        print(line)


if __name__ == "__main__":
    main()

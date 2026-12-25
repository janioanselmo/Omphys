"""Compare discharges of an LG M50 cell with the measurements in ``measured.csv`` (README.md).

    python compare.py [--rates C/2 1C 1.5C] [--model DFN] [--parameters ORegan2022]

The model is the example ``examples/multiphysics/battery_discharge``, with the current, the
temperatures of the chamber and of the start, and the coefficient of the surface changed. The
last one comes from the rest after the discharge at 1C (:func:`cooling`), and no
number from a discharge. Needs the FEM engine and PyBaMM.
"""

from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE.parents[3] / "examples" / "multiphysics" / "battery_discharge" / "model.yaml"

RADIUS, HEIGHT, MASS = 0.0105, 0.07, 0.06838  # m, m, kg
AREA = 2 * math.pi * RADIUS * (HEIGHT + RADIUS)  # m^2
CONDUCTIVITY = 1.24  # W/(m*K), across the layers
HEAT_CAPACITY = ((15, 734), (25, 773), (35, 812), (45, 849), (55, 885), (65, 918))
"""Temperature in degC and heat capacity in J/(kg*K), as in the model."""
FIT = (300.0, 900.0)  # s of the rest in which the coefficient of the surface is read

RATES = {"C/2": 2.5, "1C": 5.0, "1.5C": 7.5}  # A
CHARGE = {"ORegan2022": 0.977, "Chen2020": 0.992}
"""State of charge at the 4.186 V measured before each discharge: the sets end at 4.4 and 4.2 V."""


@dataclass
class Record:
    """A part of the test of one cell: columns of ``measured.csv``, in s, V and degC."""

    time: list[float]
    voltage: list[float]
    cell: list[float]
    chamber: list[float]


def read(path: Path = HERE / "measured.csv") -> dict[tuple[str, str], dict[str, Record]]:
    """Return the records by rate and part, and by cell."""
    found: dict[tuple[str, str], dict[str, Record]] = defaultdict(dict)
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            cells = found[row["rate"], row["part"]]
            record = cells.setdefault(row["file"], Record([], [], [], []))
            record.time.append(float(row["time [s]"]))
            record.voltage.append(float(row["voltage [V]"]))
            record.cell.append(float(row["cell [degC]"]))
            record.chamber.append(float(row["chamber [degC]"]))
    return found


def heat_capacity(celsius: float) -> float:
    """Heat capacity of the cell in J/K, from the table of the model."""
    for (a, ca), (b, cb) in pairwise(HEAT_CAPACITY):
        if a <= celsius <= b:
            return MASS * (ca + (cb - ca) * (celsius - a) / (b - a))
    raise ValueError(celsius)


def average(time: list[float], values: list[float]) -> float:
    """Mean in time of a column."""
    pairs = pairwise(zip(time, values, strict=True))
    return sum((b[0] - a[0]) * (a[1] + b[1]) / 2 for a, b in pairs) / (time[-1] - time[0])


def cooling(rest: Record) -> tuple[float, float]:
    """Time constant (s) of the cooling at rest and the coefficient (W/(m^2*K)) it means.

    The logarithm of the distance to the chamber is a line in time. The mean of the cell is above
    its surface by Bi/4 of that distance, with Bi = h R / k (quasi-steady profile).
    """
    points = [
        (t, math.log(cell - chamber), cell)
        for t, cell, chamber in zip(rest.time, rest.cell, rest.chamber, strict=True)
        if FIT[0] <= t <= FIT[1]
    ]
    t0 = sum(p[0] for p in points) / len(points)
    y0 = sum(p[1] for p in points) / len(points)
    slope = sum((p[0] - t0) * (p[1] - y0) for p in points) / sum((p[0] - t0) ** 2 for p in points)
    plain = heat_capacity(sum(p[2] for p in points) / len(points)) * -slope / AREA
    return -1 / slope, plain / (1 - plain * RADIUS / (4 * CONDUCTIVITY))


def heat(record: Record, constant: float) -> float:
    """Heat of a measured discharge in J: stored, plus lost at the time constant of the rest.

    With one temperature for the cell and no lag of the surface, so only a guide.
    """
    excess = [a - b for a, b in zip(record.cell, record.chamber, strict=True)]
    middle = heat_capacity((record.cell[0] + record.cell[-1]) / 2)
    lost = average(record.time, excess) * (record.time[-1] - record.time[0]) / constant
    return middle * (record.cell[-1] - record.cell[0] + lost)


def simulate(changes: dict[str, str], model: str, parameters: str, folder: Path) -> Any:
    """Run the example with other parameters; return its manifest, its cell and its surface."""
    from omphys.interfaces.api import run

    text = EXAMPLE.read_text(encoding="utf-8")
    for old, new in (
        ("model: DFN", f"model: {model}"),
        ("parameters: ORegan2022", f"parameters: {parameters}"),
        ("initial_soc: 0.977", f"initial_soc: {CHARGE[parameters]}"),
        ("end: 75 min, step: 30 s", "end: 150 min, step: $step"),
        ("density: 2820 kg/m^3", "density: $rho"),
        ("parameters:\n  I: 5 A", "parameters:\n  step: 30 s\n  rho: 2820 kg/m^3\n  I: 5 A"),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "model.yaml"
    path.write_text(text, encoding="utf-8")
    report = run(path, folder, parameters=changes)
    if not report.ok:
        raise SystemExit("\n".join(str(p) for p in report.problems))
    with (folder / "discharge_lg_m50.csv").open(encoding="utf-8", newline="") as stream:
        cell = [{k: float(v) for k, v in row.items()} for row in csv.DictReader(stream)]
    with (folder / "discharge_heat_probes.csv").open(encoding="utf-8", newline="") as stream:
        surface = [
            (float(row["time [s]"]), float(row["temperature [K]"]))
            for row in csv.DictReader(stream)
            if row["probe"] == "surface"
        ]
    return report.manifest, cell, surface


def interpolate(x: float, xs: list[float], ys: list[float]) -> float:
    """Value of a table at ``x``, inside it."""
    for (a, ya), (b, yb) in pairwise(zip(xs, ys, strict=True)):
        if a <= x <= b:
            return ya + (yb - ya) * (x - a) / (b - a)
    raise ValueError(x)


def main() -> None:
    """Run the rates asked for and print the differences."""
    parser = argparse.ArgumentParser(description=str(__doc__).splitlines()[0])
    parser.add_argument("--rates", nargs="+", choices=list(RATES), default=list(RATES))
    parser.add_argument("--model", default="DFN", choices=["SPM", "SPMe", "DFN"])
    parser.add_argument("--parameters", default="ORegan2022", choices=list(CHARGE))
    parser.add_argument("--window", type=float, default=150.0, help="charge of a step, in A*s")
    parser.add_argument(
        "--capacity", type=float, default=1.0, help="factor on the heat capacity, and so on h"
    )
    parser.add_argument("--output", type=Path, default=HERE / "results")
    options = parser.parse_args()

    measured = read()
    found = {name: cooling(rest) for name, rest in measured["1C", "rest"].items()}
    for name, (constant, value) in found.items():
        print(f"{name}: cools in {constant:.0f} s, h = {value:.2f} W/(m^2*K)")
    h = sum(value for _, value in found.values()) / len(found)
    print(f"h = {h:.2f} W/(m^2*K); {options.model} with {options.parameters}")

    for rate in options.rates:
        cells = measured[rate, "discharge"]
        records = list(cells.values())
        start = sum(r.cell[0] for r in records) / len(records)
        chamber = sum(average(r.time, r.chamber) for r in records) / len(records)
        manifest, table, surface = simulate(
            {
                "I": f"{RATES[rate]} A",
                "step": f"{options.window / RATES[rate]:g} s",
                "T_start": f"{start:.2f} degC",
                "T_air": f"{chamber:.2f} degC",
                "h": f"{h * options.capacity:.2f} W/(m^2*K)",
                "rho": f"{2820 * options.capacity:.1f} kg/m^3",
            },
            options.model,
            options.parameters,
            options.output / f"{rate.replace('/', '')}_{options.model}_{options.parameters}",
        )
        entry = manifest["engine"]["co_simulation"]
        time = [row["time [s]"] for row in table]
        voltage = [row["voltage [V]"] for row in table]
        ends = [r.time[-1] for r in records]
        rises = [r.cell[-1] - r.cell[0] for r in records]
        errors = [
            interpolate(t, time, voltage) - v
            for r in records
            for t, v in zip(r.time, r.voltage, strict=True)
            if 0 < t <= time[-1]
        ]
        heats = [heat(r, found[name][0]) for name, r in cells.items()]
        print(f"{rate}, start {start:.2f} degC, chamber {chamber:.2f} degC: model; measured")
        print(f"  end [s]: {time[-1]:.0f}; {', '.join(f'{e:.0f}' for e in ends)}")
        final = surface[-1][1] - surface[0][1]
        print(f"  rise at the end [K]: {final:.2f}; {', '.join(f'{x:.2f}' for x in rises)}")
        common = min(time[-1], *ends)
        for part in (0.25, 0.5, 0.75, 1.0):
            now = part * common
            value = interpolate(now, *map(list, zip(*surface, strict=True))) - surface[0][1]
            others = [
                interpolate(now, [0.0, *r.time], [r.cell[0], *r.cell]) - r.cell[0] for r in records
            ]
            print(f"  rise at {now:.0f} s: {value:.2f}; {', '.join(f'{x:.2f}' for x in others)}")
        print(
            f"  heat [J]: {entry['heat_given_J']:.0f}; about "
            f"{', '.join(f'{q:.0f}' for q in heats)}"
        )
        rms = math.sqrt(sum(e * e for e in errors) / len(errors))
        print(
            f"  voltage, model - measured [mV]: mean {1e3 * sum(errors) / len(errors):.0f}, "
            f"rms {1e3 * rms:.0f}, largest {1e3 * max(errors, key=abs):.0f}"
        )
        print(f"  inside: {entry['cells']['lg_m50']['largest_temperature_difference']}")


if __name__ == "__main__":
    main()

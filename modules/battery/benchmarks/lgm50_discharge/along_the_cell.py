"""Compare the temperature along and around a measured cell with the model (README.md).

    python along_the_cell.py

Prints ``profile.csv`` and runs the example in the conditions of that test. The model is
axisymmetric, so it has no difference around the cell. Needs the FEM engine and PyBaMM.
"""

from __future__ import annotations

import csv
import math
from pathlib import Path

import numpy as np
from compare import AREA, CONDUCTIVITY, EXAMPLE, RADIUS, heat_capacity

HERE = Path(__file__).resolve().parent
OUTPUT = HERE / "results" / "along_the_cell"
CONSTANT = 496.0  # s, of the cooling after the second discharge (heat_balance.py)
FIBRE = 65.4e-3  # m, height with fibre, from the bottom
BANDS = 12


def measured() -> None:
    """Print the spread along the height and the first harmonic around the cell."""
    print("discharge, time [s], part: mean rise [K]; along [K]; top - bottom [K]; around [K], at")
    with (HERE / "profile.csv").open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            along = np.array([float(row[f"height {i + 1} [K]"]) for i in range(BANDS)])
            around = np.array([float(v) for k, v in row.items() if k.startswith("around")])
            angle = 2 * math.pi * (np.arange(len(around)) + 0.5) / len(around)
            wave = 2 * np.mean(around * np.exp(1j * angle))
            top = along[-3:].mean() - along[:3].mean()
            print(
                f"{row['discharge']}, {row['time [s]']}, {row['part']}: {along.mean():.2f}; "
                f"{np.ptp(along):.2f}; {top:+.2f}; {abs(wave):.2f} "
                f"({100 * abs(wave) / along.mean():.0f} %), "
                f"{np.degrees(np.angle(wave)) % 360:.0f} deg"
            )


def modelled() -> None:
    """Run the example as the cell was discharged and print the spread along the height."""
    from omphys.interfaces.api import run

    plain = heat_capacity(25.0) / CONSTANT / AREA
    h = plain / (1 - plain * RADIUS / (4 * CONDUCTIVITY))
    text = EXAMPLE.read_text(encoding="utf-8")
    line = "\n  side: {line: {from: [$R, 0 mm], to: [$R, 70 mm], points: 141}}\n"
    for old, new in (
        ("initial_soc: 0.977", "initial_soc: 0.965"),  # 4.171 V at rest
        ("end: 75 min, step: 30 s", "end: 110 min, step: 60 s"),
        ("  centre: {point: [0 mm, 35 mm]}\n", line.lstrip("\n")),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    path = OUTPUT / "model.yaml"
    path.write_text(text, encoding="utf-8")
    values = {"I": "3.147 A", "T_start": "24.7 degC", "T_air": "25.04 degC"}
    report = run(path, OUTPUT, parameters={**values, "h": f"{h:.2f} W/(m^2*K)"})
    if not report.ok:
        raise SystemExit("\n".join(str(p) for p in report.problems))
    with (OUTPUT / "discharge_heat_probes.csv").open(encoding="utf-8", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["probe"] == "side"]
    time = np.array(sorted({float(r["time [s]"]) for r in rows}))
    height = np.array([float(r["z [m]"]) for r in rows]).reshape(len(time), -1)[0]
    field = np.array([float(r["temperature [K]"]) for r in rows]).reshape(len(time), -1)
    print(f"model, h = {h:.1f} W/(m^2*K): time [s]: mean rise [K]; along [K]")
    points = (np.arange(60) + 0.5) / 60 * FIBRE
    for instant in (900, 1800, 2780, 4170, time[-1]):
        now = [np.interp(instant, time, field[:, i] - field[0, i]) for i in range(len(height))]
        bands = np.interp(points, height, now).reshape(BANDS, -1).mean(axis=1)
        print(f"{instant:.0f}: {bands.mean():.2f}; {np.ptp(bands):.2f}")


if __name__ == "__main__":
    measured()
    modelled()

"""Write ``surface.csv`` and ``profile.csv`` from ``C07_LGM50_data.mat`` (README.md).

    python make_surface.py C07_LGM50_data.mat

``surface.csv`` has the second discharge, the minute before it and the half hour of rest after it:
one row in 20 s, and the first and the last of the discharge. The temperature is the mean over the
fibre; the other values are those of the file.

``profile.csv`` has, at some instants of the two discharges and of the rest after each, the rise of
the temperature since the rest before, in 12 bands of height, from the bottom, and in 12 sectors
around the cell. Each value is the mean of the last 30 s and of the points of the fibre there.
Needs h5py.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

START, END, REST = 19597, 25160, 26960  # s, first and last instants with current, end of the rest
EVERY = 20  # s
DISCHARGES = {1: (1801, 6780), 2: (19597, 25160)}  # s, first and last instants with current
INSTANTS = (900, 1800, 2780, 4170)  # s of the discharge; then its end, and in the rest
AFTER = (300, 600)  # s
TURNS, BANDS, SECTORS = 60, 12, 12


def main(path: str) -> None:
    """Read the file named and write the two tables next to this script."""
    import h5py
    import numpy as np

    with h5py.File(path, "r") as file:
        data = file["data_sync"]
        time, length = data["time_s"][0], data["length_mm"][0]
        current, voltage = data["current_A"][0], data["voltage_V"][0]
        fibre = data["temp"][()]
        wound = float(file["data_fos/end_length"][0, 0] - file["data_fos/start_length"][0, 0])
    surface = np.nanmean(fibre, axis=0)
    since = time - START
    keep = (time >= START - 60) & (time <= REST) & (since % EVERY == 0)
    keep |= (time == END) | (time == END + 1)
    here = Path(__file__).parent
    with (here / "surface.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["time [s]", "current [A]", "voltage [V]", "surface [degC]"])
        for row in zip(since[keep], -current[keep], voltage[keep], surface[keep], strict=True):
            writer.writerow([f"{row[0]:.0f}", *(f"{value:.4f}" for value in row[1:])])

    turn = np.clip(length / (wound / TURNS), 0, TURNS - 1e-6)
    band = (turn * BANDS / TURNS).astype(int)
    sector = (turn % 1 * SECTORS).astype(int)
    with (here / "profile.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        names = [f"height {i + 1} [K]" for i in range(BANDS)]
        names += [f"around {i + 1} [K]" for i in range(SECTORS)]
        writer.writerow(["discharge", "time [s]", "part", *names])
        for number, (first, last) in DISCHARGES.items():
            before = np.nanmean(fibre[:, (time > first - 300) & (time < first)], axis=1)
            for part, instant in [
                *(("discharge", first + s) for s in INSTANTS),
                ("discharge", last),
                *(("rest", last + s) for s in AFTER),
            ]:
                now = fibre[:, (time > instant - 30) & (time <= instant)]
                rise = np.nanmean(now, axis=1) - before
                means = [np.nanmean(rise[band == i]) for i in range(BANDS)]
                means += [np.nanmean(rise[sector == i]) for i in range(SECTORS)]
                writer.writerow([number, instant - first, part, *(f"{m:.3f}" for m in means)])


if __name__ == "__main__":
    main(sys.argv[1])

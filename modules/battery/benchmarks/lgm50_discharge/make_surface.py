"""Write ``surface.csv`` from ``C07_LGM50_data.mat`` of the data set of Zeng et al. (README.md).

    python make_surface.py C07_LGM50_data.mat

It keeps the second discharge, the minute before it and the half hour of rest after it: one row in
20 s, and the first and the last of the discharge. The temperature is the mean over the fibre; the
other values are those of the file. Needs h5py.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

START, END, REST = 19597, 25160, 26960  # s, first and last instants with current, end of the rest
EVERY = 20  # s


def main(path: str) -> None:
    """Read the file named and write the table next to this script."""
    import h5py
    import numpy as np

    with h5py.File(path, "r") as file:
        data = file["data_sync"]
        time = data["time_s"][0]
        current, voltage = data["current_A"][0], data["voltage_V"][0]
        surface = np.nanmean(data["temp"][()], axis=0)
    since = time - START
    keep = (time >= START - 60) & (time <= REST) & (since % EVERY == 0)
    keep |= (time == END) | (time == END + 1)
    target = Path(__file__).with_name("surface.csv")
    with target.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["time [s]", "current [A]", "voltage [V]", "surface [degC]"])
        for row in zip(since[keep], -current[keep], voltage[keep], surface[keep], strict=True):
            writer.writerow([f"{row[0]:.0f}", *(f"{value:.4f}" for value in row[1:])])


if __name__ == "__main__":
    main(sys.argv[1])

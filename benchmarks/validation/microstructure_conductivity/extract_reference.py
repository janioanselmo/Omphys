"""Take the images and the effective conductivities of this case out of DaRUS-5120.

Download ``feature_engineering_thermal_2D.h5`` (60 MB) from https://doi.org/10.18419/DARUS-5120
(CC BY 4.0) and run, with h5py and Pillow installed:

    python extract_reference.py feature_engineering_thermal_2D.h5

It writes ``reference/<name>.png`` (black: matrix, white: inclusions) and
``reference/reference.csv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path

import h5py
import numpy as np
from PIL import Image

MD5 = "4b2bf1962e82599c898a4455c6533ff9"
"""Of the file, as the repository gives it."""

IMAGES = {"rectangles": 0, "circles": 1, "oblique": 21310, "layered": 8027}
"""Rows of ``train_set``: the first image of each class; the largest off-diagonal term; the
largest difference between the two axes (these two for ``contrast_R_100``)."""

CONTRASTS = {
    "contrast_R_5": 0.2,
    "contrast_invR_5": 5.0,
    "contrast_R_100": 0.01,
    "contrast_invR_100": 100.0,
}
"""Conductivity of the inclusions over that of the matrix, in each table (see README.md)."""


def main() -> None:
    """Write the extract."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    path = parser.parse_args().file
    if hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest() != MD5:
        raise SystemExit(f"{path} is not the file of DaRUS-5120, version 1")
    folder = Path(__file__).parent / "reference"
    with (
        h5py.File(path, "r") as data,
        (folder / "reference.csv").open("w", newline="", encoding="utf-8") as out,
    ):
        table = csv.writer(out, lineterminator="\n")
        table.writerow(["image", "row", "k_inclusions/k_matrix", "first", "second", "third"])
        for name, row in IMAGES.items():
            image = data["train_set/image_data"][row]
            if set(np.unique(image)) != {0, 1}:
                raise SystemExit(f"image {row} does not have two phases")
            Image.fromarray(image.astype(bool)).save(folder / f"{name}.png", optimize=True)
            for key, ratio in CONTRASTS.items():
                values = data[f"train_set/effective_heat_conductivity/{key}"][row]
                table.writerow([name, row, ratio, *(f"{v:.8g}" for v in values)])


if __name__ == "__main__":
    main()

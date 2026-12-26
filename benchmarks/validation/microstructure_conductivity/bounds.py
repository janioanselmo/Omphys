"""Bounds of the exact effective conductivity, from the runs of compare.py.

    python bounds.py OUTPUT/comparison.csv

Finite elements that conform to the pixels give a tensor above the exact one. In 2D, the cell with
the inverse conductivities (ratio 1/r in place of r) has the inverse of that tensor turned by
90 degrees, K(r) = K(1/r) / det K(1/r) (Keller, 1964): its run gives one below. The exact tensor
of the pixels lies between the two, whatever the mesh, and so do its diagonal terms.
"""

from __future__ import annotations

import argparse
import csv
import math
from pathlib import Path


def main() -> None:
    """Print the bounds of each run that has its pair in the table."""
    parser = argparse.ArgumentParser(description="Bounds from the pairs of ratios r and 1/r")
    parser.add_argument("table", type=Path)
    with parser.parse_args().table.open(encoding="utf-8") as file:
        rows = list(csv.DictReader(file))
    print("image, every, refine, degree, ratio: term, below, above, width; place of the reference")
    for row in rows:
        for dual in rows:
            same = all(row[k] == dual[k] for k in ("image", "every", "refine", "degree"))
            ratio = float(row["ratio"])
            if not same or not math.isclose(ratio * float(dual["ratio"]), 1.0):
                continue
            xx, yy, xy = (float(dual[k]) for k in ("xx", "yy", "xy"))
            for key, value in (("xx", xx), ("yy", yy)):
                low, high = value / (xx * yy - xy**2), float(row[key])
                place = (float(row[f"{key}_reference"]) - low) / (high - low)
                print(
                    f"{row['image']}, {row['every']}, {row['refine']}, {row['degree']}, "
                    f"{ratio:g}: "
                    f"{key}, {low:.6g}, {high:.6g}, {100 * (high / low - 1):.3f} %; {place:.2f}"
                )


if __name__ == "__main__":
    main()

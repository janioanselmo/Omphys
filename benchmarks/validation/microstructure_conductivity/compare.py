"""Solve the images of this case and compare the effective conductivities with the reference.

    python compare.py OUTPUT [--images rectangles circles] [--ratios 0.2 5] \
        [--every 2] [--refine 2] [--degree 2]

Needs the engine (dolfinx, dolfinx_mpc, VTK) and Pillow. It adds a row per solve to
``OUTPUT/comparison.csv`` and prints it.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
from image_to_mesh import read_image, triangles, write_vtk

HERE = Path(__file__).parent
SIDE = 400.0
"""Side of the cell in model.yaml, in the unit of its mesh file (um)."""
Tensor = tuple[float, float, float]
"""``xx, yy, xy`` over the conductivity of the matrix; x is the column, y the row of a pixel."""


def reference(
    path: Path = HERE / "reference" / "reference.csv",
) -> dict[tuple[str, float], Tensor]:
    """Read the reference as ``xx, yy, xy``.

    Its first index is the row, and its third value is sqrt(2) times the off-diagonal term
    (README.md, "What the data holds").
    """
    with path.open(encoding="utf-8") as file:
        return {
            (row["image"], float(row["k_inclusions/k_matrix"])): (
                float(row["second"]),
                float(row["first"]),
                float(row["third"]) / math.sqrt(2),
            )
            for row in csv.DictReader(file)
        }


def effective(manifest: Mapping[str, Any], conductivity: Mapping[str, float]) -> Tensor:
    """Effective conductivity from the gradients that a run's manifest has for each phase.

    ``conductivity`` gives W/(m K) by region. The mean flux of the cell under a mean gradient of
    1 K/m along j is the column j of the tensor.
    """
    sides = manifest["geometry"]["boundaries"]
    area = sides["left"]["length_m"] * sides["bottom"]["length_m"]
    mean = dict.fromkeys(("xx", "yx", "xy", "yy"), 0.0)
    for entry in manifest["region_quantities"]:
        if entry["region"] is not None:
            mean[entry["name"]] += conductivity[entry["region"]] * entry["value"] / area
    if not math.isclose(mean["xy"], mean["yx"], rel_tol=1e-3, abs_tol=1e-6):
        raise ValueError(f"the tensor is not symmetric: {mean}")
    return mean["xx"], mean["yy"], (mean["xy"] + mean["yx"]) / 2


def solve(
    name: str,
    image: npt.NDArray[np.integer],
    folder: Path,
    ratio: float,
    *,
    refine: int = 1,
    degree: int = 1,
) -> dict[str, Any]:
    """Mesh a square image as the cell of 400 um of model.yaml, run it and return the manifest."""
    from mpi4py import MPI

    from omphys.interfaces.api import run

    comm = MPI.COMM_WORLD
    name = f"{name}_{len(image)}_{refine}_{degree}"
    model = folder / f"{name}.yaml"
    if comm.rank == 0:
        folder.mkdir(parents=True, exist_ok=True)
        points, cells, phase = triangles(image, refine)
        write_vtk(folder / f"{name}.vtk", points * SIDE / len(image), cells, phase)
        text = (HERE / "model.yaml").read_text(encoding="utf-8")
        text = text.replace("mesh: microstructure.vtk", f"mesh: {name}.vtk")
        text = re.sub(r"degree: \d", f"degree: {degree}", text)
        model.write_text(text, encoding="utf-8")
    comm.barrier()
    out = folder / f"{name}_{ratio:g}"
    report = run(model, out, parameters={"k_inclusions": f"{ratio!r} W/(m*K)"})
    if not report.ok:
        raise RuntimeError("; ".join(str(p) for p in report.problems))
    comm.barrier()
    manifest: dict[str, Any] = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    return manifest


def sampled(name: str, every: int = 1) -> npt.NDArray[np.uint8]:
    """One of the images, with one pixel of each ``every`` in both directions."""
    image = read_image(HERE / "reference" / f"{name}.png")
    return image[every // 2 :: every, every // 2 :: every]


def differences(found: Tensor, expected: Tensor) -> Tensor:
    """Differences in %, of ``xy`` relative to the mean of the diagonal, since it may be zero."""
    size = (expected[0] + expected[1]) / 2
    return (
        100 * (found[0] / expected[0] - 1),
        100 * (found[1] / expected[1] - 1),
        100 * (found[2] - expected[2]) / size,
    )


def row_of(name: str, ratio: float, setting: Mapping[str, int], found: Tensor) -> dict[str, Any]:
    """One line of the comparison: the values, the reference and the differences."""
    expected = reference()[name, ratio]
    row: dict[str, Any] = {"image": name, "ratio": ratio, **setting}
    for key, value, known in zip(("xx", "yy", "xy"), found, expected, strict=True):
        row[key] = f"{value:.6g}"
        row[f"{key}_reference"] = f"{known:.6g}"
    for key, value in zip(("xx", "yy", "xy"), differences(found, expected), strict=True):
        row[f"{key}_difference_%"] = f"{value:+.3f}"
    return row


def main() -> None:
    """Run the images and ratios asked for."""
    known = reference()
    parser = argparse.ArgumentParser(description="Effective conductivities against DaRUS-5120")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--images", nargs="+", default=list(dict.fromkeys(n for n, _ in known)))
    parser.add_argument("--ratios", nargs="+", type=float, default=[0.2, 5.0, 0.01, 100.0])
    parser.add_argument("--refine", type=int, default=1, help="squares per side of a pixel")
    parser.add_argument("--degree", type=int, default=1)
    parser.add_argument("--every", type=int, default=1, help="take one pixel of each EVERY")
    options = parser.parse_args()
    setting = {key: getattr(options, key) for key in ("every", "refine", "degree")}
    table = options.folder / "comparison.csv"
    for name in options.images:
        for ratio in options.ratios:
            manifest = solve(
                name,
                sampled(name, options.every),
                options.folder,
                ratio,
                refine=options.refine,
                degree=options.degree,
            )
            found = effective(manifest, {"matrix": 1.0, "inclusions": ratio})
            row = row_of(name, ratio, setting, found)
            new = not table.exists()
            with table.open("a", newline="", encoding="utf-8") as file:
                writer = csv.DictWriter(file, list(row), lineterminator="\n")
                if new:
                    writer.writeheader()
                writer.writerow(row)
            print(row, flush=True)


if __name__ == "__main__":
    main()

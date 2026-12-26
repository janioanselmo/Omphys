"""Two laminates with a known effective conductivity, through the same way as the images.

    python laminates.py OUTPUT

- **straight**: layers along y, on the edges of the pixels. Exactly, the harmonic mean of the
  two conductivities across the layers and the arithmetic mean along them.
- **diagonal**: the same layers at 45 degrees, so that the pixels make steps along each interface.
  Exactly, (h + a)/2 on the diagonal of the tensor and (h - a)/2 outside it. The error is that of
  the steps and of the mesh; it shrinks as the image has more pixels per layer.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import numpy.typing as npt
from compare import Tensor, differences, effective, solve

RATIO = 5.0


def laminate(kind: str, pixels: int) -> npt.NDArray[np.uint8]:
    """Image of ``pixels`` x ``pixels`` with one layer of each phase per period."""
    y, x = np.mgrid[0:pixels, 0:pixels]
    across = x + y if kind == "diagonal" else x
    return ((across % pixels) < pixels // 2).astype(np.uint8)


def exact(kind: str, ratio: float) -> Tensor:
    """Effective conductivity over that of the matrix, for equal shares of the phases."""
    harmonic, arithmetic = 2 / (1 + 1 / ratio), (1 + ratio) / 2
    if kind == "straight":
        return harmonic, arithmetic, 0.0
    middle = (harmonic + arithmetic) / 2
    return middle, middle, (harmonic - arithmetic) / 2


def main() -> None:
    """Run every laminate and print the errors."""
    parser = argparse.ArgumentParser(description="Laminates against their exact conductivity")
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    cases = [("straight", 16, 1, 1), *(("diagonal", n, 1, 1) for n in (16, 32, 64, 128))]
    cases += [("diagonal", n, 4, 1) for n in (16, 32)] + [("diagonal", 16, 4, 2)]
    print("kind, pixels, refine, degree: xx, yy, xy; differences in %")
    for kind, pixels, refine, degree in cases:
        image = laminate(kind, pixels)
        manifest = solve(kind, image, folder, RATIO, refine=refine, degree=degree)
        found = effective(manifest, {"matrix": 1.0, "inclusions": RATIO})
        error = differences(found, exact(kind, RATIO))
        print(
            f"{kind}, {pixels}, {refine}, {degree}: "
            + ", ".join(f"{v:.6f}" for v in found)
            + "; "
            + ", ".join(f"{e:+.2e}" for e in error),
            flush=True,
        )


if __name__ == "__main__":
    main()

"""Compare Omphys and FESTIM on the manufactured solution (ADR 0054); NumPy and SciPy.

Reads ``results_festim.json`` (``solve_festim.py``) and ``results_omphys.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment)::

    uv run --group reference python benchmarks/validation/\
hydrogen_thermal_diffusivity_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
FESTIM = HERE / "results_festim.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
CELLS = (25, 50, 100)
PUBLISHED = {100: 8.33e-5}
"""L2 error printed by the page of the FESTIM V&V book (read 2026-12-23), by squares per side."""


def projection_error(cells: int) -> float:
    """L2 distance (mol/m^2) between c = 1 + 2 x^2 + 3 y^2 and its P1 projection.

    The book measures ``||c_h - P c||``, with P the L2 projection onto the P1 space of the
    mesh. As c_h is in that space, ``||c_h - P c||^2 = ||c_h - c||^2 - ||c - P c||^2``.
    """
    from scipy.sparse import csc_matrix
    from scipy.sparse.linalg import spsolve

    side = np.linspace(0, 1, cells + 1)
    x, y = (grid.ravel() for grid in np.meshgrid(side, side))
    row, column = np.divmod(np.arange(cells**2), cells)
    a = row * (cells + 1) + column
    b, c, d = a + 1, a + cells + 2, a + cells + 1
    triangles = np.vstack([np.c_[a, b, c], np.c_[a, c, d]])
    nodes, weights = np.polynomial.legendre.leggauss(4)  # exact here, on the collapsed square
    u, v = (grid.ravel() for grid in np.meshgrid((nodes + 1) / 2, (nodes + 1) / 2))
    w = np.outer(weights, weights).ravel() / 4 * (1 - u) / cells**2
    shape = np.c_[1 - u - v * (1 - u), u, v * (1 - u)]
    exact = 1 + 2 * (x[triangles] @ shape.T) ** 2 + 3 * (y[triangles] @ shape.T) ** 2
    local = (shape.T * w) @ shape
    mass = csc_matrix(
        (
            np.tile(local.ravel(), len(triangles)),
            (np.repeat(triangles, 3, axis=1).ravel(), np.tile(triangles, (1, 3)).ravel()),
        )
    )
    load = np.bincount(triangles.ravel(), ((exact * w) @ shape).ravel())
    projected = spsolve(mass, load)
    return math.sqrt(float((((projected[triangles] @ shape.T) - exact) ** 2 @ w).sum()))


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    data: dict[str, Any] = {"code": "Omphys", "runs": {}}
    for cells in CELLS:
        path = HERE.parent / "results" / f"n{cells}" / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        [squared] = [
            item["value"]
            for item in manifest["region_quantities"]
            if item["name"] == "squared_error" and item["region"] == "square"
        ]
        error, projection = math.sqrt(squared), projection_error(cells)
        data["runs"][f"n{cells}"] = {
            "error": error,
            "error_book_measure": math.sqrt(squared - projection**2),
        }
    data["versions"] = {"omphys": "main of 2026-12-23 (dolfinx 0.11.0, WSL2)"}
    return data


def comparison(festim: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    tables = []
    for key, title in (
        ("error_book_measure", "The book's measure: distance to the P1 projection of c"),
        ("error", "Distance to c itself"),
    ):
        rows, previous = [], None
        for cells in CELLS:
            ours, theirs = (data["runs"][f"n{cells}"][key] for data in (omphys, festim))
            rate = "" if previous is None else f"{math.log2(previous / ours):.3f}"
            row = [f"{cells} x {cells}", f"{ours:.6e}", f"{theirs:.6e}"]
            row += [f"{tools.relative(ours, theirs):+.1e}", rate]
            if key == "error_book_measure":
                row.append(f"{PUBLISHED[cells]:.2e}" if cells in PUBLISHED else "")
            rows.append(row)
            previous = ours
        header = ["Squares", "Omphys", "FESTIM (run here)", "Omphys - FESTIM", "Omphys rate"]
        if key == "error_book_measure":
            header.append("FESTIM, printed in the book")
        tables.append(f"## {title}\n\n{tools.table(header, rows)}")
    stack = ", ".join(f"{k} {v}" for k, v in festim["versions"].items())
    body = "\n\n".join(tables)
    return f"""# Arrhenius diffusivity in a temperature gradient: Omphys and FESTIM (ADR 0054)

Written by `reference_open/compare.py` from `results_festim.json` (computed by {stack}) and
`results_omphys.json` ({omphys["versions"]["omphys"]}). L2 errors against the manufactured
solution c = 1 + 2 x² + 3 y², P1, on the same meshes in both codes.

{body}
"""


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    if parser.parse_args(argv).from_runs:
        tools.write_json(OMPHYS, omphys_from_runs())
    text = comparison(tools.read_json(FESTIM), tools.read_json(OMPHYS))
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()

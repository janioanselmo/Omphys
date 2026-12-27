"""Rates and efficiency of the adaptive mesh (ADR 0062), against uniform refinement.

Run it with the FEM engine::

    python benchmarks/verification/adaptive_mesh/run_study.py             # every case
    python benchmarks/verification/adaptive_mesh/run_study.py corner-1    # one, P1

It prints one row of the ADR's table per case, with adaptive (``marking: 0.5``) and
uniform (``marking: 1``) meshes.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from adaptive_cases import solve
from curved_cases import solve_curved
from elastic_cases import solve_elastic

CASES = {  # case, physics, degree, largest number of cells
    "corner-1": ("corner", "heat", 1, 12000),
    "corner-2": ("corner", "heat", 2, 5000),
    "corner-3": ("corner", "heat", 3, 2500),
    "quadrants-1": ("quadrants", "heat", 1, 8000),
    "quadrants-2": ("quadrants", "heat", 2, 4000),
    "smooth-1": ("smooth", "heat", 1, 12000),
    "smooth-2": ("smooth", "heat", 2, 5000),
    "edge-1": ("edge", "heat", 1, 25000),
    "edge-2": ("edge", "heat", 2, 9000),
    "filled-1": ("filled", "heat", 1, 12000),
    "filled-2": ("filled", "heat", 2, 3000),
    "cut-1": ("cut", "heat", 1, 12000),
    "cut-2": ("cut", "heat", 2, 3000),
    "filled-edge-1": ("filled-edge", "heat", 1, 20000),
    "elastic-corner-1": ("corner", "elastic", 1, 6000),
    "elastic-corner-2": ("corner", "elastic", 2, 1500),
    "elastic-filled-1": ("filled", "elastic", 1, 6000),
    "elastic-smooth-1": ("smooth", "elastic", 1, 6000),
    "elastic-smooth-2": ("smooth", "elastic", 2, 1500),
    "elastic-column-1": ("column", "elastic", 1, 6000),
    "elastic-tube-1": ("tube", "elastic", 1, 6000),
    "elastic-tube-2": ("tube", "elastic", 2, 1500),
    "elastic-smooth-3d-1": ("smooth-3d", "elastic", 1, 12000),
    "elastic-corner-3d-1": ("corner-3d", "elastic", 1, 12000),
    "elastic-corner-3d-2": ("corner-3d", "elastic", 2, 3000),
    "ring-1": ("ring", "curved", 1, 12000),
    "ring-2": ("ring", "curved", 2, 5000),
    "layers-1": ("layers", "curved", 1, 12000),
    "layers-2": ("layers", "curved", 2, 5000),
    "pipe-1": ("pipe", "curved", 1, 60000),
    "pipe-2": ("pipe", "curved", 2, 15000),
    "shell-1": ("shell", "curved", 1, 60000),
    "shell-2": ("shell", "curved", 2, 15000),
}


def main(chosen: list[str]) -> None:
    """Run the chosen cases (every one by default) and print their rows."""
    print("| Case | Marking | Meshes | N | Error | Rate | Efficiency | SICN, gamma (min) |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name in chosen or CASES:
        case, physics, degree, cells = CASES[name]
        for marking in (0.5, 1.0):
            with tempfile.TemporaryDirectory() as folder:

                def write(stem: str, text: str, folder: str = folder) -> Path:
                    path = Path(folder) / f"{stem}.yaml"
                    path.write_text(text, encoding="utf-8")
                    return path

                settings = (
                    f"target_energy_error: 1e-4, max_cells: {cells}, max_rounds: 40, "
                    f"marking: {marking}"
                )
                results = Path(folder) / "results"
                if physics == "elastic":
                    rounds, manifest = solve_elastic(write, results, case, degree, 0.5, settings)
                elif physics == "curved":
                    size = 0.4 if case in ("pipe", "shell") else 0.5
                    rounds, manifest, _ = solve_curved(
                        write, results, case, degree, size, settings
                    )
                else:
                    rounds, manifest = solve(write, results, case, physics, degree, 0.5, settings)
            quality = manifest["mesh"]["quality"]
            print(
                f"| {name} | {marking} | {len(rounds.errors)} | {rounds.unknowns[-1]} "
                f"| {rounds.errors[-1]:.3e} | {rounds.rate:.2f} "
                f"| {min(rounds.efficiency):.2f} to {max(rounds.efficiency):.2f} "
                f"| {quality['sicn']['min']:.2f}, {quality['gamma']['min']:.2f} |",
                flush=True,
            )


if __name__ == "__main__":
    main(sys.argv[1:])

"""Rates and efficiency of the adaptive mesh (ADR 0062), against uniform refinement.

Run it with the FEM engine::

    python benchmarks/verification/adaptive_mesh/run_study.py             # every case
    python benchmarks/verification/adaptive_mesh/run_study.py corner-1    # one, P1

It prints one row of the README's table per case, with adaptive (``marking: 0.5``) and
uniform (``marking: 1``) meshes.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from adaptive_cases import solve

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
                rounds, manifest = solve(
                    write, Path(folder) / "results", case, physics, degree, 0.5, settings
                )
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

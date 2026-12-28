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
from typing import Any

from adaptive_cases import Rounds, solve
from chain_cases import Chain, solve_chain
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
    "ring-2-followed": ("ring", "curved cells", 2, 5000),
    "layers-2-followed": ("layers", "curved cells", 2, 5000),
    "pipe-2-followed": ("pipe", "curved cells", 2, 15000),
    "shell-2-followed": ("shell", "curved cells", 2, 15000),
    "decay-1": ("decay", "bioheat", 1, 12000),
    "filled-decay-1": ("filled-decay", "bioheat", 1, 12000),
    "filled-decay-2": ("filled-decay", "bioheat", 2, 3000),
}
CHAINS: dict[str, tuple[Chain, int] | tuple[Chain, int, float]] = {
    # several physics, largest number of cells and, if not 0.5 m, size of the first mesh
    "joule-1": (Chain("corner"), 12000),
    "joule-2": (Chain("corner", (2, 2)), 3000),
    "joule-parts-1": (Chain("parts"), 12000),
    "expansion-1": (Chain("smooth", (1, 1, 1)), 6000),
    "expansion-2": (Chain("smooth", (2, 2, 2)), 2500),
    "both-ways-1": (Chain("corner", both_ways=True), 6000),
    "both-ways-2": (Chain("corner", (2, 2), both_ways=True), 2500),
    "richer-heat-2": (Chain("smooth", (1, 2)), 5000),
    "richer-heat-3": (Chain("smooth", (1, 3)), 5000),
    "richer-heat-corner-2": (Chain("corner", (1, 2)), 5000),
    "richer-solid-2": (Chain("smooth", (1, 1, 2)), 5000),
    "axis-1": (Chain("axis", (1, 1, 1)), 6000),
    "axis-2": (Chain("axis", (2, 2, 2)), 2500),
    "axis-both-ways-1": (Chain("axis", both_ways=True), 6000),
    "point-1": (Chain("point", (1, 1, 1)), 100000),
    "point-2": (Chain("point", (2, 2, 2)), 20000),
    "point-both-ways-1": (Chain("point", both_ways=True), 60000),
    "joule-edge-1": (Chain("edge"), 100000),
    "joule-edge-2": (Chain("edge", (2, 2)), 25000),
    **{
        f"runaway-{fraction}-1": (
            Chain("runaway", strategy="monolithic", fraction=fraction),
            cells,
            size,
        )
        for fraction, cells, size in (
            (0.5, 9000, 0.1),
            (0.8, 9000, 0.1),
            (0.9, 9000, 0.1),
            (0.95, 40000, 0.05),
        )
    },
    "runaway-0.9-2": (Chain("runaway", (2, 2), strategy="monolithic", fraction=0.9), 3000, 0.1),
}


def main(chosen: list[str]) -> None:
    """Run the chosen cases (every one by default) and print their rows."""
    print("| Case | Marking | Meshes | N | Error | Rate | Efficiency | SICN, gamma (min) |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for name in chosen or [*CASES, *CHAINS]:
        for marking in (0.5, 1.0):
            with tempfile.TemporaryDirectory() as folder:

                def write(stem: str, text: str, folder: str = folder) -> Path:
                    path = Path(folder) / f"{stem}.yaml"
                    path.write_text(text, encoding="utf-8")
                    return path

                limits = "target_energy_error: 1e-4, max_rounds: 40"
                results = Path(folder) / "results"
                if name in CHAINS:
                    chain, cells, *first = CHAINS[name]
                    settings = f"{limits}, max_cells: {cells}, marking: {marking}"
                    size = first[0] if first else 0.5
                    each, manifest = solve_chain(write, results, chain, size, settings)
                    for label, found in each.items():
                        show(f"{name}, {label}", marking, found, manifest)
                    continue
                case, physics, degree, cells = CASES[name]
                settings = f"{limits}, max_cells: {cells}, marking: {marking}"
                if physics == "elastic":
                    rounds, manifest = solve_elastic(write, results, case, degree, 0.5, settings)
                elif physics.startswith("curved"):
                    size = 0.4 if case in ("pipe", "shell") else 0.5
                    rounds, manifest, _ = solve_curved(
                        write,
                        results,
                        case,
                        degree,
                        size,
                        settings,
                        order=2 if physics == "curved cells" else 1,
                    )
                else:
                    rounds, manifest = solve(write, results, case, physics, degree, 0.5, settings)
            show(name, marking, rounds, manifest)


def show(name: str, marking: float, rounds: Rounds, manifest: dict[str, Any]) -> None:
    """Print the row of a case, or of one physics of a case."""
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

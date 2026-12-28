"""What ``mesh.optimize`` does for ``mesh.adaptive`` in 3D: unknowns and time to a target.

Run by hand: ``python run_optimize.py [case ...]``. Each case runs without it and with it, to
the same estimated error; the table goes to ADR 0062. The meshes are few, so their last true
errors differ: the unknowns "for the same error" are those at the larger of the two, on the line
between the meshes of each run in logarithms.
"""

from __future__ import annotations

import math
import sys
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np
from adaptive_cases import Rounds, solve
from curved_cases import solve_curved
from elastic_cases import solve_elastic

CASES = {  # exact solution, physics, degree, size of the first mesh (m), target
    "shell-1": ("shell", "curved", 1, 0.4, 0.08),
    "shell-2-followed": ("shell", "curved cells", 2, 0.4, 0.015),
    "pipe-1": ("pipe", "curved", 1, 0.4, 0.05),
    "pipe-2-followed": ("pipe", "curved cells", 2, 0.4, 0.007),
    "edge-1": ("edge", "heat", 1, 0.5, 0.04),
    "edge-2": ("edge", "heat", 2, 0.5, 0.02),
    "filled-edge-1": ("filled-edge", "heat", 1, 0.5, 0.04),
    "elastic-corner-3d-1": ("corner-3d", "elastic", 1, 0.5, 0.12),
}


def main(chosen: list[str]) -> None:
    """Run the chosen cases (every one by default) and print their rows."""
    columns = "Case, Optimised, Unknowns, True error, Unknowns for the same error, Efficiency"
    print(f"| {' | '.join(columns.split(', '))} | SICN (min) | Time, s | Optimising, s |")
    print("|" + " --- |" * 9)
    for name in chosen or CASES:
        measured(name, wanted=False)  # compiles the forms, for the times
        runs = [measured(name, wanted=wanted) for wanted in (False, True)]
        same = max(run[0].errors[-1] for run in runs)
        for wanted, (rounds, manifest, total, spent) in zip(("no", "yes"), runs, strict=True):
            unknowns = math.exp(
                np.interp(-math.log(same), -np.log(rounds.errors), np.log(rounds.unknowns))
            )
            print(
                f"| {name} | {wanted} | {rounds.unknowns[-1]} | {rounds.errors[-1]:.3e} "
                f"| {unknowns:.0f} | {rounds.efficiency[-1]:.2f} "
                f"| {manifest['mesh']['quality']['sicn']['min']:.2f} "
                f"| {total:.1f} | {spent:.1f} |",
                flush=True,
            )


def measured(name: str, *, wanted: bool) -> tuple[Rounds, dict[str, Any], float, float]:
    """Run a case; return its rounds, its manifest, the time and that of the optimiser (s)."""
    from omphys.infrastructure.fenicsx import adaptive

    case, physics, degree, size, target = CASES[name]
    settings = f"target_energy_error: {target}, max_cells: 1000000, marking: 0.5"
    real, spent = adaptive.optimize_refined, 0.0

    def timed(*args: Any) -> Any:
        nonlocal spent
        start = time.perf_counter()
        found = real(*args)
        spent += time.perf_counter() - start
        return found

    with (
        tempfile.TemporaryDirectory() as folder,
        mock.patch.object(adaptive, "optimize_refined", timed),
    ):

        def write(stem: str, text: str) -> Path:
            path = Path(folder) / f"{stem}.yaml"
            option = "mesh: {optimize: true, " if wanted else "mesh: {"
            path.write_text(text.replace("mesh: {", option), encoding="utf-8")
            return path

        output = Path(folder) / "results"
        start = time.perf_counter()
        if physics == "elastic":
            rounds, manifest = solve_elastic(write, output, case, degree, size, settings)
        elif physics == "heat":
            rounds, manifest = solve(write, output, case, physics, degree, size, settings)
        else:
            order = 2 if physics == "curved cells" else 1
            rounds, manifest, _ = solve_curved(
                write, output, case, degree, size, settings, order=order
            )
        return rounds, manifest, time.perf_counter() - start, spent


if __name__ == "__main__":
    main(sys.argv[1:])

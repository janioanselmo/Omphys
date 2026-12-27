"""One adaptive mesh for a transient step (ADR 0071): its estimate, and its cost.

Run it with the FEM engine::

    python benchmarks/verification/adaptive_mesh/run_transient.py estimate   # shorter steps
    python benchmarks/verification/adaptive_mesh/run_transient.py cost       # adaptive or uniform
    python benchmarks/verification/adaptive_mesh/run_transient.py cost layer-1

The cost is in unknowns times time steps, summed over all the meshes of the adaptive run.
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

from transient_cases import TransientRounds, model_text, solve_transient

ESTIMATE = {  # degree, size of the first mesh, marking
    "linear": ((1, 0.125, 1.0), (2, 0.25, 1.0)),
    "nonlinear": ((1, 0.125, 1.0),),
    "advected": ((1, 0.125, 1.0),),
    "corner": ((1, 0.25, 1.0),),
    "layer": ((1, 0.0625, 0.9),),
    "still": ((1, 0.0625, 0.9),),
}
SPANS = ((0.1, 0.02), (0.1, 1e-3), (0.02, 1e-4), (0.002, 1e-5))
COST = {  # size of the first mesh, time steps, largest number of cells, uniform sizes
    "layer-1": (0.125, 100, 12000, (0.0625, 0.03125, 0.015625, 0.0078125)),
    "layer-2": (0.125, 100, 4000, (0.125, 0.0625, 0.03125, 0.015625)),
    "still-1": (0.125, 100, 12000, (0.0625, 0.03125, 0.015625, 0.0078125)),
    "still-2": (0.125, 100, 4000, (0.125, 0.0625, 0.03125, 0.015625)),
    "corner-1": (0.25, 50, 8000, (0.125, 0.0625, 0.03125, 0.015625)),
    "corner-2": (0.25, 50, 3000, (0.25, 0.125, 0.0625, 0.03125)),
    "moving-1": (0.125, 100, 12000, (0.0625, 0.03125, 0.015625, 0.0078125)),
    "moving-2": (0.125, 100, 6000, (0.125, 0.0625, 0.03125, 0.015625)),
}


def solve(case: str, step: str, degree: int, size: float, settings: str) -> TransientRounds:
    """Run a case in a folder of its own."""
    with tempfile.TemporaryDirectory() as folder:

        def write(stem: str, text: str) -> Path:
            path = Path(folder) / f"{stem}.yaml"
            path.write_text(text, encoding="utf-8")
            return path

        text = model_text(case, step, degree, size, settings)
        return solve_transient(write, Path(folder) / "results", case, text)[0]


def estimate(chosen: list[str]) -> None:
    """Print the estimated over the true error as the time step gets shorter."""
    print("| Case | Scheme | Step (s) | N | Efficiency | Relative estimate |")
    print("| --- | --- | --- | --- | --- | --- |")
    for case in chosen or ESTIMATE:
        for degree, size, marking in ESTIMATE[case]:
            for scheme in ("backward_euler", "crank_nicolson"):
                for end, step in SPANS:
                    r = solve(
                        case,
                        f"scheme: {scheme}, span: {{end: {end} s, step: {step} s}}",
                        degree,
                        size,
                        f"target_energy_error: 1e-6, max_rounds: 2, marking: {marking}",
                    )
                    efficiency = " / ".join(f"{e:.2f}" for e in r.efficiency)
                    relative = " / ".join(
                        f"{e / n:.3f}" for e, n in zip(r.estimates, r.norms, strict=True)
                    )
                    print(
                        f"| {case}, P{degree} | {scheme} | {step:g} | {r.unknowns} "
                        f"| {efficiency} | {relative} |",
                        flush=True,
                    )


def cost(chosen: list[str]) -> None:
    """Print the error against the unknowns and the work, adaptive and uniform."""
    print("| Case | Mesh | N | Error | N times steps, all meshes | Run (s) |")
    print("| --- | --- | --- | --- | --- | --- |")
    for name in chosen or COST:
        case, degree = name.split("-")
        first, steps, cells, sizes = COST[name]
        step = f"scheme: crank_nicolson, span: {{end: 1 s, step: {1 / steps!r} s}}"
        runs = [("adaptive", first, f"target_energy_error: 1e-6, max_cells: {cells}")]
        runs += [
            (f"uniform, {h:g} m", h, "target_energy_error: 0.999, max_rounds: 1") for h in sizes
        ]
        for label, size, settings in runs:
            started = time.perf_counter()
            r = solve(case, step, int(degree), size, settings)
            elapsed = time.perf_counter() - started
            if label != "adaptive":  # only the mesh asked for
                r = TransientRounds(*(values[:1] for values in vars(r).values()))
            work = 0
            for n, taken, error, norm in zip(r.unknowns, r.steps, r.errors, r.norms, strict=True):
                work += n * taken
                print(f"| {name} | {label} | {n} | {error / norm:.4f} | {work} | |")
            print(f"| {name} | {label} | | | | {elapsed:.0f} |", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["cost"]:
        cost(sys.argv[2:])
    else:
        estimate(sys.argv[2:])

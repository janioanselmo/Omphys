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
from typing import Any

from chain_cases import Chain, solve_chain_in_time
from transient_cases import TransientRounds, model_text, solve_field, solve_solid, solve_transient

ESTIMATE = {  # degree, size of the first mesh, marking
    "linear": ((1, 0.125, 1.0), (2, 0.25, 1.0)),
    "nonlinear": ((1, 0.125, 1.0),),
    "advected": ((1, 0.125, 1.0),),
    "corner": ((1, 0.25, 1.0),),
    "layer": ((1, 0.0625, 0.9),),
    "still": ((1, 0.0625, 0.9),),
    "radiating": ((1, 0.25, 1.0),),
    "axisymmetric": ((1, 0.25, 1.0),),
    "ring": ((1, 0.25, 1.0),),
    "filled heat": ((1, 0.25, 1.0),),
    "quadrants species": ((1, 0.25, 1.0),),
    "decay species": ((1, 0.25, 1.0),),
    "decay bioheat": ((1, 0.25, 1.0),),
    "filled-decay bioheat": ((1, 0.25, 1.0),),
    "quadrants pde": ((1, 0.25, 1.0),),
    "quadrants pde-quasi-static": ((1, 0.25, 1.0),),
    "quadrants currents": ((1, 0.25, 1.0),),
    "quadrants electrostatics": ((1, 0.25, 1.0),),
    "smooth solid": ((1, 0.25, 1.0),),
    "tube solid": ((1, 0.25, 1.0),),
    "joule": ((1, 0.25, 1.0),),
    "both-ways": ((1, 0.25, 1.0),),
    "expansion": ((1, 0.25, 1.0),),
}
"""Of heat transfer; with a second word, the physics; and those of :data:`CHAINS`."""

CHAINS = {
    "joule": {"case": "corner", "degrees": (1, 1)},
    "both-ways": {"case": "corner", "degrees": (1, 1), "both_ways": True},
    "expansion": {"case": "smooth", "degrees": (1, 1, 1)},
}
"""Joule heating one way and both ways, and with thermal expansion."""

SPANS = ((0.1, 0.02), (0.1, 1e-3), (0.02, 1e-4), (0.002, 1e-5))
COST = {  # size of the first mesh, time steps, largest number of cells, uniform sizes
    "layer-1": (0.125, 100, 12000, (0.0625, 0.03125, 0.015625, 0.0078125)),
    "layer-2": (0.125, 100, 4000, (0.125, 0.0625, 0.03125, 0.015625)),
    "still-1": (0.125, 100, 12000, (0.0625, 0.03125, 0.015625, 0.0078125)),
    "still-2": (0.125, 100, 4000, (0.125, 0.0625, 0.03125, 0.015625)),
    "corner-1": (0.25, 50, 8000, (0.125, 0.0625, 0.03125, 0.015625)),
    "corner-2": (0.25, 50, 3000, (0.25, 0.125, 0.0625, 0.03125)),
    "joule-1": (0.25, 50, 8000, (0.125, 0.0625, 0.03125, 0.015625)),
    "joule-2": (0.25, 50, 3000, (0.25, 0.125, 0.0625, 0.03125)),
    "both-ways-1": (0.25, 20, 3000, (0.125, 0.0625, 0.03125)),
    "moving-1": (0.125, 100, 12000, (0.0625, 0.03125, 0.015625, 0.0078125)),
    "moving-2": (0.125, 100, 6000, (0.125, 0.0625, 0.03125, 0.015625)),
}


def solve(
    case: str, scheme: str, span: str, degree: int, size: float, settings: str
) -> dict[str, TransientRounds]:
    """Run a case in a folder of its own; return the rounds of each physics."""
    step = f"scheme: {scheme}, span: {{{span}}}"
    with tempfile.TemporaryDirectory() as folder:

        def write(stem: str, text: str) -> Path:
            path = Path(folder) / f"{stem}.yaml"
            path.write_text(text, encoding="utf-8")
            return path

        output = Path(folder) / "results"
        if case in CHAINS:
            of: dict[str, Any] = {**CHAINS[case], "timed": step.replace(", span", "\nspan")}
            of["degrees"] = (degree,) * len(of["degrees"])
            return solve_chain_in_time(write, output, Chain(**of), size, settings)[0]
        name, _, physics = case.partition(" ")
        if physics == "solid":
            found = solve_solid(write, output, name, step, degree, size, settings)[0]
        elif physics:
            found = solve_field(write, output, name, physics, step, degree, size, settings)[0]
        else:
            text = model_text(case, step, degree, size, settings)
            found = solve_transient(write, output, case, text)[0]
        return {physics or "heat": found}


def estimate(chosen: list[str]) -> None:
    """Print the estimated over the true error as the time step gets shorter."""
    print("| Case | Scheme | Step (s) | N | Efficiency | Relative estimate |")
    print("| --- | --- | --- | --- | --- | --- |")
    for case in chosen or ESTIMATE:
        for degree, size, marking in ESTIMATE[case]:
            for scheme in ("backward_euler", "crank_nicolson"):
                for end, step in SPANS:
                    found = solve(
                        case,
                        scheme,
                        f"end: {end} s, step: {step} s",
                        degree,
                        size,
                        f"target_energy_error: 1e-6, max_rounds: 2, marking: {marking}",
                    )
                    for physics, r in found.items():
                        efficiency = " / ".join(f"{e:.2f}" for e in r.efficiency)
                        relative = " / ".join(
                            f"{e / n:.3f}" for e, n in zip(r.estimates, r.norms, strict=True)
                        )
                        print(
                            f"| {case}, {physics}, P{degree} | {scheme} | {step:g} "
                            f"| {r.unknowns} | {efficiency} | {relative} |",
                            flush=True,
                        )


def cost(chosen: list[str]) -> None:
    """Print the error against the unknowns and the work, adaptive and uniform.

    With several physics, the largest of their relative errors and all of their unknowns.
    """
    print("| Case | Mesh | N | Error | N times steps, all meshes | Run (s) |")
    print("| --- | --- | --- | --- | --- | --- |")
    for name in chosen or COST:
        case, _, degree = name.rpartition("-")
        first, steps, cells, sizes = COST[name]
        span = f"end: 1 s, step: {1 / steps!r} s"
        runs = [("adaptive", first, f"target_energy_error: 1e-6, max_cells: {cells}")]
        runs += [
            (f"uniform, {h:g} m", h, "target_energy_error: 0.999, max_rounds: 1") for h in sizes
        ]
        for label, size, settings in runs:
            started = time.perf_counter()
            found = solve(case, "crank_nicolson", span, int(degree), size, settings).values()
            elapsed = time.perf_counter() - started
            unknowns = [sum(each) for each in zip(*(r.unknowns for r in found), strict=True)]
            errors = [
                max(each)
                for each in zip(
                    *([e / n for e, n in zip(r.errors, r.norms, strict=True)] for r in found),
                    strict=True,
                )
            ]
            taken = next(iter(found)).steps
            if label != "adaptive":  # only the mesh asked for
                unknowns, errors, taken = unknowns[:1], errors[:1], taken[:1]
            work = 0
            for n, number, error in zip(unknowns, taken, errors, strict=True):
                work += n * number
                print(f"| {name} | {label} | {n} | {error:.4f} | {work} | |")
            print(f"| {name} | {label} | | | | {elapsed:.0f} |", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["cost"]:
        cost(sys.argv[2:])
    else:
        estimate(sys.argv[2:])

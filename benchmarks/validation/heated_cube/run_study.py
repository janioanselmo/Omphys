"""Heated cube (model.yaml) with the coupling strategies, against published values (README.md).

    python run_study.py                                   # Ra 1e3 and 1e4 on three meshes
    python run_study.py --rayleigh 1e5 --meshes 12:36     # cells per side: inside:at the sides
    python run_study.py --transient                       # the start from rest
    python run_study.py --strategies iterative --rayleigh 1e5 --meshes 14:36

Each run is a process of its own, so the memory printed is its own (the largest resident
size, Linux only).
"""

from __future__ import annotations

import argparse
import csv
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MODEL = Path(__file__).with_name("model.yaml")
STEADY = "{type: stationary, coupling: {acceleration: aitken, max_iterations: 200}}"
STATIONARY = {
    "segregated": STEADY,
    "monolithic": "{type: stationary, coupling_strategy: monolithic}",
    "iterative": (  # the monolithic group without a factorisation (ADR 0080)
        "{type: stationary, coupling_strategy: monolithic, solver: {linear_solver: iterative}}"
    ),
}
MARCH = "{{type: transient, scheme: bdf2, span: {{end: 0.3 s, step: 0.02 s}}, {how}}}"
TRANSIENT = {
    "segregated": MARCH.format(how="coupling: {tolerance: 1e-8, max_iterations: 60}"),
    "monolithic": MARCH.format(
        how="coupling_strategy: monolithic, solver: {relative_tolerance: 1e-8}"
    ),
    "iterative": MARCH.format(
        how="coupling_strategy: monolithic, "
        "solver: {linear_solver: iterative, relative_tolerance: 1e-8}"
    ),
}
NUSSELT = {1e3: 1.070, 1e4: 2.054, 1e5: 4.335, 1e6: 8.666}
"""Overall Nusselt number of an isothermal side: Lo, Young and Murugesan (2005), tables 2, 3."""


def largest(rows: list[dict[str, str]], probe: str, component: int, along: str) -> list[float]:
    """Return the largest value of a velocity component on a probe line, and where."""
    found = [
        (float(r[f"velocity[{component}] [m/s]"]), float(r[along]))
        for r in rows
        if r["probe"].startswith(probe)
    ]
    return list(max(found))


def solve_one(rayleigh: float, inside: int, wall: int, strategy: str, march: bool) -> None:
    """Solve one case in this process and print its numbers as a JSON line."""
    import resource

    from omphys.interfaces.api import run

    text = MODEL.read_text(encoding="utf-8")
    if text.count(STEADY) != 1:
        raise SystemExit(f"{MODEL.name} has no step {STEADY}")
    text = text.replace(STEADY, (TRANSIENT if march else STATIONARY)[strategy])
    with tempfile.TemporaryDirectory() as folder:
        model, out = Path(folder, "model.yaml"), Path(folder, "out")
        model.write_text(text, encoding="utf-8")
        start = time.perf_counter()
        sizes = {"inside": f"{1 / inside!r} m", "wall": f"{1 / wall!r} m"}
        report = run(model, out, parameters={"Ra": rayleigh, **sizes})
        seconds = time.perf_counter() - start
        if not report.ok or report.result is None:
            raise SystemExit("; ".join(str(p) for p in report.problems))
        flows = {
            q.boundary: q.value for q in report.result.boundary_quantities if q.name == "heat_flow"
        }
        with (out / "steady_flow_probes.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        history = []
        if march:
            rows = [r for r in rows if float(r["time [s]"]) == float(rows[-1]["time [s]"])]
            with (out / "steady_heat_boundaries.csv").open(encoding="utf-8") as stream:
                history = [
                    (float(r["time [s]"]), 2 * float(r["value"]))
                    for r in csv.DictReader(stream)
                    if (r["boundary"], r["quantity"]) == ("cold", "heat_flow")
                ]
    entry = report.manifest["engine"]["coupling"][0]
    print(
        json.dumps(
            {
                "nusselt": -2 * flows["warm"],  # half of the cube, area 1/2 m^2
                "cold": 2 * flows["cold"],
                "u": largest(rows, "vertical", 0, "z [m]"),
                "w": largest(rows, "horizontal", 2, "x [m]"),
                "iterations": entry["iterations"],
                "linear": [
                    n for n in report.result.info.get("notes", ()) if "iterative linear" in n
                ],
                "seconds": seconds,
                "gigabytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 2**20,
                "info": report.result.info,
                "history": history,
            },
            default=str,
        )
    )


def main() -> None:
    """Solve the cases asked for, one process each, and print a line for each."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n", maxsplit=1)[0])
    parser.add_argument("--rayleigh", type=float, nargs="+", default=[1e3, 1e4])
    parser.add_argument("--meshes", nargs="+", default=["6:8", "8:12", "10:16"])
    parser.add_argument(
        "--strategies", nargs="+", default=["segregated", "monolithic"], choices=list(STATIONARY)
    )
    parser.add_argument("--transient", action="store_true", help="from rest to 0.3 L^2/alpha")
    parser.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    asked = parser.parse_args()
    for rayleigh in asked.rayleigh:
        for mesh in asked.meshes:
            inside, wall = map(int, mesh.split(":"))
            for strategy in asked.strategies:
                if asked.one:
                    solve_one(rayleigh, inside, wall, strategy, asked.transient)
                    continue
                command = [sys.executable, __file__, "--one", "--rayleigh", repr(rayleigh)]
                command += ["--meshes", mesh, "--strategies", strategy]
                command += ["--transient"] * asked.transient
                done = subprocess.run(command, capture_output=True, text=True, check=False)
                name = f"Ra {rayleigh:.0e} mesh {mesh:6s} {strategy:10s}"
                if done.returncode:
                    print(name, "failed:", (done.stderr or done.stdout).strip()[-400:])
                    continue
                found = json.loads(done.stdout.strip().splitlines()[-1])
                line = (
                    f"{name} Nu {found['nusselt']:.5f} (cold side {found['cold']:.5f}) "
                    f"u {found['u'][0]:.4f} at z {found['u'][1]:.3f}, "
                    f"w {found['w'][0]:.4f} at x {found['w'][1]:.3f}; "
                    f"{found['iterations']} iterations, {found['seconds']:.0f} s, "
                    f"{found['gigabytes']:.1f} GB, {found['info']['unknowns']} unknowns"
                )
                if rayleigh in NUSSELT and not asked.transient:
                    line += f"; {found['nusselt'] / NUSSELT[rayleigh] - 1:+.2%} from the reference"
                print("; ".join([line, *found["linear"]]), flush=True)
                for instant, value in found["history"][4::5]:
                    print(f"    t {instant:.2f}  heat flow out of the cold side {value:.6f}")


if __name__ == "__main__":
    main()

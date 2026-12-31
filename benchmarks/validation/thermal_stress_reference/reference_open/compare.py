"""Compare Omphys with the exact solutions and with NGSolve on thermal stress (ADR 0054).

Reads ``results_ngsolve.json`` (``solve_ngsolve.py``) and ``results_omphys.json``, computes the
exact solutions (``exact.py``) and writes ``comparison_open.md`` next to this script.
``--from-runs`` first rebuilds ``results_omphys.json`` from the ``omphys run`` folders of
``../results/`` (written by ``../run_variants.sh`` in the FEM environment)::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/thermal_stress_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import exact
import open_reference_tools as tools
import two_steels

HERE = Path(__file__).resolve().parent
NGSOLVE = HERE / "results_ngsolve.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
POINTS = {
    "strip": two_steels.STRIP_POINTS,
    "cylinder": two_steels.CYLINDER_POINTS,
    "joint": two_steels.JOINT_POINTS,
    "pad": two_steels.PAD_POINTS,
}
AXES = {"strip": "xy", "cylinder": "rz", "joint": "rz", "pad": "xyz"}
EXACT = {"strip": exact.strip, "cylinder": exact.cylinder}
TITLES = {
    "strip": "Strip of two steels, against the exact solution",
    "cylinder": "Compound cylinder, against the exact solution",
    "joint": "Joint of two steels in a hot pipe, against NGSolve",
    "pad": "Pad on a plate (3D), against NGSolve",
}
GROUPS = (
    ("T_", "Temperature", "degC"),
    ("u", "Displacement", "m"),
    ("vm_", "Von Mises stress", "Pa"),
    ("hoop_", "Mean hoop stress of each steel", "Pa"),
    ("reaction_", "Reaction of the support at the bottom", "N"),
)


def from_summary(case: str, summary: dict[str, Any]) -> dict[str, Any]:
    """Return the compared quantities of one ``omphys run`` (``tools.omphys_summary``)."""
    study = summary["studies"]["main"]
    probes = study["probes"]
    run: dict[str, Any] = {
        "elements": summary["cells"],
        "elapsed_s": summary["elapsed_s"],
        "temperature": {p: probes[f"temperature:{p}"] - 273.15 for p in POINTS[case]},
        "displacement": {
            f"{p}_{axis}": probes[f"displacement[{i}]:{p}"]
            for p in POINTS[case]
            for i, axis in enumerate(AXES[case])
        },
        "von_mises": {p: probes[f"von_mises_stress:{p}"] for p in POINTS[case]},
    }
    if case in ("cylinder", "joint"):
        run["reaction_z"] = study["boundary"]["reaction_force_z:bottom"]
    if case == "joint":
        run["mean_hoop"] = {
            steel: study["region"][f"hoop_{steel}:{steel}"] for steel in two_steels.STEELS
        }
    return run


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    runs: dict[str, Any] = {case: {} for case in POINTS}
    for name, summary in tools.omphys_runs(HERE.parent / "results", two_steels.VARIANTS).items():
        case, _, size = name.partition("_")
        runs[case][size] = from_summary(case, summary)
    order = {name.partition("_")[2]: i for i, name in enumerate(two_steels.VARIANTS)}
    for case, found in runs.items():
        runs[case] = {size: found[size] for size in sorted(found, key=order.__getitem__)}
    return {
        "code": "Omphys",
        "versions": {"omphys": "main of 2026-12-29, dee6c0d8 (dolfinx 0.11.0, WSL2)"},
        "runs": runs,
    }


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run, by key; those that must be zero are left out."""
    moved = dict(run["displacement"])
    if "away_top_y" in moved:  # the strip: the exact u_y is relative to the bottom, at x = 0
        base = moved["bottom_y"]
        moved = {k: v - base if k.endswith("_y") else v for k, v in moved.items()}
        moved.pop("bottom_y")
    found = {f"T_{p}": v for p, v in run["temperature"].items()}
    for key, value in moved.items():
        point, _, axis = key.rpartition("_")
        # On a plane of symmetry or a support: zero in both codes, up to round-off.
        if abs(value) > 1e-9:
            found[f"u{axis}_{point}"] = value
    found |= {f"vm_{p}": v for p, v in run["von_mises"].items()}
    found |= {f"hoop_{steel}": v for steel, v in run.get("mean_hoop", {}).items()}
    if "reaction_z" in run and abs(run["reaction_z"]) > 1.0:  # the pipe is free to expand
        found["reaction_z"] = run["reaction_z"]
    return found


def yardsticks(ngsolve: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Return the values each case is compared with: exact, or NGSolve's finest run."""
    return {
        case: EXACT[case]() if case in EXACT else flat(runs[ngsolve["yardstick"][case]])
        for case, runs in ngsolve["runs"].items()
    }


def section(
    case: str, reference: dict[str, float], ngsolve: dict[str, Any], omphys: dict[str, Any]
) -> str:
    """Return the tables of one case."""
    last = ngsolve["yardstick"][case]
    theirs = ngsolve["runs"][case]
    shown = theirs if case in EXACT else {k: v for k, v in theirs.items() if k != last}
    runs = {f"NGSolve {name}": flat(run) for name, run in shown.items()}
    runs |= {f"Omphys {name}": flat(run) for name, run in omphys["runs"][case].items()}
    keys = [k for k in reference if all(k in run for run in runs.values())]
    parts = [f"## {TITLES[case]}"]
    for start, title, unit in GROUPS:
        chosen = tuple(k for k in keys if k.startswith(start) and abs(reference[k]) > 0)
        if chosen:
            parts.append(tools.grouped_table(tools.Group(title, unit, chosen), reference, runs))
    sizes = [
        [f"NGSolve {name}", str(run["elements"]), str(run["unknowns"])]
        for name, run in theirs.items()
    ]
    sizes += [
        [f"Omphys {name}", str(run["elements"]), ""] for name, run in omphys["runs"][case].items()
    ]
    parts.append(tools.table(["Run", "Elements", "Unknowns"], sizes))
    return "\n\n".join(parts)


def comparison(ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    values = yardsticks(ngsolve)
    text = f"""# Thermal stress: exact solutions, NGSolve and Omphys (open reference, ADR 0054)

Written by `reference_open/compare.py` from `exact.py`, `results_ngsolve.json`
({stack})
and `results_omphys.json` ({omphys["versions"]["omphys"]}).
Yardstick: the exact solution in the first two cases, the finest run of NGSolve in the others.
Every other column is that run minus the yardstick, relative to it. NGSolve runs: `p` order,
`l` levels of refinement at the ends of the joint, `h` mesh size in mm.
Omphys runs: P2 elements, `h` mesh size in mm (`edge`: at the border of
the pad, in the same mesh); `continuous` writes the stress with `stress_field: continuous`,
the others with `discontinuous`. Temperatures in degC.
"""
    return text + "\n" + "\n\n".join(section(c, values[c], ngsolve, omphys) for c in POINTS) + "\n"


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    if parser.parse_args(argv).from_runs:
        tools.write_json(OMPHYS, omphys_from_runs())
    text = comparison(tools.read_json(NGSOLVE), tools.read_json(OMPHYS))
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()

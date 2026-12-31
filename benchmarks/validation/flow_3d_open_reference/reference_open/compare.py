"""Compare Omphys with NGSolve and the published values on two 3D flows (ADR 0054).

Reads ``results_ngsolve.json`` (``solve_ngsolve.py``) and ``results_omphys.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment)::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/flow_3d_open_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flows
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
NGSOLVE = HERE / "results_ngsolve.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
TITLES = {
    "duct": "Cylinder in a square duct, Re 20 (DFG 3D-1Z)",
    "cube_1e3": "Heated cube, Ra 1e3",
    "cube_1e4": "Heated cube, Ra 1e4",
    "cube_1e5": "Heated cube, Ra 1e5",
}
# See README.md for the sources, and for which of them were read at second hand.
PUBLISHED = {
    "duct": {"drag": 6.18533, "lift": 0.009401, "pressure_drop": 0.1710},
    "cube_1e3": {"nusselt": 1.070, "nusselt_middle": 1.087},
    "cube_1e4": {"nusselt": 2.054, "nusselt_middle": 2.251},
    "cube_1e5": {"nusselt": 4.335, "nusselt_middle": 4.610},
}


def from_summary(case: str, summary: dict[str, Any]) -> dict[str, Any]:
    """Return the compared quantities of one ``omphys run`` (``tools.omphys_summary``)."""
    study = summary["studies"]["steady"]
    probes, sides = study["probes"], study["boundary"]
    if case == "duct":
        factor = 2 * flows.DUCT.coefficient  # half of the duct
        values = {
            "drag": factor * sides["force_x:cylinder"],
            "lift": factor * sides["force_y:cylinder"],
            "pressure_drop": probes["pressure:front"] - probes["pressure:back"],
        }
        for name in flows.DUCT_POINTS:
            for i, axis in enumerate("xyz"):
                values[f"u{axis}_{name}"] = probes[f"velocity[{i}]:{name}"]
    else:
        values = {
            "nusselt": -2 * sides["heat_flow:warm"],
            "largest_ux": max(probes["velocity[0]:vertical"]),
            "largest_uz": max(probes["velocity[2]:horizontal"]),
        }
        for name in flows.CUBE_POINTS:
            values[f"T_{name}"] = probes[f"temperature:{name}"]
    return {"elements": summary["cells"], "elapsed_s": summary["elapsed_s"], "values": values}


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from the run folders."""
    runs: dict[str, Any] = {}
    for case, names in flows.VARIANTS.items():
        for name in names:
            folder = HERE.parent / "results" / f"{case}_{name}"
            if (folder / "manifest.json").is_file():
                summary = tools.omphys_summary(folder)
                info = tools.read_json(folder / "manifest.json")["engine"]
                run = from_summary(case, summary)
                run["unknowns"] = info.get("unknowns")
                runs.setdefault(case, {})[name] = run
    return {
        "code": "Omphys",
        "versions": {"omphys": "main of 2026-12-30, 9efee288 (dolfinx 0.11.0, WSL2)"},
        "runs": runs,
    }


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run, by key."""
    return dict(run["values"])


def yardstick(case: str, ngsolve: dict[str, Any]) -> dict[str, float]:
    """Return the values of NGSolve's finest run of a case, but what is 0 by symmetry."""
    values = flat(ngsolve["runs"][case][ngsolve["yardstick"][case]])
    return {key: value for key, value in values.items() if abs(value) > 1e-12}


def differences(run: dict[str, float], reference: dict[str, float]) -> dict[str, float]:
    """Return ``run - reference``, relative to the reference.

    A component of the velocity at a point is relative to the speed there, since it may be small.
    """
    speed = {
        point: sum(reference.get(f"u{axis}_{point}", 0.0) ** 2 for axis in "xyz") ** 0.5
        for point in flows.DUCT_POINTS
        if f"ux_{point}" in reference
    }
    return {
        key: (run[key] - value) / speed.get(key.partition("_")[2], value)
        for key, value in reference.items()
        if key in run
    }


def kind(key: str) -> str:
    """Return the kind of a quantity: velocities and temperatures at points go together."""
    return key.partition("_")[0] if key[:2] in ("ux", "uy", "uz", "T_") else key


def largest(run: dict[str, float], reference: dict[str, float]) -> dict[str, float]:
    """Return the largest difference of each kind, with its sign."""
    found: dict[str, float] = {}
    for key, value in differences(run, reference).items():
        name = "u" if kind(key) in ("ux", "uy", "uz") else kind(key)
        if abs(value) >= abs(found.get(name, 0.0)):
            found[name] = value
    return found


def section(case: str, ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the tables of one case."""
    last = ngsolve["yardstick"][case]
    reference = yardstick(case, ngsolve)
    theirs, ours = ngsolve["runs"][case], omphys["runs"][case]
    runs = {"Published": PUBLISHED[case]}
    runs |= {f"NGSolve {n}": flat(r) for n, r in theirs.items() if n != last}
    runs |= {f"Omphys {n}": flat(r) for n, r in ours.items()}
    columns = [differences(run, reference) for run in runs.values()]
    rows = [
        [f"`{key}`", f"{value:.7g}", *(f"{c[key]:+.1e}" if key in c else "" for c in columns)]
        for key, value in reference.items()
    ]
    sizes = [
        [f"{code} {n}", str(r["elements"]), str(r.get("unknowns") or "")]
        for code, group in (("NGSolve", theirs), ("Omphys", ours))
        for n, r in group.items()
    ]
    return "\n\n".join(
        (
            f"## {TITLES[case]}",
            f"Yardstick: NGSolve {last}.",
            tools.table(["Quantity", "Yardstick", *runs], rows),
            tools.table(["Run", "Elements", "Unknowns"], sizes),
        )
    )


def comparison(ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    text = f"""# Two 3D flows: published values, NGSolve and Omphys (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json`
({stack})
and `results_omphys.json` ({omphys["versions"]["omphys"]}).
Every column after the yardstick is that run minus the yardstick, relative to it; a component of
the velocity at a point, relative to the speed there. NGSolve runs: `p` order, `l` level of the
grid. Omphys runs of the duct: `h` cells at the cylinder in mm; of the cube: `n` cells per side
inside (`../flows.py`).
"""
    chosen = [c for c in TITLES if c in ngsolve["runs"] and c in omphys["runs"]]
    return text + "\n" + "\n\n".join(section(c, ngsolve, omphys) for c in chosen) + "\n"


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    if parser.parse_args(argv).from_runs:
        tools.write_json(OMPHYS, omphys_from_runs())
    text = comparison(tools.read_json(NGSOLVE), tools.read_json(OMPHYS))
    OUTPUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()

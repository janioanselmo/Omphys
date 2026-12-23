"""Compare Omphys with NGSolve on the disc capacitor (ADR 0054); plain Python.

Reads ``results_ngsolve.json`` (``solve_ngsolve.py``) and ``results_omphys.json`` and
writes ``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment)::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/capacitor_fringing_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
NGSOLVE = HERE / "results_ngsolve.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
OMPHYS_RUNS = {  # name -> (size at the corners, largest size), mm: ../run_variants.sh
    "near0.04": (0.04, 2.0),
    "near0.01": (0.01, 1.0),
    "near0.0025": (0.0025, 0.5),
}
POINTS = ("slab_centre", "slab_mid", "slab_edge", "air_side", "air_above", "air_below", "air_far")
TERMINALS = ("top", "bottom")
REGIONS = ("slab", "air", "total")
GROUPS = (
    tools.Group(
        "Capacitance",
        "F",
        ("C_top_top", "C_top_bottom", "C_bottom_bottom", "C_two_terminal"),
    ),
    tools.Group("Charge at 100 V", "C", ("charge_top", "charge_bottom")),
    tools.Group("Energy at 100 V", "J", ("energy_slab", "energy_air", "energy_total")),
    tools.Group("Potential", "V", tuple(f"V_{p}" for p in POINTS)),
    tools.Group("Field strength", "V/m", tuple(f"E_{p}" for p in POINTS)),
)


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    results = HERE.parent / "results"
    data: dict[str, Any] = {"code": "Omphys", "runs": {}}
    summaries = tools.omphys_runs(results, OMPHYS_RUNS)
    for name in OMPHYS_RUNS:
        summary = summaries[name]
        study = summary["studies"]["main"]
        manifest = json.loads((results / name / "manifest.json").read_text(encoding="utf-8"))
        matrix = next(
            m for m in manifest["engine"]["matrices"] if m["name"] == "capacitance_matrix"
        )
        capacitance = {
            f"C_{row}_{column}": matrix["values"][matrix["rows"].index(row)][
                matrix["columns"].index(column)
            ]
            for row in TERMINALS
            for column in TERMINALS
        }
        near, far = OMPHYS_RUNS[name]
        data["runs"][name] = {
            "degree": 2,
            "near_mm": near,
            "far_mm": far,
            "elements": summary["cells"],
            "elapsed_s": summary["elapsed_s"],
            "capacitance": {**capacitance, "C_two_terminal": matrix["two_terminal_capacitance"]},
            "charge": {t: study["boundary"][f"charge:{t}"] for t in TERMINALS},
            "energy": {
                r: study["region"][f"electric_energy:{r}"] for r in ("slab", "air", "total")
            },
            "potential": {p: study["probes"][f"electric_potential:{p}"] for p in POINTS},
            "field": {p: study["probes"][f"electric_field_norm:{p}"] for p in POINTS},
        }
    data["versions"] = {"omphys": "main of 2026-12-23 (dolfinx 0.11.0, WSL2)"}
    return data


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run, by key."""
    return {
        **run["capacitance"],
        **{f"charge_{k}": v for k, v in run["charge"].items()},
        **{f"energy_{k}": v for k, v in run["energy"].items()},
        **{f"V_{k}": v for k, v in run["potential"].items()},
        **{f"E_{k}": v for k, v in run["field"].items()},
    }


def comparison(ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    yardstick = ngsolve["runs"][ngsolve["yardstick"]]
    sizes, runs = [], {}
    for run in ngsolve["runs"].values():
        label = f"NGSolve p{run['order']}, {run['levels']} levels, {run['max_size_mm']:g} mm"
        sizes.append([label, str(run["elements"]), str(run["unknowns"])])
        if run is not yardstick:
            runs[label] = flat(run)
    for run in omphys["runs"].values():
        label = f"Omphys P2, {run['near_mm']:g} to {run['far_mm']:g} mm"
        sizes.append([label, str(run["elements"]), ""])
        runs[label] = flat(run)
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    meshes = [flat(run) for run in omphys["runs"].values()]
    limit = {key: tools.aitken(run[key] for run in meshes) for key in meshes[0]}
    tables = "\n\n".join(
        tools.grouped_table(
            group,
            flat(yardstick),
            {**runs, "Omphys, extrapolated": limit} if group in GROUPS[:3] else runs,
        )
        for group in GROUPS
    )
    return f"""# Disc capacitor: Omphys and NGSolve (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json` ({stack}) and
`results_omphys.json` ({omphys["versions"]["omphys"]}). Yardstick: **NGSolve order
{yardstick["order"]}**, {yardstick["levels"]} levels of geometric refinement at the singular
corners, {yardstick["max_size_mm"]:g} mm mesh. Every other column is that run minus the
yardstick, relative to the yardstick. The NGSolve columns show the reference's own mesh error;
"extrapolated" is Aitken's limit of the three Omphys meshes (integral quantities only).

## Runs

{tools.table(["Run", "Elements", "Unknowns"], sizes)}

## Differences

{tables}
"""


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

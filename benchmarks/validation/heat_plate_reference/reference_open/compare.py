"""Compare Omphys with scikit-fem on the heat plate case (ADR 0054); plain Python.

Reads ``results_skfem.json`` (``solve_skfem.py``) and ``results_omphys.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment)::

    uv run --group reference python \
        benchmarks/validation/heat_plate_reference/reference_open/compare.py [--from-runs]

The yardstick is scikit-fem's finest P2 run; the tables give each run's difference from
it, absolute and relative, for both codes, so the mesh convergence of each code is seen
next to the difference between the codes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
SKFEM = HERE / "results_skfem.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
YARDSTICK = "p2_h1.25"

# Omphys runs of ../run_variants.sh: name -> (degree, Gmsh max_size in mm, dt in s).
OMPHYS_RUNS = {
    "heat_plate_reference": (2, 4.0, 1.0),
    "p2_h2": (2, 2.0, 1.0),
    "p1_h4": (1, 4.0, 1.0),
    "p1_h2": (1, 2.0, 1.0),
    "p1_h1": (1, 1.0, 1.0),
}
POINTS = ("copper_centre", "plate_middle", "near_cold_face", "top_far")
STEADY = [
    ("flow_cold", "Heat flow `cold` (W)"),
    ("flow_top", "Heat flow `top` (W)"),
    ("T_max", "T max (K)"),
    *[(f"T_{p}", f"`{p}` (K)") for p in POINTS],
]
TRANSIENT = [
    ("flow_cold_end", "`cold`, last step (W)"),
    ("flow_top_end", "`top`, last step (W)"),
    *[(f"T_{p}_300", f"`{p}` at 300 s (K)") for p in POINTS],
]


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    runs = tools.omphys_runs(HERE.parent / "results", OMPHYS_RUNS)
    data: dict[str, Any] = {"code": "Omphys", "runs": {}}
    for name, summary in runs.items():
        degree, size, dt = OMPHYS_RUNS[name]
        steady, warm = summary["studies"]["steady"], summary["studies"]["warm_up"]
        data["runs"][name] = {
            "degree": degree,
            "max_size_mm": size,
            "dt_s": dt,
            "tetrahedra": summary["cells"],
            "elapsed_s": summary["elapsed_s"],
            "steady": {
                "points": {p: steady["probes"][f"temperature:{p}"] for p in POINTS},
                "line": steady["probes"]["temperature:cut_line"],
                "T_max": summary["max"]["temperature"],
                "heat_flow": {b: steady["boundary"][f"heat_flow:{b}"] for b in ("cold", "top")},
            },
            "transient": {
                "points": {
                    t: {p: warm["probes"][f"temperature:{p}"][t] for p in POINTS}
                    for t in warm["probes"]["temperature:copper_centre"]
                    if float(t) > 0
                },
                "heat_flow_last_step": {
                    b: next(iter(warm["boundary"][f"heat_flow:{b}"].values()))
                    for b in ("cold", "top")
                },
            },
        }
    data["versions"] = {"omphys": "main of 2026-12-13 (dolfinx 0.11.0, WSL2)"}
    return data


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run, by key."""
    steady = run["steady"]
    out = {
        "flow_cold": steady["heat_flow"]["cold"],
        "flow_top": steady["heat_flow"]["top"],
        "T_max": steady["T_max"],
        **{f"T_{p}": steady["points"][p] for p in POINTS},
    }
    if "transient" in run:
        tr = run["transient"]
        out["flow_cold_end"] = tr["heat_flow_last_step"]["cold"]
        out["flow_top_end"] = tr["heat_flow_last_step"]["top"]
        out.update({f"T_{p}_300": tr["points"]["300"][p] for p in POINTS})
    return out


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    args = parser.parse_args(argv)
    if args.from_runs:
        tools.write_json(OMPHYS, omphys_from_runs())
    layout = tools.Layout(
        title="Heat plate: Omphys and scikit-fem (open reference, ADR 0054)",
        intro=(
            "Transient: Crank-Nicolson, dt = 1 s, the same start-up in both codes; the flows\n"
            "are the mean over the last step (299 to 300 s), consistent (residual) flows in\n"
            "both codes."
        ),
        flat=flat,
        steady=STEADY,
        transient=TRANSIENT,
        points=POINTS,
        line="cut line (y = 10 mm, z = 5 mm, 101 points)",
    )
    text = tools.comparison_text(
        layout, tools.read_json(SKFEM), tools.read_json(OMPHYS), YARDSTICK
    )
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()

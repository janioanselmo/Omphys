"""Compare Omphys with scikit-fem on the contact resistance case (ADR 0054); plain Python.

Reads ``results_skfem.json`` (``solve_skfem.py``) and ``results_omphys.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment)::

    uv run --group reference python \
        benchmarks/validation/heat_contact_reference/reference_open/compare.py [--from-runs]

The yardstick is scikit-fem's finest P2 run; the tables give each run's difference from
it, absolute and relative, for both codes.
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
CONDUCTANCE_AREA = 0.0004 / 2e-4  # h_c A = A / R_c (W/K): mean jump = joint flow / h_c A

OMPHYS_RUNS = {  # name -> (degree, Gmsh max_size in mm, dt in s), ../run_variants.sh
    "heat_contact_reference": (2, 4.0, 1.0),
    "p2_h2": (2, 2.0, 1.0),
    "p1_h4": (1, 4.0, 1.0),
    "p1_h2": (1, 2.0, 1.0),
    "p1_h1": (1, 1.0, 1.0),
}
POINTS = (
    "copper_centre",
    "copper_corner",
    "steel_corner",
    "plate_middle",
    "copper_face",
    "steel_face",
)
FLOWS = ("joint", "cold", "top")
STEADY = [
    ("flow_joint", "Contact flow (W)"),
    ("jump_mean", "Mean jump (K)"),
    ("flow_cold", "`cold` (W)"),
    ("flow_top", "`top` (W)"),
    ("T_max", "T max (K)"),
    *[(f"T_{p}", f"`{p}` (K)") for p in POINTS],
    ("face_jump", "`copper_face` minus `steel_face` (K)"),
]
TRANSIENT = [
    *[(f"flow_{b}_end", f"`{b}`, last step (W)") for b in FLOWS],
    *[(f"T_{p}_300", f"`{p}` at 300 s (K)") for p in POINTS],
]


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    runs = tools.omphys_runs(HERE.parent / "results", OMPHYS_RUNS)
    data: dict[str, Any] = {"code": "Omphys", "runs": {}}

    def flows(boundary: dict[str, Any], pick: Any) -> dict[str, float]:
        return {
            "joint": pick(boundary["heat_flow:joint:copper:steel"]),
            "cold": pick(boundary["heat_flow:cold"]),
            "top": pick(boundary["heat_flow:top"]),
        }

    for name, summary in runs.items():
        degree, size, dt = OMPHYS_RUNS[name]
        steady, warm = summary["studies"]["steady"], summary["studies"]["warm_up"]
        steady_flows = flows(steady["boundary"], lambda v: v)
        steady_flows["jump_mean"] = steady_flows["joint"] / CONDUCTANCE_AREA
        data["runs"][name] = {
            "degree": degree,
            "max_size_mm": size,
            "dt_s": dt,
            "tetrahedra": summary["cells"],
            "elapsed_s": summary["elapsed_s"],
            "steady": {
                "points": {p: steady["probes"][f"temperature:{p}"] for p in POINTS},
                "line": steady["probes"]["temperature:diagonal"],
                "T_max": summary["max"]["temperature"],
                "heat_flow": steady_flows,
            },
            "transient": {
                "points": {
                    t: {p: warm["probes"][f"temperature:{p}"][t] for p in POINTS}
                    for t in warm["probes"]["temperature:copper_centre"]
                    if float(t) > 0
                },
                "heat_flow_last_step": flows(warm["boundary"], lambda v: next(iter(v.values()))),
            },
        }
    data["versions"] = {"omphys": "main of 2026-12-13 (dolfinx 0.11.0, WSL2)"}
    return data


def drop_contact_edge(run: dict[str, Any]) -> dict[str, Any]:
    """Omphys samples the diagonal at 81 points; the point on the contact edge is dropped.

    At x = y = 20 mm the temperature has two values (one per metal); scikit-fem's line
    already leaves it out (80 points).
    """
    line = run["steady"]["line"]
    if len(line) == 81:
        run["steady"]["line"] = line[:40] + line[41:]
    return run


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run, by key."""
    steady = run["steady"]
    flows = steady["heat_flow"]
    out = {
        "flow_joint": flows["joint"],
        "jump_mean": flows["jump_mean"],
        "flow_cold": flows["cold"],
        "flow_top": flows["top"],
        "T_max": steady["T_max"],
        **{f"T_{p}": steady["points"][p] for p in POINTS},
        "face_jump": steady["points"]["copper_face"] - steady["points"]["steel_face"],
    }
    if "transient" in run:
        tr = run["transient"]
        out.update({f"flow_{b}_end": tr["heat_flow_last_step"][b] for b in FLOWS})
        out.update({f"T_{p}_300": tr["points"]["300"][p] for p in POINTS})
    return out


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    args = parser.parse_args(argv)
    if args.from_runs:
        tools.write_json(OMPHYS, omphys_from_runs())
    skfem, omphys = tools.read_json(SKFEM), tools.read_json(OMPHYS)
    for run in omphys["runs"].values():
        drop_contact_edge(run)
    for run in skfem["runs"].values():  # results written before the key was renamed
        if "diagonal" in run["steady"]:
            run["steady"]["line"] = run["steady"].pop("diagonal")
    layout = tools.Layout(
        title="Contact resistance: Omphys and scikit-fem (open reference, ADR 0054)",
        intro=(
            "Contact R_c = 2e-4 m² K/W on `joint` (x = 20 mm and y = 20 mm faces of the block),\n"
            "one temperature per metal in both codes. Transient: Crank-Nicolson, dt = 1 s, the\n"
            "same start-up in both codes; the flows are the mean over the last step (299 to\n"
            "300 s). The contact flow is the integral of (T_copper - T_steel)/R_c in both codes."
        ),
        flat=flat,
        steady=STEADY,
        transient=TRANSIENT,
        points=POINTS,
        line="diagonal (0, 0, 5) to (40, 40, 5) mm, 80 points (the contact edge left out)",
    )
    OUTPUT.write_text(tools.comparison_text(layout, skfem, omphys, YARDSTICK), encoding="utf-8")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()

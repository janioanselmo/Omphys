"""Compare Omphys with NGSolve on the plate with a hole (ADR 0054); plain Python.

Reads ``results_ngsolve.json`` (``solve_ngsolve.py``) and ``results_omphys.json`` and
writes ``comparison_open.md`` next to this script. ``--from-runs`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written by
``../run_variants.sh`` in the FEM environment)::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/plate_hole_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
NGSOLVE = HERE / "results_ngsolve.json"
OMPHYS = HERE / "results_omphys.json"
OUTPUT = HERE / "comparison_open.md"
MODES = ("plane_stress", "plane_strain")
SIZES = {"h1": 1.0, "h0.5": 0.5, "h0.25": 0.25}  # Gmsh max_size, mm: ../run_variants.sh
POLYGONS = {"h1": 16, "h0.5": 32, "h0.25": 63}  # chords of the quarter circle in each mesh
PULL = 2e-5  # m, the prescribed displacement, scale of the displacement differences
# Displacements that are not zero or prescribed by a condition.
DISPLACEMENTS = (
    "hole_top_y",
    "hole_side_x",
    "ligament_y",
    "near_hole_x",
    "near_hole_y",
    "middle_x",
    "middle_y",
    "free_corner_y",
)
INSIDE = ("ligament", "near_hole", "middle", "free_corner")
ON_HOLE = ("hole_top", "hole_side")
GROUPS = (
    tools.Group("Reaction", "N/m", ("reaction_x",)),
    tools.Group(
        "Displacement, difference over 0.02 mm",
        "m",
        tuple(f"u_{p}" for p in DISPLACEMENTS),
        PULL,
    ),
    tools.Group("Von Mises stress, away from the hole", "Pa", tuple(f"vm_{p}" for p in INSIDE)),
    tools.Group("Von Mises stress, on the hole", "Pa", tuple(f"vm_{p}" for p in ON_HOLE)),
)


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    names = [f"{mode}_{size}" for mode in MODES for size in SIZES]
    summaries = tools.omphys_runs(HERE.parent / "results", names)
    data: dict[str, Any] = {"code": "Omphys", "runs": {mode: {} for mode in MODES}}
    for mode in MODES:
        for size, max_size in SIZES.items():
            summary = summaries[f"{mode}_{size}"]
            study = summary["studies"]["main"]
            probes = study["probes"]
            data["runs"][mode][size] = {
                "degree": 2,
                "max_size_mm": max_size,
                "elements": summary["cells"],
                "elapsed_s": summary["elapsed_s"],
                "reaction": {"pulled_x": study["boundary"]["reaction_force_x:pulled"]},
                "displacement": {
                    f"{p}_{axis}": probes[f"displacement[{i}]:{p}"]
                    for p in (*ON_HOLE, *INSIDE)
                    for i, axis in enumerate("xy")
                },
                "von_mises": {p: probes[f"von_mises_stress:{p}"] for p in (*ON_HOLE, *INSIDE)},
            }
    data["versions"] = {"omphys": "main of 2026-12-23 (dolfinx 0.11.0, WSL2)"}
    return data


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of one run, by key."""
    return {
        "reaction_x": run["reaction"]["pulled_x"],
        **{f"u_{p}": run["displacement"][p] for p in DISPLACEMENTS},
        **{f"vm_{p}": v for p, v in run["von_mises"].items()},
    }


def section(mode: str, ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the tables of one mode (plane stress or plane strain)."""
    theirs, ours = ngsolve["runs"][mode], omphys["runs"][mode]
    circle = theirs[ngsolve["yardstick"]]
    columns = {
        f"NGSolve p{r['order']}, {r['max_size_mm']:g} mm": flat(r)
        for r in theirs.values()
        if r["chords"] is None and r is not circle
    }
    columns |= {f"Omphys P2, {r['max_size_mm']:g} mm": flat(r) for r in ours.values()}
    limit = {k: tools.aitken(flat(ours[size])[k] for size in SIZES) for k in flat(circle)}
    columns["Omphys, extrapolated"] = limit
    parts = [f"## {mode.replace('_', ' ').capitalize()}, against the circular hole"]
    parts += [tools.grouped_table(group, flat(circle), columns) for group in GROUPS]
    parts.append(
        f"## {mode.replace('_', ' ').capitalize()}, against the same polygon\n\n"
        "Omphys on each mesh minus NGSolve (order 6) on a hole with the same number of chords:\n"
        "what is left once the straight cells are taken out. The points on the hole are left\n"
        "out: they are corners of the polygon, where its stress is singular."
    )
    header = ["Quantity", *(f"{SIZES[s]:g} mm, {n} chords" for s, n in POLYGONS.items())]
    rows = []
    for group in GROUPS[:-1]:
        for key in group.quantities:
            row = [f"`{key}`"]
            for size, chords in POLYGONS.items():
                reference = flat(theirs[f"polygon_{chords}"])[key]
                scale = group.scale or abs(reference)
                row.append(f"{(flat(ours[size])[key] - reference) / scale:+.1e}")
            rows.append(row)
    parts.append(tools.table(header, rows))
    return "\n\n".join(parts)


def comparison(ngsolve: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Return the Markdown comparison."""
    yardstick = ngsolve["runs"]["plane_stress"][ngsolve["yardstick"]]
    sizes = []
    for run in ngsolve["runs"]["plane_stress"].values():
        hole = "circle" if run["chords"] is None else f"{run['chords']} chords"
        label = f"NGSolve p{run['order']}, {run['max_size_mm']:g} mm, {hole}"
        sizes.append([label, str(run["elements"]), str(run["unknowns"])])
    for run in omphys["runs"]["plane_stress"].values():
        sizes.append([f"Omphys P2, {run['max_size_mm']:g} mm", str(run["elements"]), ""])
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    return f"""# Plate with a hole: Omphys and NGSolve (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json` ({stack}) and
`results_omphys.json` ({omphys["versions"]["omphys"]}). Yardstick: **NGSolve order
{yardstick["order"]}**, curved elements, {yardstick["max_size_mm"]:g} mm mesh. Every other
column is that run minus the yardstick, relative to the yardstick (displacements: relative to
the prescribed 0.02 mm). The NGSolve columns show the reference's own mesh error;
"extrapolated" is Aitken's limit of the three Omphys meshes (blank: not geometric).

## Runs

{tools.table(["Run (each mode)", "Elements", "Unknowns"], sizes)}

{section("plane_stress", ngsolve, omphys)}

{section("plane_strain", ngsolve, omphys)}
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

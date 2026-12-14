"""Compare Omphys with scikit-fem on the Petri dish case, example parameters (ADR 0054).

Reads ``results_skfem.json`` (``solve_skfem.py``) and ``results_omphys.json`` and writes
``comparison_open.md`` next to this script. ``--from-runs DIR`` first rebuilds
``results_omphys.json`` from the ``omphys run`` folders ``DIR/petri_near*`` written by
``run_omphys.sh``::

    uv run --group reference python \
        benchmarks/validation/petri_electrodes_reference/reference_open/compare.py \
        [--from-runs DIR]

Both codes solve on the same meshes, so the difference between them on one mesh measures
the formulation and the assembly; the change of each code from mesh to mesh, its
discretisation error. The current is Omphys's consistent terminal current and, in
scikit-fem, the Joule power divided by the applied voltage (equal in a discrete
conforming solution: V^T A V = U I).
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
V_DC, T_INITIAL, T_END = 5.0, 300.0, "10"  # V, K, s (parameters.example.yaml)
PROBES = ("gap", "above_gap", "far")
MESHES = ("petri_near0.8", "petri_near0.4", "petri_near0.25")


def omphys_from_runs(folder: Path) -> dict[str, Any]:
    """Rebuild the Omphys summary from ``folder/petri_near*``."""
    data: dict[str, Any] = {"code": "Omphys", "runs": {}}
    for name, summary in tools.omphys_runs(folder, MESHES).items():
        study = summary["studies"]["dc"]
        current = next(iter(study["boundary"]["current:e2_face"].values()))
        probes = study["probes"]
        data["runs"][name] = {
            "tetrahedra": summary["cells"],
            "elapsed_s": summary["elapsed_s"],
            "current_A": current,
            "potential_V": {p: probes[f"electric_potential:{p}"][T_END] for p in PROBES},
            "temperature_K": {
                t: {p: probes[f"temperature:{p}"][t] for p in PROBES}
                for t in probes["temperature:gap"]
                if float(t) > 0
            },
        }
    data["versions"] = {"omphys": "main of 2026-12-13 (dolfinx 0.11.0, WSL2)"}
    return data


def flat_skfem(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of a scikit-fem run."""
    out = {"current": run["joule_power_W"]["total"] / V_DC}
    out.update({f"V_{p}": run["potential_V"][p] for p in PROBES})
    out.update({f"dT_{p}": run["temperature_K"][T_END][p] - T_INITIAL for p in PROBES[:2]})
    return out


def flat_omphys(run: dict[str, Any]) -> dict[str, float]:
    """Return the compared quantities of an Omphys run."""
    out = {"current": run["current_A"]}
    out.update({f"V_{p}": run["potential_V"][p] for p in PROBES})
    out.update({f"dT_{p}": run["temperature_K"][T_END][p] - T_INITIAL for p in PROBES[:2]})
    return out


COLUMNS = [
    ("current", "Current (A)"),
    *[(f"V_{p}", f"V `{p}` (V)") for p in PROBES],
    *[(f"dT_{p}", f"ΔT `{p}` at 10 s (K)") for p in PROBES[:2]],
]


def worst_history(a: dict[str, Any], b: dict[str, Any]) -> float:
    """Largest |difference| of the temperature at the probes over every output time (K)."""
    worst = 0.0
    for moment, values in a["temperature_K"].items():
        other = b["temperature_K"].get(moment)
        if other:
            worst = max(worst, *(abs(values[p] - other[p]) for p in PROBES))
    return worst


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", type=Path, help="folder of the omphys run outputs")
    args = parser.parse_args(argv)
    if args.from_runs:
        tools.write_json(OMPHYS, omphys_from_runs(args.from_runs))
    skfem, omphys = tools.read_json(SKFEM), tools.read_json(OMPHYS)
    meshes = [m for m in MESHES if m in skfem["runs"] and m in omphys["runs"]]

    sizes = [
        [
            m.removeprefix("petri_"),
            str(skfem["runs"][m]["tetrahedra"]),
            str(skfem["runs"][m]["unknowns_electric"]),
            str(skfem["runs"][m]["unknowns_heat"]),
            f"{skfem['runs'][m]['elapsed_s']:g}",
            f"{omphys['runs'][m]['elapsed_s']:.0f}",
        ]
        for m in meshes
    ]
    same_mesh = []
    for m in meshes:
        s, o = flat_skfem(skfem["runs"][m]), flat_omphys(omphys["runs"][m])
        cells = [m.removeprefix("petri_")]
        for key, _ in COLUMNS:
            cells.append(f"{o[key] - s[key]:+.1e} ({tools.relative(o[key], s[key]):+.0e})")
        cells.append(f"{worst_history(omphys['runs'][m], skfem['runs'][m]):.1e}")
        same_mesh.append(cells)

    finest = meshes[-1]
    convergence = []
    for code, runs, flat in (
        ("scikit-fem", skfem["runs"], flat_skfem),
        ("Omphys", omphys["runs"], flat_omphys),
    ):
        reference = flat(runs[finest])
        convergence.append(
            [f"**{code}, {finest.removeprefix('petri_')}** (value)"]
            + [f"{reference[k]:.8g}" for k, _ in COLUMNS]
        )
        for m in meshes[:-1]:
            values = flat(runs[m])
            convergence.append(
                [f"{code}, {m.removeprefix('petri_')}"]
                + [
                    f"{values[k] - reference[k]:+.2e} "
                    f"({tools.relative(values[k], reference[k]):+.1e})"
                    for k, _ in COLUMNS
                ]
            )
    stack = ", ".join(f"{k} {v}" for k, v in skfem["versions"].items())
    size_header = [
        "Mesh",
        "Tetrahedra",
        "Unknowns, potential (scikit-fem)",
        "Unknowns, temperature (scikit-fem)",
        "scikit-fem run time (s)",
        "Omphys run time (s)",
    ]
    text = f"""# Petri dish (example parameters): Omphys and scikit-fem (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_skfem.json` ({stack}) and
`results_omphys.json` ({omphys["versions"]["omphys"]}). **Fictitious parameters**
(`parameters.example.yaml`), not the author's model. Both codes read the same Gmsh meshes
(`make_mesh.py --near N --far 6`, N the size at the films in mm), P2 for the potential and
the temperature, backward Euler with dt = 1 s to 10 s.

## Runs

{tools.table(size_header, sizes)}

## Same mesh: Omphys minus scikit-fem

Absolute (unit of the column) and relative; last column: largest |difference| of the
temperature at the three probes over the ten outputs (K).

{tools.table(["Mesh", *(t for _, t in COLUMNS), "T, every output (K)"], same_mesh)}

## Mesh convergence of each code

Each code's value on the finest mesh, then its coarser meshes minus it.

{tools.table(["Run", *(t for _, t in COLUMNS)], convergence)}
"""
    OUTPUT.write_text(text, encoding="utf-8")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()

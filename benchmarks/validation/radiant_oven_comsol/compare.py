"""Compare Omphys with COMSOL 6.4 on the radiant oven (ADR 0022, test 13).

Run in the FEM environment, from the repository root::

    python benchmarks/validation/radiant_oven_comsol/compare.py

It solves ``examples/thermal/radiant_oven/model.yaml`` (one patch per facet, P2) with the
three mesh sizes of the COMSOL reference (10, 5 and 2.5 mm), samples the same points
and boundary flows, and writes ``comparison.md`` next to this file. The COMSOL numbers
are in ``reference/comsol/results/stationary.csv`` (made by ``RadiantOven.java``).
"""

from __future__ import annotations

import csv
import tempfile
from pathlib import Path

from omphys.interfaces.api import run

HERE = Path(__file__).parent
EXAMPLE = HERE.parents[2] / "examples" / "thermal" / "radiant_oven"
SIZES = ("10 mm", "5 mm", "2.5 mm")
POINTS = {  # name in the COMSOL table: (x, y) in m
    "T_heater_centre_K": (0.0, 0.13),
    "T_load_centre_K": (0.0, -0.12),
    "T_load_top_K": (0.0, -0.09),
    "T_load_bottom_K": (0.0, -0.15),
    "T_wall_top_mid_K": (0.0, 0.21),
    "T_wall_right_mid_K": (0.21, 0.0),
}
FLOWS = {  # COMSOL boundary selection: Omphys boundary
    "b_heater": "heater_surface",
    "b_load": "load_surface",
    "b_wall_top": "wall_top",
    "b_wall_bottom": "wall_bottom",
    "b_wall_left": "wall_left",
    "b_wall_right": "wall_right",
    "b_out_top": "outside_top",
    "b_out_bottom": "outside_bottom",
    "b_out_left": "outside_left",
    "b_out_right": "outside_right",
}


def _omphys(size: str, work: Path) -> dict[str, float]:
    text = (EXAMPLE / "model.yaml").read_text(encoding="utf-8")
    text = text.replace("max_size: 10 mm", f"max_size: {size}")
    text = text.replace("cad: oven.step", f"cad: {(EXAMPLE / 'oven.step').as_posix()}")
    points = "".join(f"  {name}: {{point: [{x} m, {y} m]}}\n" for name, (x, y) in POINTS.items())
    text = text.replace("studies:", f"probes:\n{points}\nstudies:")
    model = work / f"oven_{size.replace(' ', '').replace('.', '_')}.yaml"
    model.write_text(text, encoding="utf-8")
    report = run(model, work / model.stem)
    assert report.ok, [str(p) for p in report.problems]
    values: dict[str, float] = {}
    for q in report.result.boundary_quantities:
        if q.name == "heat_flow":
            values[q.boundary] = q.value
    for entry in report.manifest.get("probes", []):
        values[entry["probe"]] = float(entry["value"])
    values["newton"] = float(report.result.info["newton_iterations"])
    return values


def main() -> None:
    """Solve, compare and write ``comparison.md``."""
    with tempfile.TemporaryDirectory() as tmp:
        results = [_omphys(size, Path(tmp)) for size in SIZES]
    with (HERE / "reference" / "comsol" / "results" / "stationary.csv").open() as f:
        rows = [r for r in csv.reader(f) if r and not r[0].startswith("%")]
    header = rows[0] if not rows[0][0].replace(".", "").isdigit() else None
    data = rows[1:] if header else rows
    names = [
        "mesh", "dofs", *POINTS,
        *(f"flux_{b}_W_per_m" for b in FLOWS),
    ]  # fmt: skip
    comsol = [dict(zip(names, map(float, r), strict=True)) for r in data]
    lines = ["| quantity | COMSOL finest | " + " | ".join(f"Omphys {s}" for s in SIZES) + " |"]
    lines.append("|---|---|" + "---|" * len(SIZES))
    best = comsol[-1]
    for name in POINTS:
        cells = [f"{r[name]:.3f}" for r in results]
        lines.append(f"| {name} | {best[name]:.3f} | " + " | ".join(cells) + " |")
    for b, o in FLOWS.items():
        ref = best[f"flux_{b}_W_per_m"]
        cells = [f"{r[o]:.2f}" for r in results]
        lines.append(f"| heat flow {o} (W/m) | {ref:.2f} | " + " | ".join(cells) + " |")
    lines.append("| Newton iterations | | " + " | ".join(f"{r['newton']:.0f}" for r in results))
    (HERE / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

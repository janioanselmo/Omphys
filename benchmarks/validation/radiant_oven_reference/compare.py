"""Compare Omphys with the reference solution on the radiant oven (ADR 0022, test 13).

Run in the FEM environment, from the repository root::

    python benchmarks/validation/radiant_oven_reference/compare.py

It solves ``examples/thermal/radiant_oven/model.yaml`` (one patch per facet, P2) with the
three mesh sizes of the reference (10, 5 and 2.5 mm), samples the same points and
boundary flows, and writes ``comparison.md`` next to this file. The reference numbers are
private and not distributed: ``reference/stationary.local.csv`` (git-ignored). The output
holds only Omphys's values, their differences from the reference's finest mesh and the
reference's own mesh spread, never the reference's values.
"""

from __future__ import annotations

import csv
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
EXAMPLE = HERE.parents[2] / "examples" / "thermal" / "radiant_oven"
REFERENCE = HERE / "reference" / "stationary.local.csv"  # private, git-ignored
SIZES = ("10 mm", "5 mm", "2.5 mm")
POINTS = {  # name in the reference table: (x, y) in m
    "T_heater_centre_K": (0.0, 0.13),
    "T_load_centre_K": (0.0, -0.12),
    "T_load_top_K": (0.0, -0.09),
    "T_load_bottom_K": (0.0, -0.15),
    "T_wall_top_mid_K": (0.0, 0.21),
    "T_wall_right_mid_K": (0.21, 0.0),
}
FLOWS = {  # boundary name in the reference table: Omphys boundary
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
TINY = 1e-6  # below this |reference| a relative difference is meaningless


def reference_rows() -> list[dict[str, float]]:
    """Every row of the private reference table (one per reference mesh), by column."""
    if not REFERENCE.exists():
        raise SystemExit(
            f"{REFERENCE} not found: the reference tables are private and not distributed."
        )
    with REFERENCE.open() as f:
        rows = [r for r in csv.reader(f) if r and not r[0].startswith("%")]
    names = [
        "mesh", "dofs", *POINTS,
        *(f"flux_{b}_W_per_m" for b in FLOWS),
    ]  # fmt: skip
    return [dict(zip(names, map(float, r), strict=True)) for r in rows]


def relative(diff: float, ref: float) -> str:
    """Relative difference ``diff / |ref|`` as text, ``n/a`` when ``ref`` is about zero."""
    return "n/a" if abs(ref) < TINY else f"{diff / abs(ref):+.1e}"


def _omphys(size: str, work: Path) -> dict[str, float]:
    from omphys.interfaces.api import run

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


def render(results: list[dict[str, float]], reference: list[dict[str, float]]) -> list[str]:
    """Lines of ``comparison.md``: Omphys, Omphys - reference and the reference's spread."""
    best = reference[-1]
    lines = [
        "Differences Δ = Omphys - reference (finest reference mesh); relative = Δ / |reference|;"
        " reference spread: largest difference between its meshes and its finest one.",
        "",
        "| quantity | "
        + " | ".join(f"Omphys {s}" for s in SIZES)
        + " | "
        + " | ".join(f"Δ {s}" for s in SIZES)
        + f" | relative Δ {SIZES[-1]} | reference spread |",
        "|---|" + "---|" * (2 * len(SIZES) + 2),
    ]
    rows = [(name, name, name, "{:.3f}") for name in POINTS] + [
        (f"heat flow {o} (W/m)", o, f"flux_{b}_W_per_m", "{:.2f}") for b, o in FLOWS.items()
    ]
    for label, key, column, fmt in rows:
        ref = best[column]
        spread = max(abs(r[column] - ref) for r in reference[:-1])
        cells = [fmt.format(r[key]) for r in results]
        cells += [fmt.replace("{:", "{:+").format(r[key] - ref) for r in results]
        cells += [relative(results[-1][key] - ref, ref), fmt.format(spread)]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    lines.append(
        "| Newton iterations | "
        + " | ".join(f"{r['newton']:.0f}" for r in results)
        + " |" + " |" * (len(SIZES) + 2)
    )  # fmt: skip
    return lines


def main() -> None:
    """Solve, compare and write ``comparison.md``."""
    reference = reference_rows()
    with tempfile.TemporaryDirectory() as tmp:
        results = [_omphys(size, Path(tmp)) for size in SIZES]
    lines = render(results, reference)
    (HERE / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

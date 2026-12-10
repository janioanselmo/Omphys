"""Compare Omphys with COMSOL 6.4 on the radiant oven warming up (ADR 0022, test 13).

Run in the FEM environment, from the repository root::

    python benchmarks/validation/radiant_oven_comsol/compare_transient.py

It solves ``examples/thermal/radiant_oven/warm_up.yaml`` (one patch per facet, P2,
Crank-Nicolson) on the three mesh sizes of the COMSOL reference (10, 5 and 2.5 mm) with
steps of 30 s, and the 2.5 mm mesh again with 15 s, samples the same points every 15 min
and the boundary flows at the end, and writes ``comparison_transient.md`` next to this
file (``--reuse`` rereads the Omphys numbers of the last run from ``results/``). The COMSOL
numbers are in ``reference/comsol/results/transient.csv`` (made by
``RadiantOvenTransient.java``).

Omphys's Crank-Nicolson reports a boundary ``heat_flow`` as the mean over the last step,
at its middle (7185 s with 30 s steps, 7192.5 s with 15 s); COMSOL outputs those
instants, so nothing is interpolated. ``net_radiation`` is at the end (7200 s).
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).parent
EXAMPLE = HERE.parents[2] / "examples" / "thermal" / "radiant_oven"
COMSOL = HERE / "reference" / "comsol" / "results" / "transient.csv"
SAVED = HERE / "results" / "omphys_transient.json"  # git-ignored; reread with --reuse
VARIANTS = (("10 mm", "30 s"), ("5 mm", "30 s"), ("2.5 mm", "30 s"), ("2.5 mm", "15 s"))
TIMES = (900.0, 1800.0, 3600.0, 5400.0, 7200.0)  # s, compared
PROBES = (  # Omphys probe: COMSOL column
    ("heater_centre", "T_heater_centre_K"),
    ("load_centre", "T_load_centre_K"),
    ("load_top", "T_load_top_K"),
    ("load_bottom", "T_load_bottom_K"),
    ("wall_top_mid", "T_wall_top_mid_K"),
    ("wall_right_mid", "T_wall_right_mid_K"),
)
FLOWS = (  # COMSOL boundary selection: Omphys boundary
    ("b_heater", "heater_surface"),
    ("b_load", "load_surface"),
    ("b_wall_top", "wall_top"),
    ("b_wall_bottom", "wall_bottom"),
    ("b_wall_left", "wall_left"),
    ("b_wall_right", "wall_right"),
    ("b_out_top", "outside_top"),
    ("b_out_bottom", "outside_bottom"),
    ("b_out_left", "outside_left"),
    ("b_out_right", "outside_right"),
)
RADIATING = 6  # the first FLOWS are the enclosure's surfaces


def comsol_rows() -> list[dict[str, float]]:
    """Every row of COMSOL's ``transient.csv``, by column name."""
    with COMSOL.open() as f:
        rows = [r for r in csv.reader(f) if r and not r[0].startswith("%")]
    names = [
        "mesh", "dofs", "rtol", "time_s", *(c for _, c in PROBES),
        *(f"flux_{b}_W_per_m" for b, _ in FLOWS),
    ]  # fmt: skip
    return [dict(zip(names, map(float, r), strict=True)) for r in rows]


def comsol_at(time: float, mesh: int = 2, rtol: float = 1e-6) -> dict[str, float]:
    """COMSOL's row at ``time`` (s) on run ``mesh`` with tolerance ``rtol``.

    Runs: 0 = 10 mm, 1 = 5 mm, 2 = 2.5 mm (``rtol`` 1e-6); 3 = 2.5 mm with ``rtol`` 1e-4.
    """
    (row,) = (
        r
        for r in comsol_rows()
        if r["mesh"] == mesh and r["rtol"] == rtol and abs(r["time_s"] - time) < 1e-9
    )
    return row


def omphys_values(report: object, results: Path) -> dict[str, float]:
    """Probe temperatures (``<probe>@<time>``) and boundary flows of a finished run."""
    values: dict[str, float] = {}
    (probes,) = results.glob("*_heat_probes.csv")
    with probes.open() as f:
        for row in csv.DictReader(f):
            values[f"{row['probe']}@{float(row['time [s]']):g}"] = float(row["temperature [K]"])
    for entry in report.manifest["boundary_quantities"]:  # type: ignore[attr-defined]
        values[f"{entry['name']}:{entry['boundary']}"] = float(entry["value"])
    return values


def _omphys(size: str, step: str, work: Path) -> dict[str, float]:
    from omphys.interfaces.api import run

    text = (EXAMPLE / "warm_up.yaml").read_text(encoding="utf-8")
    text = text.replace("max_size: 10 mm", f"max_size: {size}")
    text = text.replace("step: 30 s}", f"step: {step}}}")
    text = text.replace("output_every: 30", f"output_every: {round(900 / float(step[:-2]))}")
    text = text.replace("cad: oven.step", f"cad: {(EXAMPLE / 'oven.step').as_posix()}")
    tag = f"{size}_{step}".replace(" ", "").replace(".", "_")
    model = work / f"warm_up_{tag}.yaml"
    model.write_text(text, encoding="utf-8")
    report = run(model, work / model.stem)
    assert report.ok, [str(p) for p in report.problems]
    values = omphys_values(report, work / model.stem)
    values["newton"] = float(report.result.info.get("newton_iterations", 0.0))
    return values


def main() -> None:
    """Solve, compare and write ``comparison_transient.md``."""
    if "--reuse" in sys.argv:
        results = json.loads(SAVED.read_text(encoding="utf-8"))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            results = [_omphys(size, step, Path(tmp)) for size, step in VARIANTS]
        SAVED.parent.mkdir(exist_ok=True)
        SAVED.write_text(json.dumps(results, indent=1), encoding="utf-8")
    names = [f"Omphys {s}, {d}" for s, d in VARIANTS]
    lines = [
        "Temperatures (K). COMSOL: 2.5 mm, relative tolerance 1e-6; spread: largest"
        " difference of its 10 and 5 mm meshes and of tolerance 1e-4 from it.",
        "",
        "| probe | t (s) | COMSOL | COMSOL spread | " + " | ".join(names) + " |",
        "|---|---|---|---|" + "---|" * len(names),
    ]
    for time in TIMES:
        best = comsol_at(time)
        others = (comsol_at(time, 0), comsol_at(time, 1), comsol_at(time, 3, 1e-4))
        for probe, column in PROBES:
            spread = max(abs(o[column] - best[column]) for o in others)
            cells = [f"{r[f'{probe}@{time:g}']:.3f}" for r in results]
            lines.append(
                f"| {probe} | {time:g} | {best[column]:.3f} | {spread:.3f} | "
                + " | ".join(cells)
                + " |"
            )
    lines += [
        "",
        "Boundary heat flows (W/m), mean over Omphys's last step, at its middle; COMSOL at"
        " that instant (7185 s for 30 s steps, 7192.5 s for 15 s).",
        "",
        "| boundary | COMSOL 7185 s | COMSOL 7192.5 s | " + " | ".join(names) + " |",
        "|---|---|---|" + "---|" * len(names),
    ]
    a, b = comsol_at(7185.0), comsol_at(7192.5)
    for comsol, omphys in FLOWS:
        key = f"flux_{comsol}_W_per_m"
        cells = [f"{r[f'heat_flow:{omphys}']:.2f}" for r in results]
        lines.append(f"| {omphys} | {a[key]:.2f} | {b[key]:.2f} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "Net radiation (W/m) at 7200 s; COMSOL: total normal flux at 7200 s (on the"
        " radiating surfaces it is the net radiation).",
        "",
        "| boundary | COMSOL 7200 s | " + " | ".join(names) + " |",
        "|---|---|" + "---|" * len(names),
    ]
    end = comsol_at(7200.0)
    for comsol, omphys in FLOWS[:RADIATING]:
        key = f"flux_{comsol}_W_per_m"
        cells = [f"{r[f'net_radiation:{omphys}']:.2f}" for r in results]
        lines.append(f"| {omphys} | {end[key]:.2f} | " + " | ".join(cells) + " |")
    (HERE / "comparison_transient.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

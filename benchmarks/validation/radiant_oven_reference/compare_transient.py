"""Compare Omphys with the reference solution on the radiant oven warming up (ADR 0022).

Run in the FEM environment, from the repository root::

    python benchmarks/validation/radiant_oven_reference/compare_transient.py

It solves ``examples/thermal/radiant_oven/warm_up.yaml`` (one patch per facet, P2,
Crank-Nicolson) on the three mesh sizes of the reference (10, 5 and 2.5 mm) with
steps of 30 s, and the 2.5 mm mesh again with 15 s, samples the same points every 15 min
and the boundary flows at the end, and writes ``comparison_transient.md`` next to this
file (``--reuse`` rereads the Omphys numbers of the last run from ``results/``). The
reference numbers are private and not distributed: ``reference/transient.local.csv``
(git-ignored). The output holds only Omphys's values, their differences from the
reference and the reference's own spread, never the reference's values.

Omphys's Crank-Nicolson reports a boundary ``heat_flow`` as the mean over the last step,
at its middle (7185 s with 30 s steps, 7192.5 s with 15 s); the reference outputs those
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
REFERENCE = HERE / "reference" / "transient.local.csv"  # private, git-ignored
SAVED = HERE / "results" / "omphys_transient.json"  # git-ignored; reread with --reuse
VARIANTS = (("10 mm", "30 s"), ("5 mm", "30 s"), ("2.5 mm", "30 s"), ("2.5 mm", "15 s"))
TIMES = (900.0, 1800.0, 3600.0, 5400.0, 7200.0)  # s, compared
PROBES = (  # Omphys probe: reference column
    ("heater_centre", "T_heater_centre_K"),
    ("load_centre", "T_load_centre_K"),
    ("load_top", "T_load_top_K"),
    ("load_bottom", "T_load_bottom_K"),
    ("wall_top_mid", "T_wall_top_mid_K"),
    ("wall_right_mid", "T_wall_right_mid_K"),
)
FLOWS = (  # boundary name in the reference table: Omphys boundary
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


TINY = 1e-6  # below this |reference| a relative difference is meaningless
SPREAD_RUNS = ((0, 1e-6), (1, 1e-6), (3, 1e-4))  # compared with the best run (2, 1e-6)


def reference_rows() -> list[dict[str, float]]:
    """Every row of the private reference table, by column name."""
    if not REFERENCE.exists():
        raise SystemExit(
            f"{REFERENCE} not found: the reference tables are private and not distributed."
        )
    with REFERENCE.open() as f:
        rows = [r for r in csv.reader(f) if r and not r[0].startswith("%")]
    names = [
        "mesh", "dofs", "rtol", "time_s", *(c for _, c in PROBES),
        *(f"flux_{b}_W_per_m" for b, _ in FLOWS),
    ]  # fmt: skip
    return [dict(zip(names, map(float, r), strict=True)) for r in rows]


def reference_at(time: float, mesh: int = 2, rtol: float = 1e-6) -> dict[str, float]:
    """Return the reference row at ``time`` (s) on run ``mesh`` with relative tolerance ``rtol``.

    Runs: 0 = 10 mm, 1 = 5 mm, 2 = 2.5 mm (``rtol`` 1e-6); 3 = 2.5 mm with ``rtol`` 1e-4.
    """
    (row,) = (
        r
        for r in reference_rows()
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


def relative(diff: float, ref: float) -> str:
    """Relative difference ``diff / |ref|`` as text, ``n/a`` when ``ref`` is about zero."""
    return "n/a" if abs(ref) < TINY else f"{diff / abs(ref):+.1e}"


def _row(
    label: str,
    omphys: list[float],
    refs: list[float],
    spread: float,
    fmt: str,
) -> str:
    """One table row: Omphys per variant, Δ per variant, relative Δ of the last, spread."""
    signed = fmt.replace("{:", "{:+")
    cells = [fmt.format(o) for o in omphys]
    cells += [signed.format(o - r) for o, r in zip(omphys, refs, strict=True)]
    cells += [relative(omphys[-1] - refs[-1], refs[-1]), fmt.format(spread)]
    return f"| {label} | " + " | ".join(cells) + " |"


def render(results: list[dict[str, float]]) -> list[str]:
    """Lines of ``comparison_transient.md``: Omphys, Omphys - reference, reference spread."""
    names = [f"{s}, {d}" for s, d in VARIANTS]
    head = (
        " | ".join(f"Omphys {n}" for n in names)
        + " | "
        + " | ".join(f"Δ {n}" for n in names)
        + f" | relative Δ {names[-1]} | reference spread |"
    )
    rule = "---|" * (2 * len(names) + 2)
    lines = [
        "Differences Δ = Omphys - reference; relative = Δ / |reference|. Reference: its"
        " 2.5 mm mesh, relative tolerance 1e-6; reference spread: largest difference of its"
        " 10 and 5 mm meshes and of tolerance 1e-4 from it.",
        "",
        "Temperatures (K).",
        "",
        "| probe | t (s) | " + head,
        "|---|---|" + rule,
    ]
    for time in TIMES:
        best = reference_at(time)
        others = [reference_at(time, m, t) for m, t in SPREAD_RUNS]
        for probe, column in PROBES:
            spread = max(abs(o[column] - best[column]) for o in others)
            omphys = [r[f"{probe}@{time:g}"] for r in results]
            refs = [best[column]] * len(results)
            lines.append(_row(f"{probe} | {time:g}", omphys, refs, spread, "{:.3f}"))
    mids = [7200.0 - float(d.split()[0]) / 2 for _, d in VARIANTS]  # middle of the last step
    lines += [
        "",
        "Boundary heat flows (W/m), mean over Omphys's last step, at its middle; the"
        " reference at that instant (7185 s for 30 s steps, 7192.5 s for 15 s); spread at"
        " both instants.",
        "",
        "| boundary | " + head,
        "|---|" + rule,
    ]
    at_mid = {t: reference_at(t) for t in set(mids)}
    others_mid = [reference_at(t, m, r) for t in set(mids) for m, r in SPREAD_RUNS]
    for name, omphys_name in FLOWS:
        key = f"flux_{name}_W_per_m"
        spread = max(abs(o[key] - at_mid[o["time_s"]][key]) for o in others_mid)
        omphys = [r[f"heat_flow:{omphys_name}"] for r in results]
        refs = [at_mid[t][key] for t in mids]
        lines.append(_row(omphys_name, omphys, refs, spread, "{:.2f}"))
    lines += [
        "",
        "Net radiation (W/m) at 7200 s; the reference: total normal flux at 7200 s (on the"
        " radiating surfaces it is the net radiation).",
        "",
        "| boundary | " + head,
        "|---|" + rule,
    ]
    end = reference_at(7200.0)
    others_end = [reference_at(7200.0, m, t) for m, t in SPREAD_RUNS]
    for name, omphys_name in FLOWS[:RADIATING]:
        key = f"flux_{name}_W_per_m"
        spread = max(abs(o[key] - end[key]) for o in others_end)
        omphys = [r[f"net_radiation:{omphys_name}"] for r in results]
        lines.append(_row(omphys_name, omphys, [end[key]] * len(results), spread, "{:.2f}"))
    return lines


def main() -> None:
    """Solve, compare and write ``comparison_transient.md``."""
    reference_rows()  # fail early when the private tables are missing
    if "--reuse" in sys.argv:
        results = json.loads(SAVED.read_text(encoding="utf-8"))
    else:
        with tempfile.TemporaryDirectory() as tmp:
            results = [_omphys(size, step, Path(tmp)) for size, step in VARIANTS]
        SAVED.parent.mkdir(exist_ok=True)
        SAVED.write_text(json.dumps(results, indent=1), encoding="utf-8")
    lines = render(results)
    (HERE / "comparison_transient.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()

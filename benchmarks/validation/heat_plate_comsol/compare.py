"""Compare Omphys runs of this case with the COMSOL reference tables.

Run it with plain Python (no FEM stack needed) after one or more ``omphys run``::

    python benchmarks/validation/heat_plate_comsol/compare.py [RUN_DIR ...]

Each ``RUN_DIR`` holds a ``manifest.json`` written by ``omphys run``; without arguments
every ``results/*/manifest.json`` of the case folder is used. The reference is COMSOL's
finest mesh (Extra fine) in ``reference/comsol/results/``; the column ``comsol_spread`` is
the change from COMSOL's Finer to its Extra fine mesh, a bound on COMSOL's own
discretisation error.

Compared now (what the manifest holds):

- stationary: largest and smallest temperature, heat flow through ``cold`` and ``top`` and
  their sum (the source is 20 W);
- transient: heat flow through ``cold`` and ``top`` at the instants the manifest reports.
  With Crank-Nicolson the flow is the mean over the last step, reported at the middle of
  the step (e.g. 299.5 s); COMSOL's table (every 30 s) is interpolated to that instant with
  the quadratic through the three nearest output times.

COMSOL's transient table has no temperature extremes, so the transient largest temperature
of Omphys is not compared. Point and line temperatures need probes (see ``probe_rows``).

The table is printed and written to ``comparison.csv`` and ``comparison.md`` next to this
script.
"""

from __future__ import annotations

import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path

CASE = Path(__file__).resolve().parent
COMSOL = CASE / "reference" / "comsol" / "results"
FINEST = 3  # COMSOL mesh index: 0 Normal, 1 Fine, 2 Finer, 3 Extra fine

Table = list[dict[str, float]]


@dataclass(frozen=True, slots=True)
class Row:
    """One compared quantity of one run."""

    run: str
    study: str
    quantity: str
    unit: str
    time_s: float | None
    omphys: float
    comsol: float
    comsol_spread: float | None

    @property
    def difference(self) -> float:
        """Omphys minus COMSOL, in ``unit``."""
        return self.omphys - self.comsol

    @property
    def relative_error(self) -> float:
        """Difference relative to the COMSOL value (dimensionless)."""
        return self.difference / abs(self.comsol)


def read_table(path: Path) -> list[dict[str, float]]:
    """Read a COMSOL table export: ``%`` header lines, the last one naming the columns."""
    header: list[str] = []
    rows: list[dict[str, float]] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("%"):
                header = [name.strip() for name in line[1:].split(",")]
                continue
            if line.strip():
                values = next(csv.reader([line]))
                rows.append({k: float(v) for k, v in zip(header, values, strict=True)})
    return rows


def quadratic_at(times: list[float], values: list[float], t: float) -> float:
    """Interpolate ``values(times)`` at ``t`` with the quadratic through the nearest points."""
    if len(times) < 3:
        raise ValueError("need at least three samples")
    nearest = sorted(range(len(times)), key=lambda i: abs(times[i] - t))[:3]
    result = 0.0
    for i in nearest:
        weight = 1.0
        for j in nearest:
            if j != i:
                weight *= (t - times[j]) / (times[i] - times[j])
        result += weight * values[i]
    return result


def comsol_reference() -> tuple[dict[str, float], dict[str, float], dict[int, Table]]:
    """Return COMSOL stationary values (finest mesh), their mesh spread and the transient.

    The transient is returned per mesh index (rows in time order).
    """
    stationary = {int(r["mesh"]): r for r in read_table(COMSOL / "stationary.csv")}
    finest, finer = stationary[FINEST], stationary[FINEST - 1]
    spread = {key: finer[key] - finest[key] for key in finest}
    transient: dict[int, Table] = {}
    for r in read_table(COMSOL / "transient.csv"):
        transient.setdefault(int(r["mesh"]), []).append(r)
    return finest, spread, transient


def transient_at(rows: list[dict[str, float]], key: str, time: float) -> float:
    """COMSOL transient column ``key`` interpolated at ``time`` (s)."""
    return quadratic_at([r["time_s"] for r in rows], [r[key] for r in rows], time)


def compare_run(run_dir: Path) -> list[Row]:
    """Compare one Omphys run (its ``manifest.json``) with the COMSOL reference."""
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    finest, spread, transient = comsol_reference()
    run = run_dir.name
    rows: list[Row] = []

    # Stationary extremes: the field summary without a time is the stationary one.
    for field in manifest["fields"]:
        if field["name"] != "temperature" or "time" in field:
            continue
        for extreme, key in (("max", "T_max_K"), ("min", "T_min_K")):
            rows.append(
                Row(
                    run,
                    "steady",
                    f"T {extreme}",
                    "K",
                    None,
                    field[extreme],
                    finest[key],
                    spread[key],
                )
            )

    # Boundary heat flows.
    steady_total = 0.0
    for item in manifest["boundary_quantities"]:
        if item["name"] != "heat_flow":
            continue
        key = f"heat_flow_{item['boundary']}_W"
        time = item.get("time")
        if time is None:
            steady_total += item["value"]
            rows.append(
                Row(
                    run,
                    item["study"],
                    f"heat flow {item['boundary']}",
                    "W",
                    None,
                    item["value"],
                    finest[key],
                    spread[key],
                )
            )
        else:
            reference = transient_at(transient[FINEST], key, time)
            transient_spread = transient_at(transient[FINEST - 1], key, time) - reference
            rows.append(
                Row(
                    run,
                    item["study"],
                    f"heat flow {item['boundary']}",
                    "W",
                    time,
                    item["value"],
                    reference,
                    transient_spread,
                )
            )
    if any(r.quantity.startswith("heat flow") and r.time_s is None for r in rows):
        rows.append(
            Row(
                run,
                "steady",
                "heat flow cold + top",
                "W",
                None,
                steady_total,
                finest["heat_flow_cold_W"] + finest["heat_flow_top_W"],
                None,
            )
        )
    rows.extend(probe_rows(manifest, run))
    return rows


def probe_rows(manifest: dict[str, object], run: str) -> list[Row]:
    """Compare point and line temperatures (TODO: needs probes in Omphys).

    TODO(probes): once ``omphys run`` writes the YAML ``probes:`` (being implemented on
    another branch), add to ``model.yaml`` the four points of the README
    (``copper_centre``, ``plate_middle``, ``near_cold_face``, ``top_far``) and the line
    y = 10 mm, z = 5 mm, 0 <= x <= 100 mm (101 points), then compare here:

    - stationary points with ``stationary.csv`` columns ``T_<name>_K`` (mesh ``FINEST``);
    - transient points every 30 s with ``transient.csv`` (same column names, ``time_s``);
    - the line with ``cutline.csv`` (columns ``mesh, x_m, T_K``): largest and RMS
      difference along x.

    Until then there is nothing to compare and this returns no rows.
    """
    del manifest, run
    return []


def run_summary(run_dir: Path) -> list[str]:
    """Describe one run: element degree, mesh, unknowns, time steps and run time (s)."""
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    engine = manifest["engine"]
    degree = manifest["physics"]["heat"].get("discretization", {}).get("degree", 1)
    return [
        run_dir.name,
        f"P{degree}",
        str(manifest["mesh"]["cells"]),
        str(engine["unknowns"]),
        str(engine.get("time_steps", "")),
        f"{manifest['elapsed_s']:.1f}",
    ]


def number(value: float | None, digits: int = 6) -> str:
    """Format a number for the tables (empty when missing)."""
    return "" if value is None else f"{value:.{digits}g}"


def main(argv: list[str]) -> int:
    """Compare the given run folders (or every ``results/*``) and write the tables."""
    run_dirs = [Path(a) for a in argv] or sorted(
        p.parent for p in (CASE / "results").glob("*/manifest.json")
    )
    if not run_dirs:
        print("no Omphys results: run `omphys run model.yaml` first", file=sys.stderr)
        return 1
    rows = [row for run_dir in run_dirs for row in compare_run(run_dir)]
    runs = [run_summary(run_dir) for run_dir in run_dirs]

    header = [
        "run",
        "study",
        "quantity",
        "unit",
        "time_s",
        "omphys",
        "comsol",
        "difference",
        "relative_error",
        "comsol_spread",
    ]
    table = [
        [
            r.run,
            r.study,
            r.quantity,
            r.unit,
            number(r.time_s),
            number(r.omphys, 9),
            number(r.comsol, 9),
            number(r.difference, 3),
            f"{r.relative_error:.2e}",
            number(r.comsol_spread, 2),
        ]
        for r in rows
    ]
    with (CASE / "comparison.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(table)
    lines = [
        "| " + " | ".join(header) + " |",
        "|" + " --- |" * len(header),
        *("| " + " | ".join(cells) + " |" for cells in table),
    ]
    run_header = ["run", "degree", "cells", "unknowns", "time_steps", "elapsed_s"]
    run_lines = [
        "| " + " | ".join(run_header) + " |",
        "|" + " --- |" * len(run_header),
        *("| " + " | ".join(cells) + " |" for cells in runs),
    ]
    markdown = "\n".join(lines)
    (CASE / "comparison.md").write_text(
        "<!-- Written by compare.py; do not edit by hand. -->\n\n"
        + "\n".join(run_lines)
        + "\n\n"
        + markdown
        + "\n",
        encoding="utf-8",
    )
    print("\n".join(run_lines) + "\n")
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

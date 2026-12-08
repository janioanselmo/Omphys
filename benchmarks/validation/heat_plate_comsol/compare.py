"""Compare Omphys runs of this case with the COMSOL reference tables.

Run it with plain Python (no FEM stack needed) after one or more ``omphys run``::

    python benchmarks/validation/heat_plate_comsol/compare.py [RUN_DIR ...]

Each ``RUN_DIR`` holds a ``manifest.json`` written by ``omphys run``; without arguments
every ``results/*/manifest.json`` of the case folder is used. The reference is COMSOL's
finest mesh (Extra fine) in ``reference/comsol/results/``; the column ``comsol_spread`` is
the change from COMSOL's Finer to its Extra fine mesh, a bound on COMSOL's own
discretisation error.

Compared (from the manifest and the probe CSV files next to it):

- stationary: largest and smallest temperature, heat flow through ``cold`` and ``top`` and
  their sum (the source is 20 W), temperature at the four points of ``model.yaml``;
- transient: heat flow through ``cold`` and ``top`` at the instants the manifest reports.
  With Crank-Nicolson the flow is the mean over the last step, reported at the middle of
  the step (e.g. 299.5 s); COMSOL's table (every 30 s) is interpolated to that instant with
  the quadratic through the three nearest output times. Temperature at the four points at
  every instant both codes output (30 s, 60 s, ..., 300 s), without interpolation;
- the stationary cut line (y = 10 mm, z = 5 mm): largest and RMS difference along x, with
  COMSOL's own Finer minus Extra fine spread along the same line as the yardstick.

COMSOL's transient table has no temperature extremes, so the transient largest temperature
of Omphys is not compared.

The tables are printed and written to ``comparison.csv`` (one row per quantity),
``comparison_line.csv`` (one row per run) and ``comparison.md`` next to this script.
"""

from __future__ import annotations

import csv
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
    rows.extend(probe_rows(manifest, run_dir))
    return rows


POINTS = ("copper_centre", "plate_middle", "near_cold_face", "top_far")
LINE = "cut_line"
TIME_TOLERANCE = 1e-6  # s, to match an Omphys output instant with COMSOL's


def read_probes(manifest: dict[str, Any], run_dir: Path) -> dict[str, list[dict[str, str]]]:
    """Rows of each study's probe CSV file of the temperature, keyed by study name.

    The manifest names the files (``file``); they are looked up by name in ``run_dir``,
    so the comparison also works on results copied from another machine.
    """
    files: dict[str, Path] = {}
    for item in manifest.get("probes", []):
        if item["field"] == "temperature" and "file" in item:
            name = item["file"].replace("\\", "/").rsplit("/", 1)[-1]
            files[item["study"]] = run_dir / name
    tables: dict[str, list[dict[str, str]]] = {}
    for study, path in files.items():
        with path.open(encoding="utf-8", newline="") as handle:
            tables[study] = list(csv.DictReader(handle))
    return tables


def probe_rows(manifest: dict[str, Any], run_dir: Path) -> list[Row]:
    """Compare the temperature at the four points with COMSOL.

    Stationary: ``stationary.csv`` columns ``T_<point>_K``. Transient: ``transient.csv``
    at the instants both codes output (every 30 s; ``t = 0`` is skipped, both start from
    20 degC). The spread is COMSOL Finer minus Extra fine at the same point and instant.
    """
    finest, spread, transient = comsol_reference()
    by_time = {r["time_s"]: r for r in transient[FINEST]}
    by_time_finer = {r["time_s"]: r for r in transient[FINEST - 1]}
    run = run_dir.name
    rows: list[Row] = []
    for study, table in read_probes(manifest, run_dir).items():
        for sample in table:
            name = sample["probe"]
            if name not in POINTS:
                continue
            key = f"T_{name}_K"
            value = float(sample["temperature [K]"])
            if study == "steady":
                rows.append(
                    Row(run, study, f"T {name}", "K", None, value, finest[key], spread[key])
                )
                continue
            time = float(sample["time [s]"])
            match = [t for t in by_time if t > 0 and abs(t - time) < TIME_TOLERANCE]
            if not match:
                continue
            reference = by_time[match[0]][key]
            rows.append(
                Row(
                    run,
                    study,
                    f"T {name}",
                    "K",
                    time,
                    value,
                    reference,
                    by_time_finer[match[0]][key] - reference,
                )
            )
    return rows


@dataclass(frozen=True, slots=True)
class LineComparison:
    """Stationary temperature on the cut line, Omphys against COMSOL Extra fine (K)."""

    run: str
    points: int
    max_abs: float
    x_at_max_m: float
    rms: float
    comsol_spread_max_abs: float
    comsol_spread_rms: float


def linear_at(xs: list[float], values: list[float], x: float) -> float:
    """Interpolate ``values(xs)`` (``xs`` increasing) linearly at ``x``."""
    for i in range(len(xs) - 1):
        if xs[i] <= x <= xs[i + 1]:
            weight = (x - xs[i]) / (xs[i + 1] - xs[i])
            return (1.0 - weight) * values[i] + weight * values[i + 1]
    raise ValueError(f"x = {x} m outside [{xs[0]}, {xs[-1]}] m")


def line_comparison(manifest: dict[str, Any], run_dir: Path) -> LineComparison | None:
    """Compare the stationary cut line with COMSOL's ``cutline.csv``.

    Omphys is taken at COMSOL's x positions: directly where the line points coincide
    (``model.yaml`` puts them there), otherwise by linear interpolation of the Omphys
    samples. ``None`` if the run has no stationary samples of the line.
    """
    samples = [s for s in read_probes(manifest, run_dir).get("steady", []) if s["probe"] == LINE]
    if not samples:
        return None
    samples.sort(key=lambda s: int(s["index"]))
    xs = [float(s["x [m]"]) for s in samples]
    temperatures = [float(s["temperature [K]"]) for s in samples]
    comsol: dict[int, Table] = {}
    for r in read_table(COMSOL / "cutline.csv"):
        comsol.setdefault(int(r["mesh"]), []).append(r)
    finest, finer = comsol[FINEST], comsol[FINEST - 1]
    differences: list[tuple[float, float]] = []
    for r in finest:
        x = r["x_m"]
        same = [t for xi, t in zip(xs, temperatures, strict=True) if abs(xi - x) < 1e-12]
        value = same[0] if same else linear_at(xs, temperatures, x)
        differences.append((x, value - r["T_K"]))
    spreads = [b["T_K"] - a["T_K"] for a, b in zip(finest, finer, strict=True)]
    x_worst, worst = max(differences, key=lambda d: abs(d[1]))
    count = len(differences)
    return LineComparison(
        run_dir.name,
        count,
        abs(worst),
        x_worst,
        math.sqrt(sum(d * d for _, d in differences) / count),
        max(abs(d) for d in spreads),
        math.sqrt(sum(d * d for d in spreads) / count),
    )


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
    line_header = [
        "run",
        "points",
        "max_abs_difference_K",
        "x_at_max_m",
        "rms_difference_K",
        "comsol_spread_max_abs_K",
        "comsol_spread_rms_K",
    ]
    line_table = [
        [
            c.run,
            str(c.points),
            number(c.max_abs, 3),
            number(c.x_at_max_m, 3),
            number(c.rms, 3),
            number(c.comsol_spread_max_abs, 3),
            number(c.comsol_spread_rms, 3),
        ]
        for c in (line_comparison(_manifest(d), d) for d in run_dirs)
        if c is not None
    ]
    with (CASE / "comparison_line.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(line_header)
        writer.writerows(line_table)
    line_lines = [
        "| " + " | ".join(line_header) + " |",
        "|" + " --- |" * len(line_header),
        *("| " + " | ".join(cells) + " |" for cells in line_table),
    ]
    markdown = "\n".join(lines)
    (CASE / "comparison.md").write_text(
        "<!-- Written by compare.py; do not edit by hand. -->\n\n"
        + "\n".join(run_lines)
        + "\n\nStationary cut line (y = 10 mm, z = 5 mm), Omphys - COMSOL Extra fine at "
        + "COMSOL's x positions:\n\n"
        + "\n".join(line_lines)
        + "\n\n"
        + markdown
        + "\n",
        encoding="utf-8",
    )
    print("\n".join(run_lines) + "\n")
    print("\n".join(line_lines) + "\n")
    print(markdown)
    return 0


def _manifest(run_dir: Path) -> dict[str, Any]:
    """Read the ``manifest.json`` of a run folder."""
    data: dict[str, Any] = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    return data


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

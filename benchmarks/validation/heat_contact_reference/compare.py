"""Compare Omphys runs of this case with the reference tables.

Run it with plain Python (no FEM stack needed) after one or more ``omphys run``::

    python benchmarks/validation/heat_contact_reference/compare.py [RUN_DIR ...]

Each ``RUN_DIR`` holds a ``manifest.json`` written by ``omphys run``; without arguments
every ``results/*/manifest.json`` of the case folder is used. The reference is an
independent reference solution on its finest mesh (mesh 4 of meshes 0 to 4, coarsest to
finest), read from the private tables ``reference/*.local.csv`` (not distributed); the
column ``reference_spread`` is the change from the reference's mesh 3 to its mesh 4, a
bound on the reference's own discretisation error. The outputs hold only differences
(Omphys minus the reference) and that spread, not the reference's own values.

Compared (from the manifest and the probe CSV files next to it):

- the heat flow through the contact ``joint`` (R_c = 2e-4 m^2 K/W), both manifest
  entries: from copper into steel against the reference's copper energy balance (source minus the
  convective flow through the copper's top face, minus the heat stored in the copper in the
  transient); from steel into copper against minus the same value. The copper-to-steel
  entry also against the reference's own contact flow ``joint_contact_W`` (the integral of h_c
  times the jump, the definition Omphys uses). The reference's surface integrals of the
  conductive flux on each side of the faces (``joint_copper_side_W``,
  ``joint_steel_side_W``) are in the reference tables and the README, not used as the
  reference: they converge slowly (the gradient is singular at the re-entrant edge);
- heat flow through ``cold`` and ``top`` and their sum (the source is 20 W);
- largest and smallest stationary temperature, temperature at the six points of
  ``model.yaml`` (stationary, and transient at every 30 s), and the difference between the
  two points 0.5 mm on each side of the middle of the face x = 20 mm (the jump);
- the stationary diagonal line (0, 0, 5 mm) to (40, 40, 5 mm): largest and RMS difference,
  with the reference's own mesh 3 minus mesh 4 spread along the same line. The point
  x = y = 20 mm lies on the contact (the edge where its two faces meet), where the
  temperature has two values; it is left out.

The transient flows of Omphys (Crank-Nicolson) are the mean over the last step, reported
at its middle (299.5 s with dt 1 s, 299.75 s with dt 0.5 s); the reference outputs exactly those
instants, so nothing is interpolated.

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
REFERENCE = CASE / "reference"
# Reference mesh index: 0 (coarsest) to 4 (finest).
FINEST = 4
POINTS = (
    "copper_centre",
    "copper_corner",
    "steel_corner",
    "plate_middle",
    "copper_face",
    "steel_face",
)
JUMP = ("copper_face", "steel_face")  # 0.5 mm on each side of the contact
ON_CONTACT = 0.02  # m, x = y of the diagonal point on the contact edge (left out)
LINE = "diagonal"
INTERFACE = "joint"
TIME_TOLERANCE = 1e-6  # s, to match an Omphys instant with a reference output time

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
    reference: float
    reference_spread: float | None

    @property
    def difference(self) -> float:
        """Omphys minus the reference, in ``unit``."""
        return self.omphys - self.reference

    @property
    def relative_error(self) -> float:
        """Difference relative to the reference value (dimensionless)."""
        return self.difference / abs(self.reference)


def reference_table(name: str) -> Path:
    """Path of the reference table ``reference/<name>.local.csv``; exit if it is missing.

    The reference tables are private (not distributed with Omphys): the maintainers keep
    them outside git and place them in ``reference/`` as ``*.local.csv`` (git-ignored).
    """
    path = REFERENCE / f"{name}.local.csv"
    if not path.is_file():
        raise SystemExit(
            f"reference table {path} not found: the reference tables are private and not "
            "distributed; place them in reference/ as *.local.csv to run the comparison"
        )
    return path


def read_table(path: Path) -> Table:
    """Read a reference table: ``%`` header lines, the last one naming the columns."""
    header: list[str] = []
    rows: Table = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("%"):
                header = [name.strip() for name in line[1:].split(",")]
                continue
            if line.strip():
                values = next(csv.reader([line]))
                rows.append({k: float(v) for k, v in zip(header, values, strict=True)})
    return rows


def by_mesh(rows: Table) -> dict[int, Table]:
    """Group reference rows by mesh index, keeping their order."""
    grouped: dict[int, Table] = {}
    for row in rows:
        grouped.setdefault(int(row["mesh"]), []).append(row)
    return grouped


def stationary_reference() -> tuple[dict[str, float], dict[str, float]]:
    """Return the reference stationary values on the finest mesh and their mesh spread."""
    stationary = by_mesh(read_table(reference_table("stationary")))
    finest, finer = stationary[FINEST][0], stationary[FINEST - 1][0]
    return finest, {key: finer[key] - finest[key] for key in finest}


def transient_reference(time: float) -> tuple[dict[str, float], dict[str, float]] | None:
    """Return the reference transient row at ``time`` (s), finest mesh, and its spread."""
    transient = by_mesh(read_table(reference_table("transient")))

    def at(rows: Table) -> dict[str, float] | None:
        match = [r for r in rows if abs(r["time_s"] - time) < TIME_TOLERANCE]
        return match[0] if match else None

    finest, finer = at(transient[FINEST]), at(transient[FINEST - 1])
    if finest is None or finer is None:
        return None
    return finest, {key: finer[key] - finest[key] for key in finest}


def flow_key(item: dict[str, Any]) -> tuple[str, str, float]:
    """Quantity name, reference column and sign of a manifest heat-flow entry."""
    boundary = item["boundary"]
    if "from" not in item:
        return f"heat flow {boundary}", f"heat_flow_{boundary}_W", 1.0
    sign = 1.0 if (item["from"], item["to"]) == ("copper", "steel") else -1.0
    return f"heat flow {boundary} from {item['from']} into {item['to']}", "joint_balance_W", sign


def compare_run(run_dir: Path) -> list[Row]:
    """Compare one Omphys run (its ``manifest.json``) with the reference."""
    manifest = read_manifest(run_dir)
    finest, spread = stationary_reference()
    run = run_dir.name
    rows: list[Row] = []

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

    outer_total = 0.0
    for item in manifest["boundary_quantities"]:
        if item["name"] != "heat_flow":
            continue
        quantity, key, sign = flow_key(item)
        time = item.get("time")
        if time is None:
            if "from" not in item:
                outer_total += item["value"]
            row, row_spread = finest, spread
        else:
            found = transient_reference(time)
            if found is None:
                continue
            row, row_spread = found
        rows.append(
            Row(
                run,
                item["study"],
                quantity,
                "W",
                time,
                item["value"],
                sign * row[key],
                sign * row_spread[key],
            )
        )
        if "from" in item and sign > 0:
            rows.append(
                Row(
                    run,
                    item["study"],
                    f"{quantity} (reference: h_c times the jump)",
                    "W",
                    time,
                    item["value"],
                    row["joint_contact_W"],
                    row_spread["joint_contact_W"],
                )
            )
    rows.append(
        Row(
            run,
            "steady",
            "heat flow cold + top",
            "W",
            None,
            outer_total,
            finest["heat_flow_cold_W"] + finest["heat_flow_top_W"],
            None,
        )
    )
    rows.extend(probe_rows(manifest, run_dir))
    return rows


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
    """Compare the temperature at the six points with the reference (``T_<point>_K`` columns).

    Also the jump between ``copper_face`` and ``steel_face``. Transient: at the instants
    both codes output (every 30 s; ``t = 0`` is skipped, both start from 20 degC).
    """
    finest, spread = stationary_reference()
    run = run_dir.name
    rows: list[Row] = []
    for study, table in read_probes(manifest, run_dir).items():
        rows.extend(jump_rows(run, study, table))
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
            found = transient_reference(time) if time > 0 else None
            if found is not None:
                rows.append(
                    Row(run, study, f"T {name}", "K", time, value, found[0][key], found[1][key])
                )
    return rows


def jump_rows(run: str, study: str, table: list[dict[str, str]]) -> list[Row]:
    """Compare ``T(copper_face) - T(steel_face)`` with the reference's, in K.

    The two points are 0.5 mm on each side of the middle of the contact face x = 20 mm:
    the difference is the jump ``R_c q`` there plus the drop over 0.5 mm of each metal.
    """
    finest, spread = stationary_reference()
    values: dict[tuple[float, str], float] = {}
    for sample in table:
        if sample["probe"] in JUMP:
            time = float(sample.get("time [s]") or 0.0)
            values[(time, sample["probe"])] = float(sample["temperature [K]"])
    keys = [f"T_{name}_K" for name in JUMP]
    rows: list[Row] = []
    for time in sorted({t for t, _ in values}):
        jump = values[(time, JUMP[0])] - values[(time, JUMP[1])]
        if study == "steady":
            reference, reference_spread = finest, spread
        else:
            found = transient_reference(time) if time > 0 else None
            if found is None:
                continue
            reference, reference_spread = found
        rows.append(
            Row(
                run,
                study,
                "T copper_face - T steel_face",
                "K",
                None if study == "steady" else time,
                jump,
                reference[keys[0]] - reference[keys[1]],
                reference_spread[keys[0]] - reference_spread[keys[1]],
            )
        )
    return rows


@dataclass(frozen=True, slots=True)
class LineComparison:
    """Stationary temperature on the diagonal, Omphys against the reference's finest mesh (K)."""

    run: str
    points: int
    max_abs: float
    x_at_max_m: float
    rms: float
    reference_spread_max_abs: float
    reference_spread_rms: float


def line_comparison(manifest: dict[str, Any], run_dir: Path) -> LineComparison | None:
    """Compare the stationary diagonal with the reference's ``diagonal`` table (same 81 points).

    The point on the contact edge (x = y = 20 mm, two temperatures) is left out. ``None``
    if the run has no stationary samples of the line.
    """
    samples = [s for s in read_probes(manifest, run_dir).get("steady", []) if s["probe"] == LINE]
    if not samples:
        return None
    samples.sort(key=lambda s: int(s["index"]))
    tables = by_mesh(read_table(reference_table("diagonal")))
    finest, finer = tables[FINEST], tables[FINEST - 1]
    if len(samples) != len(finest):
        raise ValueError(f"{LINE}: {len(samples)} Omphys points, {len(finest)} in the reference")
    differences: list[tuple[float, float]] = []
    spreads: list[float] = []
    for sample, r, coarser in zip(samples, finest, finer, strict=True):
        if abs(float(sample["x [m]"]) - r["x_m"]) > 1e-12:
            raise ValueError(f"{LINE}: point {sample['index']} is not at the reference's x")
        if abs(r["x_m"] - ON_CONTACT) < 1e-9:
            continue
        differences.append((r["x_m"], float(sample["temperature [K]"]) - r["T_K"]))
        spreads.append(coarser["T_K"] - r["T_K"])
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


def read_manifest(run_dir: Path) -> dict[str, Any]:
    """Read the ``manifest.json`` of a run folder."""
    data: dict[str, Any] = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    return data


def run_summary(run_dir: Path) -> list[str]:
    """Describe one run: element degree, mesh, unknowns, time steps and run time (s)."""
    manifest = read_manifest(run_dir)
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


def markdown_table(header: list[str], rows: list[list[str]]) -> list[str]:
    """Lines of a Markdown table."""
    return [
        "| " + " | ".join(header) + " |",
        "|" + " --- |" * len(header),
        *("| " + " | ".join(cells) + " |" for cells in rows),
    ]


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    """Write a CSV file with a header row."""
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def main(argv: list[str]) -> int:
    """Compare the given run folders (or every ``results/*``) and write the tables."""
    run_dirs = [Path(a) for a in argv] or sorted(
        p.parent for p in (CASE / "results").glob("*/manifest.json")
    )
    if not run_dirs:
        print("no Omphys results: run `omphys run model.yaml` first", file=sys.stderr)
        return 1
    rows = [row for run_dir in run_dirs for row in compare_run(run_dir)]

    header = [
        "run",
        "study",
        "quantity",
        "unit",
        "time_s",
        "omphys",
        "difference",
        "relative_error",
        "reference_spread",
    ]
    table = [
        [
            r.run,
            r.study,
            r.quantity,
            r.unit,
            number(r.time_s),
            number(r.omphys, 9),
            number(r.difference, 3),
            f"{r.relative_error:.2e}",
            number(r.reference_spread, 2),
        ]
        for r in rows
    ]
    write_csv(CASE / "comparison.csv", header, table)

    line_header = [
        "run",
        "points",
        "max_abs_difference_K",
        "x_at_max_m",
        "rms_difference_K",
        "reference_spread_max_abs_K",
        "reference_spread_rms_K",
    ]
    line_table = [
        [
            c.run,
            str(c.points),
            number(c.max_abs, 3),
            number(c.x_at_max_m, 3),
            number(c.rms, 3),
            number(c.reference_spread_max_abs, 3),
            number(c.reference_spread_rms, 3),
        ]
        for c in (line_comparison(read_manifest(d), d) for d in run_dirs)
        if c is not None
    ]
    write_csv(CASE / "comparison_line.csv", line_header, line_table)

    run_header = ["run", "degree", "cells", "unknowns", "time_steps", "elapsed_s"]
    run_lines = markdown_table(run_header, [run_summary(d) for d in run_dirs])
    line_lines = markdown_table(line_header, line_table)
    lines = markdown_table(header, table)
    (CASE / "comparison.md").write_text(
        "<!-- Written by compare.py; do not edit by hand. -->\n\n"
        + "\n".join(run_lines)
        + "\n\nStationary diagonal (0, 0, 5 mm) to (40, 40, 5 mm), Omphys - reference "
        + "(finest mesh) at the reference's points, the point on the contact edge left out:\n\n"
        + "\n".join(line_lines)
        + "\n\n"
        + "\n".join(lines)
        + "\n",
        encoding="utf-8",
    )
    print("\n".join(run_lines) + "\n")
    print("\n".join(line_lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

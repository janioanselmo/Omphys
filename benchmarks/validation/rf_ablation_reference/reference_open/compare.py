"""Compare Omphys with NGSolve on the radiofrequency ablation (ADR 0054); plain Python.

Reads ``results_ngsolve.json`` (``solve_ngsolve.py``), ``results_exact.json``
(``exact_ngsolve.py``), ``results_published.json`` (``published_ngsolve.py``) and
``results_omphys.json``, and writes ``comparison_open.md`` next to this script. ``--from-runs``
first rebuilds ``results_omphys.json`` from the ``omphys run`` folders of ``../results/`` (written
by ``../run_variants.sh``, ``../run_exact.sh`` and ``../run_published.sh`` in the FEM environment)::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/rf_ablation_reference/reference_open/compare.py [--from-runs]
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / "results"
OUTPUT = HERE / "comparison_open.md"
VOLTAGE = 22.0  # V
NEEDLE = 0.75e-3  # m
POINTS = {  # m, the probes of ../model.yaml
    "tip_end": (0.0, 0.015),
    "below_tip": (0.0, 0.013),
    "beside_1mm": (0.00175, 0.020),
    "beside_tip": (0.002, 0.020),
    "beside_4mm": (0.004, 0.020),
    "beside_shaft": (0.002, 0.027),
}
TIMES = ("20", "40", "60", "80", "100", "120")
# name -> what the columns of the tables say
OMPHYS_RUNS = {
    "coarse_cn1": "coarse mesh, 1 s",
    "middle_cn1": "middle mesh, 1 s",
    "fine_cn1": "fine mesh, 1 s",
    "middle_cn2": "middle mesh, 2 s",
    "middle_cn0.5": "middle mesh, 0.5 s",
    "middle_be5": "middle mesh, Euler 5 s",
    "middle_be2.5": "middle mesh, Euler 2.5 s",
    "middle_be1.25": "middle mesh, Euler 1.25 s",
    "example": "the example as it ships",
}
FINEST = "fine_cn1"
EXACT_RUNS = ("exact_tube", "exact_isothermal", "exact_uniform_2", "exact_uniform_1")
EXACT_RUNS += ("exact_uniform_0.5", "exact_held")
KELVINS = ("T_max", *(f"T_{name}" for name in POINTS))
# Tables 1, 4, 5 and 8 of Chang and Nguyen (2004): degC, mm^3, and width by depth in mm.
PUBLISHED = {
    "10V_no_blood": (44.3, 0.0),
    "20V_no_blood": (71.1, 121.0),
    "10V_blood": (42.3, 0.0),
    "20V_blood": (60.7, 4.0),
    "25V_blood": (79.7, 131.0),
}
BEYOND = ("25V_blood", "30V_excised")  # above 100 degC, outside the model: not run in Omphys
MEASURED = {
    "20V_excised": ("0 x 0", "0 x 0"),
    "25V_excised": ("4 x 5", "5 x 6"),
    "30V_excised": ("10 x 21", "10 x 22"),
}


# --------------------------------------------------------------------------- the Omphys side


def read_field(run: Path, stem: str, index: int) -> tuple[Any, Any, Any]:
    """Points (m), triangles and vertex values of one instant of a VTK output in one piece."""
    piece = ElementTree.parse(run / f"{stem}_p0_{index:06d}.vtu").getroot().find(".//Piece")
    if piece is None:
        raise ValueError(f"{run}: no piece in {stem} at output {index}")

    def numbers(path: str) -> Any:
        node = piece.find(path)
        if node is None or node.text is None:
            raise ValueError(f"{run}: {stem} has no {path}")
        return np.array(node.text.split(), dtype=float)

    points = numbers("Points/DataArray").reshape(-1, 3)[:, :2]
    cells = numbers("Cells/DataArray[@Name='connectivity']").astype(int).reshape(-1, 3)
    return points, cells, numbers("PointData/DataArray[@Name='thermal_damage']")


def lesion(points: Any, cells: Any, damage: Any) -> dict[str, float]:
    """Volume (m^3) and size (m) of the set ln D >= 0, ln D linear in each triangle."""
    value = np.log(np.maximum(damage, 1e-300))
    volume, contour = 0.0, []
    for cell in cells[(value[cells] >= 0).any(axis=1)]:
        polygon = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            a, b = cell[i], cell[j]
            if value[a] >= 0:
                polygon.append(points[a])
            if (value[a] >= 0) != (value[b] >= 0):
                cut = points[a] + value[a] / (value[a] - value[b]) * (points[b] - points[a])
                polygon.append(cut)
                contour.append(cut)
        for k in range(1, len(polygon) - 1):  # 2 pi r is linear: exact at the centroid
            p, q, s = polygon[0], polygon[k], polygon[k + 1]
            area = abs((q[0] - p[0]) * (s[1] - p[1]) - (s[0] - p[0]) * (q[1] - p[1])) / 2
            volume += 2 * math.pi * (p[0] + q[0] + s[0]) / 3 * area
    if not contour:
        return {"volume": 0.0, "widest": 0.0, "bottom": math.nan, "top": math.nan}
    line = np.array(contour)
    axis = line[line[:, 0] < 1e-9, 1]
    needle = line[np.abs(line[:, 0] - NEEDLE) < 1e-9, 1]
    return {
        "volume": volume,
        "widest": float(line[:, 0].max()),
        "bottom": float(axis.min()),
        "top": float(needle.max()) if needle.size else math.nan,
    }


def at_point(points: Any, cells: Any, values: Any, point: tuple[float, float]) -> float:
    """Value at a point of a field linear in each triangle."""
    a, b, c = (points[cells[:, k]] for k in range(3))
    u, v, w = b - a, c - a, np.array(point) - a
    det = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    s = (w[:, 0] * v[:, 1] - w[:, 1] * v[:, 0]) / det
    t = (u[:, 0] * w[:, 1] - u[:, 1] * w[:, 0]) / det
    best = int(np.argmax(np.minimum(np.minimum(s, t), 1 - s - t)))
    corner = values[cells[best]]
    return float(corner[0] * (1 - s[best] - t[best]) + corner[1] * s[best] + corner[2] * t[best])


def rows(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV file of ``omphys run``."""
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def manifest_of(run: Path) -> dict[str, Any]:
    """Manifest of an ``omphys run`` folder."""
    return dict(json.loads((run / "manifest.json").read_text(encoding="utf-8")))


def region_value(manifest: dict[str, Any], name: str) -> float:
    """Total of a quantity over the regions, at the end."""
    return next(
        float(q["value"])
        for q in manifest["region_quantities"]
        if q["name"] == name and q["region"] is None
    )


def joule_power(manifest: dict[str, Any]) -> float:
    """Heat that the coupling gives the tissue at the end (W)."""
    return next(
        float(q["value"])
        for q in manifest["engine"]["coupling"][0]["quantities"]
        if q["name"] == "joule_power" and q["region"] is None
    )


def ablation_run(run: Path) -> dict[str, Any]:
    """Quantities in time of one run of ``../model.yaml`` or of the example."""
    manifest = manifest_of(run)
    series: dict[str, dict[str, float]] = {time: {} for time in TIMES}
    for row in rows(run / "ablation_electric_boundaries.csv"):
        time = f"{float(row['output [s]']):g}"
        if time in series and row["boundary"] == "active_tip" and row["quantity"] == "current":
            current = -float(row["value"])
            series[time].update(current=current, impedance=VOLTAGE / current)
    for row in rows(run / "ablation_tissue_regions.csv"):
        time = f"{float(row['time [s]']):g}"
        if time in series and row["quantity"] == "temperature_max" and not row["region"]:
            series[time]["T_max"] = float(row["value"])
    for row in rows(run / "ablation_tissue_probes.csv"):
        time = f"{float(row['time [s]']):g}"
        if time in series and row["probe"] in POINTS:
            series[time][f"T_{row['probe']}"] = float(row["temperature [K]"])
    for index, time in enumerate(TIMES, start=1):
        points, cells, damage = read_field(run, "ablation_tissue_thermal_damage", index)
        for name, point in POINTS.items():
            series[time][f"lnD_{name}"] = at_point(points, cells, np.log(damage), point)
        size = lesion(points, cells, damage)
        series[time].update({f"lesion_{key}": value for key, value in size.items()})
    last = series[TIMES[-1]]
    last["power"] = joule_power(manifest)
    last["lesion_volume_printed"] = region_value(manifest, "lesion_volume")
    return {
        "cells": manifest["mesh"]["cells"],
        "elapsed_s": manifest["elapsed_s"],
        "series": series,
    }


def exact_run(run: Path) -> dict[str, float]:
    """End values of one run of ``../exact_*.yaml``."""
    manifest = manifest_of(run)
    values: dict[str, float] = {}
    if run.name.startswith(("exact_uniform", "exact_held")):
        damage = next(f for f in manifest["fields"] if f["name"] == "thermal_damage")
        return {"T": region_value(manifest, "temperature_max"), "D": float(damage["max"])}
    summary = tools.omphys_summary(run)["studies"]["main"]
    if run.name == "exact_tube":  # 2 mm of the 10 mm of needle
        values["current"] = -5 * summary["boundary"]["current:needle"]
        values["power"] = 5 * joule_power(manifest)
        for name in ("needle", "at_3mm", "at_5mm", "at_10mm"):
            values[f"T_{name}"] = summary["probes"][f"temperature:{name}"]
        return values
    values["T_max"] = region_value(manifest, "temperature_max")
    for name in ("below_tip", "beside_1mm", "beside_tip", "beside_4mm", "beside_shaft"):
        values[f"T_{name}"] = summary["probes"][f"temperature:{name}"]
        values[f"V_{name}"] = summary["probes"][f"electric_potential:{name}"]
    return values


def published_run(run: Path) -> dict[str, float]:
    """End values of one run of ``../published.yaml``."""
    manifest = manifest_of(run)
    size = lesion(*read_field(run, "ablation_tissue_thermal_damage", 1))
    current = [
        -float(row["value"])
        for row in rows(run / "ablation_electric_boundaries.csv")
        if row["boundary"] == "active_tip" and row["quantity"] == "current"
    ]
    dead = size["volume"] > 0
    return {
        "T_max": region_value(manifest, "temperature_max"),
        "current_first": current[0],
        "current": current[-1],
        "lesion_volume": size["volume"],
        "lesion_volume_printed": region_value(manifest, "lesion_volume"),
        "lesion_width": 2 * size["widest"],
        "lesion_depth": size["top"] - size["bottom"] if dead else 0.0,
    }


def omphys_from_runs() -> dict[str, Any]:
    """Rebuild the Omphys summary from ``../results/``."""
    version = manifest_of(RESULTS / FINEST)["omphys_version"]
    return {
        "code": "Omphys",
        "versions": {"omphys": f"{version}, main of 2026-12-29 (dolfinx 0.11.0, WSL2)"},
        "runs": {name: ablation_run(RESULTS / name) for name in OMPHYS_RUNS},
        "exact": {name: exact_run(RESULTS / name) for name in EXACT_RUNS},
        "published": {
            name: published_run(RESULTS / f"published_{name}")
            for name in (*PUBLISHED, *MEASURED)
            if name not in BEYOND
        },
    }


# --------------------------------------------------------------------------- the comparison


def flat(run: dict[str, Any]) -> dict[str, float]:
    """Every quantity of one run at every instant, ``<quantity>@<time>``; the damage as itself."""
    values = {}
    for time, moment in run["series"].items():
        for key, value in moment.items():
            damage = key.startswith("lnD_")
            values[f"{key.removeprefix('ln')}@{time}"] = math.exp(value) if damage else value
    return values


def difference(key: str, value: float, reference: float) -> str:
    """Difference in the form of the tables: kelvins, or relative."""
    if key.startswith("T_"):
        return f"{value - reference:+.4f} K"
    if key.startswith("lnD_"):
        return f"{math.expm1(value - reference):+.1e}"
    return f"{tools.relative(value, reference):+.1e}"


def show(key: str, value: float) -> str:
    """Value of the reference, in the units of the tables."""
    if key.startswith("T_"):
        return f"{value - 273.15:.4f} degC"
    if key.startswith("lnD_"):
        return f"{math.exp(value):.6g}"
    if key == "lesion_volume":
        return f"{value * 1e9:.3f} mm3"
    if key.startswith("lesion_"):
        return f"{value * 1e3:.4f} mm"
    return f"{value:.7g} " + {"current": "A", "power": "W", "impedance": "ohm"}[key]


def run_table(
    keys: list[str], time: str, reference: dict[str, Any], runs: dict[str, dict[str, Any]]
) -> str:
    """One row per quantity at one instant: the yardstick and the difference of each run."""
    base = reference["series"][time]
    body = []
    for key in keys:
        cells = [f"`{key}`", show(key, base[key])]
        for run in runs.values():
            values = run["series"][time]
            cells.append(difference(key, values[key], base[key]) if key in values else "")
        body.append(cells)
    return tools.table(["Quantity", "Yardstick", *runs], body)


def time_table(reference: dict[str, Any], run: dict[str, Any]) -> str:
    """One row per instant: values of the yardstick and differences of one run."""
    keys = ("impedance", "T_max", "T_beside_tip", "lnD_beside_tip", "lesion_volume")
    body = []
    for time in TIMES:
        base, other = reference["series"][time], run["series"][time]
        cells = [time]
        for key in keys:
            if key == "lesion_volume" and base[key] == 0.0:
                cells.append("0")
                continue
            cells.append(f"{show(key, base[key])} ({difference(key, other[key], base[key])})")
        body.append(cells)
    return tools.table(["Time (s)", *(f"`{key}`" for key in keys)], body)


def exact_table(exact: dict[str, Any], omphys: dict[str, Any]) -> str:
    """One row per exact value: the difference of each program."""
    cases = exact["cases"]
    body = []

    def add(case: str, key: str, runs: dict[str, dict[str, float]], label: str) -> None:
        value = cases[case]["exact"][key]
        shown = f"{value - 273.15:.6f} degC" if key.startswith("T") else f"{value:.8g}"
        errors = [f"{n}: {difference(key + '_', r[key], value)}" for n, r in runs.items()]
        body.append([label, shown, "; ".join(errors)])

    tube = {"NGSolve": cases["tube"]["ngsolve"]["order 8"], "Omphys": omphys["exact_tube"]}
    names = {
        "current": "current (A)",
        "power": "Joule power (W)",
        "T_needle": "temperature at the needle",
        "T_at_3mm": "temperature at 3 mm",
        "T_at_5mm": "temperature at 5 mm",
        "T_at_10mm": "temperature at 10 mm",
    }
    for key, name in names.items():
        add("tube", key, tube, f"tube, {name}")
    isothermal = {
        "NGSolve": cases["isothermal"]["ngsolve"]["order 6"],
        "Omphys": omphys["exact_isothermal"],
    }
    add("isothermal", "T_max", isothermal, "isothermal needle, highest temperature")
    uniform = {f"NGSolve {n}": run for n, run in cases["uniform"]["ngsolve"].items()}
    uniform |= {f"Omphys {s} s": omphys[f"exact_uniform_{s}"] for s in ("2", "1", "0.5")}
    add("uniform", "T", uniform, "even heating, temperature")
    add("uniform", "D", uniform, "even heating, damage")
    held = {"NGSolve": cases["held"]["ngsolve"]["60 steps"], "Omphys": omphys["exact_held"]}
    add("held", "D", held, "50 degC for 600 s, damage")
    return tools.table(["Case and quantity", "Exact", "Difference"], body)


def published_tables(published: dict[str, Any], omphys: dict[str, Any]) -> str:
    """Tabulate the published ablations: the paper, NGSolve and Omphys."""

    def cells(run: dict[str, float] | None) -> tuple[str, str, str]:
        if run is None:
            return ("", "", "")
        width, depth = run["lesion_width"] * 1e3, run["lesion_depth"] * 1e3
        volume = run.get("lesion_volume_printed", run["lesion_volume"]) * 1e9
        return (f"{run['T_max'] - 273.15:.2f}", f"{volume:.0f}", f"{width:.1f} x {depth:.1f}")

    first, second = [], []
    for name, (temperature, volume) in PUBLISHED.items():
        theirs, ours = cells(published["cases"][name]["p4_n180"]), cells(omphys.get(name))
        label = name.replace("_", " ")
        first.append([label, f"{temperature:g}", f"{volume:g}", *theirs[:2], *ours[:2]])
    for name, (calculated, measured) in MEASURED.items():
        theirs, ours = cells(published["cases"][name]["p4_n180"]), cells(omphys.get(name))
        label = name.replace("_", " ")
        second.append([label, measured, calculated, theirs[2], ours[2], theirs[0], ours[0]])
    header = ["Case", "Paper, highest T (degC)", "Paper, lesion (mm3)"]
    header += ["NGSolve, T", "NGSolve, lesion", "Omphys, T", "Omphys, lesion"]
    header_measured = ["Case", "Measured, width x depth (mm)", "Paper, calculated", "NGSolve"]
    header_measured += ["Omphys", "NGSolve, highest T", "Omphys, highest T"]
    return tools.table(header, first) + "\n\n" + tools.table(header_measured, second)


def comparison() -> str:
    """Return the Markdown comparison."""
    ngsolve = tools.read_json(HERE / "results_ngsolve.json")
    omphys = tools.read_json(HERE / "results_omphys.json")
    yardstick = ngsolve["runs"][ngsolve["yardstick"]]
    keys = ["current", "impedance", "power", *KELVINS, *(f"lnD_{name}" for name in POINTS)]
    keys += ["lesion_volume", "lesion_widest", "lesion_bottom", "lesion_top"]
    own = {name: run for name, run in ngsolve["runs"].items() if run is not yardstick}
    ours = {label: omphys["runs"][name] for name, label in OMPHYS_RUNS.items()}
    sizes = [
        [f"NGSolve {name}", str(run["elements"]), str(run["unknowns"]), str(run["steps"])]
        for name, run in ngsolve["runs"].items()
    ]
    sizes += [[f"Omphys, {label}", str(run["cells"]), "", ""] for label, run in ours.items()]
    stack = ", ".join(f"{k} {v}" for k, v in ngsolve["versions"].items())
    last = TIMES[-1]
    return f"""# Radiofrequency ablation: Omphys and NGSolve (open reference, ADR 0054)

Written by `reference_open/compare.py` from `results_ngsolve.json`, `results_exact.json`,
`results_published.json` ({stack}) and `results_omphys.json` (Omphys
{omphys["versions"]["omphys"]}). Yardstick: **NGSolve order {yardstick["order"]}**,
{yardstick["levels"]} levels of geometric refinement at the ends of the bare tip,
{yardstick["steps"]} time steps. Differences are of each run minus the yardstick: in kelvins for
temperatures, relative for the rest (for the damage `lnD_...` too, of D itself). In the names of
the NGSolve runs, p is the order, l the levels, h the mesh size in mm and n the time steps.

## Parts with an exact answer

Differences from the exact value.

{exact_table(tools.read_json(HERE / "results_exact.json"), omphys["exact"])}

## Runs of the ablation

{tools.table(["Run", "Elements", "Unknowns", "Time steps"], sizes)}

## In time: yardstick, and Omphys on the finest mesh in brackets

{time_table(yardstick, omphys["runs"][FINEST])}

## At {last} s: convergence of NGSolve

{run_table(keys, last, yardstick, own)}

## At {last} s: Omphys

{run_table(keys, last, yardstick, ours)}

The lesion is measured here on the damage written at the vertices of the cells, its logarithm
linear in each cell. The volume that `omphys run` prints, from the damage itself, differs from the
yardstick by {
        tools.relative(
            omphys["runs"][FINEST]["series"][last]["lesion_volume_printed"],
            yardstick["series"][last]["lesion_volume"],
        ):+.1e} on the finest mesh.

## Published ablations (Chang and Nguyen 2004)

{published_tables(tools.read_json(HERE / "results_published.json"), omphys["published"])}
"""


def main(argv: list[str] | None = None) -> None:
    """Write the comparison."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from-runs", action="store_true", help="rebuild results_omphys.json")
    if parser.parse_args(argv).from_runs:
        tools.write_json(HERE / "results_omphys.json", omphys_from_runs())
    OUTPUT.write_text(comparison(), encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT}")


if __name__ == "__main__":
    main()

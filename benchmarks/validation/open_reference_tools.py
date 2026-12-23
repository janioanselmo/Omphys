"""Shared helpers of the open reference scripts (``<case>/reference_open/``, ADR 0054).

The scripts that redo a validation case with an independent open-source code
(scikit-fem, NGSolve) and compare it with Omphys import this module by path::

    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import open_reference_tools as tools

Nothing here needs the FEM stack of Omphys: the Omphys side is read from the files that
``omphys run`` writes (``manifest.json`` and the probe CSV files) or from the JSON summary
committed next to the scripts.
"""

from __future__ import annotations

import csv
import json
import math
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]


# --------------------------------------------------------------------------- linear algebra


def spd_solver(matrix: Any, tolerance: float = 1e-12) -> Callable[[Array, Array | None], Array]:
    """Return ``solve(b, x0)`` for a symmetric positive definite sparse matrix.

    Small systems (up to 20 000 unknowns) are factorised once (SuperLU, minimum degree
    ordering of the symmetric pattern); larger ones use conjugate gradients
    preconditioned by smoothed-aggregation algebraic multigrid (pyamg), with a relative
    residual tolerance ``tolerance``; a solve that misses it stops the script.
    """
    from scipy.sparse.linalg import splu

    matrix = matrix.tocsr()
    if matrix.shape[0] <= 20_000:
        lu = splu(matrix.tocsc(), permc_spec="MMD_AT_PLUS_A")

        def direct(b: Array, x0: Array | None = None) -> Array:
            return np.asarray(lu.solve(b), dtype=float)

        return direct

    import pyamg

    hierarchy = pyamg.smoothed_aggregation_solver(matrix, symmetry="symmetric")

    def iterative(b: Array, x0: Array | None = None) -> Array:
        residuals: list[float] = []
        x = hierarchy.solve(b, x0=x0, tol=tolerance, accel="cg", maxiter=1000, residuals=residuals)
        if residuals[-1] > tolerance * max(residuals[0], float(np.linalg.norm(b)), 1e-300) * 10:
            raise RuntimeError(
                f"AMG-CG did not converge: residuals {residuals[0]:.3g} -> {residuals[-1]:.3g}"
            )
        return np.asarray(x)

    return iterative


@dataclass(frozen=True, slots=True)
class Constrained:
    """A sparse system split into free (``free``) and prescribed (``fixed``) unknowns."""

    matrix: Any
    free: NDArray[np.int64]
    fixed: NDArray[np.int64]

    def __post_init__(self) -> None:
        """Store the matrix in CSR format."""
        object.__setattr__(self, "matrix", self.matrix.tocsr())

    def solver(self) -> Callable[[Array, Array, Array | None], Array]:
        """Return ``solve(rhs, fixed_values, guess)``: the full solution vector."""
        a_ff = self.matrix[self.free][:, self.free]
        a_fd = self.matrix[self.free][:, self.fixed]
        inner = spd_solver(a_ff)
        size = self.matrix.shape[0]

        def solve(rhs: Array, fixed_values: Array, guess: Array | None = None) -> Array:
            x = np.zeros(size)
            x[self.fixed] = fixed_values
            b = rhs[self.free] - a_fd @ fixed_values
            x[self.free] = inner(b, None if guess is None else guess[self.free])
            return x

        return solve


# --------------------------------------------------------------------------- bookkeeping


SKFEM_STACK = ("scikit-fem", "numpy", "scipy", "pyamg", "meshio")
NGSOLVE_STACK = ("ngsolve", "netgen-mesher", "netgen-occt", "ngsolve-openblas", "numpy")


def versions(names: Iterable[str] = SKFEM_STACK) -> dict[str, str]:
    """Versions of an open reference's stack, written into every result file."""
    found: dict[str, str] = {}
    for name in names:
        try:
            found[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    return found


class Timer:
    """Wall-clock timer (s) for the run summaries."""

    def __init__(self) -> None:
        """Start the timer."""
        self.start = time.perf_counter()

    def elapsed(self) -> float:
        """Seconds since the timer was made."""
        return round(time.perf_counter() - self.start, 1)


def write_json(path: Path, data: dict[str, Any]) -> None:
    """Write ``data`` as indented JSON (UTF-8), creating the folder."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=False) + "\n", encoding="utf-8")


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON file written by :func:`write_json`."""
    return dict(json.loads(path.read_text(encoding="utf-8")))


# --------------------------------------------------------------------------- Omphys side


def omphys_summary(run_dir: Path) -> dict[str, Any]:
    """Summarise one ``omphys run`` folder (``manifest.json`` and the probe CSV files).

    Returns ``{"cells", "elapsed_s", "studies": {study: {...}}}``; each study holds
    ``"boundary"``, ``"interface"`` and ``"region"`` quantities keyed ``"<name>:<where>"``
    (the interface side appended) and ``"probes"`` keyed ``"<field>:<probe>"`` (a line
    probe is a list in point order; a vector field has one key per component,
    ``"<field>[<i>]:<probe>"``). In a transient study every value is a
    ``{time: value}`` dict (time as text, ``%.6g``). ``"max"`` holds the largest value of
    each field of the stationary results (the manifest's field summaries without a time).
    """
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    studies: dict[str, dict[str, Any]] = {}

    def put(study: str, table: str, key: str, value: Any, moment: float | None) -> None:
        slot = studies.setdefault(study, {}).setdefault(table, {})
        if moment is None:
            slot[key] = value
        else:
            slot.setdefault(key, {})[f"{moment:.6g}"] = value

    for table, where_key in (
        ("boundary_quantities", "boundary"),
        ("interface_quantities", "interface"),
        ("region_quantities", "region"),
    ):
        for item in manifest.get(table, []):
            key = f"{item['name']}:{item.get(where_key) or 'total'}"
            for extra in ("side", "from", "to"):
                if extra in item:
                    key += f":{item[extra]}"
            put(item["study"], table.split("_")[0], key, item["value"], item.get("time"))
    transient = {item["study"] for item in manifest.get("probes", []) if "time" in item}
    files = {
        (item["study"], item["field"], item["file"].replace("\\", "/").rsplit("/", 1)[-1])
        for item in manifest.get("probes", [])
        if "file" in item
    }
    for study, field, name in sorted(files):
        with (run_dir / name).open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        columns = {
            c.split(" [")[0]: c for c in rows[0] if re.match(rf"{re.escape(field)}(\[\d\])? \[", c)
        }
        for quantity, column in columns.items():
            samples: dict[tuple[str, float | None], list[float]] = {}
            for row in rows:
                moment = float(row["time [s]"]) if study in transient else None
                samples.setdefault((row["probe"], moment), []).append(float(row[column]))
            for (probe, moment), values in samples.items():
                value: Any = values[0] if len(values) == 1 else values
                put(study, "probes", f"{quantity}:{probe}", value, moment)
    largest = {
        item["name"]: item["max"]
        for item in manifest.get("fields", [])
        if "max" in item and "time" not in item
    }
    return {
        "max": largest,
        "cells": manifest.get("mesh", {}).get("cells"),
        "elapsed_s": manifest.get("elapsed_s"),
        "studies": studies,
    }


def omphys_runs(results: Path, names: Iterable[str] | None = None) -> dict[str, Any]:
    """Summaries of the ``omphys run`` folders under ``results`` (all, or ``names``)."""
    folders = sorted(p.parent for p in results.glob("*/manifest.json"))
    wanted = set(names) if names is not None else None
    return {f.name: omphys_summary(f) for f in folders if wanted is None or f.name in wanted}


# --------------------------------------------------------------------------- comparison


def relative(a: float, b: float) -> float:
    """Return ``(a - b) / |b|``, or ``nan`` when ``b`` is zero."""
    return (a - b) / abs(b) if b else math.nan


def line_difference(a: Iterable[float], b: Iterable[float]) -> tuple[float, float]:
    """Largest and RMS difference between two samples of a line."""
    diff = np.asarray(list(a)) - np.asarray(list(b))
    return float(np.max(np.abs(diff))), float(np.sqrt(np.mean(diff**2)))


def fmt(value: float, digits: int = 3) -> str:
    """Format a number for a Markdown table: ``digits`` significant figures."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    return f"{value:.{digits}g}"


def table(header: list[str], rows: list[list[str]]) -> str:
    """Return a Markdown table."""
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def difference_table(
    reference_name: str,
    reference: dict[str, float],
    runs: dict[str, dict[str, float]],
    quantities: list[tuple[str, str]],
) -> str:
    """Markdown table: the reference row with values, then each run's differences.

    ``quantities`` lists ``(key, column title)``; a run's cell is
    ``difference (relative difference)``; a quantity a run lacks is left blank.
    """
    header = ["Run", *(title for _, title in quantities)]
    rows = [[f"**{reference_name}** (value)", *(f"{reference[k]:.10g}" for k, _ in quantities)]]
    for name, values in runs.items():
        cells = [name]
        for key, _ in quantities:
            if key not in values or key not in reference:
                cells.append("")
                continue
            diff = values[key] - reference[key]
            cells.append(f"{diff:+.2e} ({relative(values[key], reference[key]):+.1e})")
        rows.append(cells)
    return table(header, rows)


@dataclass(frozen=True, slots=True)
class Layout:
    """What a case's comparison shows (see :func:`comparison_text`)."""

    title: str
    intro: str
    flat: Callable[[dict[str, Any]], dict[str, float]]
    steady: list[tuple[str, str]]
    transient: list[tuple[str, str]]
    points: tuple[str, ...]
    line: str


def run_label(code: str, run: dict[str, Any]) -> str:
    """Row title: code, element and mesh size (scikit-fem: grid size; Omphys: Gmsh size)."""
    if "h_mm" in run:
        return f"{code} P{run['degree']}, grid {run['h_mm']:g} mm"
    return f"{code} P{run['degree']}, Gmsh {run['max_size_mm']:g} mm"


def comparison_text(
    layout: Layout, skfem: dict[str, Any], omphys: dict[str, Any], yardstick: str
) -> str:
    """Markdown comparison of two codes' runs against one run of the open reference.

    Each run holds ``steady`` (with ``line``, a list) and, optionally, ``transient``
    (with ``points``, ``{time: {point: value}}``); ``layout.flat`` turns a run into the
    compared quantities.
    """
    reference = skfem["runs"][yardstick]
    ref_name = run_label("scikit-fem", reference)
    order = sorted(skfem["runs"].items(), key=lambda kv: (kv[1]["degree"], -kv[1]["h_mm"]))
    o_order = sorted(omphys["runs"].values(), key=lambda r: (r["degree"], -r["max_size_mm"]))
    entries = [(run_label("scikit-fem", r), r) for n, r in order if n != yardstick]
    entries += [(run_label("Omphys", r), r) for r in o_order]
    rows = {title: layout.flat(run) for title, run in entries}
    line_rows, transient_rows = [], []
    for title, run in entries:
        largest, rms = line_difference(run["steady"]["line"], reference["steady"]["line"])
        line_rows.append([title, f"{largest:.2e}", f"{rms:.2e}"])
        if "transient" not in run:
            continue
        worst = 0.0
        for moment, values in reference["transient"]["points"].items():
            other = run["transient"]["points"].get(moment)
            if other:
                worst = max(worst, *(abs(other[p] - values[p]) for p in layout.points))
        transient_rows.append([title, f"{worst:.2e}"])
    sizes = [
        [run_label("scikit-fem", r), str(r["elements"]), str(r["unknowns"]), f"{r['elapsed_s']:g}"]
        for _, r in order
    ]
    sizes += [
        [run_label("Omphys", r), str(r["tetrahedra"]), "", f"{r['elapsed_s']:.0f}"]
        for r in o_order
    ]
    transient_keys = {key for key, _ in layout.transient}
    with_transient = {k: v for k, v in rows.items() if transient_keys <= set(v)}
    stack = ", ".join(f"{k} {v}" for k, v in skfem["versions"].items())
    return f"""# {layout.title}

Written by `reference_open/compare.py` from `results_skfem.json` ({stack}) and
`results_omphys.json` ({omphys["versions"]["omphys"]}). Yardstick: **{ref_name}**; every
other row is that run minus the yardstick, absolute (unit of the column) and relative.
{layout.intro}

## Runs

{table(["Run", "Tetrahedra", "Unknowns", "Run time (s)"], sizes)}

(Omphys run times include the Gmsh meshing of the STEP file, both studies and the output
files, in WSL2; scikit-fem's, both studies on Windows; not a speed comparison.)

## Stationary

{difference_table(ref_name, layout.flat(reference), rows, layout.steady)}

## Stationary {layout.line}

{table(["Run", "Largest |difference| (K)", "RMS difference (K)"], line_rows)}

## Transient

{difference_table(ref_name, layout.flat(reference), with_transient, layout.transient)}

Largest |difference| from the yardstick at the points over the outputs every 30 s to
300 s (K):

{table(["Run", "Largest |difference| (K)"], transient_rows)}
"""


@dataclass(frozen=True, slots=True)
class Group:
    """One table of a grouped comparison: a title and the keys of the quantities it shows."""

    title: str
    unit: str
    quantities: tuple[str, ...]
    scale: float | None = None  # differences relative to this value instead of to each one


def aitken(values: Iterable[float]) -> float:
    """Limit of three values that converge geometrically (Aitken's delta-squared).

    With meshes refined by a constant factor this is Richardson's extrapolation with the
    observed order of convergence; ``nan`` when the differences do not shrink.
    """
    coarse, middle, fine = values
    first, second = middle - coarse, fine - middle
    if not 0 < second / first < 1:
        return math.nan
    return fine + second * second / (first - second)


def grouped_table(
    group: Group, reference: dict[str, float], runs: dict[str, dict[str, float]]
) -> str:
    """Markdown table: one row per quantity, its reference value and each run's difference.

    Differences (run minus reference) are relative: to the quantity itself, or to
    ``group.scale`` when given (components that may be near zero).
    """
    rows = []
    for key in group.quantities:
        row = [f"`{key}`", f"{reference[key]:.8g}"]
        for values in runs.values():
            scale = abs(reference[key]) if group.scale is None else group.scale
            relative_difference = (values[key] - reference[key]) / scale
            row.append("" if math.isnan(relative_difference) else f"{relative_difference:+.1e}")
        rows.append(row)
    return table([f"{group.title} ({group.unit})", "Yardstick", *runs], rows)

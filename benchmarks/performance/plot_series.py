"""Plots of a performance series from its ``summary.csv`` (ADR 0055).

    python benchmarks/performance/plot_series.py results/final

Writes into ``<folder>/plots/``:

- ``phases-<physics>-<dim>d-p<degree>-<solver>.png``: median wall time of each phase of
  the Omphys run against the unknowns, one process (log-log);
- ``overhead.png``: Omphys / plain FEniCSx median wall time against the unknowns, one
  line per physics, one process;
- ``memory.png``: median peak memory (sum over the processes) against the unknowns;
- ``scaling-<tool>.png``: speed-up of the largest case of each physics against the
  process count (strong scaling), with the ideal line;
- ``solvers.png``: median ``solve`` time, direct against iterative, against the unknowns.

With ``--weak``, for the ``weak`` series, only ``weak-scaling.png``: the time of the assembly
and the linear solves against the process count, at the same unknowns per process (constant
if the scaling is perfect). Gmsh meshes on one process, so the wall time cannot be constant.

Needs matplotlib (in the FEM environment).
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from profiling import PHASES

# Categorical hues in a fixed order (validated palette of the dataviz reference); a
# phase or a physics keeps its hue in every plot.
HUES = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
PHYSICS_ORDER = ("heat", "electric", "solid", "joule", "transient")
TEXT, GRID = "#191919", "#e6e6e6"


def read(folder: Path) -> list[dict[str, Any]]:
    """Rows of ``summary.csv`` with numbers converted."""
    rows = []
    with (folder / "summary.csv").open(encoding="utf-8") as handle:
        for raw in csv.DictReader(handle):
            entry: dict[str, Any] = {}
            for key, value in raw.items():
                try:
                    entry[key] = float(value) if value not in ("", None) else None
                except ValueError:
                    entry[key] = value
            rows.append(entry)
    return rows


def _axes(title: str, ylabel: str, *, logy: bool = True) -> tuple[Any, Any]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axes = plt.subplots(figsize=(6.4, 4.2), dpi=150)
    axes.set_xscale("log")
    if logy:
        axes.set_yscale("log")
    axes.set_xlabel("unknowns (degrees of freedom)", color=TEXT)
    axes.set_ylabel(ylabel, color=TEXT)
    axes.set_title(title, color=TEXT, fontsize=11, loc="left")
    axes.grid(True, which="major", color=GRID, linewidth=0.8)
    for side in ("top", "right"):
        axes.spines[side].set_visible(False)
    return figure, axes


def _save(figure: Any, path: Path, axes: Any) -> None:
    if axes.lines:
        axes.legend(frameon=False, fontsize=8)
    figure.tight_layout()
    figure.savefig(path)
    import matplotlib.pyplot as plt

    plt.close(figure)


def _line(axes: Any, points: list[tuple[float, float]], label: str, color: str) -> None:
    points = sorted(p for p in points if p[0] and p[1])
    if points:
        xs, ys = zip(*points, strict=True)
        axes.plot(xs, ys, marker="o", markersize=4, linewidth=2, color=color, label=label)


def plot(folder: Path) -> list[Path]:
    """Write the plots of the series in ``folder``; return their paths."""
    rows = read(folder)
    out = folder / "plots"
    out.mkdir(exist_ok=True)
    written: list[Path] = []
    one = [r for r in rows if r["processes"] == 1]

    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
    for r in one:
        if r["tool"] == "omphys":
            key = (r["physics"], int(r["dimension"]), int(r["degree"]), r["solver"])
            groups[key].append(r)
    for (physics, dim, degree, solver), runs in sorted(groups.items()):
        figure, axes = _axes(f"Omphys, {physics} {dim}D P{degree}, {solver}, 1 process", "s")
        for phase, color in zip(PHASES, HUES, strict=True):
            _line(axes, [(r["dofs"], r.get(f"{phase}_s_median")) for r in runs], phase, color)
        path = out / f"phases-{physics}-{dim}d-p{degree}-{solver}.png"
        _save(figure, path, axes)
        written.append(path)

    figure, axes = _axes("Omphys / plain FEniCSx, wall time, 1 process", "ratio", logy=False)
    for physics, color in zip(PHYSICS_ORDER, HUES, strict=False):
        points = [(r["dofs"], r.get("overhead_ratio")) for r in one if r["physics"] == physics]
        _line(axes, points, physics, color)
    axes.axhline(1.0, color="#666666", linewidth=1)
    path = out / "overhead.png"
    _save(figure, path, axes)
    written.append(path)

    figure, axes = _axes("Peak memory (sum over processes), Omphys, 1 process", "MiB")
    for physics, color in zip(PHYSICS_ORDER, HUES, strict=False):
        points = [
            (r["dofs"], r.get("peak_rss_sum_mib_median"))
            for r in one
            if r["physics"] == physics and r["tool"] == "omphys"
        ]
        _line(axes, points, physics, color)
    path = out / "memory.png"
    _save(figure, path, axes)
    written.append(path)

    for tool in ("omphys", "fenicsx"):
        figure, axes = _axes(f"Strong scaling, largest case, {tool}", "speed-up", logy=False)
        axes.set_xscale("linear")
        axes.set_xlabel("processes", color=TEXT)
        counts: set[float] = set()
        for physics, color in zip(PHYSICS_ORDER, HUES, strict=False):
            mine = [r for r in rows if r["tool"] == tool and r["physics"] == physics]
            if not mine:
                continue
            serial = [r for r in mine if r["processes"] == 1 and r.get("wall_s_median")]
            if not serial:
                continue
            biggest = max(serial, key=lambda r: r["dofs"] or 0)
            same = [r for r in mine if r["case"] == biggest["case"] and r.get("wall_s_median")]
            points = [
                (r["processes"], biggest["wall_s_median"] / r["wall_s_median"]) for r in same
            ]
            counts.update(p for p, _ in points)
            _line(axes, points, f"{physics} ({biggest['case']})", color)
        if counts:
            top = max(counts)
            axes.plot([1, top], [1, top], color="#666666", linewidth=1, linestyle="--")
            axes.set_xticks(sorted(counts))
        path = out / f"scaling-{tool}.png"
        _save(figure, path, axes)
        written.append(path)

    figure, axes = _axes("Linear solve time (setup included), Omphys, 1 process", "s")
    for (physics, color), solver in [
        (pc, s) for pc in zip(PHYSICS_ORDER, HUES, strict=False) for s in ("direct", "iterative")
    ]:
        points = [
            (r["dofs"], r.get("solve_s_median"))
            for r in one
            if r["physics"] == physics and r["solver"] == solver and r["tool"] == "omphys"
        ]
        if points:
            style = "-" if solver == "direct" else ":"
            _line(axes, points, f"{physics}, {solver}", color)
            axes.lines[-1].set_linestyle(style)
    path = out / "solvers.png"
    _save(figure, path, axes)
    written.append(path)
    return written


def plot_weak(folder: Path) -> list[Path]:
    """Write the weak scaling plot of the series in ``folder``; return its path."""
    rows = read(folder)
    figure, axes = _axes("Weak scaling, assembly + solve", "s", logy=False)
    axes.set_xscale("linear")
    axes.set_xlabel("processes", color=TEXT)
    groups: dict[tuple[str, str, int], list[tuple[float, float]]] = defaultdict(list)
    for r in rows:
        seconds = (r.get("assembly_s_median") or 0) + (r.get("solve_s_median") or 0)
        groups[r["tool"], r["physics"], int(r["dimension"])].append((r["processes"], seconds))
    for ((tool, physics, dim), points), color in zip(sorted(groups.items()), HUES, strict=False):
        _line(axes, points, f"{physics} {dim}D, {tool}", color)
    axes.set_xticks(sorted({r["processes"] for r in rows}))
    axes.set_ylim(bottom=0)
    out = folder / "plots"
    out.mkdir(exist_ok=True)
    _save(figure, out / "weak-scaling.png", axes)
    return [out / "weak-scaling.png"]


def main(argv: list[str] | None = None) -> int:
    """Write the plots; print their paths."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="folder with summary.csv")
    parser.add_argument("--weak", action="store_true", help="the folder is of the weak series")
    args = parser.parse_args(argv)
    for path in (plot_weak if args.weak else plot)(args.folder):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

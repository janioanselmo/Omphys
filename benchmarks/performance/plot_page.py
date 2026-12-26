"""The two figures of ``docs/explanation/performance.md``, from a ``summary.csv`` (ADR 0055).

    python benchmarks/performance/plot_page.py results/<date>-<machine> docs/explanation/images

- ``performance-phases.png``: share of the wall time by phase on the finest first-order
  meshes, direct solver, one process;
- ``performance-overhead.png``: Omphys / plain FEniCSx median wall time against the
  unknowns, one process.

Needs matplotlib.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from plot_series import GRID, HUES, TEXT, read

PHYSICS = {
    "heat": "Heat",
    "electric": "Electric",
    "solid": "Solid",
    "transient": "Transient heat",
    "joule": "Joule heating",
}
MESHES = {
    "2d-p1-h0.003-direct": "2D, 0.26 million triangles",
    "3d-p1-h0.025-direct": "3D, 0.29 million tetrahedra",
}
PARTS = {
    "Meshing": ("mesh",),
    "Assembly": ("assembly",),
    "Linear solve": ("solve",),
    "Everything else": ("setup", "forms", "output", "postprocess", "other"),
}


def _plain(axes: Any) -> None:
    axes.set_axisbelow(True)
    axes.tick_params(length=0)
    for spine in axes.spines.values():
        spine.set_visible(False)


def phases(rows: list[dict[str, Any]], target: Path) -> None:
    """Stacked bars, one per physics: the share of each part in the wall time."""
    import matplotlib.pyplot as plt

    found = {r["case"]: r for r in rows if r["tool"] == "omphys" and r["processes"] == 1}
    figure, panels = plt.subplots(1, 2, figsize=(8, 3.1), dpi=150, sharey=True)
    for axes, (mesh, title) in zip(panels, MESHES.items(), strict=True):
        for height, physics in enumerate(PHYSICS):
            row = found[f"{physics}-{mesh}"]
            times = {n: sum(row[f"{k}_s_median"] for k in keys) for n, keys in PARTS.items()}
            left = 0.0
            for (name, seconds), colour in zip(times.items(), HUES, strict=False):
                share = 100 * seconds / sum(times.values())
                axes.barh(
                    height,
                    share,
                    left=left,
                    height=0.6,
                    color=colour,
                    edgecolor="white",
                    linewidth=1.5,
                    label=name if height == 0 else None,
                )
                if name == "Meshing":
                    axes.text(
                        left + share / 2,
                        height,
                        f"{share:.0f}%",
                        ha="center",
                        va="center",
                        color="white",
                        fontsize=8,
                    )
                left += share
            axes.text(102, height, f"{row['wall_s_median']:.0f} s", va="center", fontsize=8)
        axes.set_title(title, loc="left", fontsize=9.5)
        axes.set_yticks(range(len(PHYSICS)), list(PHYSICS.values()))
        axes.set_xlim(0, 112)
        axes.set_xticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100%"])
        axes.grid(axis="x", color=GRID, lw=0.8)
        _plain(axes)
    panels[0].invert_yaxis()
    handles, labels = panels[0].get_legend_handles_labels()
    figure.legend(handles, labels, loc="lower center", ncol=4, frameon=False)
    figure.tight_layout(rect=(0, 0.08, 1, 1))
    figure.savefig(target)
    plt.close(figure)


def overhead(rows: list[dict[str, Any]], target: Path) -> None:
    """One point per case: the ratio of the wall times of the two tools."""
    import matplotlib.pyplot as plt

    points = [
        (r["dofs"], r["overhead_ratio"])
        for r in rows
        if r["tool"] == "omphys" and r["processes"] == 1 and r["overhead_ratio"]
    ]
    figure, axes = plt.subplots(figsize=(6.4, 3.3), dpi=150)
    axes.scatter(
        *zip(*points, strict=True), s=36, color=HUES[0], edgecolor="white", linewidth=0.8, zorder=3
    )
    axes.axhline(1, color="#666666", lw=1)
    axes.text(950, 0.985, "same time", va="top", fontsize=8, color="#666666")
    axes.set_xscale("log")
    axes.set_ylim(0.7, 2.1)
    axes.set_xlabel("Unknowns")
    axes.set_ylabel("Wall time, Omphys / plain FEniCSx")
    axes.grid(color=GRID, lw=0.8)
    _plain(axes)
    figure.tight_layout()
    figure.savefig(target)
    plt.close(figure)


def main() -> None:
    """Draw both figures into the folder of the page."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("results", type=Path, help="folder with summary.csv")
    parser.add_argument("images", type=Path, help="folder of the figures")
    options = parser.parse_args()

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colours = dict.fromkeys(("text.color", "axes.labelcolor", "xtick.color", "ytick.color"), TEXT)
    plt.rcParams.update({"font.size": 9, "font.family": "DejaVu Sans", **colours})
    rows = read(options.results)
    options.images.mkdir(parents=True, exist_ok=True)
    phases(rows, options.images / "performance-phases.png")
    overhead(rows, options.images / "performance-overhead.png")


if __name__ == "__main__":
    main()

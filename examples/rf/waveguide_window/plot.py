"""The two figures of the tutorial, from the results of the sweep.

    python examples/rf/waveguide_window/plot.py docs/tutorials/images

- ``waveguide-window-s.png``: S11 and S21 against the frequency, with the transmission line;
- ``waveguide-window-field.png``: the electric field along the guide at 8 and at 9.75 GHz.

Needs matplotlib.
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")
import matplotlib.pyplot as plt
from compare import BEFORE, SWEEP, D, line, read

BLUE, ORANGE, GRID = "#0072b2", "#d55e00", "#dddddd"


def _axes(xlabel: str, ylabel: str) -> tuple[plt.Figure, plt.Axes]:
    figure, axes = plt.subplots(figsize=(6.4, 3.4), dpi=150)
    axes.set(xlabel=xlabel, ylabel=ylabel)
    axes.grid(color=GRID, lw=0.8)
    axes.spines[["top", "right"]].set_visible(False)
    return figure, axes


def response(target: Path) -> None:
    """S-parameters: a line for the theory, a mark for each run."""
    figure, axes = _axes("Frequency [GHz]", "Modulus")
    band = [8e9 + 4e9 * i / 200 for i in range(201)]
    points = read()
    for i, (name, colour, mark) in enumerate((("S11", BLUE, "o"), ("S21", ORANGE, "s"))):
        axes.plot([f / 1e9 for f in band], [abs(line(f)[i]) for f in band], color=colour, lw=1.5)
        axes.plot(
            [p[0] / 1e9 for p in points],
            [abs(p[i + 1]) for p in points],
            mark,
            color=colour,
            label=f"{name}, Omphys",
        )
    axes.plot([], [], color="#666666", lw=1.5, label="transmission line")
    axes.set_ylim(0, 1.05)
    axes.legend(frameon=False, loc="center right")
    figure.tight_layout()
    figure.savefig(target)


def field(target: Path) -> None:
    """Norm of the electric field on the axis of the guide."""
    figure, axes = _axes("Distance from port 1 [mm]", "Electric field [kV/m]")
    frequencies = [p[0] for p in read()]
    for frequency, colour, dash in ((8e9, ORANGE, "--"), (9.75e9, BLUE, "-")):
        point = frequencies.index(frequency)
        path = SWEEP / f"point_{point:03d}" / "response_waves_electric_field_norm_probes.csv"
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        x = [float(r["x [m]"]) * 1e3 for r in rows]
        e = [float(r["electric_field_norm [V/m]"]) / 1e3 for r in rows]
        axes.plot(x, e, dash, color=colour, lw=1.5, label=f"{frequency / 1e9:g} GHz")
    axes.axvspan(BEFORE * 1e3, (BEFORE + D) * 1e3, color="#eeeeee", zorder=0)
    axes.text((BEFORE + D / 2) * 1e3, 0.3, "PTFE", ha="center", color="#666666")
    axes.set_ylim(bottom=0)
    axes.legend(frameon=False, loc="upper right")
    figure.tight_layout()
    figure.savefig(target)


if __name__ == "__main__":
    images = Path(sys.argv[1])
    images.mkdir(parents=True, exist_ok=True)
    response(images / "waveguide-window-s.png")
    field(images / "waveguide-window-field.png")

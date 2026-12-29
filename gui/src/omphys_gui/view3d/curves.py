"""Draw the curves of a plot with matplotlib, for the window and for the report (no Qt)."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.plots import MAX_CURVES, Plot
from omphys_gui.model.units import unit_sign

LIGHT = ("#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647")
DARK = ("#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef", "#eb6263")
"""The curves' colours, in a fixed order that colour-blind readers can follow."""

MARKERS = ("o", "s", "^", "D", "v", "P", "X", "*")
"""The curves' marks, in the same order: each is told from the others without its colour."""

MARKED = 30
"""Curves of at most this many points show each of them."""

LONGEST_LABEL = 32
"""A longer name of the vertical axis would be cut: its unit stays there, its name in the title."""


@dataclass(frozen=True, slots=True)
class Look:
    """The colours of a plot and how many times the usual size its letters have."""

    ink: str = "#1d2529"
    soft: str = "#666666"
    paper: str = "#ffffff"
    night: bool = False
    scale: float = 1.0

    @property
    def colours(self) -> tuple[str, ...]:
        """The colours of the curves."""
        return DARK if self.night else LIGHT

    def letters(self, points: float = 10.0) -> float:
        """Return a size of letters, in points."""
        return points * self.scale


def clean_axes(figure: Any, look: Look) -> Any:
    """Start a drawing in a figure; return its axes."""
    figure.clear()
    figure.set_facecolor(look.paper)
    axes = figure.add_subplot()
    axes.set_facecolor(look.paper)
    axes.tick_params(colors=look.soft, labelsize=look.letters())
    axes.grid(visible=True, color="#303030" if look.night else "#e7e7e7", linewidth=0.8)
    axes.set_axisbelow(True)
    for side, spine in axes.spines.items():
        spine.set_visible(side in ("left", "bottom"))
        spine.set_color("#474747" if look.night else "#c2c2c2")
    return axes


def draw_curves(
    axes: Any, plot: Plot, look: Look, limits: tuple[float, float] | None = None
) -> None:
    """Draw a plot in clean axes; ``limits`` fixes the vertical axis, else it fits the curves."""
    few = len(plot.x) <= MARKED
    several = len(plot.curves) > 1
    for curve, colour, marker in zip(plot.curves, look.colours, MARKERS, strict=False):
        axes.plot(
            plot.x,
            curve.y,
            color=colour,
            linewidth=1.8 if plot.joined else 0.0,
            marker=marker if few or several or not plot.joined else None,
            markevery=1 if few or not plot.joined else len(plot.x) // 10,
            markersize=5 if few or (several and plot.joined) else 3,
            label=curve.label,
        )
    axes.set_title(plot.title, color=look.ink, fontsize=look.letters())
    axes.set_xlabel(plot.x_label, color=look.soft, fontsize=look.letters())
    axes.set_ylabel("", color=look.soft, fontsize=look.letters())
    name_height(axes, plot)
    axes.ticklabel_format(useOffset=False)
    low, high = limits or ends(plot)
    margin = 0.05 * (high - low)
    axes.set_ylim(low - margin, high + margin)
    if several:
        axes.legend(
            fontsize=look.letters(8.5),
            labelcolor=look.ink,
            facecolor=look.paper,
            framealpha=0.8,
        )


def name_height(axes: Any, plot: Plot) -> None:
    """Write what the vertical axis is: only the unit, where the name is too long for the height.

    The name is in the title then. The axis has some three quarters of the height of the figure,
    and a letter is about half as wide as its size.
    """
    room = 0.75 * 72 * axes.figure.get_figheight() / (0.55 * axes.yaxis.label.get_fontsize())
    long = len(plot.y_label) > min(LONGEST_LABEL, room) and plot.y_name in plot.title
    unit = f"({unit_sign(plot.y_unit)})" if plot.y_unit else ""
    axes.set_ylabel(unit if long else plot.y_label)


def ends(plot: Plot) -> tuple[float, float]:
    """Return the curves' range; round-off of a constant one is not stretched."""
    from omphys_gui.view3d.results import colour_limits

    numbers = [v for c in plot.curves[:MAX_CURVES] for v in c.y if math.isfinite(v)]
    return colour_limits(min(numbers, default=0.0), max(numbers, default=1.0), plot.shift)


def plot_png(plot: Plot, limits: tuple[float, float] | None = None) -> bytes:
    """Return a plot as a PNG picture on white, for a page 16 cm wide."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    figure = Figure(figsize=(7.2, 3.9), layout="constrained")
    FigureCanvasAgg(figure)
    look = Look()
    draw_curves(clean_axes(figure, look), plot, look, limits)
    stream = io.BytesIO()
    figure.savefig(stream, format="png", dpi=200, metadata={"Software": None})
    return stream.getvalue()

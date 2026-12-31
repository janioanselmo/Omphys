"""What a result says, in words: how high and how low, where and when (no Qt).

It says what the numbers are, and never whether they are safe, right or good.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from omphys_gui.model.language import tr
from omphys_gui.model.results import Frame, ResultField
from omphys_gui.model.shown_units import Scale
from omphys_gui.model.units import unit_sign
from omphys_gui.view3d.bar import end_texts
from omphys_gui.view3d.ends import Ends, Place
from omphys_gui.view3d.reading import place_text
from omphys_gui.view3d.results import FieldRange, colour_limits


def summary_text(
    field: ResultField,
    component: int | None,
    frame: Frame,
    ends: Ends | None,
    shown: Scale,
    bounds: Sequence[float],
    *,
    part: str = "",
) -> str:
    """Return the highest and the lowest value of what is shown, and where they are.

    Parameters
    ----------
    field : ResultField
        The field.
    component : int or None
        The component of a vector; ``None`` for the magnitude.
    frame : Frame
        The instant or the mode.
    ends : Ends or None
        What :func:`~omphys_gui.view3d.ends.find_ends` found in it.
    shown : Scale
        The unit.
    bounds : sequence of float
        Of the geometry.
    part : str, optional
        What was looked at, where it is not simply all that is seen.
    """
    name = field.quantity(component)
    if field.vector and component is None and field.name != "velocity":
        name = tr("{0} (magnitude)").format(name)
    steady = len(field.frames) == 1 and frame.value == 0.0 and not field.modes
    about = ", ".join(filter(None, (name, "" if steady else frame.label, part)))
    about = about[:1].upper() + about[1:]
    if ends is None:
        return tr("{0}: no value.").format(about)
    if field.modes:
        text = _mode_text(about, field, component, ends, bounds)
    elif ends.same:
        value = _values(ends.low, ends.high, field, shown)[0]
        text = tr("{0}: {1}, the same everywhere.").format(about, value)
    else:
        low, high = _values(ends.low, ends.high, field, shown)
        text = tr("{0}: highest {1} {2}; lowest {3} {4}.").format(
            about,
            high,
            place_words(ends.highest, bounds, field.axes),
            low,
            place_words(ends.lowest, bounds, field.axes),
        )
    return f"{text} {tr('Some places have no value.')}" if ends.gaps else text


def _mode_text(
    about: str, field: ResultField, component: int | None, ends: Ends, bounds: Sequence[float]
) -> str:
    """Return where a mode shape is largest: its values and its sign mean nothing."""
    scale = tr("A mode shape has any scale.")
    if ends.same:
        return tr("{0}. The same everywhere.").format(about) + " " + scale
    largest = place_words(ends.highest, bounds, field.axes)
    if field.vector and component is None:
        smallest = place_words(ends.lowest, bounds, field.axes)
        text = tr("{0}. Largest {1}; smallest {2}.").format(about, largest, smallest)
    else:  # it passes through zero, in many places as a rule
        text = tr("{0}. Largest {1}.").format(about, largest)
    return f"{text} {scale}"


def steps_text(
    field: ResultField,
    component: int | None,
    known: FieldRange | None,
    shown: Scale,
    bounds: Sequence[float],
) -> str:
    """Return the highest and the lowest value over all the steps saved, where and when.

    ``known`` is what was found by reading them; ``None`` where they were not read.
    """
    found = known.ends.get(component, ()) if known is not None else ()
    if not found:
        return tr("Only this step was read: others may go higher or lower.")
    low = min(ends.low for _, ends in found)
    high = max(ends.high for _, ends in found)
    if len(found) == len(field.frames):
        about = tr("Over the {0} steps saved").format(len(found))
    else:
        about = tr("Over {0} of the {1} steps saved").format(len(found), len(field.frames))
    everywhere = all(ends.same for _, ends in found)
    if everywhere and high - low <= 1e-9 * max(abs(low), abs(high)):
        value = _values(low, high, field, shown)[0]
        return tr("{0}: {1}, the same everywhere.").format(about, value)
    room = max(1e-6 * (high - low), 1e-9 * max(abs(low), abs(high)))

    def where(steps: list[tuple[str, Place]]) -> str:
        label, place = steps[0]
        words = place_words(place, bounds, field.axes)
        if len(steps) == 1:
            return tr("{0}, at {1}").format(words, label)
        if any(place_words(other, bounds, field.axes) != words for _, other in steps):
            text = tr("{0}, at {1} (also at later steps, not always there)")
        elif len(steps) == len(found):
            return tr("{0}, at every step").format(words)
        else:
            text = tr("{0}, at several steps, first at {1}")
        return text.format(words, label)

    highest = where([(f.label, e.highest) for f, e in found if high - e.high <= room])
    lowest = where([(f.label, e.lowest) for f, e in found if e.low - low <= room])
    texts = _values(low, high, field, shown)
    return tr("{0}: highest {1} {2}; lowest {3} {4}.").format(
        about, texts[1], highest, texts[0], lowest
    )


def bar_text(
    field: ResultField, part: Ends, bar: tuple[float, float], shown: Scale, *, steps: bool
) -> str:
    """Return what the colour bar is of, where its ends are not those of the part shown.

    ``bar`` has its ends in SI; ``steps`` says that they are over all the steps. A mode shape
    has no numbers in the text to be taken for others.
    """
    if field.modes or not all(map(math.isfinite, bar)):
        return ""
    if _values(part.low, part.high, field, shown) == _values(*bar, field, shown):
        return ""
    if steps:
        return tr("The colour bar is for the whole geometry, over all the steps.")
    return tr("The colour bar is for the whole geometry.")


def place_words(place: Place, bounds: Sequence[float], axes: Sequence[str]) -> str:
    """Return where a value is, with the word that goes before: ``at x = 2 m (on tip)``."""
    if place.everywhere:
        return tr("everywhere")
    if place.over:
        return tr("everywhere on {0}").format(", ".join(place.over))
    if place.several and place.on:
        return tr("in several places on {0}").format(", ".join(place.on))
    point = place_text(place.point, bounds, axes=axes)
    if place.several:
        return tr("in several places, one at {0}").format(point)
    if place.element:
        return tr("in the element at {0}").format(point)
    if place.on:
        return tr("at {0} (on {1})").format(point, ", ".join(place.on))
    return tr("at {0}").format(point)


def _values(low: float, high: float, field: ResultField, shown: Scale) -> tuple[str, str]:
    """Return the ends in the unit shown, as they are beside the colour bar."""
    sign = unit_sign(shown.label(field.unit))
    unit = f" {sign}" if sign else ""
    ends = shown.value(low), shown.value(high)
    if high - low <= 1e-9 * max(abs(low), abs(high)):
        return (f"{ends[0]:.6g}{unit}",) * 2
    first, last = end_texts(*colour_limits(*ends, shown.shift))
    return f"{first}{unit}", f"{last}{unit}"

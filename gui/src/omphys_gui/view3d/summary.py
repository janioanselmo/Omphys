"""What a result says, in words: how high and how low, where and when (no Qt).

It says what the numbers are, and never whether they are safe, right or good.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from omphys_gui.model.language import tr
from omphys_gui.model.results import Frame, ResultField
from omphys_gui.model.shown_units import Scale
from omphys_gui.model.units import unit_sign
from omphys_gui.view3d.bar import end_texts, number_text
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
    steady = len(field.frames) == 1 and frame.value == 0.0 and not field.modes
    about = _about(field, component, "" if steady else frame.label, part)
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


def _about(field: ResultField, component: int | None, *more: str) -> str:
    """Return what a sentence is about, with a capital: the quantity, and what else is given."""
    name = field.quantity(component)
    if field.vector and component is None and field.name != "velocity":
        name = tr("{0} (magnitude)").format(name)
    text = ", ".join(filter(None, (name, *more)))
    return text[:1].upper() + text[1:]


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


@dataclass(frozen=True, slots=True)
class Seen:
    """What one of two runs shows of a field.

    Parameters
    ----------
    field, frame : ResultField, Frame
        The field and its instant.
    ends : Ends or None
        Its highest and its lowest value there.
    bounds : sequence of float
        Of the geometry.
    """

    field: ResultField
    frame: Frame
    ends: Ends | None
    bounds: Sequence[float]


SMALL = 1e-3
"""A value this small beside the largest is next to zero: no percentage of it means anything."""


def difference_text(
    before: Seen, now: Seen, component: int | None, shown: Scale, *, part: str = ""
) -> str:
    """Return how the highest and the lowest value of a field changed from one run to another.

    With the numbers as they are read: the difference is that of the two written beside it. A
    temperature has no percentage, since its zero is not where there is none of it.

    Parameters
    ----------
    before, now : Seen
        The two runs.
    component : int or None
        The component of a vector; ``None`` for the magnitude.
    shown : Scale
        The unit.
    part : str, optional
        What was looked at, where it is not all of the geometry.
    """
    field = now.field
    about = _about(field, component, part)
    old, new = before.ends, now.ends
    if old is None or new is None:
        return tr("{0}: no value in one of the two runs.").format(about)
    sign = unit_sign(shown.label(field.unit))
    unit = f" {sign}" if sign else ""
    ends = [shown.value(value) for value in (old.high, new.high, old.low, new.low)]
    size, span = max(map(abs, ends)), max(ends) - min(ends)
    if span <= 1e-9 * max(size, abs(shown.shift)):
        return tr("{0}: {1}, the same in both runs.").format(about, f"{ends[0]:.6g}{unit}")
    decimals = 3 - math.floor(math.log10(span))

    def change(first: float, last: float) -> str:
        first, last = round(first, decimals) + 0.0, round(last, decimals) + 0.0
        texts = number_text(first, decimals), number_text(last, decimals)
        if first == last:
            return tr("{0} (equal)").format(f"{texts[1]}{unit}")
        by = f"{number_text(abs(last - first), decimals)}{unit}"
        part = ""
        if field.unit != "K" and first * last > 0.0 and abs(first) > SMALL * size:
            part = f", {_percent(abs(last / first - 1.0))}"
        by = (tr("{0} more") if last > first else tr("{0} less")).format(by)
        return f"{texts[0]}{unit} \N{RIGHTWARDS ARROW} {texts[1]}{unit} ({by}{part})"

    if old.same and new.same:
        text = tr("{0}: {1}, the same everywhere.").format(about, change(ends[0], ends[1]))
    else:
        text = tr("{0}: highest {1}; lowest {2}.").format(
            about, change(ends[0], ends[1]), change(ends[2], ends[3])
        )
    for sentence, one, other in (
        (tr("The highest value was {0} and is {1}."), old.highest, new.highest),
        (tr("The lowest value was {0} and is {1}."), old.lowest, new.lowest),
    ):
        if _went(one, other, before.bounds, now.bounds):
            words = (
                place_words(place, seen.bounds, field.axes)
                for place, seen in ((one, before), (other, now))
            )
            text = f"{text} {sentence.format(*words)}"
    return text


def _percent(part: float) -> str:
    percent = 100.0 * part
    return f"{percent:.0f} %" if percent >= 10.0 else f"{percent:.2g} %"


FAR = 0.1
"""How far a value goes to be in another place, in diagonals of the geometry."""


def _went(one: Place, other: Place, bounds: Sequence[float], others: Sequence[float]) -> bool:
    """Whether a value is in another place, and not only in a part of another size.

    One that is in several places has none of its own, unless they are a boundary.
    """
    names = [place.over or place.on for place in (one, other)]
    if all(names):
        return names[0] != names[1]
    if one.several or other.several:
        return False

    def within(place: Place, box: Sequence[float]) -> list[float]:
        sides = (box[2 * axis + 1] - box[2 * axis] for axis in range(3))
        return [
            (place.point[axis] - box[2 * axis]) / side if side > 0.0 else 0.0
            for axis, side in enumerate(sides)
        ]

    size = max(
        math.dist((box[0], box[2], box[4]), (box[1], box[3], box[5])) for box in (bounds, others)
    )
    moved = math.dist(one.point, other.point) > FAR * size
    return moved and math.dist(within(one, bounds), within(other, others)) > FAR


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
    if place.filled:
        return tr("everywhere in {0}").format(place.region)
    if place.several and place.on:
        return tr("in several places on {0}").format(", ".join(place.on))
    point = place_text(place.point, bounds, axes=axes)
    if place.several and place.region:
        return tr("in several places in {0}, one at {1}").format(place.region, point)
    if place.several:
        return tr("in several places, one at {0}").format(point)
    if place.element and place.region:
        return tr("in the element at {0} (in {1})").format(point, place.region)
    if place.element:
        return tr("in the element at {0}").format(point)
    if place.on:
        return tr("at {0} (on {1})").format(point, ", ".join(place.on))
    if place.region:
        return tr("at {0} (in {1})").format(point, place.region)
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

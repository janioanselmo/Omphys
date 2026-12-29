"""Edit the ``sweep.parameters`` of a model as a table (ADR 0031, ADR 0036 M2): no toolkit.

Each swept parameter is an :class:`Axis`: a list of values, or a range by its number of values
or by its step. Every function changes only the entry it is about, in the document, so the
comments and the order of the rest stay. Whether the values make sense is for the live
validation to say, as for every other form.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.forms import SWEEP_PATH, yaml_value
from omphys_gui.model.language import tr
from omphys_gui.model.units import (
    SplitQuantity,
    convert,
    join_quantity,
    pointed,
    spacing,
    split_quantity,
)


class AxisForm(StrEnum):
    """How the values of a swept parameter are written."""

    LIST = "list"
    NUMBER = "range"
    STEP = "steps"


@dataclass(frozen=True, slots=True)
class Axis:
    """A swept parameter, as the file writes it.

    Parameters
    ----------
    name : str
        The parameter.
    form : AxisForm
        A list, or a range by the number of values or by the step.
    values : tuple of str, optional
        The items of a list.
    start, stop, count, scale : str, optional
        The range: ``count`` is the ``num`` or the ``step``; ``scale`` is ``linear`` or ``log``.
    """

    name: str
    form: AxisForm
    values: tuple[str, ...] = ()
    start: str = ""
    stop: str = ""
    count: str = ""
    scale: str = "linear"


def read_axes(value: Any) -> tuple[Axis, ...]:
    """Read ``sweep.parameters``; what is not a map of parameters gives nothing."""
    if not isinstance(value, Mapping):
        return ()
    found = []
    for name, item in value.items():
        if isinstance(item, Mapping):
            form = AxisForm.STEP if "step" in item else AxisForm.NUMBER
            found.append(
                Axis(
                    str(name),
                    form,
                    start=_text(item.get("start")),
                    stop=_text(item.get("stop")),
                    count=_text(item.get("step" if form is AxisForm.STEP else "num")),
                    scale=_text(item.get("scale")) or "linear",
                )
            )
        else:
            many = isinstance(item, Sequence) and not isinstance(item, str)
            values = tuple(_text(v) for v in item) if many else ()
            found.append(Axis(str(name), AxisForm.LIST, values))
    return tuple(found)


def parameters_left(model: Mapping[str, Any] | None, axes: Sequence[Axis]) -> tuple[str, ...]:
    """Return the declared parameters (``model``: the ``parameters`` block) not swept yet."""
    swept = {axis.name for axis in axes}
    return tuple(str(name) for name in model or () if str(name) not in swept)


def declare(document: ModelDocument, text: str) -> str:
    """Declare a new parameter written ``name = value unit`` and return its name.

    Raises
    ------
    DocumentError
        If the text is not one, or the name is taken.
    """
    name, equals, value = (part.strip() for part in text.partition("="))
    if not (name and equals and value):
        raise DocumentError(tr("write a parameter as name = value, e.g. k = 14.9 W/(m*K)"))
    if document.value(("parameters", name)) is not None:
        raise DocumentError(tr("the parameter {0} exists already").format(name))
    document.set_value(("parameters", name), _value(pointed(value)))
    return name


def add_axis(document: ModelDocument, name: str) -> None:
    """Sweep a declared parameter, starting with the value it has."""
    value = document.value(("parameters", name))
    document.set_value((*SWEEP_PATH, name), yaml_value([1 if value is None else value]))


def remove_axis(document: ModelDocument, name: str) -> None:
    """Sweep a parameter no longer (it stays declared); without any, there is no sweep."""
    if list(document.value(SWEEP_PATH, ())) == [name]:
        remove_sweep(document)
    else:
        document.cut((*SWEEP_PATH, name))


def move_axis(document: ModelDocument, name: str, offset: int) -> None:
    """Move a parameter among the others: the last one varies fastest."""
    document.move((*SWEEP_PATH, name), offset)


def remove_sweep(document: ModelDocument) -> None:
    """Take the whole sweep out of the model."""
    if document.value(("sweep",)) is not None:
        document.cut(("sweep",))


def set_form(document: ModelDocument, axis: Axis, form: AxisForm, known: Sequence[str]) -> None:
    """Write a parameter's values in another form, keeping as much of them as it can hold.

    Parameters
    ----------
    document : ModelDocument
        The model.
    axis : Axis
        The parameter as it is.
    form : AxisForm
        The new form.
    known : sequence of str
        The values the present form gives, from the last valid check (ranges to a list).
    """
    if form is axis.form:
        return
    if form is AxisForm.LIST:
        values = _in_unit_of(axis.start, known) or [v for v in (axis.start, axis.stop) if v]
        new: Any = [_value(v) for v in values]
    else:
        start, stop = axis.start, axis.stop
        number = _integer(axis.count) if axis.form is AxisForm.NUMBER else len(known)
        if axis.form is AxisForm.LIST:
            start, stop = (axis.values[0], axis.values[-1]) if axis.values else ("0", "1")
            number = len(axis.values)
        number = max(number, 2)
        new = {"start": _value(start), "stop": _value(stop)}
        if form is AxisForm.NUMBER:
            new["num"] = number
        else:
            new["step"] = _value(spacing(start, stop, number - 1) or start)
    document.set_value((*SWEEP_PATH, axis.name), yaml_value(new))


def set_end(document: ModelDocument, axis: Axis, key: str, text: str) -> None:
    """Write one entry of a range: ``start``, ``stop``, ``count`` or ``scale``."""
    path = (*SWEEP_PATH, axis.name)
    if key == "scale":
        if text == "linear":  # the default
            document.remove((*path, "scale"))
        else:
            document.set_value((*path, "scale"), text)
        return
    if key == "count":
        key = "step" if axis.form is AxisForm.STEP else "num"
    document.set_value((*path, key), _value(text))


def set_item(document: ModelDocument, name: str, index: int, text: str) -> None:
    """Write one value of a list."""
    document.set_value((*SWEEP_PATH, name, index), _value(text))


def add_item(document: ModelDocument, name: str) -> None:
    """Add a value at the end of a list: a copy of the last one, to be edited."""
    path = (*SWEEP_PATH, name)
    values = document.value(path)
    if not isinstance(values, list):
        raise DocumentError(tr("the values of {0} are not a list").format(name))
    declared = document.value(("parameters", name), 1)
    document.set_value((*path, len(values)), values[-1] if values else declared)


def remove_item(document: ModelDocument, name: str, index: int) -> None:
    """Take a value out of a list."""
    document.cut((*SWEEP_PATH, name, index))


def move_item(document: ModelDocument, name: str, index: int, offset: int) -> None:
    """Move a value among the others of its list."""
    document.move((*SWEEP_PATH, name, index), offset)


def _in_unit_of(model: str, values: Sequence[str]) -> list[str]:
    """Write values in the unit of another one, where it has one that fits."""
    split = split_quantity(model)
    found = []
    for value in values:
        parts = split_quantity(value)
        number = None if split is None or parts is None else convert(*_pair(parts), split.unit)
        found.append(value if number is None or split is None else f"{number} {split.unit}")
    return [text.strip() for text in found]


def _pair(value: SplitQuantity) -> tuple[str, str]:
    return value.number, value.unit


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _value(text: Any) -> Any:
    """Write a cell as the model does: a bare number as a number, the rest as text."""
    return join_quantity(str(text), "")


def _integer(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        return 0

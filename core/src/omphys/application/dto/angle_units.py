"""The step of files from schema version 1 to 2: angles say their unit (ADR 0091).

Version 1 read an angle without a unit in radians; version 2 refuses it. The step writes what
was read, so the value stays the same to the last bit: ``45`` is ``45 rad``, and a number taken
from the parameters, as ``$(2*pi/n)``, becomes an expression, which is in radians by itself.

The angles are those of the orientation of a material and of the rotation of periodic sides, and
the ``feature_angle`` of an STL file, which version 1 read in degrees: ``40`` is ``40 deg``. A
material file has none: only a model places the axes of a material (ADR 0048). Every other one
of the format always had a unit.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, MutableMapping, MutableSequence
from typing import Any

from omphys.application.ports.documents import Location, dotted
from omphys.domain.shared import DomainError, Quantity

FEATURE_ANGLE: Location = ("geometry", "source", "feature_angle")
Holder = MutableMapping[str, Any] | MutableSequence[Any]


def write_angle_units(document: MutableMapping[str, Any]) -> list[str]:
    """Give each angle without a unit of a model file the one it was read in.

    Parameters
    ----------
    document : mutable mapping
        The parsed file, changed in place.

    Returns
    -------
    list of str
        One note for each angle written again.
    """
    notes: list[str] = []
    parameters: Mapping[str, Quantity] | None = None
    for location, holder, key in tuple(_angles(document)):
        written: Any = holder[key]  # type: ignore[index]
        if isinstance(written, str) and written.lstrip().startswith("$"):
            if parameters is None:
                from omphys.application.dto.parameters import declared_values

                parameters = declared_values(document)
            expression = _calculated(
                written, parameters, document if location == FEATURE_ANGLE else None
            )
            new: Any = expression
            shown = None if expression is None else f"expression {expression['expression']}"
        else:
            # There, version 1 took a text without a unit, "0.7", in radians as elsewhere.
            degrees = location == FEATURE_ANGLE and not isinstance(written, str)
            text = _with_unit(written, "deg" if degrees else "rad")
            new = shown = text
            if text is not None and not degrees:
                shown = f"{text} ({Quantity.parse(text).to('deg'):.6g} deg)"
        if new is not None:
            holder[key] = new  # type: ignore[index]
            notes.append(f"{dotted(location)}: {written} is now {shown}")
    return notes


def _with_unit(value: object, unit: str) -> str | None:
    """Return a number with its unit; ``None`` for anything else."""
    from omphys.application.dto.quantities import quantity  # here, as it brings Pydantic

    if isinstance(value, bool) or not isinstance(value, str | int | float):
        return None
    try:
        read = quantity(value)
    except DomainError:
        return None  # an expression, in radians by itself, or a mistake for the check to report
    number = float(read.si_value)
    if not read.is_dimensionless or not math.isfinite(number):
        return None
    # Not as it is written: YAML readers differ on whether 1e-3 is a number or a text.
    return f"{int(number) if number.is_integer() and abs(number) < 1e9 else number!r} {unit}"


def _calculated(
    text: str, parameters: Mapping[str, Quantity], in_degrees: Mapping[str, Any] | None
) -> dict[str, str] | None:
    """Return ``$name`` or ``$(...)`` as an expression, if its value has no unit.

    ``in_degrees`` is the document where that value was read in degrees: one that is in radians,
    as ``$(pi/4)``, was refused there, and stays for the check to refuse.
    """
    from omphys.application.dto.parameters import counts_radians, parameter_value
    from omphys.domain.sweep import REFERENCE

    found = REFERENCE.match(text)
    try:
        value = parameter_value(text, parameters)
    except DomainError:
        return None  # for the check to report
    if found is None or not value.is_dimensionless:
        return None
    if in_degrees is None:
        return {"expression": found["name"] or found["expression"]}
    if counts_radians(text, in_degrees, parameters):
        return None
    return {"expression": f"{found['name'] or '(' + found['expression'] + ')'}*(pi/180)"}


def _angles(document: Mapping[str, Any]) -> Iterator[tuple[Location, Holder, str | int]]:
    """Give where each angle may be: its location, and the mapping or list that holds it."""
    for label, material in _entries(document, "materials"):
        where: Location = ("materials", label)
        yield from _of_orientation(material, where)
        for name, entry in _entries(material, "properties"):
            yield from _of_orientation(entry, (*where, "properties", name))
    for label, constraint in _entries(document, "constraints"):
        rotation = constraint.get("rotation")
        if isinstance(rotation, MutableMapping) and "angle" in rotation:
            yield ("constraints", label, "rotation", "angle"), rotation, "angle"
    geometry = document.get("geometry")
    source = geometry.get("source") if isinstance(geometry, Mapping) else None
    if isinstance(source, MutableMapping) and "feature_angle" in source:
        yield FEATURE_ANGLE, source, "feature_angle"


def _entries(holder: Mapping[str, Any], key: str) -> Iterator[tuple[str, Mapping[str, Any]]]:
    section = holder.get(key)
    if isinstance(section, Mapping):
        for name, entry in section.items():
            if isinstance(entry, Mapping):
                yield str(name), entry


def _of_orientation(
    holder: Mapping[str, Any], where: Location
) -> Iterator[tuple[Location, Holder, str | int]]:
    orientation = holder.get("orientation")
    if not isinstance(orientation, MutableMapping):
        return
    where = (*where, "orientation")
    if "angle" in orientation:
        yield (*where, "angle"), orientation, "angle"
    angles = orientation.get("angles")
    if isinstance(angles, MutableSequence):
        for index in range(len(angles)):
            yield (*where, "angles", index), angles, index

"""Write a material as a library file (``data/materials/<field>/<name>.yaml``)."""

from __future__ import annotations

import json
import textwrap
from collections.abc import Iterable, Mapping

from omphys.domain.materials import Material, Property, TabulatedModel
from omphys.domain.shared import InvariantViolationError, Quantity

WIDTH = 99
VARIABLE_UNITS = {"temperature": "K", "pressure": "Pa"}


def _texts(items: Iterable[Quantity], unit: str) -> list[str]:
    return [json.dumps(f"{item.to(unit):.10g} {unit}") for item in items]


def _list(name: str, items: list[str]) -> list[str]:
    """``name: [a, b, ...]``, wrapped under its first item."""
    head = f"      {name}: ["
    lines, line = [], head
    for index, item in enumerate(items):
        text = item + ("]" if index == len(items) - 1 else ",")
        if line.strip() and len(line) + len(text) > WIDTH:
            lines.append(line.rstrip())
            line = " " * len(head)
        line += text + " "
    return [*lines, line.rstrip()]


def _property_lines(prop: Property, unit: str) -> list[str]:
    model = prop.model
    if not isinstance(model, TabulatedModel):
        msg = f"cannot write {prop.name}: only tabulated properties are written"
        raise InvariantViolationError(msg)
    variable = str(model.variable)
    ranges = ", ".join(
        f"{r.variable}: [{', '.join(_texts((r.minimum, r.maximum), _unit(str(r.variable))))}]"
        for r in prop.valid_for
    )
    return [
        f"  {prop.name}:",
        "    table:",
        *_list(variable, _texts(model.points, _unit(variable))),
        *_list("value", _texts(model.values, unit)),
        f"    extrapolation: {model.extrapolation.value}",
        f"    valid_for: {{{ranges}}}",
        f"    reference: {prop.reference}",
    ]


def _unit(variable: str) -> str:
    return VARIABLE_UNITS[variable]


def material_yaml(material: Material, units: Mapping[str, str], comments: Iterable[str]) -> str:
    """Text of the library file of a material with tabulated properties.

    Parameters
    ----------
    material : Material
        The material; every property a table of temperature or pressure.
    units : Mapping of str to str
        Unit to write each property in.
    comments : iterable of str
        Lines of the comment at the top.

    Returns
    -------
    str
        The file, with line feeds only; the same material gives the same text.

    Raises
    ------
    InvariantViolationError
        If a property is not a table.
    """
    lines = [f"# {comment}".rstrip() for comment in comments]
    lines += [
        "schema_version: 1",
        f"id: {material.id}",
        f"name: {json.dumps(material.name, ensure_ascii=False)}",
        f"description: {json.dumps(material.description, ensure_ascii=False)}",
        "",
        "properties:",
    ]
    for prop in material.properties:
        lines += _property_lines(prop, units[str(prop.name)])
    lines += ["", "references:"]
    for ref in material.references:
        lines += [f"  {ref.key}:", "    citation: >-"]
        lines += textwrap.wrap(
            ref.citation,
            WIDTH,
            initial_indent=" " * 6,
            subsequent_indent=" " * 6,
            break_long_words=False,
            break_on_hyphens=False,
        )
        if ref.doi is not None:
            lines.append(f"    doi: {json.dumps(ref.doi)}")
        if ref.url is not None:
            lines.append(f"    url: {json.dumps(ref.url)}")
    return "\n".join(lines) + "\n"

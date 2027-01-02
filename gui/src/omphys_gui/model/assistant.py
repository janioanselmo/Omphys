"""The guided start: what to calculate, which shape and which material make a complete model.

Each goal tells one story that fits every shape, so that nine models cover the choices and each
has a sum by hand to compare with (a fin, a cantilever, a resistance). The sizes and loads are
parameters with a name in the language of the window: they are what a user changes first.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.language import later, tr
from omphys_gui.model.library import LibraryMaterial
from omphys_gui.model.titles import plain_letters


class Goal(StrEnum):
    """What to calculate."""

    HEAT = "heat"
    BENDING = "bending"
    CURRENT = "current"


class Body(StrEnum):
    """The shape of the part; it lies along x."""

    BAR = "bar"
    ROD = "rod"
    PIPE = "pipe"


@dataclass(frozen=True, slots=True)
class Option:
    """What a card says of an answer, in English.

    Parameters
    ----------
    title : str
        The answer.
    about : str
        One line on it.
    drawing : str
        Its icon.
    """

    title: str
    about: str
    drawing: str


GOALS: Mapping[Goal, Option] = {
    Goal.HEAT: Option(later("How hot it gets"), later("Hot at one end, cooled by air"), "heat"),
    Goal.BENDING: Option(
        later("How much it bends"), later("Held at one end, a load at the other"), "solid"
    ),
    Goal.CURRENT: Option(
        later("How much current it carries"), later("A voltage between the two ends"), "electric"
    ),
}

BODIES: Mapping[Body, Option] = {
    Body.BAR: Option(later("Bar"), later("Rectangular, 200 x 20 x 10 mm"), "shape_box"),
    Body.ROD: Option(later("Rod"), later("Round, 200 mm long, 20 mm across"), "shape_cylinder"),
    Body.PIPE: Option(
        later("Pipe"), later("200 mm long, 30 mm across, wall of 5 mm"), "shape_annulus"
    ),
}

MATERIALS: Mapping[str, Option] = {
    "metals/aluminium_6061_t6": Option(
        later("Aluminium"), later("Light; heat and current pass easily"), "material"
    ),
    "metals/stainless_steel_aisi_304": Option(
        later("Stainless steel"), later("Stiff; heat and current pass slowly"), "material"
    ),
    "metals/copper": Option(
        later("Copper"), later("Heat and current pass very easily"), "material"
    ),
}
"""The materials on the page, by their place in the library; the others are one click further."""

NEEDS: Mapping[Goal, frozenset[str]] = {
    Goal.HEAT: frozenset({"thermal_conductivity"}),
    Goal.BENDING: frozenset({"youngs_modulus", "poissons_ratio"}),
    Goal.CURRENT: frozenset({"electrical_conductivity"}),
}
"""The properties that a material must have."""

PHYSICS: Mapping[Goal, str] = {
    Goal.HEAT: "heat_transfer",
    Goal.BENDING: "solid_mechanics",
    Goal.CURRENT: "electric_currents",
}
"""The type of physics of each goal: its module must be installed."""

_NOT_A_PART = ("bio", "fluids")
"""Folders of the library with what no bar, rod or pipe is made of."""

_SAYS: Mapping[Goal, str] = {
    Goal.HEAT: later(
        "One end is kept at 100 °C. Air at 20 °C cools the surface and the other end."
    ),
    Goal.BENDING: later("One end is fixed. A load of 10 N pulls the other end down."),
    Goal.CURRENT: later("A voltage of 1 mV between the two ends drives a current through it."),
}


def says(goal: Goal) -> str:
    """Return what happens to the part, in a sentence or two."""
    return tr(_SAYS[goal])


def suits(material: LibraryMaterial, goal: Goal) -> bool:
    """Whether a part of a material can be calculated for a goal.

    Only the model of heat has a temperature: a table in temperature serves no other.
    """
    has = {name for name, _, _ in material.properties}
    if goal is not Goal.HEAT:
        has -= material.varying
    return has >= NEEDS[goal] and material.folder not in _NOT_A_PART


def suitable(materials: Sequence[LibraryMaterial], goal: Goal) -> tuple[LibraryMaterial, ...]:
    """Return the materials of the library to choose from for a goal."""
    return tuple(material for material in materials if suits(material, goal))


def _name(text: str) -> str:
    """Return a name for the model file from a text in the language of the window.

    Examples
    --------
    >>> _name("Free end")
    'free_end'
    """
    return "_".join(plain_letters(tr(text)).split())


_SIZES: Mapping[Body, str] = {
    Body.BAR: "{length}: 200 mm\n  {width}: 20 mm\n  {height}: 10 mm",
    Body.ROD: "{length}: 200 mm\n  {diameter}: 20 mm",
    Body.PIPE: "{length}: 200 mm\n  {diameter}: 30 mm\n  {thickness}: 5 mm",
}

_SHAPES: Mapping[Body, str] = {
    Body.BAR: "{{primitive: box, size: [${length}, ${width}, ${height}]}}",
    Body.ROD: "{{primitive: cylinder, axis: x, radius: $({diameter}/2), height: ${length}}}",
    Body.PIPE: (
        "{{primitive: cylinder, axis: x, radius: $({diameter}/2), "
        "inner_radius: $({diameter}/2-{thickness}), height: ${length}}}"
    ),
}

_SIDES: Mapping[Body, tuple[str, str, str]] = {
    Body.BAR: ("xmin", "xmax", "[{part}.ymin, {part}.ymax, {part}.zmin, {part}.zmax]"),
    Body.ROD: ("bottom", "top", "{part}.outer"),
    Body.PIPE: ("bottom", "top", "{part}.outer"),
}
"""The end at x = 0, the other end and the outer surface."""

_AREAS: Mapping[Body, str] = {
    Body.BAR: "{width}*{height}",
    Body.ROD: "pi*{diameter}^2/4",
    Body.PIPE: "pi*{thickness}*({diameter}-{thickness})",
}

_MIDDLES: Mapping[Body, str] = {
    Body.BAR: "$({width}/2), $({height}/2)",
    Body.ROD: "0 mm, 0 mm",
    Body.PIPE: "0 mm, $({diameter}/2-{thickness}/2)",
}
"""Where a probe reads, across x: inside the material."""

_VALUES: Mapping[Goal, str] = {
    Goal.HEAT: "{hot}: 100 degC\n  {air}: 20 degC\n  {cooling}: 10 W/(m^2*K)",
    Goal.BENDING: "{load}: 10 N",
    Goal.CURRENT: "{voltage}: 1 mV",
}

_FIRST_END: Mapping[Goal, str] = {
    Goal.HEAT: later("hot end"),
    Goal.BENDING: later("fixed end"),
    Goal.CURRENT: later("live end"),
}
_OTHER_END: Mapping[Goal, str] = {
    Goal.HEAT: later("free end"),
    Goal.BENDING: later("loaded end"),
    Goal.CURRENT: later("ground end"),
}

_CONDITIONS: Mapping[Goal, str] = {
    Goal.HEAT: """\
      - {{type: temperature, boundaries: {first}, temperature: ${hot}}}
      - type: convection
        boundaries: [{surface}, {other}]
        heat_transfer_coefficient: ${cooling}
        external_temperature: ${air}""",
    Goal.BENDING: """\
      - {{type: fixed, boundaries: {first}}}
      - {{type: traction, boundaries: {other}, traction_z: $(-{load}/({area}))}}""",
    Goal.CURRENT: """\
      - {{type: electric_potential, boundaries: {first}, electric_potential: ${voltage}}}
      - {{type: ground, boundaries: {other}}}""",
}

# A thin wall makes small cells: at the level "normal" the pipe has 38 000, at "coarse" 6 000.
_MODEL = """\
schema_version: 2
name: {name}
description: {description}

parameters:
  {sizes}
  {values}

geometry:
  space: 3d
  regions: [{part}]
  boundaries: [{boundaries}]
  source:
    shapes:
      {part}: {shape}
    regions:
      {part}: {part}
    boundaries:
      {sides}

mesh:
  level: {level}
  geometric_order: 2

materials:
  {material_name}:
    library: {material}
    regions: {part}

physics:
  {physics_name}:
    type: {physics}
    discretization: {{degree: 2}}
    boundary_conditions:
{conditions}

studies:
  {study}:
    steps:
      - type: stationary

probes:
  {probe}: {{point: [${length}, {middle}]}}
"""


def model(goal: Goal, body: Body, material: str) -> ModelDocument:
    """Return a complete model, ready to run, that no file has yet.

    Parameters
    ----------
    goal : Goal
        What to calculate.
    body : Body
        The shape.
    material : str
        A material of the library, by its id: one that :func:`suits` the goal.
    """
    words = {
        "length": _name(later("length")),
        "width": _name(later("width")),
        "height": _name(later("height")),
        "diameter": _name(later("diameter")),
        "thickness": _name(later("thickness")),
        "hot": _name(later("hot temperature")),
        "air": _name(later("air temperature")),
        "cooling": _name(later("cooling by air")),
        "load": _name(later("load")),
        "voltage": _name(later("applied voltage")),
        "part": _name(later("part")),
        "surface": _name(later("surface")),
        "first": _name(_FIRST_END[goal]),
        "other": _name(_OTHER_END[goal]),
        "study": _name(later("steady")),
        "physics_name": _name(_LABELS[goal]),
        "physics": PHYSICS[goal],
        "level": "coarse" if body is Body.PIPE else "normal",
        "material": material,
        "material_name": material.rsplit("/", 1)[-1],
        "name": "_".join((_name(BODIES[body].title), _name(_LABELS[goal]))),
        "description": f'"{says(goal)}"',
    }
    first, other, around = (side.format_map(words) for side in _SIDES[body])
    ends = {words["first"]: first, words["other"]: other}
    sides = {end: f"{words['part']}.{side}" for end, side in ends.items()}
    if goal is Goal.HEAT:
        sides[words["surface"]] = around
    words |= {
        "sizes": _SIZES[body].format_map(words),
        "values": _VALUES[goal].format_map(words),
        "shape": _SHAPES[body].format_map(words),
        "area": _AREAS[body].format_map(words),
        "middle": _MIDDLES[body].format_map(words),
        "boundaries": ", ".join(sides),
        "sides": "\n      ".join(f"{name}: {side}" for name, side in sides.items()),
        "probe": words["other"],
    }
    if goal is Goal.CURRENT:  # at the end of zero there is nothing to read
        words["probe"] = _name(later("middle"))
        words["length"] = f"({words['length']}/2)"
    words["conditions"] = _CONDITIONS[goal].format_map(words)
    return ModelDocument.starting_from(_MODEL.format_map(words))


_LABELS: Mapping[Goal, str] = {
    Goal.HEAT: later("heat"),
    Goal.BENDING: later("bending"),
    Goal.CURRENT: later("current"),
}
"""The name of the physics in the model, and the end of the name of the model."""

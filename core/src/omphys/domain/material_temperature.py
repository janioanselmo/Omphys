"""Material tables in the temperature when nothing in the model calculates it (ADR 0094).

Many materials of the library have their properties tabulated in the temperature. Where a physics
of the model solves the temperature, a table follows it. Where none does, each table is read at
one temperature: the ``material_temperature`` of the physics that reads it, 20 degC by default.
:func:`hold_materials` finds those values, so the rest of the model sees constants.

Only tables in the temperature are held: an expression that reads it still needs a physics that
solves it. The value used is never silent: :func:`held_findings` says each one.

Pure Python.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from omphys.domain.materials import (
    SINGLE_TEMPERATURE_SLACK,
    ConstantModel,
    Material,
    PrincipalModel,
    Property,
    PropertyModel,
    ScalarModel,
    TabulatedModel,
    scalar_parts,
)
from omphys.domain.physics import MATERIAL_TEMPERATURE, Finding, PhysicsSetup, Severity
from omphys.domain.shared import Identifier, Quantity, si_symbol

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

TEMPERATURE = Identifier("temperature")
"""The variable of the tables, and the field that they follow when a physics solves it."""
KEY = str(MATERIAL_TEMPERATURE.name)

Path = tuple[str | int, ...]


@dataclass(frozen=True, slots=True)
class HeldProperty:
    """A property tabulated in the temperature, as read in a region at one temperature.

    Parameters
    ----------
    assignment : Identifier
        Label of the material in the model.
    material : Material
        The material, as given.
    region : Identifier
        Where it is read.
    physics : tuple of Identifier
        The physics that read it there.
    temperature : Quantity
        The temperature it is read at.
    resolved : Property
        The property with the value (or the principal values) at that temperature in the place
        of its tables.
    """

    assignment: Identifier
    material: Material
    region: Identifier
    physics: tuple[Identifier, ...]
    temperature: Quantity
    resolved: Property

    @property
    def path(self) -> Path:
        """Where the property is in the model file."""
        return ("materials", str(self.assignment), "properties", str(self.resolved.name))

    @property
    def tables(self) -> tuple[TabulatedModel, ...]:
        """The tables that were read."""
        return _tables(self.material.get_property(self.resolved.name).model)

    @property
    def values(self) -> tuple[Quantity, ...]:
        """What the tables give at the temperature, in their order."""
        given = scalar_parts(self.material.get_property(self.resolved.name).model)
        return tuple(
            part.value
            for old, part in zip(given, scalar_parts(self.resolved.model), strict=True)
            if _in_temperature(old) and isinstance(part, ConstantModel)
        )


def solved_temperatures(model: SimulationModel) -> tuple[str, ...]:
    """Return what gives the model a temperature: fields, states, a global or another program.

    A field in kelvin under another name counts: the materials are then not at a temperature that
    nobody calculates, and a table in ``temperature`` is refused as before.
    """
    given = [(v.name, v.unit) for setup in model.physics for v in setup.interface.variables]
    given += [(state.name, state.unit) for state in model.state_variables]
    names = [str(name) for name, unit in given if name == TEMPERATURE or _in_kelvin(unit)]
    names += [str(g.name) for g in model.global_variables if g.name == TEMPERATURE]
    if model.co_simulation is not None:
        names += [
            str(field.name)
            for interface in model.co_simulation.interfaces
            for field in interface.reads
            if field.name == TEMPERATURE or _in_kelvin(field.unit)
        ]
    return tuple(dict.fromkeys(names))


def hold_materials(
    model: SimulationModel,
) -> tuple[tuple[HeldProperty, ...], list[tuple[str, Path]]]:
    """Read the tables in the temperature of a model that does not calculate it.

    Returns
    -------
    tuple
        The properties read, by region, none if something gives the temperature; and what is
        wrong, each with its path: a temperature given where one is calculated, two of them in
        one region, or one out of a table. A property of these is held too, so that it is
        reported once.
    """
    given = [setup for setup in model.physics if setup.material_temperature is not None]
    if solved := solved_temperatures(model):
        return (), [
            (
                f"physics {setup.label}: material_temperature is for a model that does not "
                f"calculate the temperature, and this one has {', '.join(solved)}, which the "
                "tables of the materials follow; take material_temperature out",
                _own_path(setup),
            )
            for setup in given
        ]
    held: list[HeldProperty] = []
    problems: dict[tuple[str, Path], None] = {}
    for assignment in model.materials:
        for region in assignment.regions:
            readers = [
                (setup, names)
                for setup, names in _readers(model, region)
                if any(_has_table(assignment.material, name) for name in names)
            ]
            if not readers:
                continue
            first = readers[0][0]
            for setup, _ in readers[1:]:
                if setup.temperature_of_materials != first.temperature_of_materials:
                    at = setup if setup.material_temperature is not None else first
                    problems[
                        f"region {region}: physics {first.label} reads its material at "
                        f"{shown(first.temperature_of_materials)} and physics {setup.label} at "
                        f"{shown(setup.temperature_of_materials)}; "
                        "give both the same material_temperature",
                        _own_path(at),
                    ] = None
            names = dict.fromkeys(name for _, read in readers for name in read)
            for name in names:
                if not _has_table(assignment.material, name):
                    continue
                item = _held(
                    assignment.label,
                    assignment.material,
                    region,
                    tuple(setup.label for setup, read in readers if name in read),
                    first.temperature_of_materials,
                    name,
                )
                held.append(item)
                if outside := _outside_table(item):
                    problems[outside, item.path] = None
    return tuple(held), list(problems)


def held_findings(model: SimulationModel) -> tuple[Finding, ...]:
    """Say the temperature and the value of each property held, and what is doubtful in them.

    A note for each value; a warning for a value used outside its ``valid_for``, with the slack
    of a value given at one temperature, and for a temperature given that no property reads.
    """
    return (*held_notes(model), *_doubts(model))


def held_notes(model: SimulationModel) -> tuple[Finding, ...]:
    """Say the temperature and the value of each property held, for the check and for the run."""
    found: dict[tuple[str, Path], Finding] = {}
    for item in model.held_properties:
        at = shown(item.temperature)
        ends = [end for table in item.tables if (end := _end_used(table, item.temperature))]
        where = (
            f", the value of its table at {shown(ends[0])}, used at {at}" if ends else f" at {at}"
        )
        text = (
            f"material {item.material.id}: {item.resolved.name} = {_written(item.values)}{where}; "
            "no physics of the model calculates the temperature, and material_temperature of "
            f"physics {item.physics[0]} sets another"
        )
        found.setdefault((text, item.path), Finding(text, item.path, Severity.NOTE))
    return tuple(found.values())


def held_record(model: SimulationModel) -> list[dict[str, object]]:
    """Return the properties held, for the manifest of the run: one entry by material and value."""
    found: dict[tuple[Identifier, Identifier, Quantity], dict[str, object]] = {}
    regions: dict[tuple[Identifier, Identifier, Quantity], list[str]] = {}
    readers: dict[tuple[Identifier, Identifier, Quantity], dict[str, None]] = {}
    for item in model.held_properties:
        key = (item.assignment, item.resolved.name, item.temperature)
        values = [value.si_value for value in item.values]
        regions.setdefault(key, []).append(str(item.region))
        readers.setdefault(key, {}).update(dict.fromkeys(map(str, item.physics)))
        found[key] = {
            "material": str(item.assignment),
            "property": str(item.resolved.name),
            "regions": regions[key],
            "physics": list(readers[key]),
            "temperature_K": item.temperature.si_value,
            "value": values[0] if len(values) == 1 else values,
            "unit": _unit(item.values[0]),
        }
    return list(found.values())


def shown(temperature: Quantity) -> str:
    """Return a temperature as people write it, in degC."""
    return f"{temperature.to('degC'):.6g} degC"


def _in_kelvin(unit: str) -> bool:
    return Quantity.of(1, unit, difference=True).has_dimension_of("K")


def _unit(value: Quantity) -> str:
    return si_symbol(value.si_unit)


def _written(values: tuple[Quantity, ...]) -> str:
    texts = [f"{value.si_value:.6g} {_unit(value)}".rstrip() for value in values]
    return texts[0] if len(texts) == 1 else f"[{', '.join(texts)}]"


def _own_path(setup: PhysicsSetup) -> Path:
    return ("physics", str(setup.label), KEY)


def _in_temperature(part: ScalarModel) -> bool:
    return isinstance(part, TabulatedModel) and part.variable == TEMPERATURE


def _tables(model: PropertyModel) -> tuple[TabulatedModel, ...]:
    return tuple(
        part
        for part in scalar_parts(model)
        if isinstance(part, TabulatedModel) and _in_temperature(part)
    )


def _has_table(material: Material, name: Identifier) -> bool:
    """Whether a property is tabulated in the temperature, by points that are temperatures."""
    if not material.has_property(name):
        return False
    return any(
        table.points[0].has_dimension_of("K")
        for table in _tables(material.get_property(name).model)
    )


def _readers(
    model: SimulationModel, region: Identifier
) -> Iterator[tuple[PhysicsSetup, tuple[Identifier, ...]]]:
    """Physics that read the material of a region, with the properties each one may read.

    Those that the couplings into it read count as read by it.
    """
    for setup in model.physics:
        names: dict[Identifier, None] = {}
        if region in model.regions_of(setup):
            for spec in setup.interface.material_properties:
                if model.may_read(setup, spec.name):
                    names[spec.name] = None
        for coupling in model.couplings_into(setup.label):
            if region in model.coupling_regions(coupling):
                names.update(
                    (spec.name, None)
                    for slot in coupling.slots
                    for spec in slot.role.material_properties
                )
        if names:
            yield setup, tuple(names)


def _held(
    label: Identifier,
    material: Material,
    region: Identifier,
    physics: tuple[Identifier, ...],
    temperature: Quantity,
    name: Identifier,
) -> HeldProperty:
    prop = material.get_property(name)

    def value(part: ScalarModel) -> ScalarModel:
        if not isinstance(part, TabulatedModel) or not _in_temperature(part):
            return part
        return ConstantModel(part.evaluate(_end_used(part, temperature) or temperature))

    model = prop.model
    if isinstance(model, PrincipalModel):
        model = replace(model, values=tuple(map(value, model.values)))
    elif isinstance(model, TabulatedModel):
        model = value(model)
    return HeldProperty(label, material, region, physics, temperature, replace(prop, model=model))


def _end_used(table: TabulatedModel, temperature: Quantity) -> Quantity | None:
    """Return the end of a table that is read instead of a temperature out of it."""
    first, last = table.points[0], table.points[-1]
    if temperature.si_value < first.si_value:
        return first
    return last if temperature.si_value > last.si_value else None


def _outside_table(item: HeldProperty) -> str | None:
    """Refuse a temperature far from a table: one near its end reads the end, and is told."""
    for table in item.tables:
        end = _end_used(table, item.temperature)
        if (
            end is None
            or abs(end.si_value - item.temperature.si_value) <= SINGLE_TEMPERATURE_SLACK
        ):
            continue
        return (
            f"material {item.material.id}: {item.resolved.name} has a table from "
            f"{shown(table.points[0])} to {shown(table.points[-1])}, and physics "
            f"{item.physics[0]} reads it at {shown(item.temperature)}; "
            "give the physics a material_temperature within the table, or the property one value "
            "in this material"
        )
    return None


def _doubts(model: SimulationModel) -> Iterator[Finding]:
    """Warn of values out of their ``valid_for``, and of a temperature that changes nothing."""
    told: set[str] = set()
    for assignment in model.materials if not solved_temperatures(model) else ():
        material = assignment.material
        for setup, name in (
            (setup, name)
            for region in assignment.regions
            for setup, names in _readers(model, region)
            for name in names
            if material.has_property(name)
        ):
            # the temperature of a constant is known only if the model gives it
            if setup.material_temperature is None and not _has_table(material, name):
                continue
            prop = material.get_property(name)
            text = _outside_range(material, prop, setup.temperature_of_materials)
            if text and text not in told:
                told.add(text)
                path = ("materials", str(assignment.label), "properties", str(name))
                yield Finding(text, path, Severity.WARNING)
    for setup in model.physics:
        if setup.material_temperature is None:
            continue
        if not any(setup.label in item.physics for item in model.held_properties):
            yield Finding(
                f"physics {setup.label}: material_temperature changes nothing, because no "
                "property that the physics reads is tabulated in the temperature",
                _own_path(setup),
                Severity.WARNING,
            )


def _outside_range(material: Material, prop: Property, temperature: Quantity) -> str | None:
    for valid in prop.valid_for:
        if valid.variable != TEMPERATURE or not valid.minimum.has_dimension_of("K"):
            continue
        slack, at = SINGLE_TEMPERATURE_SLACK, temperature.si_value
        if valid.minimum.si_value - slack <= at <= valid.maximum.si_value + slack:
            continue
        return (
            f"material {material.id}: {prop.name} is read at {shown(temperature)}, and it is "
            f"valid from {shown(valid.minimum)} to {shown(valid.maximum)}"
        )
    return None

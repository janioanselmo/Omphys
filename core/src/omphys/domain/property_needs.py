"""What a step needs of the material properties, decided without the mesh (RNF-11).

A physics declares in its interface which properties it reads; some needs depend on the step
and on the other settings of the physics (a gravity needs ``density`` in a stationary step too)
or on how a property may vary (a stiffness that only varies in space). These functions say
both, in the words of the solver, for the rules a physics lists under ``model_rules``; the
solver takes its own messages from here.

Pure Python.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from omphys.domain.expressions import TABLE_TIME, Dependence, Expression, Table
from omphys.domain.materials import (
    ConstantModel,
    ExpressionModel,
    Extrapolation,
    Material,
    PropertyModel,
    ScalarModel,
    TabulatedModel,
    scalar_parts,
)
from omphys.domain.physics import Finding, PhysicsSetup
from omphys.domain.shared import Identifier
from omphys.domain.study import EigenStep, Step

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

TIME_READ = "t"
"""What :func:`names_read` gives for a property that reads the time."""


def names_read(property_model: PropertyModel) -> frozenset[str]:
    """Return the names a property reads: table variables, fields, states, globals and ``t``.

    Coordinates are left out. The principal values of an anisotropic property count (ADR 0048).
    """
    found: set[str] = set()
    for part in scalar_parts(property_model):
        found.update(str(v) for v in part.variables)
        if isinstance(part, ExpressionModel) and Dependence.TIME in part.expression.depends_on():
            found.add(TIME_READ)
    return frozenset(found)


def beyond_space(part: ScalarModel) -> str | None:
    """Say what a value varies with, if with more than the coordinates; ``None`` otherwise."""
    if isinstance(part, TabulatedModel):
        return f"tabulated in {part.variable}"
    if isinstance(part, ExpressionModel) and (
        part.expression.fields or Dependence.TIME in part.expression.depends_on()
    ):
        return f"an expression of time or of a field ({part.expression})"
    return None


def space_only_refusal(
    material: Material, name: str, part: ScalarModel, label: Identifier | str
) -> str | None:
    """Refuse a value a physics needs constant, or varying only in space (ADR 0045)."""
    what = beyond_space(part)
    if what is None:
        return None
    return (
        f"material {material.id}: {name} is {what}; the physics {label} needs it constant "
        "here, or varying only in space"
    )


def held_ends_refusal(material: Material, name: str, part: ScalarModel) -> str | None:
    """Refuse a table that forbids extrapolation: the range of a field is not known before."""
    if isinstance(part, TabulatedModel) and part.extrapolation is Extrapolation.ERROR:
        return (
            f"material {material.id}: the table of {name} refuses extrapolation; the FEniCSx "
            "backend holds the end values (extrapolation: constant)"
        )
    return None


def open_table_refusal(table: Table) -> str | None:
    """Refuse a value tabulated in a coordinate or a field that forbids extrapolation.

    A table in time is checked against the spans of the steps instead (ADR 0015).
    """
    if table.extrapolation is Extrapolation.ERROR and table.variable != TABLE_TIME:
        return (
            f"a table in {table.variable} with extrapolation: error cannot be checked before "
            "solving; the FEniCSx backend holds the end values (use extrapolation: constant)"
        )
    return None


def models_of(
    model: SimulationModel, setup: PhysicsSetup, name: str
) -> list[tuple[Identifier, Material, PropertyModel | None]]:
    """Return (region, material, property or ``None``) over the regions of a physics."""
    found: list[tuple[Identifier, Material, PropertyModel | None]] = []
    for region in model.regions_of(setup):
        material = model.material_of(region)
        if material is None:
            continue  # the model reports it
        given = material.get_property(name).model if material.has_property(name) else None
        found.append((region, material, given))
    return found


def follows_solution(model: SimulationModel, setup: PhysicsSetup, name: str) -> Identifier | None:
    """Return the first region where a property changes during a solve or a time step, if any.

    It does when it reads the physics' own field, the time, one of its state variables or a
    global variable: what puts it in Newton's residual (ADR 0045).
    """
    moving = {TIME_READ, *(str(v.name) for v in setup.interface.variables)}
    moving |= {str(s.name) for s in model.state_variables_of(setup.label)}
    moving |= {str(g.name) for g in model.global_variables}
    for region, _, given in models_of(model, setup, name):
        if given is not None and names_read(given) & moving:
            return region
    return None


def missing_properties(
    model: SimulationModel, setup: PhysicsSetup, names: Iterable[str], needed_by: str
) -> Iterator[Finding]:
    """Refuse a material of the physics without a property that ``needed_by`` reads.

    Every region of the physics counts: the solver builds the property over all of them.
    """
    for name in names:
        for region, material, given in models_of(model, setup, name):
            if given is None:
                yield Finding(
                    f"material {material.id} in region {region} lacks {name} (needed by "
                    f"{needed_by})",
                    model.property_path(region, name),
                )


def space_only(
    model: SimulationModel, setup: PhysicsSetup, names: Iterable[str]
) -> Iterator[Finding]:
    """Refuse properties that vary with more than the coordinates (see the solver's messages)."""
    for name in names:
        for region, material, given in models_of(model, setup, name):
            for part in scalar_parts(given) if given is not None else ():
                if refusal := space_only_refusal(material, name, part, setup.label):
                    yield Finding(refusal, model.property_path(region, name))


def held_ends(
    model: SimulationModel, setup: PhysicsSetup, names: Iterable[str]
) -> Iterator[Finding]:
    """Refuse the tables of some properties that forbid extrapolation."""
    for name in names:
        for region, material, given in models_of(model, setup, name):
            for part in scalar_parts(given) if given is not None else ():
                if refusal := held_ends_refusal(material, name, part):
                    yield Finding(refusal, model.property_path(region, name))


def constant_only(
    model: SimulationModel, setup: PhysicsSetup, name: str, regions: Iterable[Identifier] = ()
) -> Iterator[tuple[Identifier, Material]]:
    """Yield where a property is given and is not a constant, over some regions (default: all)."""
    wanted = set(regions)
    for region, material, given in models_of(model, setup, name):
        if wanted and region not in wanted:
            continue
        if given is not None and not isinstance(given, ConstantModel):
            yield region, material


def transport_in_modes(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse transport by a velocity that depends on time in an eigenvalue step.

    The modes of an equation whose coefficients change in time are not those of one matrix.
    A velocity constant in time makes a non-symmetric problem, which the solver takes
    (ADR 0051, note of 2026-12-27).
    """
    if not isinstance(step, EigenStep):
        return
    for index, source in enumerate(setup.sources):
        if str(source.type) != "advection":
            continue
        for name in map(str, source.parameters.names):
            value = source.parameters.value(name)
            if (
                name.startswith("velocity_")
                and isinstance(value, Expression)
                and Dependence.TIME in value.depends_on()
            ):
                yield Finding(
                    f"advection: {name} depends on time; an eigenvalue step needs a velocity "
                    "constant in time (ADR 0051)",
                    ("physics", str(setup.label), "sources", index, name),
                )

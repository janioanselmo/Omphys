"""What a step needs of the material properties, decided without the mesh (RNF-11).

A physics declares in its interface which properties it reads; some needs depend on the step
and on the other settings of the physics (a gravity needs ``density`` in a stationary step too)
or on how a property may vary (a stiffness that only varies in space). These functions say
both, in the words of the solver, for the rules a physics lists under ``model_rules``; the
solver takes its own messages from here.

Pure Python.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Sequence
from typing import TYPE_CHECKING

from omphys.domain.expressions import TABLE_TIME, Dependence, Table, is_zero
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
from omphys.domain.physics import Finding, PhysicsSetup, Severity
from omphys.domain.shared import Identifier, Quantity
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


NEGLIGIBLE_TRANSPORT = 1e-4
"""Peclet number of the largest cell below which :func:`transport_in_modes` only warns.

The solver takes a matrix symmetric to 1e-10; the margin is for cells much finer than the
largest one and for a transport in a small part of the model."""


def transport_in_modes(
    model: SimulationModel,
    setup: PhysicsSetup,
    step: Step,
    conduction: str,
    capacity: Sequence[str] = (),
) -> Iterator[Finding]:
    """Refuse transport by a velocity in an eigenvalue step, whose matrix must be symmetric.

    The solver measures the asymmetry of the matrix, so a velocity of zero, or a negligible
    one, runs. This is an error where the numbers of the model say that the velocity counts:
    all of them constants, with a Peclet number of the largest cell above
    :data:`NEGLIGIBLE_TRANSPORT`. It is a warning where they do not say (a velocity that varies
    in space or comes from a flow, a mesh without a largest size).

    Parameters
    ----------
    model, setup, step : SimulationModel, PhysicsSetup, Step
        As every rule of ``model_rules`` gets them.
    conduction : str
        The conductivity or diffusivity: a material property, or a parameter of a source that
        replaces it.
    capacity : sequence of str, optional
        Material properties whose product multiplies the velocity (the heat capacity).
    """
    if not isinstance(step, EigenStep):
        return
    for index, source in enumerate(setup.sources):
        if str(source.type) != "advection":
            continue
        names = [name for name in map(str, source.parameters.names) if name[:9] == "velocity_"]
        velocity = [source.parameters.value(name) for name in names]
        if all(v.si_value == 0 if isinstance(v, Quantity) else is_zero(v) for v in velocity):
            continue
        replaced = [
            other.parameters.value(conduction)
            for other in setup.sources
            if conduction in other.parameters
        ]
        spread = _constants(model, setup, conduction)
        stored = [_constants(model, setup, name) for name in capacity]
        size = model.mesh.max_size
        what = "transport by a velocity makes the matrix of the equation not symmetric, and an"
        what += " eigenvalue step needs it symmetric (ADR 0028)"
        where = ("physics", str(setup.label), "sources", index)
        speeds = [abs(v.si_value) for v in velocity if isinstance(v, Quantity)]
        if (
            size is not None
            and spread
            and all(stored)
            and not replaced
            and len(speeds) == len(velocity)
            and max(speeds) * size.meters * math.prod(min(values) for values in stored)
            > NEGLIGIBLE_TRANSPORT * max(spread)
        ):
            yield Finding(f"{what}; leave the advection out", where)
        else:
            text = f"{what}: the run refuses this advection unless its velocity is zero"
            yield Finding(f"{text} or negligible", where, Severity.WARNING)


def _constants(model: SimulationModel, setup: PhysicsSetup, name: str) -> list[float]:
    """Return the values of a property over the regions, or none if some is not a constant."""
    values: list[float] = []
    for _, _, given in models_of(model, setup, name):
        for part in scalar_parts(given) if given is not None else ():
            if not isinstance(part, ConstantModel):
                return []
            values.append(part.value.si_value)
    return values

r"""Declarative description of laminar incompressible flow (ADR 0033).

Strong form, for the velocity :math:`\mathbf{u}` (m/s) and the pressure :math:`p`
(Pa) of a Newtonian fluid of density :math:`\rho` (kg/m³) and dynamic viscosity
:math:`\mu` (Pa·s), with a body force :math:`\mathbf{f}` (N/m³):

.. math::

    \rho (\mathbf{u} \cdot \nabla) \mathbf{u} - \nabla \cdot \boldsymbol{\sigma}
    = \mathbf{f}, \qquad \nabla \cdot \mathbf{u} = 0, \qquad
    \boldsymbol{\sigma} = -p \mathbf{I} + \mu (\nabla \mathbf{u} + \nabla \mathbf{u}^T).

The option ``inertia: false`` drops the convective term (Stokes flow). Spaces:
plane 2D, 3D and 2D axisymmetric without swirl. Taylor-Hood elements: ``degree``
is that of the velocity (2 or 3), the pressure has one less. Stationary and transient steps.

Conditions: ``wall`` (no slip, or a moving wall), ``inlet_velocity`` (by component,
or ``normal_velocity`` into the domain), ``outlet`` (undisturbed outflow at a given
pressure), ``pressure`` (normal stress :math:`-p_0 \mathbf{n}`), ``symmetry`` and
``slip`` (:math:`\mathbf{u} \cdot \mathbf{n} = 0`, no tangential traction) and
``pressure_point`` (the pressure at one point, when every boundary prescribes the
velocity and the pressure is otherwise fixed only up to a constant). A boundary
without a condition is free of stress. Vector data are given by component with the
coordinate names of the model's space (``velocity_x``, ``force_density_z``). The
sources and the viscosity may read the fields of other physics, such as the temperature
(buoyancy, see ``docs/theory/laminar-flow.md``); :func:`reads_rule` says what else they
may not read. Two sides
may be periodic (``constraints:``, ADR 0052): both the velocity and the pressure are then the
same on them, and a ``body_force`` stands for the mean pressure gradient. The
weak form lives in ``omphys_flow.infrastructure.fenicsx``; this module is pure Python.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.geometry import Space
from omphys.domain.materials import ConstantModel, TabulatedModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldRank,
    FieldVariable,
    Finding,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    PhysicsSetup,
    Rotation,
    SolvedField,
    Source,
    SourceType,
)
from omphys.domain.property_needs import (
    TIME_READ,
    held_ends,
    missing_properties,
    models_of,
    names_read,
    space_only,
)
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.domain.study import Step, Transient

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

AXES = ("x", "y", "z", "r")
"""Every component name a vector parameter may carry; :func:`components` says which apply."""

SPACE = frozenset({Dependence.SPACE})
SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
ANYTHING = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})

BUOYANCY = "give buoyancy as a body_force that reads the temperature (ADR 0033)"
"""What to do instead of a density that depends on the temperature."""


def components(space: Space) -> tuple[str, ...]:
    """Names of the velocity components in a model's space: its coordinate names.

    Raises
    ------
    InvariantViolationError
        For a 1D model: a flow needs at least two dimensions.
    """
    if space is Space.LINE:
        msg = "laminar flow needs a 2d, 2d_axisymmetric or 3d model, not 1d"
        raise InvariantViolationError(msg)
    return space.coordinates


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


def _vector(
    prefix: str, unit: str, what: str, varies_in: frozenset[Dependence] = SPACE_TIME
) -> tuple[ParameterSpec, ...]:
    """Return the optional components ``<prefix>_x``, ``_y``, ``_z`` and ``_r`` of a vector."""
    return tuple(
        _spec(
            f"{prefix}_{axis}",
            unit,
            f"{what}, {axis} component.",
            required=False,
            varies_in=varies_in,
        )
        for axis in AXES
    )


BOUNDARY_CONDITIONS = (
    BoundaryConditionType(
        Identifier("wall"),
        BoundaryConditionKind.DIRICHLET,
        _vector("wall_velocity", "m/s", "Velocity of a moving wall"),
        description=(
            "No slip: the fluid has the velocity of the wall, zero unless given; "
            "components left out are zero."
        ),
        title="Wall (no slip)",
        symbol="wall",
    ),
    BoundaryConditionType(
        Identifier("inlet_velocity"),
        BoundaryConditionKind.DIRICHLET,
        (
            *_vector("velocity", "m/s", "Prescribed velocity"),
            _spec(
                "normal_velocity",
                "m/s",
                "Speed into the domain, normal to a flat boundary (negative leaves).",
                required=False,
                varies_in=SPACE_TIME,
            ),
        ),
        description=(
            "Prescribed velocity: by component (those left out are zero) or as "
            "normal_velocity; a profile is an expression in the coordinates."
        ),
        synonyms=("inflow", "entrance"),
        symbol="velocity",
    ),
    BoundaryConditionType(
        Identifier("outlet"),
        BoundaryConditionKind.NEUMANN,
        (
            _spec(
                "pressure",
                "Pa",
                "Pressure p0 at the outlet; 0 Pa when left out. Gauge or absolute, the same in "
                "every condition: only differences count.",
                required=False,
                varies_in=SPACE_TIME,
            ),
        ),
        description=(
            "Undisturbed outflow (do-nothing): (-p I + mu grad u) n = -p0 n, which a "
            "fully developed flow satisfies."
        ),
        synonyms=("outflow", "exit"),
    ),
    BoundaryConditionType(
        Identifier("pressure"),
        BoundaryConditionKind.NEUMANN,
        (
            _spec(
                "pressure",
                "Pa",
                "Pressure p0 on the boundary. Gauge or absolute, the same in every condition: "
                "only differences count.",
                varies_in=SPACE_TIME,
            ),
        ),
        description="Normal stress: (-p I + mu (grad u + grad u^T)) n = -p0 n.",
        synonyms=("inlet", "outlet", "open boundary"),
        symbol="pressure",
    ),
    BoundaryConditionType(
        Identifier("symmetry"),
        BoundaryConditionKind.DIRICHLET,
        (),
        description="Symmetry plane: no normal velocity, no tangential traction.",
        synonyms=("mirror",),
        symbol="guided",
    ),
    BoundaryConditionType(
        Identifier("slip"),
        BoundaryConditionKind.DIRICHLET,
        (),
        description="Frictionless wall: no normal velocity, no tangential traction.",
        title="Wall (slip)",
        synonyms=("frictionless",),
        symbol="guided",
    ),
    BoundaryConditionType(
        Identifier("pressure_point"),
        BoundaryConditionKind.NEUMANN,
        (
            *_vector("point", "m", "Position of the point", frozenset()),
            _spec("pressure", "Pa", "Pressure at the point; 0 Pa when left out.", required=False),
        ),
        description=(
            "Pressure at one point of the fluid (point_x, point_y, ...), for a flow whose "
            "velocity is prescribed on every boundary; give it on any one of them."
        ),
        with_essential=True,
        title="Pressure at a point",
        synonyms=("reference", "pin"),
        symbol="value",
    ),
)

SOURCES = (
    SourceType(
        Identifier("body_force"),
        _vector("force_density", "N/m**3", "Body force per unit volume", ANYTHING),
        description=(
            "Body force per unit volume f; components left out are zero. It may read the "
            "fields of other physics, such as the temperature (buoyancy)."
        ),
        synonyms=("volume force", "load"),
    ),
    SourceType(
        Identifier("gravity"),
        _vector("acceleration", "m/s**2", "Gravitational acceleration", ANYTHING),
        description="Weight rho g, with the material's density; components left out are zero.",
        synonyms=("weight", "buoyancy"),
    ),
)

MATERIAL_PROPERTIES = (
    _spec(
        "dynamic_viscosity",
        "Pa*s",
        "Dynamic viscosity mu; it may depend on the fields of other physics.",
        minimum=Quantity.of(0, "Pa*s"),
        exclusive_minimum=True,
    ),
    _spec(
        "density",
        "kg/m**3",
        "Density rho, for the inertia and gravity; not needed by Stokes flow without gravity.",
        required=False,
        minimum=Quantity.of(0, "kg/m**3"),
        exclusive_minimum=True,
        needed_by_transient=True,
    ),
)

VECTOR_PREFIXES = {
    "wall": "wall_velocity",
    "inlet_velocity": "velocity",
    "pressure_point": "point",
    "body_force": "force_density",
    "gravity": "acceleration",
}
"""Prefix of the vector components of each condition and source."""

STRESSES = frozenset({"outlet", "pressure"})
"""Conditions that set the normal stress of a boundary: one per boundary."""


def flow_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Check a setup against the model's space (``PhysicsInterface.rules``).

    Refuses a 1D model, a component the space does not have, an
    ``inlet_velocity`` without any velocity or with both forms, a boundary with
    both ``outlet`` and ``pressure``, more than one ``pressure_point``, one
    without all of its coordinates and one where a boundary sets the normal stress.
    """
    if space is Space.LINE:
        yield Finding("laminar flow needs a 2d, 2d_axisymmetric or 3d model, not 1d")
        return
    axes = components(space)
    groups: tuple[tuple[str, tuple[BoundaryCondition | Source, ...]], ...] = (
        ("boundary_conditions", setup.boundary_conditions),
        ("sources", setup.sources),
    )
    for where, items in groups:
        for index, item in enumerate(items):
            prefix = VECTOR_PREFIXES.get(str(item.type))
            if prefix is None:
                continue
            for name in map(str, item.parameters.names):
                axis = name.removeprefix(f"{prefix}_")
                if axis != name and axis not in axes:
                    yield Finding(
                        f"{item.type} gives {name}, but the components of a {space.value} "
                        f"model are {', '.join(axes)}",
                        (where, index, name),
                    )
    yield from _inlets(setup.boundary_conditions, axes)
    yield from _stresses(setup.boundary_conditions)
    yield from _points(setup.boundary_conditions, axes)


def _inlets(conditions: tuple[BoundaryCondition, ...], axes: tuple[str, ...]) -> Iterator[Finding]:
    """Check that each ``inlet_velocity`` gives components or a normal velocity, not both."""
    for index, condition in enumerate(conditions):
        if str(condition.type) != "inlet_velocity":
            continue
        by_component = [a for a in axes if f"velocity_{a}" in condition.parameters]
        normal = "normal_velocity" in condition.parameters
        if by_component and normal:
            yield Finding(
                "inlet_velocity gives normal_velocity and components; give one or the other",
                ("boundary_conditions", index),
            )
        elif not by_component and not normal:
            yield Finding(
                "inlet_velocity gives no velocity; give normal_velocity or some of "
                + ", ".join(f"velocity_{a}" for a in axes),
                ("boundary_conditions", index),
            )


def _stresses(conditions: tuple[BoundaryCondition, ...]) -> Iterator[Finding]:
    """Refuse two conditions on the normal stress of one boundary."""
    taken: dict[Identifier, Identifier] = {}
    for index, condition in enumerate(conditions):
        if str(condition.type) not in STRESSES:
            continue
        for boundary in condition.boundaries:
            if boundary in taken:
                yield Finding(
                    f"boundary {boundary} has {taken[boundary]} and {condition.type}; both "
                    "set its normal stress: keep one",
                    ("boundary_conditions", index),
                )
            taken[boundary] = condition.type


def free_boundary_rule(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Refuse a ``pressure_point`` next to a boundary left without a condition, free of stress.

    Only for a face that is an outer one of the fluid for certain: with the physics on part of
    the regions an outer boundary may not touch it, and in an axisymmetric model the axis takes
    no condition. The solver, which has the mesh, finds the others. The model calls it
    (``model_rules``), and the solver too.
    """
    del step
    conditions = setup.boundary_conditions
    index = next((i for i, c in enumerate(conditions) if str(c.type) == "pressure_point"), None)
    if index is None or model.geometry.space is Space.AXISYMMETRIC:
        return
    if model.is_whole_domain(setup):
        faces = [b.name for b in model.geometry.boundaries if not b.is_interface]
    else:
        faces = [name for name, _ in model.one_sided_interfaces(setup)]
    given = {b for c in conditions if str(c.type) != "pressure_point" for b in c.boundaries}
    given |= {b for c in model.constraints_of(setup.label) for b in c.boundaries}  # periodic
    if free := [str(name) for name in faces if name not in given]:
        fixed_by = f"{', '.join(free)}, without a condition and so free of stress,"
        path = ("physics", str(setup.label), "boundary_conditions", index)
        yield Finding(pressure_point_refusal(fixed_by), path)


def periodic_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a steady flow with a rotational constraint whose rotation nothing holds.

    With only ``slip`` and ``symmetry`` the fluid may turn about the centre as a solid. The model
    refuses a periodic flow without any condition on the velocity; the solver, which has the
    mesh, one that may move as a whole in some direction (:func:`drift_refusal`).
    """
    constraints = model.constraints_of(setup.label)
    if isinstance(step, Transient) or not any(
        isinstance(c.transform, Rotation) for c in constraints
    ):
        return
    kinds = {str(c.type) for c in setup.boundary_conditions}
    if kinds & {"symmetry", "slip"} and not kinds & {"wall", "inlet_velocity"}:
        names = ", ".join(str(c.name) for c in constraints)
        yield Finding(
            drift_refusal(names, "turn about the centre"),
            ("physics", str(setup.label), "boundary_conditions"),
        )


def drift_refusal(constraints: str, motion: str) -> str:
    """Say why a steady periodic flow that nothing holds back is refused (ADR 0052)."""
    return (
        f"with the periodic constraint(s) {constraints}, nothing holds the fluid back: it may "
        f"{motion} as a whole, so the steady velocity is known only up to that motion; add a "
        "wall or an inlet_velocity, or use a transient step"
    )


def reads_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse what the sources and the viscosity of a flow may not read.

    They may read the fields of other physics, in any step that has them (an earlier one, or
    the same one: a coupled group). Not the flow's own fields, nor a global variable, whose
    history an event writes while another physics is solved; the viscosity, not the time either.
    The model calls it (``model_rules``), and the solver too.
    """
    del step
    own = {str(v.name) for v in setup.interface.variables}
    own |= {str(g.name) for g in model.global_variables}
    base = ("physics", str(setup.label), "sources")
    for index, source in enumerate(setup.sources):
        for name, value in source.parameters.items:
            if not isinstance(value, Expression):
                continue
            if refused := sorted(own & set(value.fields)):
                yield Finding(
                    f"source {source.type}: {name} may read the fields of other physics, not "
                    f"{', '.join(refused)} (ADR 0033)",
                    (*base, index, str(name)),
                )
    viscosity = "dynamic_viscosity"
    for region, material, given in models_of(model, setup, viscosity):
        if given is not None and (refused := sorted(names_read(given) & (own | {TIME_READ}))):
            yield Finding(
                f"material {material.id}: {viscosity} may read the coordinates and the fields of "
                f"other physics, not {', '.join(refused)} (ADR 0033)",
                model.property_path(region, viscosity),
            )
    yield from held_ends(model, setup, (viscosity,))


def property_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a density the step needs that is missing, or varies with more than space.

    The step needs it with inertia, with gravity and if it is transient, on every region of the
    fluid. The equations conserve the volume, not the mass, so a change of the density with the
    temperature is a ``body_force`` instead. The solver takes the same messages.
    """
    needed_by = [
        what
        for what, holds in (
            ("inertia: true", setup.option("inertia") == "true"),
            ("gravity", any(str(source.type) == "gravity" for source in setup.sources)),
        )
        if holds
    ]
    if needed_by:
        yield from missing_properties(model, setup, ("density",), " and ".join(needed_by))
    if needed_by or isinstance(step, Transient):
        for finding in space_only(model, setup, ("density",)):
            yield Finding(f"{finding.message}; {BUOYANCY}", finding.path)


def pressure_point_refusal(fixed_by: str) -> str:
    """Say why a flow whose pressure level ``fixed_by`` fixes takes no ``pressure_point``.

    The validation says it of the conditions and of the boundaries left without one
    (:func:`free_boundary_rule`); the solver, of the assembled equations.
    """
    return (
        "pressure_point fixes the pressure level of a flow whose velocity is prescribed on "
        f"every boundary; here {fixed_by} already fixes it: remove pressure_point"
    )


def _points(conditions: tuple[BoundaryCondition, ...], axes: tuple[str, ...]) -> Iterator[Finding]:
    """Check ``pressure_point``: one, with every coordinate, and no other pressure level."""
    found = [(i, c) for i, c in enumerate(conditions) if str(c.type) == "pressure_point"]
    for index, condition in found:
        missing = [f"point_{a}" for a in axes if f"point_{a}" not in condition.parameters]
        if missing:
            yield Finding(
                f"pressure_point needs {', '.join(missing)}", ("boundary_conditions", index)
            )
    if len(found) > 1:
        yield Finding(
            "more than one pressure_point: the velocity leaves the pressure free by one "
            "constant, which one point fixes",
            ("boundary_conditions", found[1][0]),
        )
    stress = next((c for c in conditions if str(c.type) in STRESSES), None)
    if found and stress is not None:
        where = f"{stress.type} on {', '.join(map(str, stress.boundaries))}"
        yield Finding(pressure_point_refusal(where), ("boundary_conditions", found[0][0]))


LAMINAR_LIMIT = 2300.0
"""Reynolds number, on the hydraulic diameter, above which a flow in a pipe turns turbulent."""

INTERNAL_FLOW = 0.5
"""Least part of the outer surface that is a wall, for a flow in a pipe, a duct or a vessel.

With less, the flow is around a body or along a plate: the hydraulic diameter means nothing there
and the limit is another, so nothing is said.
"""


def reynolds_note(
    model: SimulationModel, setup: PhysicsSetup, step: Step, solved: SolvedField
) -> Iterator[str]:
    """Say that an internal flow is past the laminar regime (``PhysicsInterface.result_rules``).

    The speed is the mean over the volume and the length the hydraulic diameter of the whole
    domain, :math:`4 V / S` with the area :math:`S` of its walls: the diameter of a round pipe,
    twice the gap between two plates. Of the materials, the lowest density and the highest
    viscosity count, those of a table included, so the number is never above the real one.
    """
    del step
    if solved.name != str(VELOCITY.name) or setup.option("inertia") != "true":
        return
    lengths = _hydraulic(setup, solved)
    density = _extreme(model, setup, "density", largest=False)
    viscosity = _extreme(model, setup, "dynamic_viscosity", largest=True)
    if lengths is None or density is None or not viscosity:
        return
    speed = solved.measures.mean_magnitude()
    reynolds = density * speed * lengths / viscosity
    if reynolds <= LAMINAR_LIMIT:
        return
    yield (
        f"the Reynolds number is {reynolds:.3g} (mean speed {speed:.3g} m/s, hydraulic diameter "
        f"{lengths:.3g} m), above {LAMINAR_LIMIT:g}, where the flow in a pipe or a duct turns "
        "turbulent. This physics has no turbulence model: the real pressure drop, mixing and "
        "heat transfer are larger than the computed ones"
    )


COARSE_CELL = 1.25
"""Divergence of a cell times its size and the root of its Reynolds number, over the mean speed.

Above it the cell counts as too large.
"""

COARSE_SHARE = 0.1
"""Part of the volume with too large cells above which a flow is told to be in doubt.

It separates the right flows from the wrong ones that were measured
(``docs/theory/laminar-flow.md``). Less than that is the corner of a moving lid or the edge of an
inlet, where the velocity jumps and no mesh is fine enough.
"""


def coarse_mesh_note(
    model: SimulationModel, setup: PhysicsSetup, step: Step, solved: SolvedField
) -> Iterator[str]:
    """Say that the mesh does not resolve the flow (``PhysicsInterface.result_rules``).

    The elements make the divergence of the velocity zero against the pressures only, so what is
    left of it inside a cell measures what the cell misses. A flow that the elements
    hold exactly, as in a straight channel, has none on any mesh, whatever its Reynolds number.
    The lowest density and the highest viscosity count, as in :func:`reynolds_note`.
    """
    del step
    if solved.name != str(VELOCITY.name) or setup.option("inertia") != "true":
        return
    density = _extreme(model, setup, "density", largest=False)
    viscosity = _extreme(model, setup, "dynamic_viscosity", largest=True)
    if not density or not viscosity:
        return
    coarse = solved.measures.coarse_cells(viscosity / density, COARSE_CELL)
    if coarse is None or coarse.share <= COARSE_SHARE:
        return
    place = ", ".join(f"{x:.3g}" for x in coarse.place)
    yield (
        f"the mesh is too coarse for this flow in {100 * coarse.share:.0f} % of its volume, most "
        f"of it in region {coarse.region} (cells of {coarse.size:.2g} m, one of them at ({place}) "
        "m): the velocity, the pressure and the forces may be far from right, although the solver "
        "converged. Halve the cells there, with mesh.refinements or a smaller mesh.max_size, and "
        "compare the results"
    )


BACKFLOW = (0.01, 0.5)
"""Part of what leaves through an opening that comes back in through it: where a note begins
and ends.

Below, it changes nothing. Above, the boundary is not an outlet that an eddy crosses: it is an
inlet given by its pressure, or the two open ends of a channel in one boundary.
"""


def backflow_note(
    model: SimulationModel, setup: PhysicsSetup, step: Step, solved: SolvedField
) -> Iterator[str]:
    """Say that fluid comes back in through an outlet (``PhysicsInterface.result_rules``).

    An eddy that reaches the outlet brings in fluid whose speed no condition gives. The
    equations may then have more than one solution, each of which a finer mesh confirms
    (``docs/theory/laminar-flow.md``). Nothing is said of a flow with sources: one driven by its
    weight may well come in and go out through the same opening.
    """
    del model, step
    if solved.name != str(VELOCITY.name) or setup.option("inertia") != "true" or setup.sources:
        return
    least, most = BACKFLOW
    for condition in setup.boundary_conditions:
        if str(condition.type) not in STRESSES:
            continue
        for boundary in condition.boundaries:
            entering, leaving = solved.measures.crossing(str(boundary))
            if not least * leaving < entering < most * leaving:
                continue
            yield (
                f"fluid comes back in through {boundary}, {100 * entering / leaving:.2g} % of "
                "what leaves there: an eddy crosses it. Nothing gives the speed of that fluid, so "
                "the result depends on where the boundary is, and there may be other solutions. "
                "Put it further downstream, past the eddy"
            )


def _hydraulic(setup: PhysicsSetup, solved: SolvedField) -> float | None:
    """Return four times the volume over the area of the walls, in m; ``None`` if not internal."""
    kinds: dict[str, set[str]] = {}
    for condition in setup.boundary_conditions:
        for boundary in condition.boundaries:
            kinds.setdefault(str(boundary), set()).add(str(condition.type))
    measures = solved.measures
    walls, outer = 0.0, measures.area()
    for name, given in kinds.items():  # an interface with a solid is a wall as well
        if given & {"symmetry", "slip"}:
            outer -= measures.area(name)
        elif "wall" in given:
            walls += measures.area(name)
    if walls <= 0 or walls < INTERNAL_FLOW * outer:
        return None
    return 4.0 * measures.volume() / walls


def _extreme(
    model: SimulationModel, setup: PhysicsSetup, name: str, *, largest: bool
) -> float | None:
    """Return the largest or the smallest value of a property; ``None`` if it is not known."""
    found: list[float] = []
    for _, _, given in models_of(model, setup, name):
        if isinstance(given, ConstantModel):
            found.append(given.value.si_value)
        elif isinstance(given, TabulatedModel):
            found.extend(v.si_value for v in given.values)
        else:
            return None
    if not found:
        return None
    return max(found) if largest else min(found)


VELOCITY = FieldVariable(
    Identifier("velocity"),
    "m/s",
    rank=FieldRank.VECTOR,
    description="Velocity.",
    initial_varies_in=SPACE,
    divergence_free=True,
)
PRESSURE = FieldVariable(
    Identifier("pressure"),
    "Pa",
    description="Pressure.",
    initial_varies_in=SPACE,
    time_order=0,  # a Lagrange multiplier: it follows from the velocity at each instant
)

INERTIA = PhysicsOption(
    Identifier("inertia"),
    ("true", "false"),
    "true",
    description=(
        "Whether the convective term rho (u . grad) u is kept (Navier-Stokes) or neglected "
        "(Stokes flow, for a Reynolds number well below 1)."
    ),
)

LAMINAR_FLOW = PhysicsInterface(
    name=Identifier("laminar_flow"),
    boundary_flows=(Identifier("force"),),
    boundary_integrals=(Identifier("volumetric_flow"),),
    description=(
        "Laminar incompressible flow of a Newtonian fluid: Navier-Stokes, or "
        "Stokes with inertia false; plane 2D, 3D and 2D axisymmetric without swirl."
    ),
    variables=(VELOCITY, PRESSURE),
    boundary_condition_types=BOUNDARY_CONDITIONS,
    source_types=SOURCES,
    material_properties=MATERIAL_PROPERTIES,
    degrees=(2, 3),
    iterative_fields=True,
    picard=True,
    rules=(flow_rules,),
    model_rules=(free_boundary_rule, periodic_rule, reads_rule, property_needs),
    result_rules=(reynolds_note, coarse_mesh_note, backflow_note),
    options=(INERTIA,),
    area="fluid",
    synonyms=("fluid", "cfd", "navier-stokes", "pipe"),
)
"""The physics ``laminar_flow``; ``degree`` is that of the velocity (Taylor-Hood)."""

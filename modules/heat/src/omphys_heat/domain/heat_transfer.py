r"""Declarative description of the heat transfer physics (RF-13).

Strong form, for temperature :math:`T` in K:

.. math::

    \rho c_p \left( \frac{\partial T}{\partial t} + \mathbf{u} \cdot \nabla T \right)
    - \nabla \cdot (k \nabla T) = Q

with :math:`\mathbf{u}` a given velocity (m/s, source ``advection``, ADR 0040; zero
without one: conduction only) and fixed temperature, heat flux, convection and
surface radiation on the outer boundaries, and a fixed temperature or a surface heat source on the
interfaces between regions (ADR 0020; the field stays continuous across
them). A thermal contact resistance on an interface breaks the temperature
there: the heat flux crossing it is :math:`(T_a - T_b)/R_c`, from the first
region ``a`` of ``between`` into the second ``b``. The weak form lives in
``omphys_heat.infrastructure.fenicsx`` (phase 1, task 9). This module is pure Python.

``varies_in`` states which parameters may be expressions or tables and what
they may depend on (ADR 0015); the FEniCSx formulation evaluates them all.

A model chooses Lagrange elements of degree 1, 2 or 3 for the temperature
(``discretization: {degree: 2}``, ADR 0017); each is verified by MMS.

Surface-to-surface radiation (``surface_to_surface``, ADR 0022) is validated
here (:mod:`omphys_heat.domain.surface_to_surface`) and solved by the heat formulation
with one patch per facet, per agglomerated group of facets or per named boundary
(ADR 0022 PRs 4 to 6).

The ``advection`` source (ADR 0040) carries the heat with a prescribed velocity,
whose components are named after the coordinates of the model's space
(``velocity_x``, ``velocity_y``, ``velocity_z``; ``velocity_r`` and ``velocity_z`` on
``2d_axisymmetric`` models); components not given are zero. A component may be an
expression in space and time or read another physics' field, never the temperature;
the velocity of a flow is read by component, ``{expression: velocity_x}`` (ADR 0063).
It is stabilised by the streamline-upwind Petrov-Galerkin method (SUPG), on by
default (``streamline_stabilization`` :data:`DEFAULT_STREAMLINE_STABILIZATION`, as
in ``species_transport``), and off by default in a transient step whose velocity
depends on time, where asking for it is refused. Advection needs ``density`` and
``heat_capacity`` in stationary studies too.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.geometry import Space
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    CarryingVelocity,
    DiscretizationSection,
    FieldVariable,
    Finding,
    ParameterKind,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Placement,
    Severity,
    SourceType,
    below_absolute_zero,
    components_read,
    outside_the_data,
    temperatures_above_zero,
)
from omphys.domain.shared import Identifier, Quantity
from omphys_heat.domain.needs import advected_modes, advection_needs, eigen_needs, storage_needs
from omphys_heat.domain.surface_to_surface import (
    CONDITION,
    radiation_across_contacts,
    radiation_in_a_group,
    radiation_limits,
    read_settings,
    surface_to_surface_rules,
)


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


def _non_negative(unit: str) -> Quantity:
    return Quantity.of(0, unit)


SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
ANYTHING = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})

DEFAULT_STREAMLINE_STABILIZATION = 1.0
"""SUPG factor when the advection source gives none (ADR 0040), dimensionless.

Off (0) instead in a transient step whose velocity depends on time.
"""
VELOCITY_COMPONENTS = ("velocity_x", "velocity_y", "velocity_z", "velocity_r")
"""Names of the velocity components a model may give (those of its space's coordinates)."""

HIGH_DEGREE = "the energy balance closes only to the discretisation error"
"""What a degree too high for the flow that carries the field costs (ADR 0063)."""


def _velocity(name: str) -> ParameterSpec:
    axis = name.removeprefix("velocity_")
    return _spec(
        name,
        "m/s",
        f"Velocity component along {axis}; zero when not given. May read another "
        "physics' field, not the temperature.",
        required=False,
        varies_in=ANYTHING,
    )


def advection_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Check the advection sources (ADR 0040).

    At most one per physics; velocity components only along the coordinates of
    the model's space; a velocity that does not read the temperature itself
    (the advective term must stay linear in it).
    """
    indices = [i for i, s in enumerate(setup.sources) if str(s.type) == "advection"]
    if len(indices) > 1:
        yield Finding(f"at most one advection source, got {len(indices)}", ("sources",))
    allowed = {f"velocity_{name}" for name in space.coordinates}
    own = {str(variable.name) for variable in setup.interface.variables}
    for index in indices:
        parameters = setup.sources[index].parameters
        for name in (str(n) for n in parameters.names):
            if not name.startswith("velocity_"):
                continue
            if name not in allowed:
                yield Finding(
                    f"advection: {name} is not a coordinate of the {space.value} space; "
                    f"velocity components: {', '.join(sorted(allowed))}",
                    ("sources", index, name),
                )
                continue
            value = parameters.value(name)
            if isinstance(value, Expression) and own & set(value.fields):
                yield Finding(
                    f"advection: {name} may not depend on the temperature it carries",
                    ("sources", index, name),
                )


def _partly_read(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Warn when the advection reads some components of a vector field and leaves others out."""
    for index, source in enumerate(setup.sources):
        if str(source.type) != "advection":
            continue
        given = {c: f"velocity_{c}" for c in space.coordinates}
        given = {c: name for c, name in given.items() if name in source.parameters}
        read = components_read(
            {c: source.parameters.value(name) for c, name in given.items()}, setup.other_fields
        )
        missing = [c for c in space.coordinates if c not in given]
        if read is None or not missing:
            continue
        field = read[0].name
        yield Finding(
            f"advection reads {field} along {', '.join(read[1])} only: "
            f"{', '.join(f'velocity_{c}' for c in missing)} not given, taken as zero; "
            f"give {', '.join(f'velocity_{c}: {{expression: {field}_{c}}}' for c in missing)}, "
            "or 0 m/s if that is meant",
            ("sources", index),
            Severity.WARNING,
        )


HEAT_TRANSFER = PhysicsInterface(
    name=Identifier("heat_transfer"),
    boundary_flows=(Identifier("heat_flow"),),
    boundary_integrals=(Identifier("net_radiation"), Identifier("enthalpy_flow")),
    adaptive_mesh=True,
    adaptive_transient=True,
    description=(
        "Heat transfer by conduction and advection by a given velocity, with convection "
        "and radiation on boundaries."
    ),
    variables=(
        FieldVariable(
            Identifier("temperature"),
            "K",
            description="Temperature.",
            initial_varies_in=frozenset({Dependence.SPACE}),
        ),
    ),
    boundary_condition_types=(
        BoundaryConditionType(
            Identifier("temperature"),
            BoundaryConditionKind.DIRICHLET,
            (_spec("temperature", "K", "Prescribed temperature.", varies_in=SPACE_TIME),),
            description="Fixed temperature, on outer boundaries or interfaces.",
            placement=Placement.ANY,
            synonyms=("prescribed", "isothermal"),
            symbol="temperature",
        ),
        BoundaryConditionType(
            Identifier("heat_flux"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "heat_flux",
                    "W/m**2",
                    "Inward heat flux; negative leaves the body.",
                    varies_in=ANYTHING,
                ),
            ),
            description="Prescribed heat flux. Boundaries without a condition are insulated.",
            placement=Placement.OUTER,
            synonyms=("heating", "insulated", "adiabatic"),
            symbol="heat",
        ),
        BoundaryConditionType(
            Identifier("total_power"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "power",
                    "W",
                    "Total heat into the body through the boundaries given, together; negative "
                    "leaves it. In plane 2D, per metre of depth; in 1D, per square metre.",
                    varies_in=frozenset({Dependence.TIME}),
                ),
            ),
            description=(
                "Total heating power, spread evenly over the boundaries given: the heat flux is "
                "the power divided by their area together, measured on the mesh. Instead of "
                "heat_flux."
            ),
            placement=Placement.OUTER,
            synonyms=("heating", "heater", "watts"),
            symbol="heat",
            total_of=Identifier("heat_flux"),
        ),
        BoundaryConditionType(
            Identifier("convection"),
            BoundaryConditionKind.ROBIN,
            (
                _spec(
                    "heat_transfer_coefficient",
                    "W/(m**2*K)",
                    "Convective heat transfer coefficient h.",
                    minimum=_non_negative("W/(m**2*K)"),
                    varies_in=ANYTHING,
                ),
                _spec(
                    "external_temperature",
                    "K",
                    "Temperature of the surrounding fluid.",
                    varies_in=ANYTHING,
                ),
            ),
            description="Newton cooling: q = h (T_ext - T).",
            placement=Placement.OUTER,
            synonyms=("fan", "cooling", "air", "film coefficient"),
        ),
        BoundaryConditionType(
            Identifier("radiation"),
            BoundaryConditionKind.ROBIN,
            (
                _spec(
                    "emissivity",
                    "",
                    "Surface emissivity.",
                    minimum=Quantity.dimensionless(0),
                    maximum=Quantity.dimensionless(1),
                    varies_in=ANYTHING,
                ),
                _spec(
                    "ambient_temperature",
                    "K",
                    "Temperature of the surroundings.",
                    varies_in=ANYTHING,
                ),
            ),
            description="Radiation to the surroundings: q = eps * sigma * (T_amb**4 - T**4).",
            placement=Placement.OUTER,
            title="Radiation to the surroundings",
            synonyms=("emissivity", "ambient"),
        ),
        BoundaryConditionType(
            CONDITION,
            BoundaryConditionKind.ROBIN,
            (
                _spec(
                    "emissivity",
                    "",
                    "Surface emissivity (grey, diffuse, opaque); constant.",
                    minimum=Quantity.dimensionless(0),
                    maximum=Quantity.dimensionless(1),
                ),
                _spec(
                    "ambient_temperature",
                    "K",
                    "Temperature of the black ambient seen through the openings of the "
                    "enclosure; without it, the enclosure is closed.",
                    required=False,
                    minimum=_non_negative("K"),
                ),
                _spec(
                    "enclosure",
                    "",
                    "Name of the group of surfaces that see each other; one per physics "
                    "by default.",
                    required=False,
                    kind=ParameterKind.IDENTIFIER,
                ),
            ),
            description=(
                "Radiation exchanged between surfaces that see each other (view factors, "
                "net-radiation method), and with the ambient for open surfaces (ADR 0022)."
            ),
            placement=Placement.OUTER,
            with_essential=True,  # a surface at a fixed temperature still radiates
            title="Surface-to-surface radiation",
            synonyms=("enclosure", "view factor", "emissivity"),
        ),
        BoundaryConditionType(
            Identifier("surface_heat_source"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "heat_flux",
                    "W/m**2",
                    "Heat deposited per unit area of the interface; it leaves through both sides.",
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Heat source on an interface (heater film, friction): the normal heat flux "
                "jumps by q_s, the temperature stays continuous."
            ),
            placement=Placement.INTERFACE,
            synonyms=("heater", "friction"),
            symbol="heat",
        ),
        BoundaryConditionType(
            Identifier("thermal_contact"),
            BoundaryConditionKind.CONTACT,
            (
                _spec(
                    "contact_resistance",
                    "m**2*K/W",
                    "Thermal contact resistance R_c (> 0); the conductance is h_c = 1/R_c.",
                    minimum=_non_negative("m**2*K/W"),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Contact resistance between two regions: the heat flux is continuous and "
                "equals (T_first - T_second)/R_c; the temperature jumps across the interface."
            ),
            placement=Placement.INTERFACE,
            synonyms=("resistance", "gap"),
        ),
    ),
    source_types=(
        SourceType(
            Identifier("heat_source"),
            (
                _spec(
                    "power_density",
                    "W/m**3",
                    "Heat generated per unit volume.",
                    varies_in=ANYTHING,
                ),
            ),
            description="Volumetric heat source Q.",
            synonyms=("power", "generation", "heater"),
        ),
        SourceType(
            Identifier("advection"),
            (
                *(_velocity(name) for name in VELOCITY_COMPONENTS),
                _spec(
                    "streamline_stabilization",
                    "",
                    (
                        "Factor on the SUPG parameter: 0 switches it off, 1 is optimal and "
                        "the default (0 by default in a transient step with a velocity "
                        "that depends on time)."
                    ),
                    required=False,
                    minimum=Quantity.dimensionless(0),
                    maximum=Quantity.dimensionless(2),
                ),
            ),
            description=(
                "Heat carried by a given velocity u, rho c_p u . grad T (at most one per "
                "physics), stabilised by SUPG by default (ADR 0040)."
            ),
            carrier=CarryingVelocity("velocity", HIGH_DEGREE),
            title="Advection by a given velocity",
            synonyms=("moving", "flow"),
        ),
    ),
    material_properties=(
        _spec(
            "thermal_conductivity",
            "W/(m*K)",
            "Thermal conductivity k; a scalar, or a symmetric tensor K given in full or by "
            "principal values and an orientation (anisotropic, ADR 0048).",
            minimum=_non_negative("W/(m*K)"),
            tensor=True,
        ),
        _spec(
            "density",
            "kg/m**3",
            "Density rho; needed by transient studies and by advection.",
            required=False,
            needed_by_transient=True,
            minimum=_non_negative("kg/m**3"),
        ),
        _spec(
            "heat_capacity",
            "J/(kg*K)",
            "Specific heat capacity c_p; needed by transient studies and by advection.",
            required=False,
            needed_by_transient=True,
            minimum=_non_negative("J/(kg*K)"),
        ),
    ),
    degrees=(1, 2, 3),
    discretization_sections=(
        DiscretizationSection(
            CONDITION,
            read_settings,
            "Patches, view factors and cache of surface-to-surface radiation (ADR 0022).",
            title="Surface-to-surface radiation",
        ),
    ),
    rules=(surface_to_surface_rules, advection_rules, _partly_read, temperatures_above_zero),
    level_advice="a temperature, convection or radiation",
    result_rules=(
        below_absolute_zero,
        outside_the_data(
            {
                "temperature": "temperature",
                "convection": "external_temperature",
                "radiation": "ambient_temperature",
            },
            neutral=("thermal_contact",),
            carried_by=("advection",),
        ),
    ),
    model_rules=(
        radiation_across_contacts,
        radiation_in_a_group,
        radiation_limits,
        advection_needs,
        storage_needs,
        eigen_needs,
        advected_modes,
    ),
    area="heat",
    synonyms=("thermal", "conduction", "temperature"),
)

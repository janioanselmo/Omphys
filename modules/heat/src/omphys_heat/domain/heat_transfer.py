r"""Declarative description of the heat transfer physics (RF-13).

Strong form, for temperature :math:`T` in K:

.. math::

    \rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (k \nabla T) = Q

with fixed temperature, heat flux, convection and surface radiation on the
outer boundaries, and a fixed temperature or a surface heat source on the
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
"""

from __future__ import annotations

from omphys.domain.expressions import Dependence
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    DiscretizationSection,
    FieldVariable,
    ParameterKind,
    ParameterSpec,
    PhysicsInterface,
    Placement,
    SourceType,
)
from omphys.domain.shared import Identifier, Quantity
from omphys_heat.domain.surface_to_surface import (
    CONDITION,
    read_settings,
    surface_to_surface_rules,
)


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


def _non_negative(unit: str) -> Quantity:
    return Quantity.of(0, unit)


SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
ANYTHING = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})


HEAT_TRANSFER = PhysicsInterface(
    name=Identifier("heat_transfer"),
    description="Heat transfer by conduction, with convection and radiation on boundaries.",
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
                    "Black ambient seen through what the enclosure does not cover; "
                    "omitted: a closed surface.",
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
        ),
    ),
    material_properties=(
        _spec(
            "thermal_conductivity",
            "W/(m*K)",
            "Thermal conductivity k.",
            minimum=_non_negative("W/(m*K)"),
        ),
        _spec(
            "density",
            "kg/m**3",
            "Density rho; needed by transient studies.",
            required=False,
            needed_by_transient=True,
            minimum=_non_negative("kg/m**3"),
        ),
        _spec(
            "heat_capacity",
            "J/(kg*K)",
            "Specific heat capacity c_p; needed by transient studies.",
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
        ),
    ),
    rules=(surface_to_surface_rules,),
)

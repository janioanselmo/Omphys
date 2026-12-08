r"""Declarative description of the heat transfer physics (RF-13).

Strong form, for temperature :math:`T` in K:

.. math::

    \rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (k \nabla T) = Q

with fixed temperature, heat flux, convection and surface radiation on the
boundaries. The weak form lives in ``omphys_heat.infrastructure.fenicsx``
(phase 1, task 9). This module is pure Python.
"""

from __future__ import annotations

from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    SourceType,
)
from omphys.domain.shared import Identifier, Quantity


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


def _non_negative(unit: str) -> Quantity:
    return Quantity.of(0, unit)


HEAT_TRANSFER = PhysicsInterface(
    name=Identifier("heat_transfer"),
    description="Heat transfer by conduction, with convection and radiation on boundaries.",
    variables=(FieldVariable(Identifier("temperature"), "K", description="Temperature."),),
    boundary_condition_types=(
        BoundaryConditionType(
            Identifier("temperature"),
            BoundaryConditionKind.DIRICHLET,
            (_spec("temperature", "K", "Prescribed temperature."),),
            description="Fixed temperature.",
        ),
        BoundaryConditionType(
            Identifier("heat_flux"),
            BoundaryConditionKind.NEUMANN,
            (_spec("heat_flux", "W/m**2", "Inward heat flux; negative leaves the body."),),
            description="Prescribed heat flux. Boundaries without a condition are insulated.",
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
                ),
                _spec("external_temperature", "K", "Temperature of the surrounding fluid."),
            ),
            description="Newton cooling: q = h (T_ext - T).",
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
                ),
                _spec("ambient_temperature", "K", "Temperature of the surroundings."),
            ),
            description="Radiation to the surroundings: q = eps * sigma * (T_amb**4 - T**4).",
        ),
    ),
    source_types=(
        SourceType(
            Identifier("heat_source"),
            (_spec("power_density", "W/m**3", "Heat generated per unit volume."),),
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
)

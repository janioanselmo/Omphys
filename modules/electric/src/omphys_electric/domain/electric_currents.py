r"""Declarative description of the electric currents physics (ADR 0018).

Strong form, for the electric potential :math:`V` in V, with the current
density :math:`\mathbf{J} = -\sigma \nabla V` in A/m²:

.. math::

    \nabla \cdot \mathbf{J} = -\nabla \cdot (\sigma \nabla V) = Q_j

with a fixed potential (or ground, 0 V) and an inward normal current density
on the boundaries; boundaries without a condition are electrically insulated
(:math:`\mathbf{J} \cdot \mathbf{n} = 0`). :math:`Q_j` (A/m³) is a current
injected per unit volume, used mainly by manufactured solutions.

An electrical contact resistance on an interface between regions (ADR 0020,
PR 8) breaks the potential there: the normal current density crossing it is
:math:`J_n = (V_a - V_b)/R_c`, from the first region ``a`` of ``between`` into
the second ``b``, with :math:`R_c` in Ω·m² (``electrical_contact``). A thin
resistive layer of thickness :math:`d` and conductivity :math:`\sigma_l`
(``thin_resistive_layer``) is the same condition with :math:`R_c = d/\sigma_l`:
the layer is not meshed, and the current along it is neglected.

The physics has no time derivative (``quasi_static``): in a transient step it
is solved as a stationary problem at each instant, with the data of that
instant (DC or slowly varying currents; displacement currents and induction
are neglected). The weak form lives in ``omphys_electric.infrastructure.fenicsx``.
This module is pure Python.

``varies_in`` states which parameters may be expressions or tables and what
they may depend on (ADR 0015). The electrical conductivity may be constant or
tabulated in the potential; a conductivity that depends on the temperature
needs the coupling of ADR 0018 (implementation plan, item 2).

A model chooses Lagrange elements of degree 1, 2 or 3 for the potential
(``discretization: {degree: 2}``, ADR 0017); each is verified by MMS.
"""

from __future__ import annotations

from omphys.domain.expressions import Dependence
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    Placement,
    SourceType,
)
from omphys.domain.shared import Identifier, Quantity


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})


ELECTRIC_CURRENTS = PhysicsInterface(
    name=Identifier("electric_currents"),
    description="Electric currents in conductors (stationary, quasi-static in time).",
    variables=(FieldVariable(Identifier("electric_potential"), "V", description="Potential."),),
    boundary_condition_types=(
        BoundaryConditionType(
            Identifier("electric_potential"),
            BoundaryConditionKind.DIRICHLET,
            (
                _spec(
                    "electric_potential",
                    "V",
                    "Prescribed electric potential.",
                    varies_in=SPACE_TIME,
                ),
            ),
            description="Fixed potential (an electrode), on outer boundaries or interfaces.",
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            Identifier("ground"),
            BoundaryConditionKind.DIRICHLET,
            (),
            description="Zero potential (V = 0), on outer boundaries or interfaces.",
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            Identifier("normal_current_density"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "current_density",
                    "A/m**2",
                    "Inward normal current density; negative leaves the body.",
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Prescribed current density through the boundary, -J . n. "
                "Boundaries without a condition are insulated."
            ),
            placement=Placement.OUTER,
        ),
        BoundaryConditionType(
            Identifier("electrical_contact"),
            BoundaryConditionKind.CONTACT,
            (
                _spec(
                    "contact_resistance",
                    "ohm*m**2",
                    "Electrical contact resistance R_c (> 0), per unit area; the "
                    "conductance per unit area is 1/R_c.",
                    minimum=Quantity.of(0, "ohm*m**2"),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Contact resistance between two regions: the normal current density is "
                "continuous and equals (V_first - V_second)/R_c; the potential jumps."
            ),
            placement=Placement.INTERFACE,
        ),
        BoundaryConditionType(
            Identifier("thin_resistive_layer"),
            BoundaryConditionKind.CONTACT,
            (
                _spec(
                    "thickness",
                    "m",
                    "Thickness d of the layer (> 0); the layer is not meshed.",
                    minimum=Quantity.of(0, "m"),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME,
                ),
                _spec(
                    "electrical_conductivity",
                    "S/m",
                    "Electrical conductivity sigma_l of the layer (> 0).",
                    minimum=Quantity.of(0, "S/m"),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Thin resistive layer between two regions (an oxide, a coating, a glue): "
                "a contact resistance R_c = d/sigma_l; the potential jumps across it."
            ),
            placement=Placement.INTERFACE,
        ),
    ),
    source_types=(
        SourceType(
            Identifier("current_source"),
            (
                _spec(
                    "current_source",
                    "A/m**3",
                    "Current injected per unit volume.",
                    varies_in=SPACE_TIME,
                ),
            ),
            description="Volumetric current source Q_j (mainly for manufactured solutions).",
        ),
    ),
    material_properties=(
        _spec(
            "electrical_conductivity",
            "S/m",
            "Electrical conductivity sigma.",
            minimum=Quantity.of(0, "S/m"),
        ),
    ),
    degrees=(1, 2, 3),
    quasi_static=True,
)

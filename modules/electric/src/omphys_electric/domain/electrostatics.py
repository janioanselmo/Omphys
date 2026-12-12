r"""Declarative description of the electrostatics physics (ADR 0049, RF-14).

Strong form, for the electric potential :math:`V` in V in perfect dielectrics,
with the electric field :math:`\mathbf{E} = -\nabla V` (V/m) and the electric
displacement :math:`\mathbf{D} = \varepsilon_0 \varepsilon_r \mathbf{E}` (C/m²):

.. math::

    \nabla \cdot \mathbf{D} = -\nabla \cdot (\varepsilon_0 \varepsilon_r \nabla V) = \rho_v

with :math:`\varepsilon_0` = 8.8541878188e-12 F/m, the relative permittivity
:math:`\varepsilon_r` (dimensionless, required) of every material and a space
charge density :math:`\rho_v` (C/m³).

Conditions: a fixed potential (an electrode) or ground (0 V); ``zero_charge``,
:math:`\mathbf{n} \cdot \mathbf{D} = 0`, the natural condition of boundaries
without one; ``surface_charge_density`` :math:`\rho_s` (C/m²), on outer
boundaries :math:`-\mathbf{n} \cdot \mathbf{D} = \rho_s` and on interfaces the
jump :math:`\mathbf{n}_1 \cdot (\mathbf{D}_2 - \mathbf{D}_1) = \rho_s` (the
potential stays continuous); ``floating_potential``, a conductor at an unknown
constant potential whose boundaries carry the total charge :math:`Q` (C, zero by
default), solved by superposition (ADR 0049, decision 4).

The physics has no time derivative (``quasi_static``): a transient step solves
it at each instant with the data of that instant. Floating conductors are solved
in stationary steps only, and with a permittivity that does not read the
potential (the problem must be linear). The usual region set holds the
dielectrics only (ADR 0025): conductors are left out, and their surfaces are
boundaries with a potential or a floating condition.

Electrostatics is the limit of electroquasistatics (``electric_currents`` with
``formulation: electroquasistatic``, ADR 0044) without conduction: in a medium
with any conductivity the steady state is the conduction solution, and
electrostatics gives the instantaneous (capacitive) division of a voltage step.

The weak form lives in ``omphys_electric.infrastructure.fenicsx``. This module
is pure Python.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.expressions import Dependence
from omphys.domain.geometry import Space
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    Finding,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Placement,
    SourceType,
)
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary, Step

FLOATING = "floating_potential"


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
SPACE_TIME_FIELD = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})


def floating_conductors(setup: PhysicsSetup) -> int:
    """Count the floating conductors of a setup (one per ``floating_potential`` condition)."""
    return sum(1 for c in setup.boundary_conditions if str(c.type) == FLOATING)


def _floating_needs_a_reference(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse floating conductors without a fixed potential elsewhere (V_f is undefined)."""
    if not floating_conductors(setup):
        return
    fixed = {"electric_potential", "ground"}
    if not any(str(c.type) in fixed for c in setup.boundary_conditions):
        yield Finding(
            "a floating_potential needs an electric_potential or a ground condition on another "
            "boundary: without one the potential of the floating conductor is undefined",
            ("boundary_conditions",),
        )


def _floating_in_stationary_steps(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Floating conductors are solved in stationary steps only (ADR 0049, v1)."""
    if isinstance(step, Stationary):
        return
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) == FLOATING:
            yield Finding(
                "floating_potential is solved in stationary steps only (ADR 0049); "
                "use one stationary step per instant",
                ("boundary_conditions", index, "type"),
            )


ELECTROSTATICS = PhysicsInterface(
    name=Identifier("electrostatics"),
    description=(
        "Electrostatics in perfect dielectrics: potential from fixed charges and electrodes, "
        "floating conductors, charge, field, displacement and energy."
    ),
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
            Identifier("zero_charge"),
            BoundaryConditionKind.NEUMANN,
            (),
            description=(
                "No surface charge, n . D = 0: the condition of every boundary without one "
                "(the explicit type only documents it)."
            ),
            placement=Placement.OUTER,
        ),
        BoundaryConditionType(
            Identifier("surface_charge_density"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "surface_charge_density",
                    "C/m**2",
                    "Surface charge density rho_s on the boundary or interface.",
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Charge per unit area: on an outer boundary -n . D = rho_s; on an interface "
                "the jump of the normal displacement, n1 . (D2 - D1) = rho_s."
            ),
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            Identifier(FLOATING),
            BoundaryConditionKind.DIRICHLET,
            (
                _spec(
                    "charge",
                    "C",
                    "Total charge Q of the floating conductor (C; C/m per unit depth in plane "
                    "2D, C/m^2 per unit area in 1D).",
                    required=False,
                    default=Quantity.of(0, "C"),
                ),
            ),
            description=(
                "The boundaries given form one conductor at an unknown constant potential "
                "carrying the total charge Q (0 by default); solved by superposition."
            ),
            placement=Placement.OUTER,
        ),
    ),
    source_types=(
        SourceType(
            Identifier("space_charge_density"),
            (
                _spec(
                    "space_charge_density",
                    "C/m**3",
                    "Space charge density rho_v (charge per unit volume).",
                    varies_in=SPACE_TIME_FIELD,
                ),
            ),
            description="Volumetric charge rho_v, e.g. fixed ions or a manufactured source.",
        ),
    ),
    material_properties=(
        _spec(
            "relative_permittivity",
            "",
            "Relative permittivity eps_r (> 0, dimensionless); the permittivity is "
            "eps_0 eps_r with eps_0 = 8.8541878188e-12 F/m; may be a tensor (ADR 0048).",
            minimum=Quantity.of(0, ""),
            exclusive_minimum=True,
            tensor=True,
        ),
    ),
    renamable_field=True,
    degrees=(1, 2, 3),
    quasi_static=True,
    rules=(_floating_needs_a_reference,),
    step_rules=(_floating_in_stationary_steps,),
)

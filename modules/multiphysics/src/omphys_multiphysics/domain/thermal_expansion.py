r"""Thermal expansion: a temperature field strains a solid (thermal stress, ADR 0018).

The coupling has two roles, bound to physics by the fields they solve: ``heat``
(``temperature`` in K) and ``solid`` (``displacement`` in m, whose residual is a
force per unit volume, N/m^3, reading the material's
``thermal_expansion_coefficient`` alpha in 1/K). It writes into the solid the
isotropic thermal strain

.. math::

    \boldsymbol{\varepsilon}_{th} = \alpha \, (T - T_{ref}) \, \mathbf{I}

so the stress is :math:`\mathbf{C} : (\boldsymbol{\varepsilon}(\mathbf{u}) -
\boldsymbol{\varepsilon}_{th})`. :math:`T_{ref}` (``reference_temperature``, K)
is the temperature at which the body is free of thermal strain. One-way: the
temperature does not depend on the displacement. alpha may be a table in the
temperature, or an expression of it, of the position and of the fields of other
physics. Whatever its form it is the secant (mean) coefficient about
``reference_temperature``: it multiplies the whole :math:`T - T_{ref}` and is not
integrated over the temperature.

Either field may jump on an interface (ADR 0020), the temperature across a
``thermal_contact`` and the displacement across an ``elastic_interface``: each side then
expands with its own temperature.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.coupling import CouplingInterface, CouplingRole, CouplingSetup, RoleField
from omphys.domain.expressions import vector_use
from omphys.domain.materials import ConstantModel, ExpressionModel, TabulatedModel
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    FieldRank,
    FieldVariable,
    Finding,
    ParameterSpec,
    Severity,
    below_zero,
    bounds_of,
)
from omphys.domain.property_needs import TIME_READ, names_read
from omphys.domain.shared import Identifier
from omphys.domain.study import Step

HEAT = Identifier("heat")
"""Role of the physics that solves the temperature."""
SOLID = Identifier("solid")
"""Role of the physics that solves the displacement and receives the thermal strain."""
TEMPERATURE = Identifier("temperature")
DISPLACEMENT = Identifier("displacement")
EXPANSION = Identifier("thermal_expansion_coefficient")
REFERENCE_TEMPERATURE = Identifier("reference_temperature")


def expansion_refusal(
    model: SimulationModel, setup: CouplingSetup, region: Identifier
) -> str | None:
    """Say why the coupling does not take alpha in one of its regions, or ``None`` if it does.

    It takes a constant, a table in the temperature, and an expression of the coordinates
    and of the fields that physics other than the solid solve, as the stiffness of the solid
    does. The validation and the solver both use it.
    """
    material = model.material_of(region)
    if material is None:  # the model reports it
        return None
    given = material.get_property(EXPANSION).model
    what = f"material {material.id}: {EXPANSION}"
    if isinstance(given, ConstantModel):
        return None
    if isinstance(given, ExpressionModel):
        refused = [r for r in sorted(names_read(given)) if not _solved_elsewhere(model, setup, r)]
        if refused:
            listed = ", ".join("the time" if r == TIME_READ else r for r in refused)
            return (
                f"{what} reads {listed}; it may read the temperature, the coordinates and the "
                "fields of physics other than the solid only"
            )
        vectors = {
            str(v.name)
            for physics in model.physics
            for v in physics.interface.variables
            if v.rank is FieldRank.VECTOR
        }
        if use := vector_use(given.expression, vectors):
            return (
                f"{what}: the value {given.expression} {use}, a number is needed; read a "
                "component or take the norm"
            )
        return None
    if isinstance(given, TabulatedModel) and given.variable == TEMPERATURE:
        return None
    how = f"tabulated in {given.variable}" if isinstance(given, TabulatedModel) else "a tensor"
    return (
        f"{what} is {how}; "
        "the coupling accepts a constant, a table in temperature or an expression"
    )


def _solved_elsewhere(model: SimulationModel, setup: CouplingSetup, name: str) -> bool:
    """Whether physics solve a field, none of them one the coupling writes into."""
    if any(str(state.name) == name for state in model.state_variables):
        return False
    solvers = model.solvers_of(name)
    return bool(solvers) and not set(solvers) & set(setup.targets)


def expansion_needs(model: SimulationModel, setup: CouplingSetup, step: Step) -> Iterator[Finding]:
    """Refuse an alpha that the coupling does not take (:func:`expansion_refusal`)."""
    del step
    for region in model.coupling_regions(setup):
        if refusal := expansion_refusal(model, setup, region):
            yield Finding(refusal, model.property_path(region, EXPANSION))


def reference_above_zero(setup: CouplingSetup) -> Iterator[Finding]:
    """Warn of a reference temperature below absolute zero (``CouplingInterface.rules``)."""
    if REFERENCE_TEMPERATURE not in setup.parameters:
        return  # the model reports it
    bounds = bounds_of(setup.parameters.value(REFERENCE_TEMPERATURE))
    if bounds is not None and bounds[0] < 0:
        yield Finding(
            f"{REFERENCE_TEMPERATURE}: {below_zero(bounds[0])}",
            (str(REFERENCE_TEMPERATURE),),
            Severity.WARNING,
        )


THERMAL_EXPANSION = CouplingInterface(
    name=Identifier("thermal_expansion"),
    roles=(
        CouplingRole(HEAT, (FieldVariable(TEMPERATURE, "K", description="Temperature."),)),
        CouplingRole(
            SOLID,
            (
                FieldVariable(
                    DISPLACEMENT, "m", rank=FieldRank.VECTOR, description="Displacement."
                ),
            ),
            material_properties=(
                ParameterSpec(
                    EXPANSION,
                    "1/K",
                    description="Coefficient of linear thermal expansion alpha (secant).",
                ),
            ),
            residual_unit="N/m^3",
        ),
    ),
    writes=(SOLID,),
    supports_contact=True,
    rules=(reference_above_zero,),
    model_rules=(expansion_needs,),
    adaptive_mesh=True,
    reads=(RoleField(HEAT, TEMPERATURE),),
    parameters=(
        ParameterSpec(
            REFERENCE_TEMPERATURE,
            "K",
            description="Temperature at which the body is free of thermal strain.",
        ),
    ),
    description="Thermal expansion: the solid strains by alpha (T - T_ref) in every direction, "
    "which gives the thermal stress.",
    synonyms=("thermal stress", "thermoelastic"),
)
"""Published in the ``omphys.couplings`` entry-point group."""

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
temperature does not depend on the displacement. alpha may be tabulated in the
temperature (a secant coefficient about ``reference_temperature``).

Either field may jump on an interface (ADR 0020), the temperature across a
``thermal_contact`` and the displacement across an ``elastic_interface``: each side then
expands with its own temperature.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.coupling import CouplingInterface, CouplingRole, CouplingSetup, RoleField
from omphys.domain.materials import ConstantModel, Material, TabulatedModel
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldRank, FieldVariable, Finding, ParameterSpec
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


def expansion_refusal(material: Material) -> str | None:
    """Say why the coupling does not take the material's alpha, or ``None`` if it does."""
    model = material.get_property(EXPANSION).model
    if isinstance(model, ConstantModel):
        return None
    if isinstance(model, TabulatedModel):
        if str(model.variable) == str(TEMPERATURE):
            return None
        what = f"tabulated in {model.variable}"
    else:
        what = "an expression"
    return (
        f"material {material.id}: {EXPANSION} is {what}; "
        "the coupling accepts a constant or a table in temperature"
    )


def expansion_needs(model: SimulationModel, setup: CouplingSetup, step: Step) -> Iterator[Finding]:
    """Refuse an alpha that is neither a constant nor a table in the temperature."""
    del step
    for region in model.coupling_regions(setup):
        material = model.material_of(region)
        if material is not None and (refusal := expansion_refusal(material)):
            yield Finding(refusal, model.property_path(region, EXPANSION))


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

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

from omphys.domain.coupling import CouplingInterface, CouplingRole, RoleField
from omphys.domain.physics import FieldRank, FieldVariable, ParameterSpec
from omphys.domain.shared import Identifier

HEAT = Identifier("heat")
"""Role of the physics that solves the temperature."""
SOLID = Identifier("solid")
"""Role of the physics that solves the displacement and receives the thermal strain."""
TEMPERATURE = Identifier("temperature")
DISPLACEMENT = Identifier("displacement")
EXPANSION = Identifier("thermal_expansion_coefficient")
REFERENCE_TEMPERATURE = Identifier("reference_temperature")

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
            takes_broken_vector=True,
        ),
    ),
    writes=(SOLID,),
    reads=(RoleField(HEAT, TEMPERATURE),),
    parameters=(
        ParameterSpec(
            REFERENCE_TEMPERATURE,
            "K",
            description="Temperature at which the body is free of thermal strain.",
        ),
    ),
    description="Thermal expansion: strain alpha (T - T_ref) I in the solid (thermal stress)",
)
"""Published in the ``omphys.couplings`` entry-point group."""

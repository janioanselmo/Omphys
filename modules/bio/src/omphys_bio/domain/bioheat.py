r"""Declarative description of the Pennes bioheat physics (ADR 0032, option A).

Strong form, for the tissue temperature :math:`T` in K (Pennes 1948):

.. math::

    \rho c_p \frac{\partial T}{\partial t} - \nabla \cdot (k \nabla T)
    = \omega_b \rho_b c_b (T_a - T) + Q_{met} + Q

``bioheat`` is ``heat_transfer`` (every boundary condition, source, material
property, element degree and settings block of :data:`omphys_heat.domain.HEAT_TRANSFER`,
built by composition, not copied) plus:

- the material properties ``blood_perfusion_rate`` :math:`\omega_b` (1/s,
  volume of blood per volume of tissue per second; required, at least 0) and
  ``metabolic_heat`` :math:`Q_{met}` (W/m³; optional, zero where a material
  does not give it): they differ from tissue to tissue, so a tissue file of the
  library carries them;
- the physics parameters (ADR 0027 section 2) ``blood_density`` :math:`\rho_b`
  (kg/m³), ``blood_heat_capacity`` :math:`c_b` (J/(kg·K)) and
  ``arterial_temperature`` :math:`T_a` (K): properties of the blood, the same in
  every tissue, written once under the physics. No default is built in (ADR
  0032, decision 2): the model gives them, e.g. from ``bio/blood``.

The perfusion term is linear in :math:`T`: a volumetric exchange
:math:`h_v (T - T_a)` with :math:`h_v = \omega_b \rho_b c_b` (W/(m³·K)). The weak
form lives in ``omphys_bio.infrastructure.fenicsx``. This module is pure Python.
"""

from __future__ import annotations

from dataclasses import replace

from omphys.domain.expressions import Dependence
from omphys.domain.physics import ParameterSpec
from omphys.domain.shared import Identifier, Quantity
from omphys_heat.domain import HEAT_TRANSFER

PERFUSION = ParameterSpec(
    Identifier("blood_perfusion_rate"),
    "1/s",
    minimum=Quantity.of(0, "1/s"),
    description=(
        "Blood perfusion rate omega_b: volume of blood per volume of tissue per second, "
        "(m^3/s)/m^3."
    ),
)
METABOLIC_HEAT = ParameterSpec(
    Identifier("metabolic_heat"),
    "W/m**3",
    required=False,
    description="Metabolic heat generated per unit volume of tissue, Q_met; 0 if not given.",
)
BLOOD_DENSITY = ParameterSpec(
    Identifier("blood_density"),
    "kg/m**3",
    minimum=Quantity.of(0, "kg/m**3"),
    exclusive_minimum=True,
    description="Density of blood rho_b.",
)
BLOOD_HEAT_CAPACITY = ParameterSpec(
    Identifier("blood_heat_capacity"),
    "J/(kg*K)",
    minimum=Quantity.of(0, "J/(kg*K)"),
    exclusive_minimum=True,
    description="Specific heat capacity of blood c_b.",
)
ARTERIAL_TEMPERATURE = ParameterSpec(
    Identifier("arterial_temperature"),
    "K",
    minimum=Quantity.of(0, "K"),
    exclusive_minimum=True,
    varies_in=frozenset({Dependence.SPACE, Dependence.TIME}),
    description="Temperature of the arterial blood entering the capillaries, T_a.",
)

BIOHEAT = replace(
    HEAT_TRANSFER,
    name=Identifier("bioheat"),
    description=(
        "Pennes bioheat transfer: heat transfer plus blood perfusion "
        "omega_b rho_b c_b (T_a - T) and metabolic heat."
    ),
    material_properties=(*HEAT_TRANSFER.material_properties, PERFUSION, METABOLIC_HEAT),
    parameters=(BLOOD_DENSITY, BLOOD_HEAT_CAPACITY, ARTERIAL_TEMPERATURE),
)
"""The ``bioheat`` physics, published in the ``omphys.physics`` entry-point group."""

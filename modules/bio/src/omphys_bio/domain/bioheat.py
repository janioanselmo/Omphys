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

The perfusion term is a volumetric exchange :math:`h_v (T - T_a)` with
:math:`h_v = \omega_b \rho_b c_b` (W/(m³·K)): linear in :math:`T`, unless a material
tabulates the perfusion in temperature, :math:`\omega_b(T)` (ADR 0032 item 5.1).
The weak form lives in ``omphys_bio.infrastructure.fenicsx``. This module is
pure Python.

Thermal damage (ADR 0032 item 5.2, ADR 0038): with the option
``thermal_damage: arrhenius`` a transient step also accumulates the Arrhenius
damage integral :math:`\Omega = \int A e^{-E_a/(R T)} dt` from the material
properties ``damage_frequency_factor`` :math:`A` (1/s) and
``damage_activation_energy`` :math:`E_a` (J/mol); see
:mod:`omphys_bio.domain.damage`. With ``perfusion_damage: exponential`` (or
``stasis``) the damage feeds back into the perfusion,
:math:`\omega_b = \omega_{b,0}(T) e^{-\Omega}` (or zero where
:math:`\Omega \geq \Omega_c`, the parameter ``stasis_damage``, 1 by default).

Specific absorption rate (ADR 0032 item 5.3): the source
``specific_absorption_rate`` gives a heat source per unit mass (W/kg), turned
into :math:`Q = \rho \, SAR` with the density of each region's material; with
a ``joule_heating`` coupling into the physics, the absorbed power
:math:`\sigma |\nabla V|^2 / \rho` is written as the derived field
``specific_absorption_rate``.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

from omphys.domain.expressions import Dependence
from omphys.domain.materials import ConstantModel, TabulatedModel
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    Finding,
    ParameterSpec,
    PhysicsOption,
    PhysicsSetup,
    Severity,
    SourceType,
    below_absolute_zero,
)
from omphys.domain.property_needs import constant_only, follows_solution, models_of, space_only
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import EigenStep, Step, Transient
from omphys_bio.domain.damage import NO_FEEDBACK, PERFUSION_DAMAGE_MODELS
from omphys_heat.domain import HEAT_TRANSFER
from omphys_heat.domain.needs import nonlinear_here, reads_field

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

SAR_SOURCE = SourceType(
    Identifier("specific_absorption_rate"),
    (
        ParameterSpec(
            Identifier("specific_absorption_rate"),
            "W/kg",
            varies_in=frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD}),
            description="Power absorbed per unit mass of tissue (SAR).",
        ),
    ),
    description=(
        "Volumetric heat source given per unit mass, Q = rho SAR, with rho the density of "
        "each region's material (W/kg times kg/m^3)."
    ),
    title="Specific absorption rate (SAR)",
    synonyms=("absorbed power", "microwave", "antenna"),
)

DAMAGE_FREQUENCY_FACTOR = ParameterSpec(
    Identifier("damage_frequency_factor"),
    "1/s",
    required=False,
    minimum=Quantity.of(0, "1/s"),
    exclusive_minimum=True,
    description=(
        "Arrhenius frequency (pre-exponential) factor A of the tissue's thermal damage; "
        "used with thermal_damage: arrhenius."
    ),
)
DAMAGE_ACTIVATION_ENERGY = ParameterSpec(
    Identifier("damage_activation_energy"),
    "J/mol",
    required=False,
    minimum=Quantity.of(0, "J/mol"),
    exclusive_minimum=True,
    description=(
        "Arrhenius activation energy E_a of the tissue's thermal damage; used with "
        "thermal_damage: arrhenius."
    ),
)
THERMAL_DAMAGE = PhysicsOption(
    Identifier("thermal_damage"),
    ("none", "arrhenius"),
    "none",
    "none: no damage; arrhenius: accumulate Omega = integral of A exp(-E_a/(R T)) dt in "
    "transient steps, written as the field thermal_damage (ADR 0032 item 5.2).",
)
DAMAGE_FIELD = PhysicsOption(
    Identifier("damage_field"),
    ("nodal", "cellwise"),
    "nodal",
    "nodal: Omega at the nodes of the temperature's space (exact for the pointwise ODE); "
    "cellwise: one value per cell (DG0), from the temperature at the cell's midpoint.",
)

PERFUSION_DAMAGE = PhysicsOption(
    Identifier("perfusion_damage"),
    PERFUSION_DAMAGE_MODELS,
    NO_FEEDBACK,
    "Thermal damage feeding back into the blood perfusion (vascular stasis; needs "
    "thermal_damage: arrhenius): none: the perfusion ignores the damage; exponential: "
    "omega_b = omega_b0 exp(-Omega); stasis: omega_b = 0 where Omega >= stasis_damage.",
)
STASIS_DAMAGE = ParameterSpec(
    Identifier("stasis_damage"),
    "",
    required=False,
    minimum=Quantity.of(0, ""),
    exclusive_minimum=True,
    default=Quantity.of(1, ""),
    description=(
        "Damage Omega_c from which the perfusion stops, with perfusion_damage: stasis "
        "(dimensionless; 1 by default, the usual lesion boundary)."
    ),
)


def damage_across_contacts(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Refuse the thermal damage of a temperature that jumps, in a transient step (ADR 0038).

    A stationary step accumulates none. The model calls it (``model_rules``), and the solver
    too.
    """
    del model
    contacts = setup.breaking_conditions
    if contacts and isinstance(step, Transient) and setup.option("thermal_damage") != "none":
        yield Finding(
            "thermal_damage is not available with a condition that breaks the temperature on an "
            f"interface ({', '.join(map(str, contacts))}) yet; leave that condition out, or "
            "mesh the layer it stands for (ADR 0020, ADR 0038)",
            ("physics", str(setup.label), "options", "thermal_damage"),
        )


def damage_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse the thermal damage without its two constants, or its feedback without the damage.

    A material gives both or none (its regions then have no damage), and at least one gives
    them. In every step: the solver reads them before the solve (ADR 0032).
    """
    del step
    here = ("physics", str(setup.label), "options")
    feedback = setup.option("perfusion_damage")
    if setup.option("thermal_damage") == "none":
        if feedback != NO_FEEDBACK:
            yield Finding(
                f"perfusion_damage: {feedback} needs the option thermal_damage: arrhenius",
                (*here, "perfusion_damage"),
            )
        return
    names = [str(p.name) for p in (DAMAGE_FREQUENCY_FACTOR, DAMAGE_ACTIVATION_ENERGY)]
    both = " and ".join(names)
    some = False
    for region in model.regions_of(setup):
        material = model.material_of(region)
        given = [n for n in names if material is not None and material.has_property(n)]
        if material is None or not given:
            continue
        some = True
        if len(given) < len(names):
            yield Finding(
                f"material {material.id}: thermal_damage needs both {both}",
                model.property_path(region, given[0]),
            )
        for name in given:
            if not isinstance(material.get_property(name).model, ConstantModel):
                yield Finding(
                    f"material {material.id}: {name} varies; thermal_damage needs it constant",
                    model.property_path(region, name),
                )
    if not some:
        yield Finding(
            f"thermal_damage: arrhenius, but no material of the physics gives {both}",
            (*here, "thermal_damage"),
        )


DAMAGE_ERROR_NOTE = (
    "the target of mesh.adaptive is the error of the temperature; the error it leaves in the "
    "accumulated damage, and in the perfusion that follows the damage, is not in the estimate: "
    "compare the lesion with that of a run with a smaller target_energy_error"
)
"""What ``mesh.adaptive`` does not control when the damage acts on the perfusion (ADR 0071)."""


def damage_on_adaptive_mesh(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Say what the estimated error of the mesh leaves out with ``perfusion_damage``."""
    if (
        model.mesh.adaptive is not None
        and isinstance(step, Transient)
        and (choice := setup.option("perfusion_damage")) != NO_FEEDBACK
    ):
        path = ("physics", str(setup.label), "options", "perfusion_damage")
        yield Finding(f"perfusion_damage: {choice}: {DAMAGE_ERROR_NOTE}", path, Severity.NOTE)


def tissue_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a perfusion, a metabolic heat or a density of the SAR that varies too much.

    A perfusion given by expressions only varies in space (a table may follow a field); the
    metabolic heat is constant, and so is the density where a ``specific_absorption_rate``
    applies.
    """
    del step
    perfusion = str(PERFUSION.name)
    if not any(isinstance(m, TabulatedModel) for _, _, m in models_of(model, setup, perfusion)):
        yield from space_only(model, setup, (perfusion,))
    name = str(METABOLIC_HEAT.name)
    for region, material in constant_only(model, setup, name):
        yield Finding(
            f"material {material.id}: {name} varies; the bioheat physics needs it constant",
            model.property_path(region, name),
        )
    for source in setup.sources:
        if source.type != SAR_SOURCE.name:
            continue
        regions = source.regions or model.regions_of(setup)
        for region, _, given in models_of(model, setup, "density"):
            if given is None and region in regions:
                yield Finding(
                    f"region {region}: {source.type} needs the density of its material",
                    model.property_path(region, "density"),
                )
        for region, material in constant_only(model, setup, "density", regions):
            yield Finding(
                f"material {material.id}: {source.type} needs a constant density",
                model.property_path(region, "density"),
            )


def tissue_modes(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a perfusion or a SAR that depends on the temperature, in an eigenvalue step."""
    if not isinstance(step, EigenStep):
        return
    label = str(setup.label)
    perfusion = str(PERFUSION.name)
    if region := follows_solution(model, setup, perfusion):
        yield nonlinear_here(
            f"{perfusion} that depends on the solution", model.property_path(region, perfusion)
        )
    if (feedback := setup.option("perfusion_damage")) != NO_FEEDBACK:
        path = ("physics", label, "options", "perfusion_damage")
        yield nonlinear_here(f"perfusion_damage: {feedback}", path)
    for index, source in enumerate(setup.sources):
        if source.type == SAR_SOURCE.name and reads_field(
            source.parameters.value(str(SAR_SOURCE.name))
        ):
            yield nonlinear_here(
                f"{source.type} that depends on a field", ("physics", label, "sources", index)
            )


BIOHEAT = replace(
    HEAT_TRANSFER,
    name=Identifier("bioheat"),
    description=(
        "Pennes bioheat transfer: heat transfer plus blood perfusion "
        "omega_b rho_b c_b (T_a - T) and metabolic heat."
    ),
    material_properties=(
        *HEAT_TRANSFER.material_properties,
        PERFUSION,
        METABOLIC_HEAT,
        DAMAGE_FREQUENCY_FACTOR,
        DAMAGE_ACTIVATION_ENERGY,
    ),
    source_types=(*HEAT_TRANSFER.source_types, SAR_SOURCE),
    parameters=(BLOOD_DENSITY, BLOOD_HEAT_CAPACITY, ARTERIAL_TEMPERATURE, STASIS_DAMAGE),
    options=(*HEAT_TRANSFER.options, THERMAL_DAMAGE, DAMAGE_FIELD, PERFUSION_DAMAGE),
    model_rules=(
        *HEAT_TRANSFER.model_rules,
        damage_across_contacts,
        damage_needs,
        damage_on_adaptive_mesh,
        tissue_needs,
        tissue_modes,
    ),
    result_rules=(below_absolute_zero,),  # the metabolic heat may take it out of its data
    synonyms=("tissue", "blood", "perfusion", "thermal"),
)
"""The ``bioheat`` physics, published in the ``omphys.physics`` entry-point group."""

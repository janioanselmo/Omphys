r"""Declarative description of the modes of a closed cavity (ADR 0072).

A cavity without losses holds an electric field without any source at its natural frequencies,

.. math::

    \nabla \times \left( \mu_r^{-1} \nabla \times \mathbf{E} \right)
    = \left( \frac{\omega}{c} \right)^2 \varepsilon_r \mathbf{E}, \qquad
    \nabla \cdot (\varepsilon_r \mathbf{E}) = 0,

which an ``eigenfrequency`` step finds. Conditions: ``perfect_electric_conductor`` and
``perfect_magnetic_conductor``, one of them on every outer boundary. The losses of the materials
are left out, with a warning. The weak form lives in ``omphys_rf.infrastructure.fenicsx``; this
module is pure Python.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from omphys.domain.geometry import Space
from omphys.domain.materials import ConstantModel
from omphys.domain.physics import (
    FieldRank,
    FieldVariable,
    Finding,
    PhysicsInterface,
    PhysicsSetup,
    Severity,
)
from omphys.domain.property_needs import models_of
from omphys.domain.shared import Identifier
from omphys.domain.study import Eigenfrequency, Normalization, Step
from omphys_rf.domain.electromagnetic_waves import (
    BOUNDARY_CONDITIONS,
    MATERIAL_PROPERTIES,
    one_condition_rule,
    open_boundary_rule,
    periodic_rule,
    property_rule,
    setup_rules,
)

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

CONDITIONS = ("perfect_electric_conductor", "perfect_magnetic_conductor")
PROPERTIES = ("relative_permittivity", "relative_permeability")
LOSSES = ("dielectric_loss", "electrical_conductivity")


def damping_rule(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a Rayleigh damping: it is that of a solid."""
    del space
    if setup.damping is not None:
        yield Finding("cavity modes are without losses: leave damping out (ADR 0072)")


def mode_step_rule(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a step without modes, and a scaling by the unknowns of the elements."""
    del setup
    if not isinstance(step, Eigenfrequency):
        yield Finding("cavity modes are found by an eigenfrequency step (ADR 0072)")
    elif step.normalization is not Normalization.MASS:
        yield Finding(
            f"cavity modes do not take normalization: {step.normalization.value}: the unknowns "
            "of their elements are not values of the field; leave it out, and the integral of "
            "eps |E|^2 is 1 J (ADR 0072)"
        )


def loss_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Warn that the losses of a material are left out."""
    del step
    regions = {
        str(region): None
        for name in LOSSES
        for region, _, given in models_of(model, setup, name)
        if given is not None
        and not (isinstance(given, ConstantModel) and given.value.si_value == 0)
    }
    if regions:
        yield Finding(
            f"the losses of the material of {', '.join(regions)} are left out: the modes are "
            "those of the cavity without losses (ADR 0072)",
            severity=Severity.WARNING,
        )


CAVITY_MODES = PhysicsInterface(
    name=Identifier("cavity_modes"),
    description="Natural frequencies and fields of a closed cavity without losses, 3D.",
    variables=(
        FieldVariable(
            Identifier("electric_field"),
            "V/m",
            rank=FieldRank.VECTOR,
            description="Electric field of the mode; its scale is free.",
            time_order=2,
            zero_mode="static",
        ),
    ),
    boundary_condition_types=tuple(t for t in BOUNDARY_CONDITIONS if str(t.name) in CONDITIONS),
    source_types=(),
    material_properties=tuple(p for p in MATERIAL_PROPERTIES if str(p.name) in PROPERTIES),
    degrees=(1, 2),
    preferred_degree=2,
    rules=(setup_rules, one_condition_rule, damping_rule),
    step_rules=(mode_step_rule,),
    model_rules=(open_boundary_rule, periodic_rule, property_rule, loss_rule),
    area="electromagnetics",
    synonyms=("resonator", "resonance", "microwave", "eigenfrequency", "maxwell"),
)
"""The physics ``cavity_modes``; ``degree`` is that of the Nédélec elements."""

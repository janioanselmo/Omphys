r"""Declarative description of the modes of a closed cavity (ADR 0072).

A cavity without losses holds an electric field without any source at its natural frequencies,

.. math::

    \nabla \times \left( \mu_r^{-1} \nabla \times \mathbf{E} \right)
    = \left( \frac{\omega}{c} \right)^2 \varepsilon_r \mathbf{E}, \qquad
    \nabla \cdot (\varepsilon_r \mathbf{E}) = 0,

which an ``eigenfrequency`` step finds. Conditions: ``perfect_electric_conductor``,
``surface_impedance`` (the same, with losses) and ``perfect_magnetic_conductor``, one of them on
every outer boundary. Small losses, of the materials and of the walls, change neither the field
nor the frequency here and give the quality factor of each mode. The weak form lives in
``omphys_rf.infrastructure.fenicsx``; this module is pure Python.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from omphys.domain.geometry import Space
from omphys.domain.physics import (
    FieldRank,
    FieldVariable,
    Finding,
    PhysicsInterface,
    PhysicsSetup,
)
from omphys.domain.property_needs import space_only
from omphys.domain.shared import Identifier
from omphys.domain.study import Eigenfrequency, Normalization, Step
from omphys_rf.domain.electromagnetic_waves import (
    BOUNDARY_CONDITIONS,
    MATERIAL_PROPERTIES,
    one_condition_rule,
    open_boundary_rule,
    periodic_rule,
    setup_rules,
)

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

CONDITIONS = ("perfect_electric_conductor", "perfect_magnetic_conductor", "surface_impedance")


def property_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a property that varies with more than the coordinates."""
    del step
    for finding in space_only(model, setup, [str(p.name) for p in MATERIAL_PROPERTIES]):
        yield Finding(
            f"{finding.message}: the modes are those of a fixed material (ADR 0072)", finding.path
        )


def damping_rule(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a Rayleigh damping: it is that of a solid."""
    del space
    if setup.damping is not None:
        yield Finding(
            "damping is that of a solid: leave it out, and give the losses of the materials "
            "and of the walls (ADR 0072)"
        )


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


CAVITY_MODES = PhysicsInterface(
    name=Identifier("cavity_modes"),
    description="Natural frequencies and fields of a closed cavity, 3D, with the quality factor "
    "of small losses.",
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
    material_properties=MATERIAL_PROPERTIES,
    degrees=(1, 2),
    preferred_degree=2,
    rules=(setup_rules, one_condition_rule, damping_rule),
    step_rules=(mode_step_rule,),
    model_rules=(open_boundary_rule, periodic_rule, property_rule),
    area="electromagnetics",
    synonyms=("resonator", "resonance", "microwave", "eigenfrequency", "maxwell"),
)
"""The physics ``cavity_modes``; ``degree`` is that of the Nédélec elements."""

r"""Declarative description of time-harmonic electromagnetic waves (ADR 0072).

Every field varies as :math:`e^{+j\omega t}` and is given by its complex peak value,
:math:`\mathbf{E} = \mathbf{E}_r + j \mathbf{E}_i` (V/m). Strong form, with the angular frequency
:math:`\omega = 2 \pi f` and :math:`k_0 = \omega / c`:

.. math::

    \nabla \times \left( \mu_r^{-1} \nabla \times \mathbf{E} \right)
    - k_0^2 \left( \varepsilon' - j \varepsilon'' - \frac{j \sigma}{\omega \varepsilon_0}
    \right) \mathbf{E} = -j \omega \mu_0 \mathbf{J},

with the relative permittivity :math:`\varepsilon'` and dielectric loss :math:`\varepsilon''`,
the conductivity :math:`\sigma` (S/m), the relative permeability :math:`\mu_r` (real) and an
impressed current density :math:`\mathbf{J}` (A/m²).

Conditions: ``perfect_electric_conductor`` (:math:`\mathbf{n} \times \mathbf{E} = 0`) and
``perfect_magnetic_conductor`` (:math:`\mathbf{n} \times \mathbf{H} = 0`), which is what the
weak form gives a boundary left alone. A boundary without a condition is therefore refused
(:func:`open_boundary_rule`): it would be a magnetic conductor in silence. The weak form lives
in ``omphys_rf.infrastructure.fenicsx``; this module is pure Python.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from omphys.domain.expressions import Dependence
from omphys.domain.geometry import Space
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldRank,
    FieldVariable,
    Finding,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    SourceType,
)
from omphys.domain.property_needs import space_only
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary, Step

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

AXES = ("x", "y", "z")
SPACE = frozenset({Dependence.SPACE})
CURRENT_REAL = "current_density_real"
CURRENT_IMAG = "current_density_imag"
"""Prefixes of the components of the impressed current."""


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


BOUNDARY_CONDITIONS = (
    BoundaryConditionType(
        Identifier("perfect_electric_conductor"),
        BoundaryConditionKind.DIRICHLET,
        (),
        description="No tangential electric field, n x E = 0: a lossless metal, or a symmetry "
        "plane that the field crosses at a right angle.",
    ),
    BoundaryConditionType(
        Identifier("perfect_magnetic_conductor"),
        BoundaryConditionKind.NEUMANN,
        (),
        description="No tangential magnetic field, n x H = 0: a symmetry plane that the field "
        "is parallel to.",
    ),
    BoundaryConditionType(
        Identifier("port"),
        BoundaryConditionKind.ROBIN,
        (
            _spec(
                "number",
                "",
                "Number of the port in the names of the S-parameters: a whole one from 1 to 9.",
                minimum=Quantity.of(1, ""),
                maximum=Quantity.of(9, ""),
            ),
            _spec(
                "incident_power",
                "W",
                "Mean power of the TE10 mode coming in; without it the port only absorbs.",
                required=False,
                minimum=Quantity.of(0, "W"),
                exclusive_minimum=True,
            ),
        ),
        description="The whole section of a rectangular guide in its TE10 mode.",
    ),
)

SOURCES = (
    SourceType(
        Identifier("current_density"),
        tuple(
            _spec(
                f"{prefix}_{axis}",
                "A/m**2",
                f"{part} part of the impressed current density (peak value), {axis} component.",
                required=False,
                varies_in=SPACE,
            )
            for prefix, part in ((CURRENT_REAL, "Real"), (CURRENT_IMAG, "Imaginary"))
            for axis in AXES
        ),
        description="Impressed current density J; components left out are zero.",
        title="Impressed current density",
    ),
)


def _property(
    name: str, unit: str, description: str, *, above_zero: bool = False
) -> ParameterSpec:
    return _spec(
        name,
        unit,
        description,
        required=name == "relative_permittivity",
        minimum=Quantity.of(0, unit),
        exclusive_minimum=above_zero,
    )


MATERIAL_PROPERTIES = (
    _property(
        "relative_permittivity",
        "",
        "Real part of the relative permittivity.",
        above_zero=True,
    ),
    _property(
        "dielectric_loss",
        "",
        "Loss factor eps'': minus the imaginary part of the relative permittivity, without the "
        "conductivity; 0 when left out.",
    ),
    _property(
        "electrical_conductivity",
        "S/m",
        "Conductivity sigma at the frequency of the model; 0 when left out.",
    ),
    _property(
        "relative_permeability",
        "",
        "Relative permeability, real; 1 when left out.",
        above_zero=True,
    ),
)

FREQUENCY = _spec(
    "frequency",
    "Hz",
    "Frequency f of the fields; a frequency response is a sweep.",
    minimum=Quantity.of(0, "Hz"),
    exclusive_minimum=True,
)


@dataclass(frozen=True, slots=True)
class PortSetting:
    """A port of the model: its boundary, its number and the power coming in, in W."""

    name: Identifier
    number: int
    power: float | None


def ports_of(setup: PhysicsSetup) -> list[PortSetting]:
    """Return the ports of a physics, in model order (:func:`port_rules` checks them)."""

    def value(condition: BoundaryCondition, name: str) -> float | None:
        if name not in condition.parameters:
            return None
        given = condition.parameters.value(name)
        return given.si_value if isinstance(given, Quantity) else None

    return [
        PortSetting(name, round(value(c, "number") or 0), value(c, "incident_power"))
        for c in setup.boundary_conditions
        if str(c.type) == "port"
        for name in c.boundaries
    ]


def port_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse ports that are not told apart, and what would mix with their S-parameters."""
    del space
    numbers: dict[int, Identifier] = {}
    excited: Identifier | None = None
    others = {
        name for c in setup.boundary_conditions if str(c.type) != "port" for name in c.boundaries
    }
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) != "port":
            continue
        where = ("boundary_conditions", index)
        name = condition.boundaries[0]
        if len(condition.boundaries) > 1:
            yield Finding("a port is one boundary: give one condition per port", where)
        if name in others:
            yield Finding(f"{name} has a port and another condition", where)
        number = condition.parameters.value("number")
        if isinstance(number, Quantity):
            if number.si_value != round(number.si_value):
                yield Finding("the number of a port is a whole one", (*where, "number"))
            elif (other := numbers.setdefault(round(number.si_value), name)) != name:
                yield Finding(f"ports {other} and {name} have the same number", (*where, "number"))
        if "incident_power" in condition.parameters:
            if excited is not None:
                yield Finding(
                    f"ports {excited} and {name} both have an incident_power; the S-parameters "
                    "are those of one: solve the model once per port",
                    (*where, "incident_power"),
                )
            excited = name
    if excited is not None and setup.sources:
        yield Finding(
            f"the port {excited} has an incident_power and there is a current_density: the "
            "S-parameters would have the field of both; solve one at a time",
            ("sources",),
        )
    if excited is None and not setup.sources:
        yield Finding(
            "nothing makes a field: give an incident_power to a port, or a current_density"
        )


def setup_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a model that is not 3D and a source without any component."""
    if space is not Space.SOLID:
        yield Finding(f"electromagnetic waves need a 3d model, not {space.value} (ADR 0072)")
    for index, source in enumerate(setup.sources):
        if not source.parameters.names:
            yield Finding(
                "current_density gives no component; give some of "
                f"{', '.join(f'{CURRENT_REAL}_{a}' for a in AXES)} or of the imaginary part, "
                f"{CURRENT_IMAG}_x, ...",
                ("sources", index),
            )


def step_rule(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a step that is not stationary: the fields are phasors."""
    del setup
    if not isinstance(step, Stationary):
        yield Finding(
            "electromagnetic waves are solved at one frequency, in a stationary step (ADR 0072)"
        )


def open_boundary_refusal(faces: Iterable[str]) -> str:
    """Say which outer boundaries have no condition; the solver, with the mesh, says it too."""
    return (
        f"no boundary condition on {', '.join(faces)}: give "
        "perfect_electric_conductor, perfect_magnetic_conductor or port to every "
        "outer boundary, or it would be a magnetic conductor without the model saying so"
    )


def open_boundary_rule(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Refuse an outer boundary without a condition.

    For a physics on part of the regions only its interfaces with the others are outer for
    certain: an outer boundary of the model may not touch it. The solver finds the rest.
    """
    del step
    if model.is_whole_domain(setup):
        faces = [b.name for b in model.geometry.boundaries if not b.is_interface]
    else:
        faces = [name for name, _ in model.one_sided_interfaces(setup)]
    given = {b for c in setup.boundary_conditions for b in c.boundaries}
    given |= {b for c in model.constraints_of(setup.label) for b in c.boundaries}
    if bare := [str(name) for name in faces if name not in given]:
        yield Finding(
            open_boundary_refusal(bare),
            ("physics", str(setup.label), "boundary_conditions"),
        )


def periodic_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse periodic sides, which the core ties for Lagrange elements only."""
    del step
    if names := [str(c.name) for c in model.constraints_of(setup.label)]:
        yield Finding(
            f"periodic sides ({', '.join(names)}) are not available for "
            "electromagnetic waves yet (ADR 0072)",
            ("constraints",),
        )


def property_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a property that varies with more than the coordinates."""
    del step
    for finding in space_only(model, setup, [str(p.name) for p in MATERIAL_PROPERTIES]):
        yield Finding(
            f"{finding.message}: the wave is solved once, before any temperature (ADR 0072)",
            finding.path,
        )


def _field(name: str, part: str) -> FieldVariable:
    return FieldVariable(
        Identifier(name),
        "V/m",
        rank=FieldRank.VECTOR,
        description=f"{part} part of the electric field (peak value, time factor e^(+j w t)).",
        time_order=0,  # a phasor: no time derivative, no initial value
        title=f"Electric field, {part.lower()} part",
    )


ELECTROMAGNETIC_WAVES = PhysicsInterface(
    name=Identifier("electromagnetic_waves"),
    description="Time-harmonic electromagnetic waves: the electric field at one frequency, 3D.",
    variables=(
        _field("electric_field_real", "Real"),
        _field("electric_field_imag", "Imaginary"),
    ),
    boundary_condition_types=BOUNDARY_CONDITIONS,
    source_types=SOURCES,
    material_properties=MATERIAL_PROPERTIES,
    degrees=(1, 2),
    preferred_degree=2,
    rules=(setup_rules, port_rules),
    step_rules=(step_rule,),
    model_rules=(open_boundary_rule, periodic_rule, property_rule),
    parameters=(FREQUENCY,),
    area="electromagnetics",
)
"""The physics ``electromagnetic_waves``; ``degree`` is that of the Nédélec elements."""

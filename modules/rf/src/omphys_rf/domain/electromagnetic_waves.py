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

Conditions: ``perfect_electric_conductor`` (:math:`\mathbf{n} \times \mathbf{E} = 0`);
``perfect_magnetic_conductor`` (:math:`\mathbf{n} \times \mathbf{H} = 0`), which is what the
weak form gives a boundary left alone; ``port``; ``absorbing``, first order; and
``surface_impedance``, a good conductor with losses. The source type ``matched_layer`` is no
source: it says which regions are layers that absorb the wave at any angle. A boundary without a
condition is refused (:func:`open_boundary_rule`): it would be a magnetic conductor in silence.

The permittivity, the losses and the conductivity may read a field that another physics solves,
the temperature above all (:func:`property_rule`): the wave is then solved again in each sweep of
the segregated loop, and at each instant of a transient step.
The weak form lives in ``omphys_rf.infrastructure.fenicsx``; this module is pure Python.
"""

from __future__ import annotations

import math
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
    Source,
    SourceType,
)
from omphys.domain.property_needs import held_ends, models_of, names_read, space_only
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary, Step, Transient
from omphys_rf.domain.constants import EPS_0, skin_depth

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel

AXES = ("x", "y", "z")
GOOD_CONDUCTOR = 100.0
"""Least conductivity of a wall over ``omega eps_0``."""
THICK = 3.0
"""Least thickness of a wall in skin depths: its impedance is then within 0.5 % of the limit."""
REFLECTION = 1e-6
"""Default reflection of a matched layer at a right angle, in amplitude."""
SPACE = frozenset({Dependence.SPACE})
FOLLOWING = ("relative_permittivity", "dielectric_loss", "electrical_conductivity")
"""Properties that may read a field of another physics."""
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
        synonyms=("metal", "wall", "pec"),
        symbol="wall",
    ),
    BoundaryConditionType(
        Identifier("perfect_magnetic_conductor"),
        BoundaryConditionKind.NEUMANN,
        (),
        description="No tangential magnetic field, n x H = 0: a symmetry plane that the field "
        "is parallel to.",
        synonyms=("symmetry", "pmc"),
        symbol="wall",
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
        synonyms=("waveguide", "feed", "s-parameters"),
    ),
    BoundaryConditionType(
        Identifier("absorbing"),
        BoundaryConditionKind.ROBIN,
        (),
        description="Lets a wave out, first order: all of it at a right angle, less and less the "
        "more it is tilted.",
        synonyms=("open boundary", "radiation", "scattering"),
    ),
    BoundaryConditionType(
        Identifier("surface_impedance"),
        BoundaryConditionKind.ROBIN,
        (
            _spec(
                "electrical_conductivity",
                "S/m",
                "Conductivity of the metal at the frequency of the model.",
                minimum=Quantity.of(0, "S/m"),
                exclusive_minimum=True,
            ),
            _spec(
                "relative_permeability",
                "",
                "Relative permeability of the metal; 1 by default.",
                required=False,
                minimum=Quantity.of(0, ""),
                exclusive_minimum=True,
            ),
            _spec(
                "thickness",
                "m",
                "Thickness of the metal, only to check that it is several skin depths.",
                required=False,
                minimum=Quantity.of(0, "m"),
                exclusive_minimum=True,
            ),
        ),
        description="Wall of a good conductor, with its losses: the wave enters by a skin depth.",
        synonyms=("metal", "wall", "skin depth", "copper"),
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
        synonyms=("antenna", "excitation"),
    ),
    SourceType(
        Identifier("matched_layer"),
        (
            _spec(
                "reflection",
                "",
                "Amplitude that the layer sends back at a right angle, on a fine mesh; "
                f"{REFLECTION:g} by default.",
                required=False,
                minimum=Quantity.of(0, ""),
                exclusive_minimum=True,
                maximum=Quantity.of(0.1, ""),
            ),
        ),
        description="Regions around the others where the wave dies, whatever its angle: an open "
        "space. The fields in them are not physical.",
        title="Matched layer",
        synonyms=("pml", "perfectly matched layer", "open boundary", "radiation"),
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


def currents_of(setup: PhysicsSetup) -> list[tuple[int, Source]]:
    """Return the impressed currents, each with its place among the sources."""
    return [(i, s) for i, s in enumerate(setup.sources) if str(s.type) == "current_density"]


def layers_of(setup: PhysicsSetup) -> dict[Identifier, float]:
    """Return the regions that are matched layers, each with its reflection."""
    found = {}
    for source in setup.sources:
        if str(source.type) != "matched_layer":
            continue
        given = (
            source.parameters.value("reflection") if "reflection" in source.parameters else None
        )
        value = given.si_value if isinstance(given, Quantity) else REFLECTION
        found.update(dict.fromkeys(source.regions, value))
    return found


@dataclass(frozen=True, slots=True)
class WallSetting:
    """A wall of a real metal: conductivity in S/m, relative permeability, thickness in m."""

    name: Identifier
    conductivity: float
    permeability: float
    thickness: float | None


def walls_of(setup: PhysicsSetup) -> list[WallSetting]:
    """Return the walls with a ``surface_impedance``, in model order."""
    found = []
    for condition in setup.boundary_conditions:
        if str(condition.type) != "surface_impedance":
            continue
        given = {
            str(name): value.si_value
            for name in condition.parameters.names
            if isinstance(value := condition.parameters.value(str(name)), Quantity)
        }
        found += [
            WallSetting(
                name,
                given["electrical_conductivity"],
                given.get("relative_permeability", 1.0),
                given.get("thickness"),
            )
            for name in condition.boundaries
        ]
    return found


def wall_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a wall that is not a good conductor, or not thick, at the frequency."""
    del space
    frequency = setup.parameter("frequency")
    if not isinstance(frequency, Quantity) or frequency.si_value <= 0:
        return  # said by the parameter's own check
    omega = 2 * math.pi * frequency.si_value
    for wall in walls_of(setup):
        displaced = omega * EPS_0
        if wall.conductivity < GOOD_CONDUCTOR * displaced:
            yield Finding(
                f"{wall.name}: {wall.conductivity:.4g} S/m is less than {GOOD_CONDUCTOR:g} "
                f"omega eps_0 ({GOOD_CONDUCTOR * displaced:.4g} S/m), so it is not a good "
                "conductor at this frequency; model it as a region",
                ("boundary_conditions",),
            )
            continue
        depth = skin_depth(omega, wall.conductivity, wall.permeability)
        if wall.thickness is not None and wall.thickness < THICK * depth:
            yield Finding(
                f"{wall.name}: the thickness, {wall.thickness:.4g} m, is less than {THICK:g} skin "
                f"depths ({depth:.4g} m each), so the wave crosses the wall; model it as a region",
                ("boundary_conditions",),
            )


def one_condition_rule(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a boundary with two conditions (:func:`port_rules` says it of a port)."""
    del space
    seen: dict[Identifier, str] = {}
    for index, condition in enumerate(setup.boundary_conditions):
        kind = str(condition.type)
        if kind == "port":
            continue
        for name in condition.boundaries:
            if name in seen:
                yield Finding(
                    f"{name} has two conditions, {seen[name]} and {kind}",
                    ("boundary_conditions", index),
                )
            seen.setdefault(name, kind)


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
    if excited is not None and currents_of(setup):
        yield Finding(
            f"the port {excited} has an incident_power and there is a current_density: the "
            "S-parameters would have the field of both; solve one at a time",
            ("sources",),
        )
    if excited is None and not currents_of(setup):
        yield Finding(
            "nothing makes a field: give an incident_power to a port, or a current_density"
        )


def setup_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a model that is not 3D and a source without any component."""
    if space is not Space.SOLID:
        yield Finding(f"electromagnetic waves need a 3d model, not {space.value} (ADR 0072)")
    for index, source in currents_of(setup):
        if not source.parameters.names:
            yield Finding(
                "current_density gives no component; give some of "
                f"{', '.join(f'{CURRENT_REAL}_{a}' for a in AXES)} or of the imaginary part, "
                f"{CURRENT_IMAG}_x, ...",
                ("sources", index),
            )


def layer_rules(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse a region that is a matched layer twice, or that has a current."""
    del space
    seen: set[Identifier] = set()
    layers = layers_of(setup)
    for index, source in enumerate(setup.sources):
        current = str(source.type) == "current_density"
        if not source.regions and (layers or not current):
            yield Finding(f"{source.type} needs its regions, or it is on all", ("sources", index))
        for region in source.regions:
            if current:
                if region in layers:
                    yield Finding(
                        f"region {region} has a current_density and is a matched layer, whose "
                        "fields are not physical: put the current in another region",
                        ("sources", index),
                    )
            elif region in seen:
                yield Finding(f"region {region} is a matched layer twice", ("sources", index))
            else:
                seen.add(region)


def step_rule(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a search for modes; :func:`property_rule` says which transient steps are refused."""
    del setup
    if not isinstance(step, Stationary | Transient):
        yield Finding(
            "electromagnetic waves are solved at one frequency, in a stationary step (ADR 0072)"
        )


def open_boundary_refusal(faces: Iterable[str], setup: PhysicsSetup) -> str:
    """Say which outer boundaries have no condition; the solver, with the mesh, says it too."""
    *others, last = [str(t.name) for t in setup.interface.boundary_condition_types]
    return (
        f"no boundary condition on {', '.join(faces)}: give {', '.join(others)} or {last} "
        "to every outer boundary, or it would be a magnetic conductor without the model saying so"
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
            open_boundary_refusal(bare, setup),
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


def names_followed(model: SimulationModel, setup: PhysicsSetup) -> dict[Identifier, set[str]]:
    """Return the names that the properties of :data:`FOLLOWING` read, by region.

    Only the regions where one of them reads something: a field, the time or another variable.
    """
    found: dict[Identifier, set[str]] = {}
    for name in FOLLOWING:
        for region, _, given in models_of(model, setup, name):
            if given is not None and (names := names_read(given)):
                found.setdefault(region, set()).update(names)
    return found


def property_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse what a property may not read."""
    del step
    fixed = [str(p.name) for p in MATERIAL_PROPERTIES if str(p.name) not in FOLLOWING]
    yield from space_only(model, setup, fixed)
    yield from held_ends(model, setup, FOLLOWING)
    solved = {
        str(v.name)
        for other in model.physics
        if other.label != setup.label
        for v in other.interface.variables
        if v.rank is FieldRank.SCALAR
    } - {str(v.name) for v in setup.interface.variables}
    layers = layers_of(setup)
    for name in FOLLOWING:
        for region, material, given in models_of(model, setup, name):
            reads = names_read(given) if given is not None else frozenset()
            if refused := sorted(reads - solved):
                yield Finding(
                    f"material {material.id}: {name} reads {', '.join(refused)}; a property of a "
                    "wave may read the coordinates and the scalar fields of other physics, such "
                    "as the temperature (ADR 0072)",
                    model.property_path(region, name),
                )
            elif reads and region in layers:
                yield Finding(
                    f"material {material.id}: {name} reads {', '.join(sorted(reads))} in region "
                    f"{region}, a matched layer, which is made for a constant medium (ADR 0072)",
                    model.property_path(region, name),
                )


def instants_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a transient step in which the wave would be the same at every instant."""
    if not isinstance(step, Transient):
        return
    read = set().union(*names_followed(model, setup).values())
    beside = {
        str(v.name)
        for other in model.physics
        if other.label != setup.label and (not step.physics or other.label in step.physics)
        for v in other.interface.variables
    }
    if read & beside:
        return
    place = next(
        (
            ("studies", str(study.name), "steps", number)
            for study in model.studies
            for number, one in enumerate(study.steps)
            if one is step
        ),
        (),
    )
    yield Finding(
        "no property of the wave reads a field that this transient step solves, so the wave "
        "would be the same at every instant; solve it before, in a stationary step (ADR 0072)",
        place,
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
    boundary_integrals=(Identifier("outgoing_power"), Identifier("wall_dissipated_power")),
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
    quasi_static=True,
    rules=(setup_rules, one_condition_rule, port_rules, wall_rules, layer_rules),
    step_rules=(step_rule,),
    model_rules=(open_boundary_rule, periodic_rule, property_rule, instants_rule),
    parameters=(FREQUENCY,),
    area="electromagnetics",
    synonyms=("microwave", "antenna", "radio frequency", "maxwell"),
)
"""The physics ``electromagnetic_waves``; ``degree`` is that of the Nédélec elements."""

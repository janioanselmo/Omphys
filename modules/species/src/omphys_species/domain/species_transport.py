r"""Declarative description of the transport of one diluted species.

Strong form, for the molar concentration :math:`c` in mol/m³, written as a
conservation law with the total molar flux
:math:`\mathbf{N} = -D \nabla c + \mathbf{u} c` in mol/(m²·s):

.. math::

    \frac{\partial c}{\partial t} + \nabla \cdot (-D \nabla c + \mathbf{u} c) + k c = R

with :math:`D` the diffusivity (m²/s, a material property), :math:`\mathbf{u}`
a given velocity (m/s, source ``advection``), :math:`k` a first-order rate
constant (1/s, source ``reaction``: the species is consumed at the rate
:math:`k c`) and :math:`R` a production rate (mol/(m³·s), source
``species_source``). For a divergence-free velocity the advective term is the
usual :math:`\mathbf{u} \cdot \nabla c`.

Nonlinear kinetics add a consumption :math:`r(c)` (mol/(m³·s)) to the left-hand
side: ``power_law_reaction``, :math:`r = k \, c_{ref} (c / c_{ref})^n` (order
:math:`n`, so :math:`k` is in 1/s whatever the order; with the default
:math:`c_{ref} = 1` mol/m³ it is the usual :math:`k_n` in SI units), and
``michaelis_menten``, :math:`r = V_{max} c / (K_M + c)`. Either may follow
Arrhenius' law, :math:`k(T) = k \exp(-E_a / R \, (1/T - 1/T_{ref}))` (and the
same for :math:`V_{max}`), with the temperature a constant, an expression, or
the field of a heat transfer physics (``temperature: {expression: temperature}``,
ADR 0018). Negative concentrations (a numerical undershoot) do not react.

``immobile_exchange`` holds part of the species at every point, with a finite capacity
(traps, sorption sites): :mod:`omphys_species.domain.immobile_exchange` (ADR 0061).

Boundary conditions: a fixed concentration (also on interfaces), an inward
normal molar flux :math:`-\mathbf{N} \cdot \mathbf{n} = N_0`, mass transfer to
a surrounding fluid :math:`-\mathbf{N} \cdot \mathbf{n} = k_m (c_\infty - c)`,
and ``outflow`` (:math:`-D \nabla c \cdot \mathbf{n} = 0`: the species leaves
with the flow). The fixed concentration may read the field of another physics (Sieverts'
law, :math:`c = K_s(T) \sqrt{p}`), and the molar flux that and the concentration itself
(recombination at a surface, :math:`N_0 = -K_r(T) c^2`, by Newton's method).
Boundaries without a condition are impermeable,
:math:`\mathbf{N} \cdot \mathbf{n} = 0` (which is :math:`-D \nabla c \cdot
\mathbf{n} = 0` where the velocity is tangent to the boundary); an outlet of
the flow needs ``outflow``.

The velocity components are named after the coordinates of the model's space
(``velocity_x``, ``velocity_y``, ``velocity_z``; ``velocity_r`` and
``velocity_z`` on ``2d_axisymmetric`` models); components not given are zero.
A component may read another physics' field, never the concentration it carries: the
velocity of a flow is read by component, ``{expression: velocity_x}`` (ADR 0063).
The advection source also stabilises the transport by the streamline-upwind
Petrov-Galerkin method (SUPG), on by default (``streamline_stabilization``
:data:`DEFAULT_STREAMLINE_STABILIZATION`, i.e. 1) for high cell Péclet numbers;
it fades where diffusion dominates. In a transient step with a velocity that
depends on time the default is off (0), and an explicit factor above 0 is
refused there (the stabilised mass would change in time).

Several species (ADR 0035): a model holds one setup of this physics per
species, each naming its concentration with ``field`` (e.g. ``c_a``, ``c_b``).
The production rate :math:`R` may read the concentrations of the other species
(and the species' own): a reaction A → B of rate :math:`k c_A` is a ``reaction``
of rate constant :math:`k` on A and a ``species_source`` of production
``k * c_a`` on B; the core orders and couples the solves (ADR 0018). A
production that reads the species' own concentration is solved by Newton's
method.

The weak form lives in ``omphys_species.infrastructure.fenicsx``. This module
is pure Python.

Between two regions where the species dissolves differently, ``partition`` breaks the
concentration along their interface (ADR 0070): the flux is continuous and the two sides
are at equilibrium, :math:`c_a = K c_b` with :math:`K` the partition coefficient (the ratio of
the solubilities, which may follow a computed temperature), or exchange at a finite rate,
:math:`N = k (c_a - K c_b)`.

A diffusivity of zero is taken where the step has a storage term and no region diffuses:
each point then keeps its own balance, :math:`\partial_t c = R - k c`, or the flow alone
carries the species. A stationary step refuses it (nothing would determine :math:`c`), and so
does a model that diffuses in other regions: :math:`c` is continuous, so it would enter the
still region by a row of cells and oscillate. What a species held in place beside a mobile
form of it needs is ``immobile_exchange``.

``varies_in`` states which parameters may be expressions or tables and what
they may depend on (ADR 0015): space and time. The velocity, the diffusivity and the
Arrhenius temperature may also
depend on solved fields: the material ``diffusivity`` may be tabulated in the
concentration (:math:`D(c)`, then the problem is nonlinear and solved by
Newton's method) or in a field of another physics (:math:`D(T)` read from a
heat transfer physics, ADR 0018), and the source ``diffusion`` gives it as an
expression or table in space, the concentration or another physics' field,
replacing the material value in its regions. A model chooses Lagrange elements of degree 1 or 2
(``discretization: {degree: 2}``, ADR 0017); each is verified by MMS.
"""

from __future__ import annotations

from collections.abc import Iterable

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    CarryingVelocity,
    FieldVariable,
    Finding,
    ParameterSpec,
    PhysicsInterface,
    PhysicsSetup,
    Placement,
    Severity,
    Source,
    SourceType,
    components_read,
    outside_the_data,
)
from omphys.domain.property_needs import follows_solution, transport_in_modes
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import EigenStep, Step, Transient
from omphys_species.domain.immobile_exchange import (
    IMMOBILE_EXCHANGE_SOURCE,
    immobile_exchange_rules,
)


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


DEFAULT_STREAMLINE_STABILIZATION = 1.0
"""SUPG factor when the advection source gives none (Jânio, 2026-12-09), dimensionless.

Off (0) instead in a transient step whose velocity depends on time.
"""

SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
SPACE_TIME_FIELD = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})
ARRHENIUS = ("activation_energy", "reference_temperature", "temperature")
"""Parameters of the Arrhenius factor of a nonlinear reaction: all three, or none."""
NONLINEAR_REACTIONS = ("power_law_reaction", "michaelis_menten")
SPACE_FIELD = frozenset({Dependence.SPACE, Dependence.FIELD})
VELOCITY_COMPONENTS = ("velocity_x", "velocity_y", "velocity_z", "velocity_r")
"""Names of the velocity components a model may give (those of its space's coordinates)."""

NO_DIFFUSION = (
    "leave those regions out of the physics (regions:), or hold the species in place there with "
    "an immobile_exchange source"
)
"""What to do where the model refuses a diffusivity of zero."""

PARTITION = "partition"
"""Name of the condition that breaks the concentration between two regions (ADR 0070)."""

HIGH_DEGREE = "a uniform concentration is kept only to the discretisation error"
"""What a degree too high for the flow that carries the field costs (ADR 0063)."""


def _velocity(name: str) -> ParameterSpec:
    axis = name.removeprefix("velocity_")
    return _spec(
        name,
        "m/s",
        f"Velocity component along {axis}; zero when not given. May read another "
        "physics' field, such as the velocity of a flow, not the concentration.",
        required=False,
        varies_in=SPACE_TIME_FIELD,
    )


def _arrhenius() -> tuple[ParameterSpec, ...]:
    return (
        _spec(
            "activation_energy",
            "J/mol",
            "Activation energy E_a of Arrhenius' law; without it the rate does not "
            "depend on the temperature.",
            required=False,
            minimum=Quantity.of(0, "J/mol"),
        ),
        _spec(
            "reference_temperature",
            "K",
            "Temperature at which the rate constant is given.",
            required=False,
            minimum=Quantity.of(0, "K"),
            exclusive_minimum=True,
        ),
        _spec(
            "temperature",
            "K",
            "Temperature of the reaction: a constant, an expression, or the field of a "
            "heat transfer physics ({expression: temperature}).",
            required=False,
            varies_in=SPACE_TIME_FIELD,
        ),
    )


def _arrhenius_complete(setup: PhysicsSetup, space: Space) -> Iterable[Finding]:
    """Report a nonlinear reaction with some, but not all, of the Arrhenius parameters."""
    for index, source in enumerate(setup.sources):
        if str(source.type) not in NONLINEAR_REACTIONS:
            continue
        given = [name for name in ARRHENIUS if name in source.parameters]
        if given and len(given) < len(ARRHENIUS):
            missing = [name for name in ARRHENIUS if name not in given]
            yield Finding(
                f"source {source.type}: Arrhenius' law needs {', '.join(ARRHENIUS)}; "
                f"missing {', '.join(missing)}",
                ("sources", index),
            )


def _velocity_of_others(setup: PhysicsSetup, space: Space) -> Iterable[Finding]:
    """Refuse an advection velocity that reads the concentration it carries (ADR 0063)."""
    own = {str(variable.name) for variable in setup.interface.variables}
    for index, source in enumerate(setup.sources):
        if str(source.type) != "advection":
            continue
        for name in map(str, source.parameters.names):
            value = source.parameters.value(name)
            if isinstance(value, Expression) and own & set(value.fields):
                yield Finding(
                    f"advection: {name} may not depend on the concentration it carries",
                    ("sources", index, name),
                )


def _advection_components(setup: PhysicsSetup, space: Space) -> Iterable[Finding]:
    """Check the advection: at most one, with velocities along the coordinates of the space."""
    indices = [i for i, s in enumerate(setup.sources) if str(s.type) == "advection"]
    if len(indices) > 1:
        yield Finding(f"at most one advection source, got {len(indices)}", ("sources",))
    allowed = [f"velocity_{name}" for name in space.coordinates]
    for index in indices:
        for name in map(str, setup.sources[index].parameters.names):
            if name.startswith("velocity_") and name not in allowed:
                yield Finding(
                    f"advection: {name} is not a coordinate of the {space.value} space; "
                    f"velocity components: {', '.join(allowed)}",
                    ("sources", index, name),
                )


def stabilised_storage(setup: PhysicsSetup, step: Step) -> Iterable[Finding]:
    """Refuse SUPG asked for with a velocity that depends on time, in a transient step (ADR 0040).

    The model calls it (``step_rules``), and the solver too.
    """
    if not isinstance(step, Transient):
        return
    for index, source in enumerate(setup.sources):
        p = source.parameters
        if str(source.type) != "advection" or "streamline_stabilization" not in p:
            continue
        given = p.value("streamline_stabilization")
        velocity = [p.value(n) for n in map(str, p.names) if n.startswith("velocity_")]
        timed = any(
            isinstance(v, Expression) and Dependence.TIME in v.depends_on() for v in velocity
        )
        if timed and isinstance(given, Quantity) and given.si_value > 0:
            yield Finding(
                "SUPG (streamline_stabilization) in a transient step needs a velocity that does "
                "not depend on time",
                ("sources", index, "streamline_stabilization"),
            )


def eigen_needs(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterable[Finding]:
    """Refuse what makes the transport nonlinear, in an eigenvalue step (ADR 0028).

    A diffusivity, a production or a flux that depends on the concentration, and the
    nonlinear reactions. The model calls it (``model_rules``), and the solver too.
    """
    if not isinstance(step, EigenStep):
        return
    label = str(setup.label)
    own = {str(variable.name) for variable in setup.interface.variables}
    found: list[tuple[str, tuple[str | int, ...]]] = []
    if region := follows_solution(model, setup, "diffusivity"):
        path = model.property_path(region, "diffusivity")
        found.append(("diffusivity that depends on the solution or on time", path))
    items: list[tuple[str, int, Source | BoundaryCondition]] = [
        *(("sources", i, source) for i, source in enumerate(setup.sources)),
        *(("boundary_conditions", i, bc) for i, bc in enumerate(setup.boundary_conditions)),
    ]
    for key, index, item in items:
        here = ("physics", label, key, index)
        if str(item.type) in NONLINEAR_REACTIONS:
            found.append((str(item.type), here))
        elif str(item.type) in ("diffusion", "species_source", "molar_flux") and any(
            isinstance(value := item.parameters.value(name), Expression)
            and own & set(value.fields)
            for name in item.parameters.names
        ):
            found.append((f"{item.type} that depends on the concentration", here))
    for what, where in found:
        yield Finding(
            f"it has nonlinear terms ({what}); eigenvalue steps linearised around the previous "
            "step's solution come later (ADR 0028, section 5)",
            where,
        )


def advected_modes(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterable[Finding]:
    """Refuse a velocity that depends on time in an eigenvalue step."""
    return transport_in_modes(setup, step)


def _partly_read(setup: PhysicsSetup, space: Space) -> Iterable[Finding]:
    """Warn when the advection reads some components of a vector field and leaves others out."""
    for index, source in enumerate(setup.sources):
        if str(source.type) != "advection":
            continue
        given = {c: f"velocity_{c}" for c in space.coordinates}
        given = {c: name for c, name in given.items() if name in source.parameters}
        read = components_read(
            {c: source.parameters.value(name) for c, name in given.items()}, setup.other_fields
        )
        missing = [c for c in space.coordinates if c not in given]
        if read is None or not missing:
            continue
        field = read[0].name
        yield Finding(
            f"advection reads {field} along {', '.join(read[1])} only: "
            f"{', '.join(f'velocity_{c}' for c in missing)} not given, taken as zero; "
            f"give {', '.join(f'velocity_{c}: {{expression: {field}_{c}}}' for c in missing)}, "
            "or 0 m/s if that is meant",
            ("sources", index),
            Severity.WARNING,
        )


def _fixed_by_others(setup: PhysicsSetup, space: Space) -> Iterable[Finding]:
    """Refuse a fixed concentration that reads anything but the fields of other physics."""
    own = {str(variable.name) for variable in setup.interface.variables}
    others = {str(variable.name) for variable in setup.other_fields}
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) != "concentration":
            continue
        value = condition.parameters.value("concentration")
        if not isinstance(value, Expression):
            continue
        for name in sorted(set(value.fields) - others):
            what = "the concentration it fixes" if name in own else f"{name}, which is not a field"
            yield Finding(
                f"boundary condition concentration: the value may not read {what}; it may vary "
                "in space and time and read the fields of other physics"
                + (" (a flux that depends on it is molar_flux)" if name in own else ""),
                ("boundary_conditions", index, "concentration"),
            )


def fixed_by_one_value(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterable[Finding]:
    """Refuse a fixed concentration that reads a global or a state variable.

    The solver gives the value of an essential condition the fields of the other physics
    only (ADR 0018). The model calls it (``model_rules``).
    """
    kinds = {str(s.name): "a state variable" for s in model.state_variables}
    kinds |= {str(g.name): "a global variable" for g in model.global_variables}
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) != "concentration":
            continue
        value = condition.parameters.value("concentration")
        if not isinstance(value, Expression):
            continue
        for name in sorted(kinds.keys() & set(value.fields)):
            yield Finding(
                f"boundary condition concentration: the value may not read {name}, "
                f"{kinds[name]}; it may vary in space and time and read the fields of other "
                "physics",
                ("physics", str(setup.label), "boundary_conditions", index, "concentration"),
            )


def _partition_without_exchange(setup: PhysicsSetup, space: Space) -> Iterable[Finding]:
    """Refuse an immobile form with a broken concentration (state variables, ADR 0042)."""
    if not setup.source_states():
        return
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) == PARTITION:
            yield Finding(
                "boundary condition partition: not available with an immobile_exchange source in "
                "the same physics yet (ADR 0070)",
                ("boundary_conditions", index),
            )


SPECIES_TRANSPORT = PhysicsInterface(
    name=Identifier("species_transport"),
    boundary_flows=(Identifier("molar_flow"),),
    adaptive_mesh=True,
    adaptive_transient=True,
    description="Transport of a diluted species by diffusion, advection and reaction.",
    variables=(
        FieldVariable(
            Identifier("concentration"),
            "mol/m**3",
            description="Molar concentration.",
            initial_varies_in=frozenset({Dependence.SPACE}),
        ),
    ),
    boundary_condition_types=(
        BoundaryConditionType(
            Identifier("concentration"),
            BoundaryConditionKind.DIRICHLET,
            (
                _spec(
                    "concentration",
                    "mol/m**3",
                    "Prescribed concentration; may read the field of another physics, e.g. "
                    "a solubility K_s(temperature).",
                    varies_in=SPACE_TIME_FIELD,
                ),
            ),
            description="Fixed concentration, on outer boundaries or interfaces.",
            placement=Placement.ANY,
            synonyms=("prescribed", "dissolved"),
            symbol="concentration",
        ),
        BoundaryConditionType(
            Identifier("molar_flux"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "molar_flux",
                    "mol/(m**2*s)",
                    "Inward total normal molar flux; negative leaves the body. May read the "
                    "concentration itself (recombination, -K_r c^2; then Newton's method) and "
                    "the fields of other physics.",
                    varies_in=SPACE_TIME_FIELD,
                ),
            ),
            description=(
                "Prescribed total molar flux through the boundary, -N . n. "
                "Boundaries without a condition are impermeable."
            ),
            placement=Placement.OUTER,
            synonyms=("permeation", "release", "impermeable"),
        ),
        BoundaryConditionType(
            Identifier("mass_transfer"),
            BoundaryConditionKind.ROBIN,
            (
                _spec(
                    "mass_transfer_coefficient",
                    "m/s",
                    "Mass transfer coefficient k_m.",
                    minimum=Quantity.of(0, "m/s"),
                    varies_in=SPACE_TIME,
                ),
                _spec(
                    "external_concentration",
                    "mol/m**3",
                    "Concentration in the surrounding fluid.",
                    varies_in=SPACE_TIME,
                ),
            ),
            description="Mass transfer to a surrounding fluid: -N . n = k_m (c_ext - c).",
            placement=Placement.OUTER,
            synonyms=("convection", "evaporation"),
        ),
        BoundaryConditionType(
            Identifier("outflow"),
            BoundaryConditionKind.ROBIN,
            (),
            description=(
                "Outlet of the flow: no diffusive flux, -D grad(c) . n = 0, so the species "
                "leaves with the velocity (N . n = c u . n)."
            ),
            placement=Placement.OUTER,
            synonyms=("outlet", "exit"),
            symbol="flux",
        ),
        BoundaryConditionType(
            Identifier(PARTITION),
            BoundaryConditionKind.CONTACT,
            (
                _spec(
                    "partition_coefficient",
                    "",
                    "Partition coefficient K (> 0): c_first / c_second at equilibrium, the ratio "
                    "of the solubilities; may read the field of another physics (temperature).",
                    minimum=Quantity.dimensionless(0),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME_FIELD,
                ),
                _spec(
                    "transfer_coefficient",
                    "m/s",
                    "Transfer coefficient k (> 0) of the interface, on the concentration of the "
                    "first region; without it the two sides are at equilibrium.",
                    required=False,
                    minimum=Quantity.of(0, "m/s"),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME_FIELD,
                ),
            ),
            description=(
                "Two regions where the species dissolves differently: the molar flux is "
                "continuous and c_first = K c_second, or the flux is k (c_first - K c_second); "
                "the concentration jumps."
            ),
            placement=Placement.INTERFACE,
            title="Solubility jump",
            synonyms=("partition coefficient", "membrane"),
        ),
    ),
    source_types=(
        SourceType(
            Identifier("advection"),
            (
                *(_velocity(name) for name in VELOCITY_COMPONENTS),
                _spec(
                    "streamline_stabilization",
                    "",
                    (
                        "Factor on the SUPG parameter: 0 switches it off, 1 is optimal and "
                        "the default (0 by default in a transient step with a velocity "
                        "that depends on time)."
                    ),
                    required=False,
                    minimum=Quantity.dimensionless(0),
                    maximum=Quantity.dimensionless(2),
                ),
            ),
            description=(
                "Transport by a given velocity u (at most one per physics), stabilised by "
                "SUPG by default."
            ),
            carrier=CarryingVelocity("velocity", HIGH_DEGREE),
            title="Advection by a given velocity",
            synonyms=("flow", "convection"),
        ),
        SourceType(
            Identifier("reaction"),
            (
                _spec(
                    "rate_constant",
                    "1/s",
                    "First-order rate constant k: the species is consumed at k c.",
                    minimum=Quantity.of(0, "1/s"),
                    varies_in=SPACE_TIME,
                ),
            ),
            description="First-order consumption k c (decay, a first-order reaction).",
            title="First-order reaction",
            synonyms=("decay", "consumption", "degradation"),
        ),
        SourceType(
            Identifier("power_law_reaction"),
            (
                _spec(
                    "rate_constant",
                    "1/s",
                    "Rate constant k: the species is consumed at k c_ref (c/c_ref)^n.",
                    minimum=Quantity.of(0, "1/s"),
                    varies_in=SPACE_TIME,
                ),
                _spec(
                    "order",
                    "",
                    "Reaction order n (orders below 1 have an infinite slope at c = 0).",
                    minimum=Quantity.dimensionless(0),
                ),
                _spec(
                    "reference_concentration",
                    "mol/m**3",
                    "Reference concentration c_ref; 1 mol/m^3 when not given, so that k is "
                    "the usual k_n in SI units.",
                    required=False,
                    minimum=Quantity.of(0, "mol/m**3"),
                    exclusive_minimum=True,
                ),
                *_arrhenius(),
            ),
            description=(
                "Consumption of order n, k c_ref (c/c_ref)^n, optionally with Arrhenius' law "
                "(nonlinear: Newton's method)."
            ),
            title="Power-law reaction",
            synonyms=("kinetics",),
        ),
        SourceType(
            Identifier("michaelis_menten"),
            (
                _spec(
                    "maximum_rate",
                    "mol/(m**3*s)",
                    "Maximum rate V_max of the consumption V_max c / (K_M + c).",
                    minimum=Quantity.of(0, "mol/(m**3*s)"),
                    varies_in=SPACE_TIME,
                ),
                _spec(
                    "michaelis_constant",
                    "mol/m**3",
                    "Michaelis constant K_M (> 0): the concentration at half the maximum rate.",
                    minimum=Quantity.of(0, "mol/m**3"),
                    exclusive_minimum=True,
                ),
                *_arrhenius(),
            ),
            description=(
                "Saturating consumption V_max c / (K_M + c) (enzyme kinetics), optionally with "
                "Arrhenius' law (nonlinear: Newton's method)."
            ),
            title="Michaelis-Menten reaction",
            synonyms=("enzyme", "uptake", "kinetics"),
        ),
        SourceType(
            Identifier("diffusion"),
            (
                _spec(
                    "diffusivity",
                    "m**2/s",
                    "Diffusivity D (0 only in a transient step): an expression or table in "
                    "space, the concentration or a field of another physics (e.g. temperature).",
                    minimum=Quantity.of(0, "m**2/s"),
                    zero_needs_storage=NO_DIFFUSION,
                    varies_in=SPACE_FIELD,
                ),
            ),
            description=(
                "Diffusivity given by the model, replacing the material's in the source's "
                "regions: D(x), D(c) (nonlinear, Newton's method) or D(T)."
            ),
            title="Diffusivity by region",
            synonyms=("diffusion coefficient",),
        ),
        SourceType(
            Identifier("species_source"),
            (
                _spec(
                    "production_rate",
                    "mol/(m**3*s)",
                    "Moles produced per unit volume and time; negative consumes. May read "
                    "the concentrations of other species (a reaction A -> B: k * c_a) or of "
                    "this one (then Newton's method).",
                    varies_in=SPACE_TIME_FIELD,
                ),
            ),
            description=(
                "Volumetric production R, which may read the fields of the other physics "
                "(other species: reactions between species)."
            ),
            synonyms=("production", "release"),
        ),
        IMMOBILE_EXCHANGE_SOURCE,
    ),
    renamable_field=True,
    material_properties=(
        _spec(
            "diffusivity",
            "m**2/s",
            "Diffusivity D of the species in the medium (0 only in a transient step); "
            "constant, or tabulated in the concentration or in a field of another physics "
            "(e.g. temperature); may be a tensor (ADR 0048).",
            minimum=Quantity.of(0, "m**2/s"),
            zero_needs_storage=NO_DIFFUSION,
            tensor=True,
        ),
    ),
    degrees=(1, 2),
    level_advice="a concentration or a mass transfer",
    result_rules=(
        outside_the_data(
            {"concentration": "concentration", "mass_transfer": "external_concentration"},
            neutral=("outflow",),
        ),
    ),
    rules=(
        _arrhenius_complete,
        _velocity_of_others,
        _advection_components,
        _partly_read,
        _fixed_by_others,
        _partition_without_exchange,
        immobile_exchange_rules,
    ),
    step_rules=(stabilised_storage,),
    model_rules=(eigen_needs, advected_modes, fixed_by_one_value),
    area="chemistry",
    synonyms=("concentration", "diffusion", "solute"),
)

r"""Declarative description of the electrostatics physics (ADR 0049, RF-14).

Strong form, for the electric potential :math:`V` in V in perfect dielectrics,
with the electric field :math:`\mathbf{E} = -\nabla V` (V/m) and the electric
displacement :math:`\mathbf{D} = \varepsilon_0 \varepsilon_r \mathbf{E}` (C/m²):

.. math::

    \nabla \cdot \mathbf{D} = -\nabla \cdot (\varepsilon_0 \varepsilon_r \nabla V) = \rho_v

with :math:`\varepsilon_0` = 8.8541878188e-12 F/m, the relative permittivity
:math:`\varepsilon_r` (dimensionless, required) of every material and a space
charge density :math:`\rho_v` (C/m³).

Conditions: a fixed potential (an electrode) or ground (0 V); ``zero_charge``,
:math:`\mathbf{n} \cdot \mathbf{D} = 0`, the natural condition of boundaries
without one; ``surface_charge_density`` :math:`\rho_s` (C/m²), on outer
boundaries :math:`-\mathbf{n} \cdot \mathbf{D} = \rho_s` and on interfaces the
jump :math:`\mathbf{n}_1 \cdot (\mathbf{D}_2 - \mathbf{D}_1) = \rho_s` (the
potential stays continuous); ``floating_potential``, a conductor at an unknown
constant potential whose boundaries carry the total charge :math:`Q` (C, zero by
default), solved by superposition (ADR 0049, decision 4);
``thin_dielectric_layer``, an unmeshed layer of thickness :math:`d` and relative
permittivity :math:`\varepsilon_l` on an interface: the potential jumps and
:math:`D_n = \varepsilon_0 \varepsilon_l (V_{first} - V_{second}) / d`, continuous.

Capacitance matrix (ADR 0049, decision 5 and addendum): the conditions with a
fixed or floating potential take an optional ``terminal`` name; the boundaries
of the conditions that share a name form one terminal. When a setup names at
least one terminal, the formulation also reports the Maxwell capacitance matrix
of its terminals, :math:`C_{ij}` the charge on terminal :math:`i` with terminal
:math:`j` at 1 V and the others at 0 V (no charges; fixed potentials not named
as terminals at 0 V, floating conductors not named left floating and uncharged).

Forces (ADR 0049): on the conductors with the option ``maxwell_force``, and on each
dielectric body, a group of regions that the setup names under ``bodies``.

The physics has no time derivative (``quasi_static``): a transient step solves
it at each instant with the data of that instant. Floating conductors are solved
in stationary steps only, and with a permittivity that does not read the
potential (the problem must be linear). The usual region set holds the
dielectrics only (ADR 0025): conductors are left out, and their surfaces are
boundaries with a potential or a floating condition.

Electrostatics is the limit of electroquasistatics (``electric_currents`` with
``formulation: electroquasistatic``, ADR 0044) without conduction: in a medium
with any conductivity the steady state is the conduction solution, and
electrostatics gives the instantaneous (capacitive) division of a voltage step.

The weak form lives in ``omphys_electric.infrastructure.fenicsx``. This module
is pure Python.
"""

from __future__ import annotations

from collections.abc import Iterator

from omphys.domain.expressions import Dependence, Expression
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    Finding,
    ParameterKind,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    PhysicsSetup,
    Placement,
    SourceType,
)
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary, Step

FLOATING = "floating_potential"
FIXED = ("electric_potential", "ground")
"""Conditions that hold the potential at a given value."""
LAYER = "thin_dielectric_layer"
TERMINAL = "terminal"
"""Optional name of the terminal a fixed or floating potential belongs to (capacitance)."""


MAXWELL_FORCE = PhysicsOption(
    Identifier("maxwell_force"),
    ("none", "conductors"),
    "none",
    description=(
        "conductors: report the electrostatic force on every outer boundary with a fixed or "
        "floating potential (maxwell_force_x, _y, _z); needs a permittivity continuous in "
        "each region that does not read the potential. none: not computed."
    ),
)
"""The ``maxwell_force`` option of ``electrostatics`` (ADR 0049, decision 5)."""


def reports_forces(setup: PhysicsSetup) -> bool:
    """Whether the setup asks for the force on the conductors."""
    return setup.option("maxwell_force") == "conductors"


def _spec(name: str, unit: str, description: str, **kw: object) -> ParameterSpec:
    return ParameterSpec(Identifier(name), unit, description=description, **kw)  # type: ignore[arg-type]


SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
SPACE_TIME_FIELD = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})


def _terminal_spec() -> ParameterSpec:
    return ParameterSpec(
        Identifier(TERMINAL),
        "",
        required=False,
        description=(
            "Terminal of the capacitance matrix these boundaries belong to; conditions "
            "with the same name form one terminal. Omitted: not a terminal."
        ),
        kind=ParameterKind.IDENTIFIER,
    )


def terminal_of(condition: BoundaryCondition) -> str | None:
    """Terminal named by a condition, or ``None``."""
    if TERMINAL not in {str(n) for n in condition.parameters.names}:
        return None
    return str(condition.parameters.identifier(TERMINAL))


def terminals(setup: PhysicsSetup) -> tuple[tuple[str, tuple[Identifier, ...]], ...]:
    """Return the terminals of a setup, in the order they first appear, with their boundaries.

    The boundaries of every condition that names the same terminal are gathered
    (without repeats). Empty when no condition names a terminal: then no
    capacitance matrix is computed.
    """
    found: dict[str, list[Identifier]] = {}
    for condition in setup.boundary_conditions:
        if (name := terminal_of(condition)) is not None:
            boundaries = found.setdefault(name, [])
            boundaries.extend(b for b in condition.boundaries if b not in boundaries)
    return tuple((name, tuple(boundaries)) for name, boundaries in found.items())


def floating_conductors(setup: PhysicsSetup) -> int:
    """Count the floating conductors of a setup (one per ``floating_potential`` condition)."""
    return sum(1 for c in setup.boundary_conditions if str(c.type) == FLOATING)


def provisional_reads(model: SimulationModel, setup: PhysicsSetup, step: Step) -> list[Finding]:
    """Refuse a superposition that reads a field solved together with it (ADR 0018, ADR 0049).

    The floating conductors and the capacitance matrix are solved while the forms are built,
    when the fields of the physics solved together have no values yet. The matrix reads the
    permittivity only; a floating conductor also the space charge. The other values may not
    read a field. The model calls it (``model_rules``), and the solver too.
    """
    floating = bool(floating_conductors(setup))
    if not floating and not terminals(setup):
        return []
    study = next(s for s in model.studies if step in s.steps)
    clusters = model.solve_order(step, model.solve_plan(study, step))
    together = {
        label
        for cluster in clusters
        if any(setup.label in group for group in cluster)
        for group in cluster
        for label in group
    } - {setup.label}
    what = "a floating_potential" if floating else "a terminal (capacitance matrix)"
    found = []
    for need in model.field_needs():
        solver = next((s for s in model.solvers_of(need.field) if s in together), None)
        if need.physics != setup.label or solver is None:
            continue
        if not floating and need.path[0] == "physics":
            continue  # the charges are not in the capacitance matrix
        found.append(
            Finding(
                f"{what} is solved before the fields of its own step, and {need.via} reads "
                f"{need.field}, which {solver} solves in the same step (ADR 0049); solve "
                f"{solver} in an earlier step of the study",
                need.path,
            )
        )
    return found


def _floating_needs_a_reference(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Refuse floating conductors without a fixed potential elsewhere (V_f is undefined)."""
    if not floating_conductors(setup):
        return
    if not any(str(c.type) in FIXED for c in setup.boundary_conditions):
        yield Finding(
            "a floating_potential needs an electric_potential or a ground condition on another "
            "boundary: without one the potential of the floating conductor is undefined",
            ("boundary_conditions",),
        )


def _floating_in_stationary_steps(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Floating conductors are solved in stationary steps only (ADR 0049, v1)."""
    if isinstance(step, Stationary):
        return
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) == FLOATING:
            yield Finding(
                "floating_potential is solved in stationary steps only (ADR 0049); "
                "use one stationary step per instant",
                ("boundary_conditions", index, "type"),
            )


def _matrix_of_a_changing_layer(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse the capacitance matrix, computed once per step, of a layer that changes in it."""
    if isinstance(step, Stationary) or not terminals(setup):
        return
    for index, condition in enumerate(setup.boundary_conditions):
        if str(condition.type) != LAYER:
            continue
        for name, value in condition.parameters.items:
            if isinstance(value, Expression) and Dependence.TIME in value.depends_on():
                yield Finding(
                    f"the capacitance matrix (terminal) is computed once per step, and the {name} "
                    f"of this {LAYER} varies in time (ADR 0049); use one stationary step per "
                    "instant",
                    ("boundary_conditions", index, str(name)),
                )


ELECTROSTATICS = PhysicsInterface(
    name=Identifier("electrostatics"),
    adaptive_mesh=True,
    description=(
        "Electrostatics in perfect dielectrics: potential from fixed charges and electrodes, "
        "floating conductors, charge, field, displacement and energy."
    ),
    variables=(FieldVariable(Identifier("electric_potential"), "V", description="Potential."),),
    boundary_condition_types=(
        BoundaryConditionType(
            Identifier("electric_potential"),
            BoundaryConditionKind.DIRICHLET,
            (
                _spec(
                    "electric_potential",
                    "V",
                    "Prescribed electric potential.",
                    varies_in=SPACE_TIME,
                ),
                _terminal_spec(),
            ),
            description="Fixed potential (an electrode), on outer boundaries or interfaces.",
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            Identifier("ground"),
            BoundaryConditionKind.DIRICHLET,
            (_terminal_spec(),),
            description="Zero potential (V = 0), on outer boundaries or interfaces.",
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            Identifier("zero_charge"),
            BoundaryConditionKind.NEUMANN,
            (),
            description=(
                "No surface charge, n . D = 0: the condition of every boundary without one "
                "(the explicit type only documents it)."
            ),
            placement=Placement.OUTER,
        ),
        BoundaryConditionType(
            Identifier("surface_charge_density"),
            BoundaryConditionKind.NEUMANN,
            (
                _spec(
                    "surface_charge_density",
                    "C/m**2",
                    "Surface charge density rho_s on the boundary or interface.",
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Charge per unit area: on an outer boundary -n . D = rho_s; on an interface "
                "the jump of the normal displacement, n1 . (D2 - D1) = rho_s."
            ),
            placement=Placement.ANY,
        ),
        BoundaryConditionType(
            Identifier(FLOATING),
            BoundaryConditionKind.DIRICHLET,
            (
                _spec(
                    "charge",
                    "C",
                    "Total charge Q of the floating conductor (C; C/m per unit depth in plane "
                    "2D, C/m^2 per unit area in 1D).",
                    required=False,
                    default=Quantity.of(0, "C"),
                ),
                _terminal_spec(),
            ),
            description=(
                "The boundaries given form one conductor at an unknown constant potential "
                "carrying the total charge Q (0 by default); solved by superposition."
            ),
            placement=Placement.OUTER,
        ),
        BoundaryConditionType(
            Identifier(LAYER),
            BoundaryConditionKind.CONTACT,
            (
                _spec(
                    "thickness",
                    "m",
                    "Thickness d of the layer (> 0); the layer is not meshed.",
                    minimum=Quantity.of(0, "m"),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME,
                ),
                _spec(
                    "relative_permittivity",
                    "",
                    "Relative permittivity eps_l of the layer (> 0, dimensionless).",
                    minimum=Quantity.of(0, ""),
                    exclusive_minimum=True,
                    varies_in=SPACE_TIME,
                ),
            ),
            description=(
                "Thin dielectric layer between two regions (an oxide, a coating, an air gap): "
                "D_n = eps_0 eps_l (V_first - V_second)/d is continuous; the potential jumps."
            ),
            placement=Placement.INTERFACE,
        ),
    ),
    source_types=(
        SourceType(
            Identifier("space_charge_density"),
            (
                _spec(
                    "space_charge_density",
                    "C/m**3",
                    "Space charge density rho_v (charge per unit volume).",
                    varies_in=SPACE_TIME_FIELD,
                ),
            ),
            description="Volumetric charge rho_v, e.g. fixed ions or a manufactured source.",
        ),
    ),
    material_properties=(
        _spec(
            "relative_permittivity",
            "",
            "Relative permittivity eps_r (> 0, dimensionless); the permittivity is "
            "eps_0 eps_r with eps_0 = 8.8541878188e-12 F/m; may be a tensor (ADR 0048).",
            minimum=Quantity.of(0, ""),
            exclusive_minimum=True,
            tensor=True,
        ),
    ),
    renamable_field=True,
    degrees=(1, 2, 3),
    quasi_static=True,
    options=(MAXWELL_FORCE,),
    bodies=(
        "The electrostatic force on each dielectric body, just outside its surface "
        "(maxwell_force_x, _y, _z)."
    ),
    rules=(_floating_needs_a_reference,),
    step_rules=(_floating_in_stationary_steps, _matrix_of_a_changing_layer),
    model_rules=(provisional_reads,),
)

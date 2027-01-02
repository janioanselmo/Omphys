"""The ``SimulationModel`` aggregate root.

It gathers the geometry, the material assignments, the physics setups and the
studies of one simulation, and is only valid when every cross-reference holds.
Each part validates itself on construction; this module checks how the parts
fit together and reports every problem at once (RNF-11).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Container, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum

from omphys.domain.cosimulation import CoSimulation, co_simulation_problems
from omphys.domain.coupling import (
    CouplingInterface,
    CouplingRole,
    CouplingSetup,
    coupled_groups,
)
from omphys.domain.expressions import (
    CONSTANTS,
    COORDINATES,
    TABLE_TIME,
    TIME,
    Dependence,
    Expression,
    ExpressionError,
    Scope,
    check,
    fields_in_effect,
    vector_use,
)
from omphys.domain.geometry import Geometry, MeshSpec, Space
from omphys.domain.material_temperature import (
    HeldProperty,
    held_findings,
    hold_materials,
)
from omphys.domain.materials import (
    PLANE_ORIENTATIONS,
    SPACE_ORIENTATIONS,
    ConstantModel,
    ExpressionModel,
    Extrapolation,
    Material,
    PrincipalModel,
    Property,
    ScalarModel,
    TabulatedModel,
    TensorModel,
    scalar_parts,
)
from omphys.domain.physics import (
    RESERVED_FIELD_NAMES,
    BoundaryCondition,
    BoundaryConditionKind,
    Event,
    FieldRank,
    FieldVariable,
    Finding,
    GlobalVariable,
    ParameterSpec,
    PeriodicConstraint,
    PhysicsInterface,
    PhysicsSetup,
    PlacedSpecification,
    Placement,
    Rotation,
    Severity,
    StateCoupling,
    StateVariableSpec,
    ValuedSpecification,
    components_read,
    divergence_text,
    vector_components,
)
from omphys.domain.physics.state import unknown_until_solved
from omphys.domain.property_needs import held_ends, models_of, open_table_refusal
from omphys.domain.results import (
    BoundaryIntegral,
    IntegralOperation,
    OutputSettings,
    PointProbe,
    Probe,
    RegionIntegral,
)
from omphys.domain.shared import (
    Dimension,
    DomainError,
    Identifier,
    InvariantViolationError,
    Quantity,
    UnknownEntityError,
    si_symbol,
)
from omphys.domain.study import (
    SEVERAL_FIELDS_SCHEMES,
    Buckling,
    CouplingSettings,
    CouplingStrategy,
    Eigenfrequency,
    EigenStep,
    Eigenvalue,
    FieldSplitSettings,
    FieldSplitType,
    LinearSolver,
    Prestress,
    Stationary,
    Step,
    Study,
    TimeScheme,
    Transient,
)
from omphys.domain.time_data import time_findings

TIME_ERROR_NOTE = (
    "in a transient step the target is the error of the mesh, integrated over the time; the error "
    "of the time steps is not estimated: compare with a run with a shorter step, or a smaller "
    "tolerance"
)
"""What ``mesh.adaptive`` does not control in a transient step (ADR 0071)."""

AXIS_ENDINGS = ("_x", "_y", "_z", "_r")
"""Endings of the components of a vector that a physics reports on its boundaries."""

MANY_STEPS = 10_000_000
"""Instants of a transient step above which the validation warns: a step in the wrong unit."""

ProblemPath = tuple[str | int, ...]
"""Where a problem is in the model, as keys and indices, e.g. ``("physics", "heat")``.

The keys follow the model file layout (``materials``, ``physics``,
``studies``...), so a reader can turn them into a line number.
"""


class ModelValidationError(InvariantViolationError):
    """Raised when the parts of a model do not fit together.

    Parameters
    ----------
    problems : iterable of str or (str, ProblemPath)
        Every problem found, one sentence each, optionally with its path.

    Attributes
    ----------
    problems : tuple of str
        Every problem found, one sentence each.
    paths : tuple of ProblemPath
        Where each problem is (same order; empty when not known).
    """

    def __init__(self, problems: Iterable[str | tuple[str, ProblemPath]]) -> None:
        pairs = [(p, ()) if isinstance(p, str) else p for p in problems]
        self.problems = tuple(message for message, _ in pairs)
        self.paths: tuple[ProblemPath, ...] = tuple(path for _, path in pairs)
        lines = "\n".join(f"- {problem}" for problem in self.problems)
        super().__init__(f"the model has {len(self.problems)} problem(s):\n{lines}")


Located = tuple[str, ProblemPath]
"""A problem message and where it is."""


class FaceRole(Enum):
    """What a named boundary is for one physics (ADR 0025, section 2).

    Attributes
    ----------
    OUTER
        An outer boundary of the model. For a physics on part of the regions,
        whether it touches them is known only after meshing (checked then).
    INTERNAL
        An interface with both sides in the physics' regions: an internal face
        of the physics (ADR 0020).
    ONE_SIDED
        An interface with exactly one side in the physics' regions: an outer
        face *for the physics*, with the normal out of its regions.
    OUTSIDE
        An interface with no side in the physics' regions.
    """

    OUTER = "outer"
    INTERNAL = "internal"
    ONE_SIDED = "one_sided"
    OUTSIDE = "outside"

    @property
    def is_outer(self) -> bool:
        """Whether conditions meant for outer boundaries go here (``OUTER`` or ``ONE_SIDED``)."""
        return self in (FaceRole.OUTER, FaceRole.ONE_SIDED)


def _repeated(items: Iterable[object]) -> list[str]:
    return sorted(str(item) for item, count in Counter(items).items() if count > 1)


def _listing(names: Iterable[object]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"


def _properties_read(coupling: CouplingSetup) -> list[Identifier]:
    """Names of the material properties the bound roles of a coupling read."""
    return [p.name for slot in coupling.slots for p in slot.role.material_properties]


def _residual_problem(
    where: str, slot: str, role: CouplingRole, label: Identifier, interface: PhysicsInterface
) -> str | None:
    """Residual-dimension rule of a written role (ADR 0026, section 6), or ``None`` if it holds.

    A role a coupling writes into declares the unit of the residual its terms
    add to; a physics that declares its own (a ``pde``'s ``source_unit``)
    must match it, so that a source in W/m^3 is not added to an equation in
    K/s. A physics that declares none satisfies its roles by construction.
    """
    wanted, own = role.residual_unit, interface.residual_unit
    if wanted is None or own is None or Quantity.of(1, own).has_dimension_of(wanted):
        return None
    return (
        f"{where}: role {slot} adds terms in {wanted}, but the equation of {label} is "
        f"in {own}; bind a physics whose equation is in {wanted} (for a pde, source_unit: "
        f"{wanted})"
    )


@dataclass(frozen=True, slots=True)
class MaterialAssignment:
    """A material assigned to one or more regions (RF-09).

    Parameters
    ----------
    label : Identifier
        Name of the assignment in the model (e.g. ``liver``).
    material : Material
        The material, with any model overrides already applied.
    regions : tuple of Identifier
        Regions made of this material; at least one, no repeats.

    Raises
    ------
    InvariantViolationError
        If there is no region or one repeats.
    """

    label: Identifier
    material: Material
    regions: tuple[Identifier, ...]

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "regions", tuple(self.regions))
        if not self.regions:
            msg = f"material assignment {self.label} needs at least one region"
            raise InvariantViolationError(msg)
        if repeated := _repeated(self.regions):
            msg = f"material assignment {self.label} repeats regions: {', '.join(repeated)}"
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class FieldNeed:
    """A physics that reads a field of another physics: an edge of the dependence graph.

    Parameters
    ----------
    physics : Identifier
        Label of the physics that reads the field.
    field : Identifier
        The field read.
    via : str
        What reads it, for messages (``"coupling joule"``, ``"material copper:
        electrical_conductivity"``, ``"boundary condition convection:
        heat_transfer_coefficient"``).
    path : ProblemPath
        Where the reader is in the model file.
    """

    physics: Identifier
    field: Identifier
    via: str
    path: ProblemPath


@dataclass(frozen=True, slots=True)
class SolvePlan:
    """How the physics of one study step are solved together (ADR 0018).

    Parameters
    ----------
    groups : tuple of tuple of Identifier
        The coupled groups, in solve order (see
        :func:`~omphys.domain.coupling.coupled_groups`); a physics that needs no
        other one and that no other one needs is a group of its own.
    needs : tuple of (Identifier, tuple of Identifier)
        For each physics of the step, the physics *of the step* whose fields it
        reads (coupling terms, material tables, expressions).
    frozen : tuple of Identifier
        Physics outside the step whose fields the step reads: their results of
        an earlier step of the study, held fixed.
    strategy : CouplingStrategy
        How the coupled groups are solved (the step's, or the study's).
    settings : CouplingSettings
        Settings of the segregated loop.
    """

    groups: tuple[tuple[Identifier, ...], ...]
    needs: tuple[tuple[Identifier, tuple[Identifier, ...]], ...]
    frozen: tuple[Identifier, ...]
    strategy: CouplingStrategy
    settings: CouplingSettings

    @property
    def coupled(self) -> tuple[tuple[Identifier, ...], ...]:
        """The groups of more than one physics, solved by the coupling strategy."""
        return tuple(group for group in self.groups if len(group) > 1)

    def needs_of(self, label: Identifier | str) -> tuple[Identifier, ...]:
        """Physics of the step whose fields a physics reads."""
        wanted = Identifier(str(label))
        return next((needed for name, needed in self.needs if name == wanted), ())

    @property
    def clusters(self) -> tuple[tuple[tuple[Identifier, ...], ...], ...]:
        """The groups, split into clusters linked by a dependence, in solve order.

        Two groups are in the same cluster when a physics of one reads a field of
        the other, directly or through other groups. A cluster keeps the solve
        order of its groups; clusters come in the order of their first group.
        """
        owner = {label: index for index, group in enumerate(self.groups) for label in group}
        parent = list(range(len(self.groups)))

        def root(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        for label, needed in self.needs:
            for other in needed:
                a, b = root(owner[label]), root(owner[other])
                if a != b:
                    parent[max(a, b)] = min(a, b)
        found: dict[int, list[tuple[Identifier, ...]]] = {}
        for index, group in enumerate(self.groups):
            found.setdefault(root(index), []).append(group)
        return tuple(tuple(cluster) for cluster in found.values())


@dataclass(frozen=True, slots=True)
class SimulationModel:
    """Everything needed to run one simulation; the aggregate root of the domain.

    Parameters
    ----------
    name : Identifier
        Model name.
    geometry : Geometry
        Regions and boundaries.
    materials : tuple of MaterialAssignment
        Which material each region is made of. A region gets at most one material.
    physics : tuple of PhysicsSetup
        At least one; unique labels.
    studies : tuple of Study
        At least one; unique names.
    mesh : MeshSpec, optional
        Meshing settings; mesher defaults if omitted.
    description : str, optional
        Free text.
    probes : tuple of Probe, optional
        Points and lines where every solved field is sampled (ADR 0019);
        unique names, as many coordinates as the space, ``r >= 0`` on
        axisymmetric models.
    output : OutputSettings, optional
        File formats of the solved fields; XDMF alone if omitted.
    couplings : tuple of CouplingSetup, optional
        Coupling terms between physics (ADR 0018); unique labels. Dependences
        through material tables and expressions need no entry here.
    state_variables : tuple of StateVariableSpec, optional
        Pointwise ODEs written by the user (ADR 0042), each carried by a
        physics. To the rest of the model a state variable is a field of its
        carrier: expressions read it by name, and a physics that reads it is
        solved after (or with) the carrier. The model adds those the sources of its
        physics bring (:meth:`PhysicsSetup.source_states`, ADR 0061).
    global_variables : tuple of GlobalVariable, optional
        Scalars of the whole model (ADR 0043), read by name in the rates of the
        state variables, the region integrals and the events.
    events : tuple of Event, optional
        Actions at given instants of a physics' transient steps (ADR 0043): set a
        global variable to a value read at a probe or over a region.
    constraints : tuple of PeriodicConstraint, optional
        Periodic and antiperiodic conditions between outer boundaries
        (ADR 0052); unique names.
    co_simulation : CoSimulation, optional
        The transient step solved together with another program (ADR 0053).

    Raises
    ------
    ModelValidationError
        With every problem found: unknown regions or boundaries, regions
        without material or with two, missing or ill-dimensioned material
        properties, unknown physics in a study, a transient step whose
        fields have no initial value, a material that lacks a property its
        physics needs in transient steps (``ParameterSpec.needed_by_transient``),
        or values that vary (ADR 0015) in a coordinate the space lacks, in time
        in a physics no transient step solves, or a time table with
        ``extrapolation: error`` that does not cover the times it is used at,
        probes with a repeated name, the wrong number of coordinates or a
        negative radius, and conditions in the wrong place (ADR 0020, refined
        by ADR 0025 rule 1): a type meant for outer boundaries on an interface
        inside the physics or the other way round, a type meant for interfaces
        on an interface with only one side in the physics' regions (which is an
        outer face for it), any condition on an interface with no side in them,
        or an interface value that depends on a solved field; a field of another
        physics read where that physics is not solved (ADR 0025, rule 3); and the errors
        of each physics' own rules (:attr:`PhysicsInterface.rules`, see
        :meth:`findings`). For couplings (ADR 0018, section 2): a role bound to
        an unknown physics or to a physics of a type it refuses, a bound physics
        that lacks a field of its role (or solves it with another dimension),
        coupling regions outside a bound physics or without the material
        properties the coupling reads, the same coupling twice between the
        same physics; a field read by a coupling, a material table or an
        expression that no other physics solves, or that two solve; a study
        step whose physics read a field that neither the step nor an earlier
        step of the study solves. For constraints (ADR 0052): see
        :meth:`_check_constraints`.
    """

    name: Identifier
    geometry: Geometry
    materials: tuple[MaterialAssignment, ...]
    physics: tuple[PhysicsSetup, ...]
    studies: tuple[Study, ...]
    mesh: MeshSpec = field(default_factory=MeshSpec)
    description: str = ""
    probes: tuple[Probe, ...] = ()
    output: OutputSettings = field(default_factory=OutputSettings)
    couplings: tuple[CouplingSetup, ...] = ()
    state_variables: tuple[StateVariableSpec, ...] = ()
    global_variables: tuple[GlobalVariable, ...] = ()
    events: tuple[Event, ...] = ()
    constraints: tuple[PeriodicConstraint, ...] = ()
    co_simulation: CoSimulation | None = None
    held_properties: tuple[HeldProperty, ...] = field(
        init=False, default=(), compare=False, repr=False
    )
    """Properties tabulated in a temperature that the model does not calculate, each with its value
    at the temperature of the materials (ADR 0094); :meth:`material_of` gives them."""

    def __post_init__(self) -> None:
        """Check that the parts fit together."""
        for attr in (
            "materials",
            "physics",
            "studies",
            "probes",
            "couplings",
            "state_variables",
            "global_variables",
            "events",
            "constraints",
        ):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        declared = [s for s in self.state_variables if not s.origin]  # the rest is made again
        brought = [s for setup in self.physics for s in setup.source_states()]  # ADR 0061
        object.__setattr__(self, "state_variables", (*declared, *brought))
        held, misread = hold_materials(self)  # ADR 0094
        object.__setattr__(self, "held_properties", held)
        problems = [
            *self._check_labels(),
            *self._check_mesh(),
            *self._check_material_regions(),
            *self._check_physics_references(),
            *self._check_material_properties(),
            *misread,
            *self._check_couplings(),
            *self._check_state_variables(),
            *self._check_events(),
            *self._check_field_needs(),
            *self._check_studies(),
            *self._check_several_fields(),
            *self._check_varying_values(),
            *self._check_probes(),
            *self._check_region_integrals(),
            *self._check_boundary_integrals(),
            *self._check_placements(),
            *self._check_reads(),
            *self._check_zero_needs_storage(),
            *self._check_monolithic_conditions(),
            *self._check_parts(),
            *self._check_broken_vectors(),
            *self._check_constraints(),
            *self._check_adaptive(),
            *co_simulation_problems(
                self, (str(n) for n in (*self._field_units(), *self._global_units()))
            ),
            *(
                (finding.message, finding.path)
                for finding in self._setup_findings()
                if finding.severity is Severity.ERROR
            ),
        ]
        if not problems:  # these follow the references of the model, now known to be right
            problems = [
                *self._check_broken_states(),
                *self._check_vector_reads(),
                *self._check_steady_states(),
                *(
                    (finding.message, finding.path)
                    for finding in self._model_findings()
                    if finding.severity is Severity.ERROR
                ),
            ]
            problems.extend(self._check_held_ends({path for _, path in problems}))
        if problems:
            raise ModelValidationError(problems)

    @classmethod
    def geometry_only(
        cls, name: Identifier, geometry: Geometry, mesh: MeshSpec | None = None
    ) -> SimulationModel:
        """Return a model with only a geometry and a mesh, for a geometry preview (ADR 0036).

        It has no materials, physics or studies, so it is **not** a model that can be
        solved: the checks of the constructor, which need at least one physics and one
        study, are skipped (the geometry checks its own names when it is built). Only the
        geometry adapters (meshing, preview) may be given it.

        Parameters
        ----------
        name : Identifier
            The model's name.
        geometry : Geometry
            Its regions, boundaries and interfaces.
        mesh : MeshSpec, optional
            Its meshing settings; the defaults when omitted.
        """
        model = object.__new__(cls)
        values: dict[str, object] = {
            "name": name,
            "geometry": geometry,
            "materials": (),
            "physics": (),
            "studies": (),
            "mesh": mesh if mesh is not None else MeshSpec(),
            "description": "",
            "probes": (),
            "output": OutputSettings(),
            "couplings": (),
            "state_variables": (),
            "global_variables": (),
            "events": (),
            "constraints": (),
            "co_simulation": None,
            "held_properties": (),
        }
        for key, value in values.items():
            object.__setattr__(model, key, value)
        return model

    # ------------------------------------------------------------ queries

    def findings(self) -> tuple[Finding, ...]:
        """Return what the rules of each physics find, located in the model file.

        Each :class:`Finding` of :meth:`PhysicsSetup.findings`, and of the
        physics' step rules (:attr:`PhysicsInterface.step_rules`, called with
        every study step that solves it, the study and step named in the
        message), and a warning for each field of too high a degree for the velocity
        that carries it (:meth:`_carried_degrees`), gets the physics label in front
        of its message and ``("physics", <label>)`` in front of its path; those of the
        couplings' rules (:attr:`CouplingInterface.rules`) get the coupling's. Last come
        those of the rules that look at the whole model
        (:attr:`PhysicsInterface.model_rules` and :attr:`CouplingInterface.model_rules`),
        whose paths start at the root of the file, and what the time steps do not follow in the
        data that change in time (:func:`~omphys.domain.time_data.time_findings`), the values
        read at one temperature (:func:`~omphys.domain.material_temperature.held_findings`) and
        time steps too short for their interval.
        Errors make the model invalid (they are raised on construction); warnings and notes
        are for the validation report.
        """
        return (
            self._setup_findings()
            + self._model_findings()
            + self._mesh_findings()
            + time_findings(self)
            + held_findings(self)
            + self._step_findings()
        )

    def _step_findings(self) -> tuple[Finding, ...]:
        """Warn of a time step so short that its study would hardly end."""
        found = []
        for study in self.studies:
            for index, step in enumerate(study.steps):
                if not isinstance(step, Transient):
                    continue
                count = step.span.duration / step.span.step.si_value  # it may be infinite
                if count <= MANY_STEPS:
                    continue
                msg = (
                    f"study {study.name}, step {index + 1}: from {step.span.start} to "
                    f"{step.span.end} there are {count:.3g} instants "
                    f"{step.span.step} apart, which may never end; check span.step and span.end, "
                    "and their units"
                )
                path = ("studies", str(study.name), "steps", index, "span", "step")
                found.append(Finding(msg, path, Severity.WARNING))
        return tuple(found)

    def _mesh_findings(self) -> tuple[Finding, ...]:
        """Say what the target of an adaptive mesh leaves out in a transient step (ADR 0071)."""
        steps = [step for study in self.studies for step in study.steps]
        if self.mesh.adaptive is None or not any(isinstance(s, Transient) for s in steps):
            return ()
        return (Finding(f"mesh.adaptive: {TIME_ERROR_NOTE}", ("mesh", "adaptive"), Severity.NOTE),)

    def _model_findings(self) -> tuple[Finding, ...]:
        """Return what the rules that look at the whole model find, each finding once."""
        found: dict[tuple[str, Finding], Finding] = {}
        for study in self.studies:
            for number, step in enumerate(study.steps, start=1):
                for setup in self.physics:
                    if step.physics and setup.label not in step.physics:
                        continue
                    where = f"physics {setup.label}"
                    at = f"{where}: study {study.name}, step {number}"
                    for rule in setup.interface.model_rules:
                        for finding in rule(self, setup, step):
                            located = replace(finding, message=f"{at}: {finding.message}")
                            found.setdefault((where, finding), located)
                for coupling in self.couplings:  # its terms are built where a target is solved
                    if step.physics and not set(coupling.targets) & set(step.physics):
                        continue
                    where = f"coupling {coupling.label}"
                    at = f"{where}: study {study.name}, step {number}"
                    for check_of in coupling.interface.model_rules:
                        for finding in check_of(self, coupling, step):
                            located = replace(finding, message=f"{at}: {finding.message}")
                            found.setdefault((where, finding), located)
        return tuple(found.values())

    def _setup_findings(self) -> tuple[Finding, ...]:
        """Return what the rules of each setup, of its steps and of each coupling find."""
        found = [
            (setup, finding)
            for setup in self.physics
            for finding in setup.findings(self.geometry.space)
        ]
        for study in self.studies:
            for number, step in enumerate(study.steps, start=1):
                for setup in self.physics:
                    if step.physics and setup.label not in step.physics:
                        continue
                    found.extend(
                        (
                            setup,
                            replace(
                                finding,
                                message=f"study {study.name}, step {number}: {finding.message}",
                            ),
                        )
                        for rule in setup.interface.step_rules
                        for finding in rule(setup, step)
                    )
        found.extend(
            (setup, finding)
            for setup in self.physics
            if setup.interface.static_rules and self._stands_alone(setup)
            for rule in setup.interface.static_rules
            for finding in rule(setup, self.geometry.space)
        )
        found.extend(self._carried_degrees())
        return tuple(
            replace(
                finding,
                message=f"physics {setup.label}: {finding.message}",
                path=("physics", str(setup.label), *finding.path),
            )
            for setup, finding in found
        ) + tuple(
            replace(
                finding,
                message=f"coupling {coupling.label}: {finding.message}",
                path=("couplings", str(coupling.label), *finding.path),
            )
            for coupling in self.couplings
            for finding in coupling.findings()
        )

    def _stands_alone(self, setup: PhysicsSetup) -> bool:
        """Whether a step solves the physics statically, held by its own conditions only."""
        static = any(
            isinstance(step, Stationary) or (isinstance(step, Transient) and setup.quasi_static)
            for study in self.studies
            for step in study.steps
            if not step.physics or setup.label in step.physics
        )
        written = any(setup.label in c.targets for c in self.couplings)
        return static and not written and not self.constraints_of(setup.label)

    def _carried_degrees(self) -> list[tuple[PhysicsSetup, Finding]]:
        """Warn of a field of too high a degree for the flow that carries it (ADR 0063).

        Only where the source reads the velocity as it is, component by component, as the
        run does; a name that is something else of the model here is not a component.
        """
        coordinates = self.geometry.space.coordinates
        taken = {str(n) for n in (*self._field_units(), *self._global_units())}
        if self.co_simulation is not None:
            taken |= {str(f.name) for i in self.co_simulation.interfaces for f in i.reads}
        found: list[tuple[PhysicsSetup, Finding]] = []
        for setup in self.physics:
            for source in setup.sources:
                carrier = setup.interface.source_type(source.type).carrier
                if carrier is None:
                    continue
                names = {c: f"{carrier.prefix}_{c}" for c in coordinates}
                values = {
                    c: source.parameters.value(name)
                    for c, name in names.items()
                    if name in source.parameters
                }
                read = components_read(values, setup.other_fields)
                if read is None or not read[0].divergence_free:
                    continue
                field, along = read
                solvers = [s for s in self.solvers_of(field.name) if s != setup.label]
                if len(solvers) != 1 or any(f"{field.name}_{c}" in taken for c in along):
                    continue
                text = divergence_text(
                    setup.discretization.degree,
                    str(field.name),
                    self.physics_setup(solvers[0]).discretization.degree,
                    carrier.high_degree,
                )
                if text is not None:
                    path = ("discretization", "degree")
                    found.append((setup, Finding(text, path, Severity.WARNING)))
        return found

    def constraints_of(self, label: Identifier | str) -> tuple[PeriodicConstraint, ...]:
        """Return the constraints that apply to a physics (ADR 0052), in model order."""
        return tuple(c for c in self.constraints if c.applies_to(label))

    def material_of(self, region: Identifier | str) -> Material | None:
        """Return the material of a region, or ``None`` if it has none.

        Its tables in a temperature that the model does not calculate are constants here
        (:attr:`held_properties`, ADR 0094).
        """
        wanted = Identifier(str(region))
        for assignment in self.materials:
            if wanted in assignment.regions:
                held = [h.resolved for h in self.held_properties if h.region == wanted]
                return assignment.material.with_overrides(held) if held else assignment.material
        return None

    def physics_setup(self, label: Identifier | str) -> PhysicsSetup:
        """Return a physics setup by label.

        Raises
        ------
        UnknownEntityError
            If there is no such setup.
        """
        wanted = Identifier(str(label))
        for setup in self.physics:
            if setup.label == wanted:
                return setup
        available = _listing(p.label for p in self.physics)
        msg = f"unknown physics {str(wanted)!r}; physics: {available}"
        raise UnknownEntityError(msg)

    def regions_of(self, setup: PhysicsSetup) -> tuple[Identifier, ...]:
        """Regions where a physics applies: its own list, or every region if empty."""
        return setup.regions or self.geometry.region_names

    def is_whole_domain(self, setup: PhysicsSetup) -> bool:
        """Whether a physics applies to every region (else it is solved on part of them).

        ADR 0025: a physics whose ``regions`` leave some region out is solved
        on a sub-mesh of its regions; a list of every region is the whole domain.
        """
        return set(self.regions_of(setup)) >= set(self.geometry.region_names)

    def face_role(self, setup: PhysicsSetup, boundary: Identifier | str) -> FaceRole:
        """Return what a named boundary is for a physics: outer, internal, one-sided or outside.

        Raises
        ------
        UnknownEntityError
            If the geometry has no such boundary.
        """
        sides = self.geometry.boundary(boundary).sides
        if sides is None:
            return FaceRole.OUTER
        covered = set(self.regions_of(setup))
        inside = sum(side in covered for side in sides)
        return (FaceRole.OUTSIDE, FaceRole.ONE_SIDED, FaceRole.INTERNAL)[inside]

    def inner_side(self, setup: PhysicsSetup, boundary: Identifier | str) -> Identifier | None:
        """Return the side of a one-sided interface in the physics; ``None`` for other faces."""
        if self.face_role(setup, boundary) is not FaceRole.ONE_SIDED:
            return None
        covered = set(self.regions_of(setup))
        sides = self.geometry.boundary(boundary).sides
        assert sides is not None
        return next(side for side in sides if side in covered)

    def one_sided_interfaces(
        self, setup: PhysicsSetup
    ) -> tuple[tuple[Identifier, Identifier], ...]:
        """Return every interface with one side in a physics, and that side, in model order."""
        found = []
        for name in self.geometry.interface_names:
            side = self.inner_side(setup, name)
            if side is not None:
                found.append((name, side))
        return tuple(found)

    def integral_scope(self) -> Scope:
        """Scope of a region integral (ADR 0041): every field, with its gradient.

        And the components of the vector fields (ADR 0063), as in the scopes below.
        """
        return self._reading_scope(state_gradients=True)

    def property_scope(self) -> Scope:
        """Scope of a material property given as an expression (ADR 0045).

        Every field (solved fields with their gradients, the state variables
        without), the global variables, the coordinates and ``t``.
        """
        return self._reading_scope()

    def _reading_scope(self, *, state_gradients: bool = False) -> Scope:
        """Every field, state variable, global variable and component, by name.

        The solved fields and the components of the vector ones have derivatives. A component
        called like something else of the model gives way to it (ADR 0063).
        """
        units = self._field_units()
        fields = {str(n): v.dimension for n, v in units.items()}
        derivatives = [str(n) for n in units if state_gradients or not self._is_state(n)]
        fields.update(self._global_units())
        for setup in self.physics:
            for component in self._components_of(setup):
                name = str(component.name)
                if name not in fields:
                    fields[name] = component.dimension
                    derivatives.append(name)
        return Scope.of(fields, self.geometry.space.coordinates, derivatives=derivatives)

    def _own_component(self, setup: PhysicsSetup, name: Identifier | str) -> FieldVariable | None:
        """Vector field of a physics that a name is a component of, if it is nothing else."""
        if Identifier(str(name)) in self._field_units() or str(name) in self._global_units():
            return None
        return next(
            (
                variable
                for variable in setup.interface.variables
                for c in vector_components([variable], self.geometry.space.coordinates)
                if str(c.name) == str(name)
            ),
            None,
        )

    def _global_units(self) -> dict[str, Dimension]:
        """Return the global variables (ADR 0043) by name, with their dimensions."""
        return {str(g.name): g.dimension for g in self.global_variables}

    def events_of(self, label: Identifier | str) -> list[Event]:
        """Events whose instants a physics' transient steps land on (ADR 0043)."""
        wanted = Identifier(str(label))
        return [e for e in self.events if e.physics == wanted]

    def integral_physics(self, integral: RegionIntegral | BoundaryIntegral) -> PhysicsSetup:
        """Physics at whose output instants an integral is evaluated (ADR 0041, ADR 0093).

        Its ``physics``, or else the only physics whose fields the expression reads.

        Raises
        ------
        UnknownEntityError
            If ``physics`` names no physics.
        InvariantViolationError
            If ``physics`` is not given and the expression reads the fields of no
            physics or of several.
        """
        if integral.physics is not None:
            return self.physics_setup(integral.physics)
        readers = {label for name in integral.expression.fields for label in self.solvers_of(name)}
        if len(readers) != 1:
            read = "no field" if not readers else f"fields of {_listing(sorted(readers))}"
            msg = (
                f"{integral.label}: the expression reads {read}; name the "
                "physics it is evaluated with (physics: <label>)"
            )
            raise InvariantViolationError(msg)
        return self.physics_setup(readers.pop())

    def boundary_integrals_of(self, setup: PhysicsSetup) -> tuple[BoundaryIntegral, ...]:
        """Boundary integrals evaluated with a physics (ADR 0093), in model order."""
        return tuple(
            item
            for item in self.output.boundary_integrals
            if self.integral_physics(item).label == setup.label
        )

    def integral_unit(self, integral: RegionIntegral | BoundaryIntegral) -> str:
        """SI unit of a region or boundary integral, by the names of the derived units.

        The unit of the expression for a mean, a largest or a smallest value;
        times the volume measure for an integral: m^3 in 3D and axisymmetric
        models, m^2 (per metre of depth) in plane 2D, m in 1D; or times that of the
        boundary: m^2, m and nothing. ``"1"`` if dimensionless.
        """
        dimension = check(integral.expression, self.integral_scope()).dimension
        unit = dimension.base_units()
        if integral.operation is IntegralOperation.INTEGRAL:
            space = self.geometry.space
            power = 3 if space is Space.AXISYMMETRIC else space.dimension
            power -= isinstance(integral, BoundaryIntegral)
            unit = f"({unit})*m^{power}" if power else unit
        return si_symbol(unit) or "1"

    def solvers_of(self, name: Identifier | str) -> tuple[Identifier, ...]:
        """Labels of the physics that solve a field, in model order.

        A name that no physics solves may be a component of a vector field
        (``velocity_x``, ADR 0063): its solvers are those of the vector.
        """
        wanted = str(name)
        solvers = tuple(
            p.label
            for p in self.physics
            if any(str(v.name) == wanted for v in p.interface.variables)
            or any(str(s.name) == wanted and s.physics == p.label for s in self.state_variables)
        )
        return solvers or tuple(
            p.label
            for p in self.physics
            if any(str(c.name) == wanted for c in self._components_of(p))
        )

    def _components_of(self, setup: PhysicsSetup) -> tuple[FieldVariable, ...]:
        """Components of the vector fields of a physics, along the model's coordinates."""
        return vector_components(setup.interface.variables, self.geometry.space.coordinates)

    def own_fields(self, setup: PhysicsSetup) -> set[Identifier]:
        """Names a physics holds itself, never needs from another physics.

        Its solved fields, the state variables it carries (ADR 0042) and the
        model's global variables (ADR 0043).
        """
        own = {v.name for v in setup.interface.variables}
        own.update(s.name for s in self.state_variables if s.physics == setup.label)
        own.update(g.name for g in self.global_variables)
        return own

    def state_variables_of(self, label: Identifier | str) -> tuple[StateVariableSpec, ...]:
        """State variables carried by a physics (ADR 0042), in model order."""
        wanted = Identifier(str(label))
        return tuple(s for s in self.state_variables if s.physics == wanted)

    def state_scope(self, spec: StateVariableSpec) -> Scope:
        """Scope of a state variable's rate or maximum (ADR 0042, 0068).

        The fields its carrier sees (its own and the other physics') with their
        gradients, every state variable, the coordinates and ``t``.
        """
        return self._reading_scope()

    def _is_state(self, name: Identifier | str) -> bool:
        return any(str(s.name) == str(name) for s in self.state_variables)

    def coupling_regions(self, coupling: CouplingSetup) -> tuple[Identifier, ...]:
        """Regions where a coupling acts: its own list, or where every bound physics applies."""
        if coupling.regions:
            return coupling.regions
        labels = {p.label: p for p in self.physics}
        regions = list(self.geometry.region_names)
        for label in coupling.physics:
            if label in labels:
                covered = set(self.regions_of(labels[label]))
                regions = [r for r in regions if r in covered]
        return tuple(regions)

    def couplings_into(self, label: Identifier | str) -> tuple[CouplingSetup, ...]:
        """Couplings that write terms into the equations of a physics."""
        wanted = Identifier(str(label))
        return tuple(c for c in self.couplings if wanted in c.targets)

    def field_needs(self) -> tuple[FieldNeed, ...]:
        """Every field of another physics that a physics reads (ADR 0018, section 2).

        From the coupling terms written into it (the fields their roles read
        and the tables of the material properties the coupling reads), the
        tables of the material properties it reads, and its expressions and
        tables (ADR 0015), and the values of a configurable physics' equation
        (ADR 0026). A field of the physics itself is not a need.
        """
        needs: list[FieldNeed] = []
        for setup in self.physics:
            own = self.own_fields(setup)
            base: ProblemPath = ("physics", str(setup.label))
            for item in setup.varying_values:
                assert isinstance(item.value, Expression)
                via = f"{item.owner}: {item.name}"
                needs.extend(
                    FieldNeed(setup.label, Identifier(name), via, (*base, *item.path))
                    for name in item.value.fields
                    if Identifier(name) not in own
                )
            if isinstance(setup.specification, ValuedSpecification):  # ADR 0026
                needs.extend(
                    FieldNeed(setup.label, Identifier(field), f"equation: {name}", (*base, *path))
                    for path, name, value in setup.specification.equation_values()
                    if isinstance(value, Expression)
                    for field in value.fields
                    if Identifier(field) not in own
                )
            specs = [s.name for s in setup.interface.material_properties]
            needs.extend(
                need
                for need in self._table_needs(setup.label, specs, self.regions_of(setup))
                if need.field not in own
            )
        for coupling in self.couplings:
            needs.extend(self._coupling_needs(coupling))
        labels = {p.label: p for p in self.physics}
        for event in self.events:  # ADR 0043: the value is evaluated with the physics
            reader = labels.get(event.physics)
            if reader is None:
                continue
            own = self.own_fields(reader)
            path = ("events", str(event.name), "value")
            needs.extend(
                FieldNeed(event.physics, Identifier(name), f"event {event.name}", path)
                for name in event.value.fields
                if Identifier(name) not in own and name not in self._global_units()
            )
        for spec in self.state_variables:  # ADR 0042: the rate is evaluated with the carrier
            carrier = labels.get(spec.physics)
            if carrier is None:
                continue
            own = self.own_fields(carrier)
            key, definition = spec.definition
            at: ProblemPath = spec.origin or ("state_variables", str(spec.name), key)
            needs.extend(
                FieldNeed(spec.physics, Identifier(name), f"state variable {spec.name}", at)
                for name in definition.fields
                if Identifier(name) not in own and name not in self._global_units()
            )
        return tuple(needs)

    def solve_plan(self, study: Study, step: Step) -> SolvePlan:
        """Return the coupled groups of a study step and their solve order (ADR 0018).

        A field read by a physics of the step is taken from the physics of the
        step that solves it (an edge of the graph) or, when no physics of the
        step solves it, from an earlier step (``frozen``). Fields that no physics
        or two physics solve are left out (the model reports them).
        """
        labels = [p.label for p in self.physics]
        nodes = [label for label in step.physics if label in labels] if step.physics else labels
        in_step = set(nodes)
        needed: dict[Identifier, set[Identifier]] = {label: set() for label in nodes}
        frozen: list[Identifier] = []
        for need in self.field_needs():
            if need.physics not in in_step:
                continue
            solvers = [s for s in self.solvers_of(need.field) if s != need.physics]
            if len(solvers) != 1:
                continue
            solver = solvers[0]
            if solver in in_step:
                needed[need.physics].add(solver)
            elif solver not in frozen:
                frozen.append(solver)
        order = {label: index for index, label in enumerate(nodes)}
        return SolvePlan(
            coupled_groups(nodes, needed),
            tuple((label, tuple(sorted(needed[label], key=order.__getitem__))) for label in nodes),
            tuple(frozen),
            study.strategy_of(step),
            step.coupling,
        )

    def solve_order(
        self, step: Step, plan: SolvePlan
    ) -> tuple[tuple[tuple[Identifier, ...], ...], ...]:
        """Clusters of a step (:attr:`SolvePlan.clusters`), a physics with several fields alone.

        In a stationary step, groups that only depend one way give the same result
        solved one after the other, each reading the results before it (ADR 0063); so
        a cluster where a physics of several fields (a velocity and a pressure) is alone in
        its group is split into its groups. One that depends on its readers too (buoyancy)
        stays with them. A transient step keeps the cluster, whose groups are solved in
        order at every instant: apart, the readers would see only the last one.
        """
        found: list[tuple[tuple[Identifier, ...], ...]] = []
        for cluster in plan.clusters:
            alone = any(
                len(group) == 1 and self.physics_setup(group[0]).several_fields
                for group in cluster
            )
            if alone and isinstance(step, Stationary):
                found.extend((group,) for group in cluster)
            else:
                found.append(cluster)
        return tuple(found)

    def reads_across_meshes(
        self, labels: Iterable[Identifier | str]
    ) -> tuple[tuple[FieldNeed, Identifier], ...]:
        """Fields some physics read from a physics solved on another mesh, with that physics.

        Each set of regions has its mesh (ADR 0025); every region is the whole mesh.
        """
        readers = {str(label) for label in labels}

        def mesh(label: Identifier) -> frozenset[Identifier] | None:
            setup = self.physics_setup(label)
            return None if self.is_whole_domain(setup) else frozenset(self.regions_of(setup))

        return tuple(
            (need, solver)
            for need in self.field_needs()
            if str(need.physics) in readers
            for solver in self.solvers_of(need.field)
            if solver != need.physics and mesh(solver) != mesh(need.physics)
        )

    def reads_across_parts(self, labels: Iterable[Identifier | str]) -> tuple[Located, ...]:
        """Refusals of the fields some physics read from another part of the regions, located.

        The solver relates the mesh of some regions to that of the whole model, not to that
        of other regions (ADR 0025): the reader or the solver of the field must be on every
        region. The validation and the solver both use it.
        """

        def listing(setup: PhysicsSetup) -> str:
            return ", ".join(sorted(map(str, self.regions_of(setup))))

        refused: list[Located] = []
        for need, solver in self.reads_across_meshes(labels):
            mine, theirs = self.physics_setup(need.physics), self.physics_setup(solver)
            if self.is_whole_domain(mine) or self.is_whole_domain(theirs):
                continue
            message = (
                f"physics {need.physics} (on {listing(mine)}) reads "
                f"{need.field} of physics {solver} (on {listing(theirs)}) "
                f"through {need.via}: physics on two different parts of the regions "
                "cannot read each other's fields yet; put one of them on every "
                "region (ADR 0025)"
            )
            refused.append((message, need.path))
        return tuple(refused)

    def state_reads_across_meshes(
        self, step: Step, labels: Iterable[Identifier | str]
    ) -> tuple[Located, ...]:
        """Refusals of what crosses meshes by a state variable, located.

        Of the physics a step solves together: a state variable (ADR 0042), such as the
        immobile form of a species (ADR 0061), lives with its carrier's mesh, and only the
        members on that mesh see it while it changes. A later step reads its result. What
        advances it in a transient step sees the fields of that mesh only, whichever step solves
        them. The validation and the solver both use it.
        """
        together = {str(label) for label in labels}
        found: list[Located] = []
        for need, solver in self.reads_across_meshes(together):
            if need.via.startswith("state variable ") and isinstance(step, Transient):
                message = (
                    f"physics {need.physics}: {need.via} reads {need.field}, solved by physics "
                    f"{solver} on other regions, which is not available yet; solve both on the "
                    f"same regions, or give the variable to a physics on the regions of {solver} "
                    "(ADR 0025, ADR 0042)"
                )
                found.append((message, need.path))
                continue
            if str(solver) not in together or not self._is_state(need.field):
                continue
            setup = self.physics_setup(need.physics)
            used = self._properties_in(setup, [step])
            material, _, name = need.via.partition(": ")
            if material.startswith("material ") and name not in used:
                continue
            message = (
                f"physics {need.physics}: {need.via} reads {need.field}, a state variable of "
                f"physics {solver}, solved on other regions in the same step, which is not "
                f"available yet; solve {solver} in an earlier step, or both on the same regions "
                "(ADR 0025, ADR 0042)"
            )
            found.append((message, need.path))
        return tuple(found)

    def solved_coupled(self, labels: Sequence[Identifier | str]) -> bool:
        """Whether the solver takes the coupled path for the physics of a cluster (ADR 0018).

        It does for more than one physics, for one that a coupling writes into and for one
        that reads a field from another mesh.
        """
        return (
            len(labels) > 1
            or bool(self.couplings_into(labels[0]))
            or bool(self.reads_across_meshes(labels))
        )

    def solved_with(self, label: Identifier | str, step: Step) -> tuple[Identifier, ...] | None:
        """Return the other physics of the coupled group a step solves a physics in (ADR 0018).

        ``None`` when the step solves it on its own; empty when it is alone in the group but a
        coupling writes into it, or it reads a field solved on other regions
        (:meth:`solved_coupled`). For the rules of a physics.
        """
        study = next((s for s in self.studies if step in s.steps), None)
        if study is None:
            return None
        for cluster in self.solve_order(step, self.solve_plan(study, step)):
            labels = [solved for group in cluster for solved in group]
            if label in labels and self.solved_coupled(labels):
                return tuple(other for other in labels if other != label)
        return None

    def eigen_read_refusals(self, label: Identifier | str) -> tuple[str, ...]:
        """Refusals of the fields an eigenvalue step would read from another mesh (ADR 0028).

        Where neither physics is on every region, :meth:`reads_across_parts` refuses the
        read in any step. The validation and the solver both use it.
        """
        return tuple(
            f"physics {label}: an eigenvalue step cannot read {need.field} of physics {solver}, "
            f"solved on other regions, yet (through {need.via}); solve both on the same "
            "regions (ADR 0028, ADR 0025)"
            for need, solver in self.reads_across_meshes([label])
            if self.is_whole_domain(self.physics_setup(label))
            or self.is_whole_domain(self.physics_setup(solver))
        )

    def transient_refusals(
        self, label: Identifier | str, *, coupled: bool = False
    ) -> tuple[str, ...]:
        """Refusals of what a transient step does not advance yet (ADR 0038, ADR 0043).

        State variables and events with inertia, and events of a physics on the ``coupled``
        path (:meth:`solved_coupled`). The validation and the solver both use it.
        """
        found = []
        inertia = self.physics_setup(label).inertial
        if inertia and (states := self.state_variables_of(label)):
            names = ", ".join(str(s.name) for s in states)
            found.append(
                f"physics {label}: state variables ({names}) are not available with inertia yet "
                "(ADR 0038)"
            )
        if self.events_of(label) and coupled:
            found.append(
                f"physics {label}: events (ADR 0043) are not available in a group of physics "
                "solved together yet; solve the physics on its own"
            )
        elif self.events_of(label) and inertia:
            found.append(f"physics {label}: events (ADR 0043) are not available with inertia yet")
        return tuple(found)

    def reversed_stress_refusal(self, label: Identifier | str, step: Step) -> str | None:
        """Refusal of modes about a stress that an antiperiodic constraint reverses (ADR 0052).

        The validation and the solver both use it.
        """
        prestressed = isinstance(step, Eigenfrequency) and step.prestress is Prestress.PREVIOUS
        reversing = [str(c.name) for c in self.constraints_of(label) if c.antiperiodic]
        if not reversing or not (prestressed or isinstance(step, Buckling)):
            return None
        kind = "eigenfrequency with prestress: previous" if prestressed else "buckling"
        return (
            f"physics {label}: {kind} is not possible with the antiperiodic constraint "
            f"{', '.join(reversing)}: the stress of the previous step changes sign from one side "
            "to the other, and with it the geometric stiffness, so the modes of the body do not "
            "follow the constraint; model the whole period"
        )

    def damped_constraint_refusal(self, label: Identifier | str, step: Step) -> str | None:
        """Refusal of the quadratic problem of a Rayleigh damping with a constraint (ADR 0051).

        About a prestress the stiffness-proportional part keeps no undamped mode. The
        validation and the solver both use it; an antiperiodic constraint is refused with any
        prestress (:meth:`reversed_stress_refusal`).
        """
        if not (
            isinstance(step, Eigenfrequency)
            and step.damped
            and step.prestress is Prestress.PREVIOUS
        ):
            return None
        damping = self.physics_setup(label).damping
        constraints = self.constraints_of(label)
        if damping is None or not damping.stiffness.si_value or not constraints:
            return None
        if any(c.antiperiodic for c in constraints):
            return None
        return (
            f"physics {label}: damped: true with prestress: previous does not take a "
            "stiffness-proportional damping with the periodic constraint "
            f"{', '.join(str(c.name) for c in constraints)} yet; give the mass-proportional one "
            "only, or leave out the prestress or the constraint (ADR 0051)"
        )

    def broken_reads_refusal(self, label: Identifier | str) -> str | None:
        """Say why a physics whose field jumps does not read others when solved on its own.

        ``None`` if it reads none, or has no condition that breaks its field (ADR 0020).
        Only for a physics solved apart from those it reads: their fields come from an
        earlier step, or from a flow solved first in the same step (:meth:`solve_order`).
        On the coupled path (:meth:`solved_coupled`) it reads them. The validation and the
        solver both use it.
        """
        setup = self.physics_setup(label)
        if not setup.breaking_conditions:
            return None
        read: dict[str, FieldNeed] = {}
        together = True
        for need in self.field_needs():
            solvers = [s for s in self.solvers_of(need.field) if s != setup.label]
            if need.physics != setup.label or len(solvers) != 1:
                continue
            read.setdefault(str(need.field), need)
            together = together and not self.physics_setup(solvers[0]).several_fields
        if not read:
            return None
        listed = ", ".join(f"{name} through {need.via}" for name, need in read.items())
        advice = (
            "solve them in the same step"
            if together
            else "leave the condition out, or mesh the layer it stands for"
        )
        return (
            f"physics {setup.label}: a physics with a condition that breaks its field on an "
            f"interface ({_listing(setup.breaking_conditions)}) cannot read the fields of other "
            f"physics solved before it yet ({listed}); {advice} (ADR 0018, ADR 0020)"
        )

    def broken_group_refusal(
        self,
        label: Identifier | str,
        groups: Iterable[Sequence[Identifier | str]],
        strategy: CouplingStrategy,
    ) -> str | None:
        """Say why a physics whose field jumps is not solved in its coupled group (ADR 0020).

        ``None`` with the segregated strategy, for a physics alone in its group and for one
        without a condition that breaks its field. The validation and the solver both use it.
        """
        together = any(len(g) > 1 and str(label) in map(str, g) for g in groups)
        if strategy is not CouplingStrategy.MONOLITHIC or not together:
            return None
        return self.physics_setup(label).broken_refusal(
            "in a monolithic group", "use coupling_strategy: segregated (ADR 0018, ADR 0020)"
        )

    def mixed_group_refusal(
        self,
        label: Identifier | str,
        step: Step,
        groups: Iterable[Sequence[Identifier | str]],
        strategy: CouplingStrategy,
    ) -> str | None:
        """Say why a physics solved in a mixed space is not solved in its group (ADR 0037).

        ``None`` with the segregated strategy, for a physics alone in its group and for one
        that is not :attr:`~omphys.domain.physics.PhysicsSetup.mixed`. A monolithic group is
        taken with the direct solver, without inertia of the mixed physics and without a
        physics of several fields. The validation and the solver both use it.
        """
        if strategy is not CouplingStrategy.MONOLITHIC:
            return None
        partners = {str(m) for g in groups if str(label) in map(str, g) for m in g}
        partners.discard(str(label))
        if not partners:
            return None
        setup = self.physics_setup(label)
        chosen = step.solver.linear_solver
        fields = [m for m in sorted(partners) if self.physics_setup(m).several_fields]
        segregated = "use coupling_strategy: segregated (ADR 0018)"
        if chosen is not LinearSolver.DIRECT:
            where = f"in a monolithic group with linear_solver: {chosen.value}"
            return setup.mixed_refusal(where, "use linear_solver: direct")
        if setup.inertial and isinstance(step, Transient):
            return setup.mixed_refusal("in a monolithic group with inertia", segregated)
        if fields:
            where = f"in a monolithic group with a physics of several fields ({', '.join(fields)})"
            return setup.mixed_refusal(where, segregated)
        return None

    def broken_coupling_refusals(
        self,
        label: Identifier | str,
        takes: Callable[[CouplingInterface], bool] = lambda _: True,
    ) -> tuple[str, ...]:
        """Say which couplings do not take a physics whose field jumps (ADR 0018, ADR 0020).

        Empty for a physics without a condition that breaks its field. Only for one solved on
        the coupled path (:meth:`solved_coupled`). The validation and the solver both use it.

        Parameters
        ----------
        label : Identifier or str
            The physics.
        takes : callable, optional
            Whether the solver's terms of a coupling take such a field, which only the solver
            knows. Without it, only a coupling that declares it does not
            (:attr:`~omphys.domain.coupling.CouplingInterface.supports_contact`) is refused.
        """
        if not self.physics_setup(label).breaking_conditions:
            return ()
        return tuple(
            f"physics {label}: a physics with a condition that breaks its field on an interface "
            f"cannot be bound to a {coupling.interface.name} coupling ({coupling.label}) yet "
            "(ADR 0018, ADR 0020)"
            for coupling in self.couplings
            if str(label) in map(str, coupling.physics)
            and (coupling.interface.supports_contact is False or not takes(coupling.interface))
        )

    def broken_states_refusal(self, label: Identifier | str) -> str | None:
        """Say why a physics whose field jumps carries no state variable (ADR 0042, ADR 0020).

        ``None`` if it carries none, or has no condition that breaks its field. The validation
        and the solver both use it.
        """
        names = _listing(spec.name for spec in self.state_variables_of(label))
        if not self.state_variables_of(label):
            return None
        return self.physics_setup(label).broken_refusal(f"with state variables ({names})")

    def _check_broken_states(self) -> list[Located]:
        """Refuse the state variables of a physics whose field jumps, if a step solves it."""
        problems: list[Located] = []
        steps = [step for study in self.studies for step in study.steps]
        for setup in self.physics:
            if not any(not step.physics or setup.label in step.physics for step in steps):
                continue
            if refusal := self.broken_states_refusal(setup.label):
                first = self.state_variables_of(setup.label)[0]
                problems.append((refusal, first.origin or ("state_variables", str(first.name))))
        return problems

    def several_fields_refusals(self, setup: PhysicsSetup, step: Step) -> tuple[str, ...]:
        """Say why the solver does not take a physics with several fields in a step (ADR 0033).

        Of the step (its type, scheme and linear solver) and of what the model gives the
        physics (events, state variables); periodic constraints, co-simulation and what a
        coupled group does not take (:meth:`coupled_fields_refusal`) are refused apart, and
        what its iterative solver does not take is refused here too. Empty for a physics with one
        field. The validation reports the same messages, located.
        """
        found = (
            *_several_fields_in_step(setup, step),
            *self._iterative_refusals(setup, step),
            *self._several_fields_data(setup),
        )
        return tuple(message for message, _ in found)

    def coupled_fields_refusal(
        self,
        label: Identifier | str,
        step: Step,
        groups: Iterable[Sequence[Identifier | str]],
        strategy: CouplingStrategy,
    ) -> str | None:
        """Say why a physics with several fields is not solved coupled to others (ADR 0033).

        For one solved on the coupled path (:meth:`solved_coupled`), whose ``groups`` are those
        of its cluster. ``None`` for a physics with one field, and where the solver takes it:
        without a coupling that writes into it and, in a monolithic group, without another
        member that reads an algebraic field of it (a pressure), which the equations may give
        only up to a constant. Periodic constraints in a monolithic group are refused for every
        physics (ADR 0052). What a transient step does not advance with it:
        :meth:`shared_step_refusals`. The validation and the solver both use it.
        """
        setup = self.physics_setup(label)
        if writing := self.couplings_into(label):
            return setup.several_fields_refusal(
                f"with a coupling that writes into it ({_listing(c.label for c in writing)})"
            )
        if not setup.several_fields or strategy is not CouplingStrategy.MONOLITHIC:
            return None
        partners = {str(m) for g in groups if str(label) in map(str, g) for m in g}
        algebraic = {v.name for v in setup.interface.variables if v.time_order == 0}
        reads = [
            f"{need.physics} reads {need.field} ({need.via})"
            for need in self.field_needs()
            if need.field in algebraic
            and str(need.physics) in partners
            and need.physics != setup.label
        ]
        if reads:
            return (
                f"physics {label}: {'; '.join(dict.fromkeys(reads))}, in the same coupled group, "
                "and the monolithic strategy does not take that, because the equations may give "
                "that field up to a constant; use coupling_strategy: segregated "
                "(ADR 0018, ADR 0033)"
            )
        return None

    def shared_step_refusals(
        self, step: Step, labels: Sequence[Identifier | str]
    ) -> tuple[str, ...]:
        """Say what a transient step does not advance with a physics of several fields (ADR 0033).

        ``labels`` are the physics of a cluster solved on the coupled path
        (:meth:`solved_coupled`). They advance with one scheme, so that each keeps the order it
        has on its own: ``bdf2`` needs of every physics what only a plain time derivative gives
        yet. Empty for a stationary step, or without a physics of several fields in the
        cluster. The validation and the solver both use it.
        """
        setups = [self.physics_setup(label) for label in labels]
        several = [setup for setup in setups if setup.several_fields]
        if not several or not isinstance(step, Transient):
            return ()
        first = several[0]
        names = ", ".join(str(v.name) for v in first.interface.variables)
        group = f"solved together with {first.label}, a physics with several fields ({names})"
        bdf2 = step.scheme is TimeScheme.BDF2
        found = []
        if bdf2 and step.adaptive is not None:
            found.append(
                f"physics {first.label}: adaptive steps with scheme bdf2 are not available in a "
                "group of physics solved together yet; use a fixed step, or scheme "
                "backward_euler (ADR 0033)"
            )
        for setup in setups:
            states = self.state_variables_of(setup.label)
            if setup.inertial:
                found.append(
                    f"physics {setup.label}: inertia (dynamics: dynamic) is not available "
                    f"{group} yet; use dynamics: quasi_static, or solve it in a later step "
                    "(ADR 0028, ADR 0033)"
                )
            if bdf2 and setup.breaking_conditions:
                found.append(
                    f"physics {setup.label}: scheme bdf2 is not available for a field with a "
                    "condition that breaks it on an interface yet; choose backward_euler "
                    "(ADR 0020, ADR 0033)"
                )
            if bdf2 and states:
                found.append(
                    f"physics {setup.label}: state variables "
                    f"({', '.join(str(s.name) for s in states)}) are not advanced by scheme "
                    "bdf2 yet; choose backward_euler (ADR 0033, ADR 0042)"
                )
                continue
            maxima = [s for s in states if s.maximum is not None]
            if maxima:
                found.append(
                    f"physics {setup.label}: state variables that keep a maximum "
                    f"({', '.join(str(s.name) for s in maxima)}) are not available {group} yet; "
                    f"solve {setup.label} in another step (ADR 0033, ADR 0068)"
                )
            solved_with = {str(v.name) for s in several for v in s.interface.variables[1:]}
            for spec in states:
                if spec.coupling is not StateCoupling.IMPLICIT or spec.rate is None:
                    continue
                if setup.quasi_static:
                    found.append(
                        f"physics {setup.label}: the state variable {spec.name} with coupling: "
                        f"implicit, on a physics without a time derivative, is not available "
                        f"{group} yet; use coupling: explicit (ADR 0033, ADR 0042)"
                    )
                elif read := sorted(solved_with & set(spec.rate.fields)):
                    # the variable of a source is always implicit
                    instead = "" if spec.origin else ", or use coupling: explicit"
                    found.append(
                        f"physics {setup.label}: the state variable {spec.name} with coupling: "
                        f"implicit reads {', '.join(read)}, solved with it by {first.label}, "
                        f"which is not available yet; write its rate without it{instead} "
                        "(ADR 0033, ADR 0042)"
                    )
        return tuple(found)

    # ------------------------------------------------------------ checks

    def takes_iterative(self, setup: PhysicsSetup, step: Step) -> bool:
        """Whether the iterative solver takes a physics with several fields in a step of the model.

        The step may ask for another one: this is what it could ask for (ADR 0077, ADR 0080).
        ``False`` for a physics with one field.
        """
        return (
            setup.interface.iterative_fields
            and not isinstance(step, EigenStep)
            and not self._beyond_iterative(setup, step)
        )

    def _picard_refusals(self, step: Step, in_step: Sequence[Identifier]) -> tuple[str, ...]:
        """Refuse Picard iterations that no physics of the step would take (ADR 0033).

        They start the solve of a physics whose interface says so (``picard``), on its own in a
        stationary step; a step that asks for them in vain would seem to have taken them.
        """
        if not step.solver.picard_iterations:
            return ()
        if not isinstance(step, Stationary):
            return (
                "solver.picard_iterations starts the solve of a stationary step; remove it: a "
                "time step starts from the instant before (ADR 0033)",
            )
        able = [label for label in in_step if self.physics_setup(label).interface.picard]
        if not able:
            return (
                "solver.picard_iterations is for a flow, and the step solves "
                f"{_listing(in_step)}; remove it (ADR 0033)",
            )
        if all(self.solved_with(label, step) is not None for label in able):
            return (
                f"solver.picard_iterations is for a flow solved on its own, and {_listing(able)} "
                "is in a coupled group; remove it (ADR 0033)",
            )
        return ()

    def _iterative_refusals(self, setup: PhysicsSetup, step: Step) -> list[Located]:
        """Refuse the iterative solver where a step asks for it and it is not available."""
        if (
            not setup.interface.iterative_fields
            or isinstance(step, EigenStep)
            or step.solver.linear_solver is not LinearSolver.ITERATIVE
        ):
            return []
        return self._beyond_iterative(setup, step)

    def _beyond_iterative(self, setup: PhysicsSetup, step: Step) -> list[Located]:
        """Say what the iterative solver of a physics with several fields does not take (ADR 0077).

        Periodic sides, and other physics of the step that read its fields or whose fields it
        reads, unless one monolithic group solves them all and each has one scalar field.
        """
        said = f"physics {setup.label}: linear_solver iterative"
        where: ProblemPath = ("solver", "linear_solver")
        found: list[Located] = []
        if periodic := self.constraints_of(setup.label):
            names = _listing(c.name for c in periodic)
            found.append(
                (
                    f"{said} is not available with periodic sides ({names}) yet; use direct "
                    "(ADR 0077)",
                    where,
                )
            )
        others = {
            str(solver if need.physics == setup.label else need.physics)
            for need in self.field_needs()
            for solver in self.solvers_of(need.field)
            if (need.physics == setup.label) != (solver == setup.label)
        }
        if step.physics:
            others &= set(map(str, step.physics))
        group = {str(label) for label in self._monolithic_group(setup.label, step)}
        if apart := sorted(others - group):
            found.append(
                (
                    f"{said} solves it on its own, or in one group with coupling_strategy: "
                    f"monolithic, and the same step solves {', '.join(apart)} apart, which it "
                    "reads or is read by; use direct, or, if it reads none of them, give it a "
                    "step of its own before theirs (ADR 0077, ADR 0080)",
                    where,
                )
            )
        partners = [self.physics_setup(label) for label in sorted(group - {str(setup.label)})]
        if unlike := [
            str(p.label)
            for p in partners
            if p.several_fields or p.solves_vector or p.mixed or p.breaking_conditions
        ]:
            found.append(
                (
                    f"{said} takes only physics with one scalar, continuous field in its "
                    f"coupled group, not {', '.join(unlike)}; use direct (ADR 0080)",
                    where,
                )
            )
        return found

    def _monolithic_group(self, label: Identifier, step: Step) -> tuple[Identifier, ...]:
        """Return the coupled group that one Newton's method solves a physics in; empty without."""
        study = next((s for s in self.studies if step in s.steps), None)
        if study is None:
            return ()
        plan = self.solve_plan(study, step)
        if plan.strategy is not CouplingStrategy.MONOLITHIC:
            return ()
        return next((group for group in plan.coupled if label in group), ())

    def _several_fields_data(self, setup: PhysicsSetup) -> list[Located]:
        """Refuse the events and state variables of a physics with several fields."""
        found: list[Located] = []
        for event in self.events_of(setup.label):
            refusal = setup.several_fields_refusal(
                f"with events ({event.name})",
                "remove the event, or give it a physics with one field (ADR 0033)",
            )
            if refusal:
                found.append((refusal, ("events", str(event.name), "physics")))
        for spec in self.state_variables_of(setup.label):
            refusal = setup.several_fields_refusal(
                f"with state variables ({spec.name})",
                "remove the state variable, or give it a physics with one field (ADR 0033)",
            )
            if refusal:
                path = spec.origin or ("state_variables", str(spec.name), "physics")
                found.append((refusal, path))
        return found

    def _check_several_fields(self) -> list[Located]:
        """Refuse what the solver does not do yet for a physics with several fields (ADR 0033).

        Only for a physics that some step solves. Coupled physics are refused by
        :meth:`_check_step_plan`, periodic constraints by :meth:`_check_constraints` and
        co-simulation by :func:`~omphys.domain.cosimulation.co_simulation_problems`.
        """
        problems: list[Located] = []
        for setup in self.physics:
            if not setup.several_fields:
                continue
            solving = False
            for study in self.studies:
                for number, step in enumerate(study.steps, start=1):
                    if step.physics and setup.label not in step.physics:
                        continue
                    solving = True
                    path: ProblemPath = ("studies", str(study.name), "steps", number - 1)
                    problems.extend(
                        (f"study {study.name}, step {number}: {message}", (*path, *where))
                        for message, where in (
                            *_several_fields_in_step(setup, step),
                            *self._iterative_refusals(setup, step),
                        )
                    )
            if solving:
                problems.extend(self._several_fields_data(setup))
        return problems

    def broken_vector_refusals(self, setup: PhysicsSetup, step: Step) -> tuple[str, ...]:
        """Say why the solver does not take a vector field that jumps on an interface (ADR 0020).

        Empty for a scalar field, or one without a contact condition. The solver takes such a
        field without inertia, in a stationary step or at every instant of a transient one,
        with the direct solver. It may read other physics, solved before it in the step or in an
        earlier one, in its materials and through a coupling that declares that it takes such a
        field (:attr:`~omphys.domain.coupling.CouplingInterface.supports_contact`); no other
        physics reads it yet. The validation and the solver both use it.
        """
        if not setup.solves_vector or not setup.breaking_conditions:
            return ()
        label = setup.label
        needs = self.field_needs()
        refusing = [
            str(c.label)
            for c in self.couplings
            if label in c.physics and not c.interface.supports_contact
        ]
        reads = [
            f"{need.field} through {need.via}"
            for need in needs
            if need.physics == label and need.path[:1] not in (("couplings",), ("materials",))
        ]
        readers = [
            f"{need.physics} through {need.via}"
            for need in needs
            if need.physics != label and label in self.solvers_of(need.field)
        ]
        exchanged = self.co_simulation is not None and label in self.co_simulation.physics
        reasons = (
            (
                not isinstance(step, Stationary | Transient),
                "is solved in stationary and transient steps only",
            ),
            (
                isinstance(step, Transient) and not setup.quasi_static,
                "is not solved with inertia (dynamics: dynamic) yet",
            ),
            (
                step.solver.linear_solver is not LinearSolver.DIRECT,
                f"is not solved with linear_solver: {step.solver.linear_solver.value} yet; "
                "use direct",
            ),
            (
                bool(refusing),
                f"is not taken by these couplings yet: {', '.join(refusing)}",
            ),
            (
                bool(reads),
                "reads other physics only through couplings and materials yet, not "
                f"{'; '.join(dict.fromkeys(reads))}",
            ),
            (
                bool(readers),
                f"is not read by other physics yet ({'; '.join(dict.fromkeys(readers))})",
            ),
            (exchanged, "is not co-simulated yet"),
            (bool(self.state_variables_of(label)), "does not take state variables yet"),
        )
        return tuple(
            f"physics {label}: a vector field with a condition that breaks it on an interface "
            f"{reason} (ADR 0020)"
            for present, reason in reasons
            if present
        )

    def _check_broken_vectors(self) -> list[Located]:
        """Refuse a vector field that jumps on an interface where no step can solve it."""
        found: dict[str, ProblemPath] = {}
        for study in self.studies:
            for number, step in enumerate(study.steps):
                for setup in self.physics:
                    if step.physics and setup.label not in step.physics:
                        continue
                    for message in self.broken_vector_refusals(setup, step):
                        found.setdefault(message, ("studies", str(study.name), "steps", number))
        return list(found.items())

    def _check_parts(self) -> list[Located]:
        """Refuse a field read from a physics on another part of the regions (ADR 0025).

        Only by a physics that some step solves, and where :meth:`_check_reads` does not say
        already that the field is read outside the regions where it is solved.
        """
        steps = [step for study in self.studies for step in study.steps]
        refused = self.reads_across_parts(
            setup.label
            for setup in self.physics
            if any(not step.physics or setup.label in step.physics for step in steps)
        )
        if not refused:
            return []
        reported = {path for _, path in self._check_reads()}
        return [(message, path) for message, path in refused if path not in reported]

    def _broken_refusals(self, step: Step, plan: SolvePlan) -> list[str]:
        """Refuse scalar fields that jump on an interface where the step does not solve them.

        A vector one has rules of its own (:meth:`broken_vector_refusals`).
        """
        refusals: list[str | None] = []
        for cluster in self.solve_order(step, plan):
            labels = [label for group in cluster for label in group]
            alone = not self.solved_coupled(labels)
            for label in labels:
                setup = self.physics_setup(label)
                if alone and not isinstance(step, EigenStep):
                    refusals.append(self.broken_integrals_refusal(label))
                if setup.solves_vector:
                    continue
                if isinstance(step, EigenStep):
                    refusals.append(setup.broken_refusal("in an eigenvalue step"))
                elif alone:
                    refusals.append(self.broken_reads_refusal(label))
                else:
                    refusals.append(self.broken_group_refusal(label, cluster, plan.strategy))
                    refusals.extend(self.broken_coupling_refusals(label))
        return [refusal for refusal in refusals if refusal]

    def _transient_refusals(self, step: Step, plan: SolvePlan) -> list[str]:
        """Refuse what a transient step does not advance (:meth:`transient_refusals`)."""
        if not isinstance(step, Transient):
            return []
        return [
            refusal
            for cluster in self.solve_order(step, plan)
            for labels in [[label for group in cluster for label in group]]
            for label in labels
            for refusal in self.transient_refusals(label, coupled=self.solved_coupled(labels))
        ]

    def _coupled_refusals(self, step: Step, plan: SolvePlan) -> list[str]:
        """Refuse some mixed formulations and physics of several fields on the coupled path.

        See :meth:`solved_coupled`.
        """
        refusals: list[str] = []
        for cluster in self.solve_order(step, plan):
            labels = [label for group in cluster for label in group]
            if not self.solved_coupled(labels):
                continue
            for setup in map(self.physics_setup, labels):
                found = self.coupled_fields_refusal(
                    setup.label, step, cluster, plan.strategy
                ) or self.mixed_group_refusal(setup.label, step, cluster, plan.strategy)
                if found:
                    refusals.append(found)
            refusals.extend(self.shared_step_refusals(step, labels))
        return refusals

    def _with_several_fields(self, study: Study, step: Step) -> set[Identifier]:
        """Physics that a step solves together with one of several fields, that one included."""
        found: set[Identifier] = set()
        for cluster in self.solve_order(step, self.solve_plan(study, step)):
            labels = {label for group in cluster for label in group}
            if any(self.physics_setup(label).several_fields for label in labels):
                found |= labels
        return found

    def _assignment_of(self, region: Identifier) -> Identifier | None:
        """Label of the (first) material assignment of a region."""
        for assignment in self.materials:
            if region in assignment.regions:
                return assignment.label
        return None

    def property_path(self, region: Identifier, name: Identifier | str) -> ProblemPath:
        """Path in the model file of a property of the material of a region.

        For the rules of a physics (:attr:`PhysicsInterface.model_rules`).
        """
        return _property_path(self._assignment_of(region), name)

    def _table_needs(
        self, label: Identifier, properties: Iterable[Identifier], regions: Iterable[Identifier]
    ) -> list[FieldNeed]:
        """Fields that some material properties read, over some regions.

        The variable of a table, the fields and state variables an expression
        reads (ADR 0045); global variables are never needs (ADR 0043).
        """
        needs: list[FieldNeed] = []
        seen: set[tuple[str, Identifier, Identifier]] = set()
        names = tuple(properties)
        globals_ = self._global_units()
        # an expression's unknown names are reported by its check
        known = set(self._field_units()).union(
            c.name for setup in self.physics for c in self._components_of(setup)
        )
        for region in regions:
            material = self.material_of(region)
            if material is None:
                continue
            assignment = self._assignment_of(region)
            for name in names:
                if not material.has_property(name):
                    continue
                model = material.get_property(name).model
                for variable in model.variables:
                    key = (str(material.id), name, variable)
                    if key in seen or str(variable) in globals_:
                        continue
                    if isinstance(model, ExpressionModel) and variable not in known:
                        continue
                    seen.add(key)
                    needs.append(
                        FieldNeed(
                            label,
                            variable,
                            f"material {material.id}: {name}",
                            _property_path(assignment, name),
                        )
                    )
        return needs

    def _coupling_needs(self, coupling: CouplingSetup) -> list[FieldNeed]:
        """Fields of other physics that the terms of a coupling make its targets read."""
        needs: list[FieldNeed] = []
        path: ProblemPath = ("couplings", str(coupling.label))
        regions = self.coupling_regions(coupling)
        properties = _properties_read(coupling)
        labels = {p.label: p for p in self.physics}
        read = self._fields_read(coupling)
        for target in coupling.targets:
            setup = labels.get(target)
            own = self.own_fields(setup) if setup else set()
            needs.extend(
                FieldNeed(target, name, f"coupling {coupling.label}", path)
                for name in read
                if name not in own
            )
            needs.extend(
                replace(need, via=f"coupling {coupling.label} ({need.via})", path=path)
                for need in self._table_needs(target, properties, regions)
                if need.field not in own
            )
        return needs

    def _fields_read(self, coupling: CouplingSetup) -> tuple[Identifier, ...]:
        """Names of the fields a coupling reads, as the bound physics call them, without repeats.

        One of a role left out is not read. In a role of several physics each one's own
        field is, by the name its setup gives it (ADR 0035).
        """
        labels = {p.label: p for p in self.physics}
        names: list[Identifier] = []
        for read in coupling.interface.reads:
            for slot in coupling.slots:
                if slot.role.name != read.role:
                    continue
                setup = labels.get(slot.physics)
                field = slot.role.field(read.field)
                own = slot.role.solved_by(field, setup.interface) if setup else None
                names.append(read.field if own is None else own.name)
        return tuple(dict.fromkeys(names))

    def _check_labels(self) -> list[Located]:
        problems: list[Located] = []
        if not self.physics:
            problems.append(("the model needs at least one physics", ()))
        if not self.studies:
            problems.append(("the model needs at least one study", ()))
        groups = [
            ("material assignment labels", [m.label for m in self.materials]),
            ("physics labels", [p.label for p in self.physics]),
            ("study names", [s.name for s in self.studies]),
            ("coupling labels", [c.label for c in self.couplings]),
        ]
        for what, names in groups:
            if repeated := _repeated(names):
                problems.append((f"repeated {what}: {', '.join(repeated)}", ()))
        return problems

    def _check_material_regions(self) -> list[Located]:
        problems: list[Located] = []
        owners: dict[Identifier, list[Identifier]] = {}
        for assignment in self.materials:
            where: ProblemPath = ("materials", str(assignment.label), "regions")
            for region in assignment.regions:
                if not self.geometry.has_region(region):
                    problems.append(
                        (
                            f"material assignment {assignment.label}: unknown region {region}; "
                            f"regions: {_listing(self.geometry.region_names)}",
                            where,
                        )
                    )
                owners.setdefault(region, []).append(assignment.label)
        for region, labels in owners.items():
            if len(labels) > 1:
                problems.append(
                    (
                        f"region {region} has more than one material: {_listing(labels)}",
                        ("materials", str(labels[1]), "regions"),
                    )
                )
        return problems

    def _check_physics_references(self) -> list[Located]:
        problems: list[Located] = []
        for setup in self.physics:
            base: ProblemPath = ("physics", str(setup.label))
            # First place each name appears, for the problem's path.
            regions: dict[Identifier, ProblemPath] = {}
            for region in setup.regions:
                regions.setdefault(region, (*base, "regions"))
            for index, source in enumerate(setup.sources):
                for region in source.regions:
                    regions.setdefault(region, (*base, "sources", index, "regions"))
            for region, path in setup.equation_regions:
                regions.setdefault(region, (*base, *path))
            for body in setup.bodies:
                place = (*base, "bodies", str(body.name))
                for region in body.regions:
                    regions.setdefault(region, place)
                if self.geometry.has_region(body.name) and body.regions != (body.name,):
                    problems.append(
                        (
                            f"physics {setup.label}: body {body.name} has the name of a region "
                            "but is not that region alone; give it another name",
                            place,
                        )
                    )
            boundaries: dict[Identifier, ProblemPath] = {}
            for index, condition in enumerate(setup.boundary_conditions):
                for boundary in condition.boundaries:
                    path = (*base, "boundary_conditions", index, "boundaries")
                    boundaries.setdefault(boundary, path)
            for region in setup.referenced_regions:
                if not self.geometry.has_region(region):
                    problems.append(
                        (
                            f"physics {setup.label}: unknown region {region}; "
                            f"regions: {_listing(self.geometry.region_names)}",
                            regions.get(region, base),
                        )
                    )
            for boundary in setup.referenced_boundaries:
                if not self.geometry.has_boundary(boundary):
                    problems.append(
                        (
                            f"physics {setup.label}: unknown boundary {boundary}; "
                            f"boundaries: {_listing(self.geometry.boundary_names)}",
                            boundaries.get(boundary, base),
                        )
                    )
        return problems

    def _check_material_properties(self) -> list[Located]:
        problems: list[Located] = []
        for setup in self.physics:
            specs = setup.interface.material_properties
            if not specs:
                continue
            for region in self.regions_of(setup):
                if not self.geometry.has_region(region):
                    continue  # already reported
                material = self.material_of(region)
                if material is None:
                    needed = _listing(s.name for s in specs if s.required)
                    problems.append(
                        (
                            f"physics {setup.label}: region {region} has no material "
                            f"(needs {needed})",
                            ("physics", str(setup.label)),
                        )
                    )
                    continue
                label = self._assignment_of(region)
                for spec in specs:
                    problems.extend(
                        (message, _property_path(label, spec.name))
                        for message in _check_property(
                            setup,
                            region,
                            material,
                            spec,
                            self._field_units(),
                            self.property_scope(),
                            self.geometry.space,
                        )
                    )
                    problems.extend(
                        (message, _property_path(label, spec.name))
                        for message in self._own_components_read(setup, material, spec)
                    )
        return problems

    def _own_components_read(
        self, setup: PhysicsSetup, material: Material, spec: ParameterSpec
    ) -> Iterator[str]:
        """Refuse a property that reads its physics' own vector field by component (ADR 0063).

        Whether it belongs in Newton's residual is asked by the name of the field.
        """
        if not material.has_property(spec.name):
            return
        for name in material.get_property(spec.name).model.variables:
            if variable := self._own_component(setup, name):
                yield (
                    f"physics {setup.label}: material {material.id}: {spec.name} reads {name}, a "
                    f"component of {variable.name}, which the physics solves itself; it may read "
                    "the coordinates and the fields of other physics, by component too (ADR 0063)"
                )

    def _check_zero_needs_storage(self) -> list[Located]:
        """Refuse a zero that only a storage term everywhere makes harmless (e.g. no diffusion).

        The values of :attr:`ParameterSpec.zero_needs_storage`, zero in some regions of a
        physics, in two cases: a step solves the physics without the storage term of its
        field (stationary, eigenvalue, or any for a quasi-static physics), so nothing
        determines the field there; or the value is positive in other regions, and the
        field, continuous between them, would enter the still ones by a row of cells and
        oscillate. A physics with a contact condition may separate them, so only the first
        case is checked.
        """
        problems: list[Located] = []
        for setup in self.physics:
            step = next(
                (
                    f"study {study.name}, step {number}"
                    for study in self.studies
                    for number, step in enumerate(study.steps, start=1)
                    if (not step.physics or setup.label in step.physics)
                    and (setup.quasi_static or not isinstance(step, Transient))
                ),
                None,
            )
            regions = self.regions_of(setup)
            joined = not any(kind.breaks_field for kind in _condition_kinds(setup))
            found: list[tuple[str, ParameterSpec, tuple[Identifier, ...], ProblemPath]] = []
            for spec in setup.interface.material_properties:
                if not spec.zero_needs_storage:
                    continue
                zeros = tuple(r for r in regions if self._is_zero(setup, r, spec))
                if zeros:
                    path = _property_path(self._assignment_of(zeros[0]), spec.name)
                    found.append((f"physics {setup.label}: {spec.name}", spec, zeros, path))
            for index, source in enumerate(setup.sources):
                for spec in setup.interface.source_type(source.type).parameters:
                    if not spec.zero_needs_storage or spec.name not in source.parameters:
                        continue
                    value = source.parameters.value(spec.name)
                    if isinstance(value, Quantity) and value.si_value == 0:
                        where = f"physics {setup.label}, source {source.type}: {spec.name}"
                        at = ("physics", str(setup.label), "sources", index, str(spec.name))
                        found.append((where, spec, source.regions or regions, at))
            for what, spec, zeros, path in found:
                where = f"{what} is 0 in {_listing(zeros)}"
                if step is not None:
                    problems.append(
                        (
                            f"{where}, and {step} solves the physics without a storage term, so "
                            "nothing determines the field there; use a transient step, or "
                            f"{spec.zero_needs_storage}",
                            path,
                        )
                    )
                elif joined and set(zeros) != set(regions):
                    problems.append(
                        (
                            f"{where} and not in the other regions of the physics, where the "
                            "field is continuous: it would enter by a row of cells and "
                            f"oscillate; {spec.zero_needs_storage}",
                            path,
                        )
                    )
        return problems

    def _is_zero(self, setup: PhysicsSetup, region: Identifier, spec: ParameterSpec) -> bool:
        """Whether a material property reaches the zero its bounds accept, in a region."""
        material = self.material_of(region)
        if material is None:
            return False
        known = (self._field_units(), self.property_scope(), self.geometry.space)
        strict = replace(spec, exclusive_minimum=True)
        return bool(
            _check_property(setup, region, material, strict, *known)
            and not _check_property(setup, region, material, spec, *known)
        )

    def _check_monolithic_conditions(self) -> list[Located]:
        """Refuse an essential value that reads a field solved in the same monolithic block.

        Its row would need the derivative in the other field; the segregated strategy
        evaluates the value again in every sweep (ADR 0018).
        """
        problems: list[Located] = []
        for study in self.studies:
            for number, step in enumerate(study.steps, start=1):
                if isinstance(step, EigenStep):
                    continue
                plan = self.solve_plan(study, step)
                if plan.strategy is not CouplingStrategy.MONOLITHIC:
                    continue
                for group in plan.coupled:
                    for label in group:
                        problems.extend(
                            (
                                f"study {study.name}, step {number}: physics {label}, boundary "
                                f"condition {kind}: the prescribed {name} reads {read}, solved "
                                f"in the same coupled group ({' + '.join(map(str, group))}), "
                                "and the monolithic strategy does not take that; use "
                                "coupling_strategy: segregated",
                                ("studies", str(study.name), "steps", number - 1),
                            )
                            for kind, name, read in self._essential_reads(label, group)
                        )
        return problems

    def _essential_reads(
        self, label: Identifier, group: Iterable[Identifier]
    ) -> list[tuple[Identifier, Identifier, str]]:
        """Return the type, parameter and field of each essential value that reads a group."""
        setup = self.physics_setup(label)
        others = {other for other in group if other != label}
        return [
            (condition.type, name, read)
            for condition in setup.boundary_conditions
            if setup.interface.boundary_condition_type(condition.type).kind.is_essential
            for name, value in condition.parameters.items
            if isinstance(value, Expression)
            for read in value.fields
            if others & set(self.solvers_of(Identifier(read)))
        ]

    def _check_studies(self) -> list[Located]:
        problems: list[Located] = []
        labels = {p.label for p in self.physics}
        reported: set[tuple[Identifier, Identifier, Identifier]] = set()
        for study in self.studies:
            solved: set[Identifier] = set()
            for number, step in enumerate(study.steps, start=1):
                where = f"study {study.name}, step {number}"
                path: ProblemPath = ("studies", str(study.name), "steps", number - 1)
                unknown = [p for p in step.physics if p not in labels]
                if unknown:
                    problems.append(
                        (
                            f"{where}: unknown physics {_listing(unknown)}; "
                            f"physics: {_listing(p.label for p in self.physics)}",
                            (*path, "physics"),
                        )
                    )
                in_step = [p for p in self.physics if not step.physics or p.label in step.physics]
                if isinstance(step, Transient):
                    problems.extend(
                        (message, path)
                        for message in _check_initial_values(where, in_step, solved)
                    )
                    problems.extend(
                        (message, path)
                        for message in _second_order(
                            where, step, in_step, self._with_several_fields(study, step)
                        )
                    )
                    problems.extend(self._check_transient_properties(where, in_step, reported))
                    problems.extend(_check_absolute_tolerance(where, step, in_step, path))
                if isinstance(step, Buckling):
                    problems.extend(
                        (message, path) for message in _buckling_physics(where, in_step, solved)
                    )
                elif isinstance(step, EigenStep):
                    problems.extend(
                        (message, path) for message in _eigen_physics(where, step, in_step)
                    )
                    if isinstance(step, Eigenfrequency) and step.prestress is Prestress.PREVIOUS:
                        problems.extend(
                            (message, path)
                            for message in _prestress_physics(where, in_step, solved)
                        )
                    if isinstance(step, Eigenfrequency) and step.damped:
                        problems.extend(
                            (message, path) for message in _damped_physics(where, in_step)
                        )
                    kind = "eigenfrequency" if isinstance(step, Eigenfrequency) else "eigenvalue"
                    problems.extend(
                        self._check_transient_properties(where, in_step, reported, f"{kind} steps")
                    )
                if not unknown:
                    problems.extend(self._check_step_plan(study, step, number, solved))
                if not isinstance(step, EigenStep):  # a mode shape is not a state
                    solved.update(p.label for p in in_step)
        return problems

    def _check_couplings(self) -> list[Located]:
        """Check couplings against physics, regions and materials (ADR 0018, rules 1-3, 6)."""
        problems: list[Located] = []
        labels = {p.label: p for p in self.physics}
        seen: dict[tuple[Identifier, frozenset[Identifier], str | None], Identifier] = {}
        for coupling in self.couplings:
            where = f"coupling {coupling.label}"
            base: ProblemPath = ("couplings", str(coupling.label))
            interface = coupling.interface
            bound = True
            for slot in coupling.slots:
                role, label = slot.role, slot.physics
                path: ProblemPath = (*base, "physics", str(role.name))
                if slot.key is not None:
                    path = (*path, slot.key)
                setup = labels.get(label)
                if setup is None:
                    problems.append(
                        (
                            f"{where}: role {slot.name} is bound to unknown physics {label}; "
                            f"physics: {_listing(labels)}",
                            path,
                        )
                    )
                    bound = False
                    continue
                if role.physics_types and setup.interface.name not in role.physics_types:
                    problems.append(
                        (
                            f"{where}: role {slot.name} takes physics of type "
                            f"{_listing(role.physics_types)}, but {label} is "
                            f"{setup.interface.name}",
                            path,
                        )
                    )
                    if role.several:  # its field would only be reported again
                        bound = False
                        continue
                solved = {v.name: v for v in setup.interface.variables}
                for variable in role.fields:
                    own = role.solved_by(variable, setup.interface)
                    if own is None:
                        problems.append(
                            (
                                f"{where}: role {slot.name} needs a physics that solves "
                                f"{variable.name} ({variable.unit}), but {label} solves "
                                f"{_listing(solved)}{f'; {role.hint}' if role.hint else ''}",
                                path,
                            )
                        )
                        bound = False
                    elif own.dimension != variable.dimension:
                        problems.append(
                            (
                                f"{where}: role {slot.name} needs {variable.name} with the "
                                f"dimension of {variable.unit!r}, but {label} solves it in "
                                f"{own.unit!r}",
                                path,
                            )
                        )
                        bound = False
                if problem := _residual_problem(where, slot.name, role, label, setup.interface):
                    problems.append((problem, path))
            data = None if coupling.data is None else coupling.data.sha256
            key = (interface.name, frozenset(coupling.physics), data)
            if key in seen:
                problems.append(
                    (
                        f"{where}: {interface.name} between {_listing(coupling.physics)} is "
                        f"already given as coupling {seen[key]}",
                        base,
                    )
                )
            seen.setdefault(key, coupling.label)
            if bound:
                problems.extend(self._check_coupling_regions(coupling))
        return problems

    def _check_coupling_regions(self, coupling: CouplingSetup) -> list[Located]:
        """Coupling regions inside every bound physics, not empty, with the properties read."""
        where = f"coupling {coupling.label}"
        path: ProblemPath = ("couplings", str(coupling.label), "regions")
        labels = {p.label: p for p in self.physics}
        problems: list[Located] = []
        for region in coupling.regions:
            if not self.geometry.has_region(region):
                problems.append(
                    (
                        f"{where}: unknown region {region}; "
                        f"regions: {_listing(self.geometry.region_names)}",
                        path,
                    )
                )
                continue
            outside = [
                str(label)
                for label in coupling.physics
                if region not in self.regions_of(labels[label])
            ]
            if outside:
                problems.append(
                    (f"{where}: region {region} is outside physics {_listing(outside)}", path)
                )
        regions = self.coupling_regions(coupling)
        if not regions:
            problems.append(
                (
                    f"{where}: the physics {_listing(coupling.physics)} share no region, so the "
                    "coupling acts nowhere",
                    ("couplings", str(coupling.label)),
                )
            )
        if problems:
            return problems
        for slot in coupling.slots:
            role, setup = slot.role, labels[slot.physics]
            for region in regions:
                material = self.material_of(region)
                if material is None:
                    if role.material_properties:
                        problems.append(
                            (
                                f"{where}: region {region} has no material (the coupling reads "
                                f"{_listing(p.name for p in role.material_properties)})",
                                path,
                            )
                        )
                    continue
                label = self._assignment_of(region)
                for spec in role.material_properties:
                    at = _property_path(label, spec.name)
                    problems.extend(
                        (f"coupling {coupling.label}, role {slot.name}: {message}", at)
                        for message in _check_property(
                            setup,
                            region,
                            material,
                            spec,
                            self._field_units(),
                            self.property_scope(),
                            self.geometry.space,
                        )
                    )
        return problems

    def _check_state_variables(self) -> list[Located]:
        """Check each state variable (ADR 0042): name, carrier, regions, rate and initial value."""
        problems: list[Located] = []
        labels = {p.label: p for p in self.physics}
        solved = {v.name for p in self.physics for v in p.interface.variables}
        reserved = {*COORDINATES, TIME, TABLE_TIME, *CONSTANTS}
        for name in _repeated(s.name for s in self.state_variables):
            brought = [s for s in self.state_variables if str(s.name) == name and s.origin]
            hint = self._naming_hint(brought[-1]) if brought else ""
            msg = f"state variable {name} is declared more than once{hint}"
            problems.append((msg, brought[-1].origin if brought else ()))
        for spec in self.state_variables:
            path: ProblemPath = spec.origin or ("state_variables", str(spec.name))
            where = f"state variable {spec.name}"
            if spec.origin and (
                str(spec.name) in RESERVED_FIELD_NAMES or not str(spec.name).isidentifier()
            ):
                msg = (
                    f"{where}: not a valid name for an expression variable (letters, digits "
                    f"and _, not a coordinate, a function or a constant)"
                    f"{self._naming_hint(spec)}"
                )
                problems.append((msg, path))
                continue
            if spec.name in solved or str(spec.name) in reserved:
                what = "a solved field" if spec.name in solved else "a reserved name"
                problems.append((f"{where}: {spec.name} is {what}; choose another name", path))
                continue
            carrier = labels.get(spec.physics)
            if carrier is None:
                msg = f"{where}: unknown physics {spec.physics}; physics: {_listing(labels)}"
                problems.append((msg, (*path, "physics")))
                continue
            covered = set(self.regions_of(carrier))
            for region in () if spec.origin else spec.regions:  # a source's are checked with it
                if region not in self.geometry.region_names:
                    problems.append((f"{where}: unknown region {region}", (*path, "regions")))
                elif region not in covered:
                    msg = (
                        f"{where}: region {region} is outside physics {carrier.label} "
                        f"(regions: {_listing(self.regions_of(carrier))})"
                    )
                    problems.append((msg, (*path, "regions")))
            key, definition = spec.definition
            try:
                found = check(definition, self.state_scope(spec))
            except DomainError as error:
                problems.append((f"{where}: {key}: {error}", (*path, key)))
            else:
                keeps = spec.maximum is not None
                if found.dimension != (spec.dimension if keeps else spec.rate_dimension):
                    msg = (
                        f"{where}: the {key} has the dimension of {found.dimension}, not that "
                        f"of {spec.unit}{'' if keeps else ' per second'}"
                    )
                    problems.append((msg, (*path, key)))
                read = [name for name in definition.fields if self._is_state(name)]
                if keeps and read:
                    msg = (
                        f"{where}: the maximum reads the state variable {_listing(read)}, which "
                        "is not available yet; write it with the fields (ADR 0068)"
                    )
                    problems.append((msg, (*path, key)))
            if isinstance(spec.initial, Expression):
                try:
                    initial = check(spec.initial, Scope.of({}, self.geometry.space.coordinates))
                except DomainError as error:
                    problems.append((f"{where}: initial: {error}", (*path, "initial")))
                else:
                    if (
                        initial.dimension != spec.dimension
                        or Dependence.TIME in initial.depends_on
                    ):
                        msg = (
                            f"{where}: the initial value must be in {spec.unit} and may vary "
                            "only in space"
                        )
                        problems.append((msg, (*path, "initial")))
        return problems

    def _naming_hint(self, spec: StateVariableSpec) -> str:
        """How to name a state variable a source brings (ADR 0061)."""
        setup = self.physics_setup(spec.physics)
        source = setup.sources[int(spec.origin[-1])]
        state = setup.interface.source_type(source.type).state
        assert state is not None
        return f"; name it with {state.parameter} in the source {source.type}"

    def _check_events(self) -> list[Located]:
        """Check the global variables and the events (ADR 0043)."""
        problems: list[Located] = []
        taken = {str(n) for n in self._field_units()} | {*COORDINATES, TIME, TABLE_TIME}
        taken |= set(CONSTANTS)
        for name in _repeated(g.name for g in self.global_variables):
            problems.append((f"global variable {name} is declared more than once", ()))
        for variable in self.global_variables:
            if str(variable.name) in taken:
                msg = f"global variable {variable.name}: the name is taken; choose another"
                problems.append((msg, ("global_variables", str(variable.name))))
        globals_ = {g.name: g for g in self.global_variables}
        labels = {p.label: p for p in self.physics}
        probes = {p.name: p for p in self.probes}
        for name in _repeated(e.name for e in self.events):
            problems.append((f"event {name} is declared more than once", ()))
        for event in self.events:
            path: ProblemPath = ("events", str(event.name))
            where = f"event {event.name}"
            setup = labels.get(event.physics)
            if setup is None:
                msg = f"{where}: unknown physics {event.physics}; physics: {_listing(labels)}"
                problems.append((msg, (*path, "physics")))
                continue
            marched = any(
                isinstance(step, Transient) and (not step.physics or setup.label in step.physics)
                for study in self.studies
                for step in study.steps
            )
            if marched and any(kind.breaks_field for kind in _condition_kinds(setup)):
                msg = (
                    f"{where}: events are not available yet for a physics with a condition that "
                    f"breaks its field on an interface, such as {setup.label} (ADR 0020, "
                    "ADR 0043)"
                )
                problems.append((msg, (*path, "physics")))
            target = globals_.get(event.target)
            if target is None:
                msg = (
                    f"{where}: {event.target} is not a global variable; declared: "
                    f"{_listing(globals_) or 'none'}"
                )
                problems.append((msg, (*path, "set")))
            if event.probe is not None and not isinstance(probes.get(event.probe), PointProbe):
                msg = f"{where}: {event.probe} is not a point probe of the model"
                problems.append((msg, (*path, "probe")))
            if event.region is not None and event.region not in self.regions_of(setup):
                msg = (
                    f"{where}: region {event.region} is not a region of physics "
                    f"{setup.label} (regions: {_listing(self.regions_of(setup))})"
                )
                problems.append((msg, (*path, "region")))
            try:
                checked = check(event.value, self._reading_scope())
            except DomainError as error:
                problems.append((f"{where}: value: {error}", (*path, "value")))
                continue
            if target is not None and checked.dimension != target.dimension:
                msg = (
                    f"{where}: the value has the dimension of {checked.dimension}, not that of "
                    f"{target.name} ({target.unit})"
                )
                problems.append((msg, (*path, "value")))
        return problems

    def _field_units(self) -> dict[Identifier, FieldVariable]:
        """Every field solved in the model, by name (the first physics that solves it)."""
        units: dict[Identifier, FieldVariable] = {}
        for setup in self.physics:
            for variable in setup.interface.variables:
                units.setdefault(variable.name, variable)
        for spec in self.state_variables:  # ADR 0042
            units.setdefault(spec.name, FieldVariable(spec.name, spec.unit))
        return units

    def _never_read(self, need: FieldNeed) -> bool:
        """Whether a need comes from a property of a material that no step of its physics reads.

        The physics says so (``PhysicsInterface.may_read``). What a coupling reads is always a
        need, and so is every property of a physics that no step solves.
        """
        if not need.via.startswith("material "):  # a coupling may name a physics that is not there
            return False
        return not self.may_read(self.physics_setup(need.physics), need.via.rpartition(": ")[2])

    def may_read(self, setup: PhysicsSetup, name: Identifier | str) -> bool:
        """Whether a step of the model may read a material property of a physics.

        Only what the physics is sure not to read counts as not read
        (:attr:`PhysicsInterface.may_read`); what the couplings read is not looked at.
        """
        may_read = setup.interface.may_read
        if may_read is None:
            return True
        steps = [
            step
            for study in self.studies
            for step in study.steps
            if not step.physics or setup.label in step.physics
        ]
        return not steps or any(may_read(setup, str(name), step) for step in steps)

    def _check_field_needs(self) -> list[Located]:
        """Each field read from another physics is solved by exactly one (ADR 0018, rule 4)."""
        problems: list[Located] = []
        units = self._field_units()
        for setup in self.physics:  # ADR 0063
            for component in self._components_of(setup):
                units.setdefault(component.name, component)
        reported: set[tuple[Identifier, Identifier, str]] = set()
        for need in self.field_needs():
            key = (need.physics, need.field, need.via)
            if key in reported:
                continue
            reported.add(key)
            solvers = [s for s in self.solvers_of(need.field) if s != need.physics]
            where = f"physics {need.physics}: {need.via}"
            if (
                not solvers
                and need.via.startswith(("event ", "state variable ", "material "))
                and self._own_component(self.physics_setup(need.physics), need.field)
            ):
                continue  # a component of its own field: a material is refused with its property
            if not solvers and self._never_read(need):
                continue
            if not solvers and need.via.startswith("material "):
                problems.append(
                    (
                        f"{where} is tabulated in {need.field}, which the physics "
                        f"{need.physics} does not solve, nor any other physics of the model; "
                        f"fields: {_listing(units)}",
                        need.path,
                    )
                )
            elif not solvers:
                problems.append(
                    (
                        f"{where} reads {need.field}, which no other physics of the model "
                        f"solves; fields: {_listing(units)}",
                        need.path,
                    )
                )
            elif len(solvers) > 1:
                problems.append(
                    (
                        f"{where} reads {need.field}, which is solved by more than one "
                        f"physics ({_listing(solvers)}); which one is meant is ambiguous",
                        need.path,
                    )
                )
        for setup in self.physics:
            for variable in setup.other_fields:
                if variable.name in self.own_fields(setup):  # a state it carries (ADR 0042)
                    continue
                solvers = [s for s in self.solvers_of(variable.name) if s != setup.label]
                given = units.get(variable.name)
                if not solvers or given is None:
                    problems.append(
                        (
                            f"physics {setup.label}: no other physics solves {variable.name}",
                            ("physics", str(setup.label)),
                        )
                    )
                elif given.dimension != variable.dimension:
                    problems.append(
                        (
                            f"physics {setup.label}: {variable.name} is solved in "
                            f"{given.unit!r}, not {variable.unit!r}",
                            ("physics", str(setup.label)),
                        )
                    )
        return problems

    def _check_step_plan(
        self,
        study: Study,
        step: Step,
        number: int,
        solved: set[Identifier],
    ) -> list[Located]:
        """Fields read by the step are solved by it or before it; strategy and steps allowed.

        ADR 0018, rules 5 and 8: a field a physics of the step reads must be
        solved in the step or by an earlier step of the study (it is then held
        at that result). Both strategies, ``segregated`` and ``monolithic``, are
        allowed, with fixed or adaptive steps (also with inertia, ADR 0028).
        """
        where = f"study {study.name}, step {number}"
        path: ProblemPath = ("studies", str(study.name), "steps", number - 1)
        labels = {p.label for p in self.physics}
        in_step = [label for label in (step.physics or tuple(labels)) if label in labels]
        problems: list[Located] = []
        reported: set[tuple[Identifier, Identifier]] = set()
        for need in self.field_needs():
            if need.physics not in in_step or (need.physics, need.field) in reported:
                continue
            solvers = [s for s in self.solvers_of(need.field) if s != need.physics]
            if len(solvers) != 1:
                continue  # reported by _check_field_needs
            if solvers[0] in in_step or solvers[0] in solved:
                continue
            reported.add((need.physics, need.field))
            problems.append(
                (
                    f"{where} solves {need.physics}, but {need.via} needs {need.field} "
                    f"(solved by {solvers[0]}), which no step up to it solves; add "
                    f"{solvers[0]} to this step or to an earlier one",
                    (*path, "physics"),
                )
            )
        plan = self.solve_plan(study, step)
        coupled = plan.coupled
        receivers = [label for label in in_step if self.couplings_into(label)]
        problems.extend(
            (f"{where}: {message}", (*path, "physics"))
            for message in self._broken_refusals(step, plan)
        )
        problems.extend(
            (f"{where}: {message}", (*path, "solver", "picard_iterations"))
            for message in self._picard_refusals(step, in_step)
        )
        if isinstance(step, EigenStep):
            readers = [
                need.physics
                for need in self.field_needs()
                if need.physics in in_step
                and any(s in in_step and s != need.physics for s in self.solvers_of(need.field))
            ]
            joined = sorted({*receivers, *readers, *(p for g in coupled for p in g)})
            if joined:
                problems.append(
                    (
                        f"{where}: an eigenvalue step solves each physics on its own; "
                        f"{_listing(joined)} read fields of, or are coupled with, physics of the "
                        "same step (coupled eigenproblems wait for monolithic blocks, ADR 0028); "
                        "solve the other physics in an earlier step",
                        (*path, "physics"),
                    )
                )
            problems.extend(
                (f"{where}: {message}", path)
                for label in in_step
                if label not in joined
                for message in self.eigen_read_refusals(label)
            )
            problems.extend(
                (f"{where}: {message}", path)
                for label in in_step
                for message in (
                    self.reversed_stress_refusal(label, step),
                    self.damped_constraint_refusal(label, step),
                )
                if message
            )
            return problems
        if step.solver.linear_solver is LinearSolver.FIELDSPLIT:
            fields = any(p.several_fields for p in self.physics if p.label in in_step)
            problems.extend(
                _check_fieldsplit(where, path, plan, step.solver.split, several_fields=fields)
            )
        problems.extend(
            (f"{where}: {message}", (*path, "physics"))
            for message in (
                *self._coupled_refusals(step, plan),
                *self._transient_refusals(step, plan),
            )
        )
        states = [
            refusal
            for cluster in self.solve_order(step, plan)
            for refusal in self.state_reads_across_meshes(step, [p for g in cluster for p in g])
        ]
        if states:  # but those said already of the regions
            said = {at for _, at in (*self._check_reads(), *self.reads_across_parts(in_step))}
            problems.extend((f"{where}: {text}", at) for text, at in states if at not in said)
        return problems

    def _check_varying_values(self) -> list[Located]:
        """Check expressions and tables against the model (ADR 0015)."""
        problems: list[Located] = []
        transient = {
            p.label
            for study in self.studies
            for step in study.steps
            if isinstance(step, Transient)
            for p in self.physics
            if not step.physics or p.label in step.physics
        }
        for setup in self.physics:
            scope = setup.scope(self.geometry.space.coordinates)
            for item in setup.varying_values:
                assert isinstance(item.value, Expression)
                where = f"physics {setup.label}, {item.owner}: {item.name}"
                path: ProblemPath = ("physics", str(setup.label), *item.path)
                try:
                    checked = check(item.value, setup.value_scope(item, scope))
                except ExpressionError as error:
                    problems.append((f"{where}: {error}", path))
                    continue
                if Dependence.TIME in checked.depends_on and setup.label not in transient:
                    problems.append(
                        (
                            f"{where} varies in time, but no transient step solves physics "
                            f"{setup.label} (in stationary steps t is the end of the previous "
                            "step, or 0 s)",
                            path,
                        )
                    )
                table = item.value.table
                if (
                    table is not None
                    and table.variable == TABLE_TIME
                    and table.extrapolation is Extrapolation.ERROR
                ):
                    problems.extend(
                        (f"{where}: {message}", path)
                        for message in self._uncovered_times(setup, table.points)
                    )
            problems.extend(self._open_tables(setup))
        return problems

    def _check_mesh(self) -> list[Located]:
        """Check that the mesh refinements name declared regions and boundaries (RF-05)."""
        return [
            (message, ("mesh", *path))
            for message, path in self.mesh.reference_problems(self.geometry)
        ]

    def _check_adaptive(self) -> list[Located]:
        """Check that the mesh can be refined for this model (ADR 0062).

        Stationary steps, and transient ones (ADR 0071), in 2D or 3D, with no periodic
        condition, state variable or co-simulation; each physics as
        :meth:`_not_adaptive` and, in time, :meth:`_not_adaptive_in_time` say.
        """
        if self.mesh.adaptive is None or not self.physics:
            return []
        steps = [step for study in self.studies for step in study.steps]
        refused = [
            reason
            for present, reason in (
                (self.geometry.space.dimension < 2, "a 1d model"),
                (
                    not all(isinstance(step, Stationary | Transient) for step in steps),
                    "an eigenvalue or buckling step",
                ),
                (bool(self.constraints), "periodic constraints"),
                (bool(self.state_variables), "state variables"),
                (self.co_simulation is not None, "co-simulation"),
            )
            if present
        ]
        refused += [reason for setup in self.physics for reason in self._not_adaptive(setup)]
        refused += [
            reason
            for setup in self.physics
            if any(
                isinstance(step, Transient) and (not step.physics or setup.label in step.physics)
                for step in steps
            )
            for reason in self._not_adaptive_in_time(setup)
        ]
        refused += [
            f"the coupling type {c.interface.name}, whose error estimate was not verified,"
            for c in self.couplings
            if not c.interface.adaptive_mesh
        ]
        return [
            (f"mesh adaptive does not support {reason} yet (ADR 0062)", ("mesh", "adaptive"))
            for reason in dict.fromkeys(refused)
        ]

    @staticmethod
    def _not_adaptive_in_time(setup: PhysicsSetup) -> list[str]:
        """Say why the error of a physics is not estimated in a transient step (ADR 0071)."""
        if setup.inertial:
            return ["inertia (a second-order time derivative)"]
        interface = setup.interface
        unverified = [
            f"{option.name} {setup.option(option.name)}"
            for option in interface.options
            if setup.option(option.name) in option.not_adaptive_transient
        ]
        if interface.adaptive_mesh and not interface.adaptive_transient:
            unverified = [f"the physics type {interface.name}"]
        return [
            f"a transient step with {what}, whose error estimate was not verified there,"
            for what in unverified
        ]

    @staticmethod
    def _not_adaptive(setup: PhysicsSetup) -> list[str]:
        """Say why the error of a physics is not estimated: it takes one field, with no contact."""
        kinds = [
            setup.interface.boundary_condition_type(c.type).kind for c in setup.boundary_conditions
        ]
        unverified = [
            f"{option.name} {setup.option(option.name)}"
            for option in setup.interface.options
            if setup.option(option.name) in option.not_adaptive
        ]
        return [
            reason
            for present, reason in (
                (len(setup.interface.variables) > 1, "a physics that solves several fields"),
                (
                    not setup.interface.adaptive_mesh,
                    f"the physics type {setup.interface.name}, whose error estimate was not "
                    "verified,",
                ),
                (
                    setup.interface.adaptive_mesh and bool(unverified),
                    f"{' and '.join(unverified)}, whose error estimate was not verified,",
                ),
                (any(kind.breaks_field for kind in kinds), "a contact condition"),
            )
            if present
        ]

    def _check_probes(self) -> list[Located]:
        """Check probe names and coordinates against the space (ADR 0019)."""
        problems: list[Located] = []
        if repeated := _repeated(p.name for p in self.probes):
            problems.append((f"repeated probe names: {', '.join(repeated)}", ("probes",)))
        space = self.geometry.space
        for probe in self.probes:
            path: ProblemPath = ("probes", str(probe.name), probe.kind)
            if probe.dimension != space.dimension:
                problems.append(
                    (
                        f"probe {probe.name}: a {space.value} model needs "
                        f"{space.dimension} coordinate(s) ({', '.join(space.coordinates)}), "
                        f"got {probe.dimension}",
                        path,
                    )
                )
            elif space is Space.AXISYMMETRIC and any(p[0] < 0 for p in probe.ends):
                problems.append((f"probe {probe.name}: the radius r must not be negative", path))
        return problems

    def _check_region_integrals(self) -> list[Located]:
        """Check each region integral: expression, physics and regions (ADR 0041)."""
        problems: list[Located] = []
        scope = self.integral_scope()
        for integral in self.output.region_integrals:
            path: ProblemPath = ("output", "region_integrals", str(integral.name))
            try:
                check(integral.expression, scope)
            except DomainError as error:
                msg = f"region integral {integral.name}: {error}"
                problems.append((msg, (*path, "expression")))
                continue
            try:
                setup = self.integral_physics(integral)
            except DomainError as error:
                problems.append((str(error), (*path, "physics")))
                continue
            known = set(self.regions_of(setup))
            for region in integral.regions:
                if region not in self.geometry.region_names:
                    msg = f"region integral {integral.name}: unknown region {region}"
                    problems.append((msg, (*path, "regions")))
                elif region not in known:
                    msg = (
                        f"region integral {integral.name}: region {region} is outside physics "
                        f"{setup.label} (regions: {_listing(self.regions_of(setup))})"
                    )
                    problems.append((msg, (*path, "regions")))
        return problems

    def _check_boundary_integrals(self) -> list[Located]:
        """Check each boundary integral: expression, physics, boundaries and side (ADR 0093)."""
        problems: list[Located] = []
        scope = self.integral_scope()
        for integral in self.output.boundary_integrals:
            path: ProblemPath = ("output", "boundary_integrals", str(integral.name))
            try:
                check(integral.expression, scope)
            except DomainError as error:
                problems.append((f"{integral.label}: {error}", (*path, "expression")))
                continue
            try:
                setup = self.integral_physics(integral)
            except DomainError as error:
                problems.append((str(error), (*path, "physics")))
                continue
            reported = {
                str(name)
                for name in (
                    *setup.interface.boundary_flows,
                    *setup.interface.boundary_integrals,
                )
            }
            own = str(integral.name)
            if own in reported or (own.endswith(AXIS_ENDINGS) and own[:-2] in reported):
                msg = (
                    f"{integral.label}: physics {setup.label} already reports {own} on its "
                    "boundaries; give the integral another name"
                )
                problems.append((msg, path))
            side = integral.side
            if side is not None and side not in self.regions_of(setup):
                msg = (
                    f"{integral.label}: side {side} is not a region of physics {setup.label} "
                    f"(regions: {_listing(self.regions_of(setup))})"
                )
                problems.append((msg, (*path, "side")))
                continue
            for name in integral.boundaries:
                if not self.geometry.has_boundary(name):
                    msg = f"{integral.label}: unknown boundary {name}"
                    problems.append((msg, (*path, "boundaries")))
                    continue
                sides = self.geometry.boundary(name).sides
                if sides is None:
                    continue
                role = self.face_role(setup, name)
                if role is FaceRole.OUTSIDE:
                    msg = (
                        f"{integral.label}: interface {name} is outside physics {setup.label} "
                        f"(regions: {_listing(self.regions_of(setup))})"
                    )
                    problems.append((msg, (*path, "boundaries")))
                elif side is None and role is FaceRole.INTERNAL:
                    msg = (
                        f"{integral.label}: on interface {name} a gradient has a value on each "
                        f"side; say which one to take with side: {sides[0]} or side: {sides[1]}"
                    )
                    problems.append((msg, path))
                elif side is not None and side not in sides:
                    msg = (
                        f"{integral.label}: side {side} does not touch interface {name}, which "
                        f"lies between {sides[0]} and {sides[1]}"
                    )
                    problems.append((msg, (*path, "side")))
        return problems

    def broken_integrals_refusal(self, label: Identifier | str) -> str | None:
        """Say why a field that jumps, solved on its own, has no boundary integrals (ADR 0093).

        ``None`` if none is asked for with the physics, or no condition breaks its field. In
        a coupled group (:meth:`solved_coupled`) they are evaluated. The validation and the
        solver both use it.
        """
        setup = self.physics_setup(label)
        asked = self.boundary_integrals_of(setup) if setup.breaking_conditions else ()
        if not asked:
            return None
        return (
            f"physics {setup.label}: boundary integrals ({_listing([i.name for i in asked])}) are "
            "not evaluated on a field that jumps on an interface "
            f"({_listing(setup.breaking_conditions)}) yet; leave them out, or mesh the layer "
            "that the condition stands for (ADR 0093)"
        )

    def _check_placements(self) -> list[Located]:
        """Check where conditions go (ADR 0020 rules 3, 5, 6, refined by ADR 0025 rule 1).

        An outer boundary of the model and a one-sided interface are outer faces
        for the physics: ``OUTER`` and ``ANY`` types; an interface with both sides
        in the physics is internal: ``INTERFACE`` and ``ANY`` types; an interface
        with no side in it takes no condition of the physics.
        """
        problems: list[Located] = []
        for setup in self.physics:
            covered = set(self.regions_of(setup))
            for index, condition in enumerate(setup.boundary_conditions):
                where = f"physics {setup.label}, boundary condition {condition.type}"
                path: ProblemPath = (
                    "physics",
                    str(setup.label),
                    "boundary_conditions",
                    index,
                )
                at: ProblemPath = (*path, "boundaries")
                placement = setup.interface.boundary_condition_type(condition.type).placement
                on_interface = False
                for name in condition.boundaries:
                    if not self.geometry.has_boundary(name):
                        continue  # already reported
                    boundary = self.geometry.boundary(name)
                    role = self.face_role(setup, name)
                    if role is FaceRole.OUTSIDE:
                        assert boundary.sides is not None
                        problems.append(
                            (
                                f"{where}: interface {boundary.name} lies between "
                                f"{boundary.sides[0]} and {boundary.sides[1]}, outside the "
                                f"regions of physics {setup.label} "
                                f"({_listing(self.regions_of(setup))})",
                                at,
                            )
                        )
                        continue
                    if role is FaceRole.ONE_SIDED and placement is Placement.INTERFACE:
                        assert boundary.sides is not None
                        outside = [side for side in boundary.sides if side not in covered]
                        problems.append(
                            (
                                f"{where}: interface {boundary.name} is between "
                                f"{boundary.sides[0]} and {boundary.sides[1]}, but physics "
                                f"{setup.label} does not cover {_listing(outside)}",
                                at,
                            )
                        )
                        continue
                    if role is not FaceRole.ONE_SIDED and not placement.allows(
                        interface=boundary.is_interface
                    ):
                        problems.append((_misplaced(where, boundary.name, placement), at))
                        continue
                    on_interface = on_interface or role is FaceRole.INTERNAL
                if on_interface:
                    problems.extend(self._field_dependent(setup, index, where, path))
        return problems

    def _check_constraints(self) -> list[Located]:
        """Check the periodic constraints against the geometry and the physics (ADR 0052).

        Each constraint names outer boundaries of the geometry; a boundary is
        the target of at most one constraint in each physics (a potential may be
        antiperiodic where the temperature is periodic); the map has the dimension of the
        space (no constraint in ``1d`` other than a translation, only a
        translation along ``z`` in ``2d_axisymmetric``); each listed physics
        exists. For every physics the constraint applies to: no boundary
        condition on a source or target boundary, and, if a stationary step
        solves it, at least one Dirichlet or Robin condition elsewhere (a field
        with only natural conditions and periodic sides is known up to a
        constant), unless an antiperiodic constraint already rules that out. No
        constraint on a physics of a coupled group solved monolithic or on one whose field a
        condition breaks, and no antiperiodic one on a physics with several fields; those a
        coupled group does not take are refused by :meth:`coupled_fields_refusal`.
        """
        problems: list[Located] = []
        space = self.geometry.space
        labels = {setup.label for setup in self.physics}
        targets: dict[Identifier, list[PeriodicConstraint]] = {}
        for twice in _repeated(c.name for c in self.constraints):
            problems.append((f"constraint {twice} is declared more than once", ("constraints",)))
        for constraint in self.constraints:
            where = f"constraint {constraint.name}"
            path: ProblemPath = ("constraints", str(constraint.name))
            for side in ("source", "target"):
                for name in getattr(constraint, side):
                    if not self.geometry.has_boundary(name):
                        problems.append(
                            (
                                f"{where}: unknown boundary {name}; boundaries: "
                                f"{_listing(self.geometry.boundary_names)}",
                                (*path, side),
                            )
                        )
                    elif self.geometry.boundary(name).is_interface:
                        problems.append(
                            (
                                f"{where}: {name} is an interface; a periodic side must be an "
                                "outer boundary",
                                (*path, side),
                            )
                        )
            for name in constraint.target:
                others = targets.setdefault(name, [])
                clashing = [
                    other.name
                    for other in others
                    if not (constraint.physics and other.physics)
                    or set(constraint.physics) & set(other.physics)
                ]
                if clashing:
                    problems.append(
                        (
                            f"{where}: boundary {name} is already the target of constraint "
                            f"{clashing[0]}; a boundary follows at most one source in each "
                            "physics",
                            (*path, "target"),
                        )
                    )
                others.append(constraint)
            problems.extend((m, path) for m in _transform_problems(where, constraint, space))
            for label in constraint.physics:
                if label not in labels:
                    problems.append(
                        (
                            f"{where}: unknown physics {label}; physics: {_listing(labels)}",
                            (*path, "physics"),
                        )
                    )
            for setup in self.physics:
                if constraint.applies_to(setup.label):
                    problems.extend(self._constrained_setup(constraint, setup))
        problems.extend(self._check_constrained_definiteness())
        problems.extend(self._check_constrained_groups())
        return problems

    def _check_constrained_groups(self) -> list[Located]:
        """Refuse a constrained physics in a coupled group solved monolithic (ADR 0052)."""
        problems: list[Located] = []
        for study in self.studies:
            for number, step in enumerate(study.steps, start=1):
                plan = self.solve_plan(study, step)
                if isinstance(step, EigenStep) or (
                    plan.strategy is not CouplingStrategy.MONOLITHIC
                ):
                    continue
                for group in plan.coupled:
                    problems.extend(
                        (
                            f"study {study.name}, step {number}: physics {label}, with the "
                            f"periodic constraint(s) "
                            f"{_listing(c.name for c in self.constraints_of(label))}, is in the "
                            f"coupled group {' + '.join(map(str, group))}, solved monolithic, "
                            "which does not take constraints yet (ADR 0052); use "
                            "coupling_strategy: segregated",
                            ("studies", str(study.name), "steps", number - 1),
                        )
                        for label in group
                        if self.constraints_of(label)
                    )
        return problems

    def _constrained_setup(
        self, constraint: PeriodicConstraint, setup: PhysicsSetup
    ) -> list[Located]:
        """Check one physics a constraint applies to: no condition on its two sides."""
        problems: list[Located] = []
        where = f"constraint {constraint.name}"
        sides = set(constraint.boundaries)
        kinds = _condition_kinds(setup)
        natural = {BoundaryConditionKind.NEUMANN, BoundaryConditionKind.ROBIN}
        inside = any(
            _condition_kinds(setup, condition) & natural
            and self.geometry.has_boundary(name)
            and self.geometry.boundary(name).is_interface
            and self.face_role(setup, name) is FaceRole.INTERNAL
            for condition in setup.boundary_conditions
            for name in condition.boundaries
        )
        unsupported = [
            reason
            for present, reason in (
                (setup.mixed, "is solved with a mixed formulation"),
                (any(kind.breaks_field for kind in kinds), "has a contact condition"),
                (inside, "has a source or a flux on an interface inside it"),
            )
            if present
        ]
        problems.extend(
            (
                f"{where}: physics {setup.label} {reason}, which a periodic constraint does not "
                "support yet (ADR 0052); if the constraint is meant for other physics, list "
                "them in its physics:",
                ("constraints", str(constraint.name)),
            )
            for reason in unsupported
        )
        if constraint.antiperiodic and (refusal := self.antiperiodic_refusal(setup.label)):
            problems.append((refusal, ("constraints", str(constraint.name), "antiperiodic")))
        for index, condition in enumerate(setup.boundary_conditions):
            for name in condition.boundaries:
                if name in sides:
                    problems.append(
                        (
                            f"physics {setup.label}, boundary condition {condition.type}: "
                            f"boundary {name} is periodic in {where}; remove the condition "
                            "there (the constraint already sets the field on it)",
                            ("physics", str(setup.label), "boundary_conditions", index),
                        )
                    )
        return problems

    def antiperiodic_refusal(self, label: Identifier | str) -> str | None:
        """Say why a physics with several fields takes no antiperiodic constraint (ADR 0052).

        ``None`` if it has none, and for a physics with one field. The validation and the
        solver both use it.
        """
        reversing = [c.name for c in self.constraints_of(label) if c.antiperiodic]
        if not reversing:
            return None
        return self.physics_setup(label).several_fields_refusal(
            f"with an antiperiodic constraint ({_listing(reversing)})",
            "every field and term would have to change sign with it (ADR 0052)",
        )

    def _check_constrained_definiteness(self) -> list[Located]:
        """Refuse a constrained physics solved without storage with only natural conditions.

        In a stationary step, and in a transient one if the physics is quasi-static.
        """
        problems: list[Located] = []
        steps = [step for study in self.studies for step in study.steps]
        for setup in self.physics:
            constrained = self.constraints_of(setup.label)
            if not constrained or setup.interface.holds_level:
                continue
            vector = any(v.rank is FieldRank.VECTOR for v in setup.interface.variables)
            if any(c.fixes_constants(vector=vector) for c in constrained):
                continue
            solving = [s for s in steps if not s.physics or setup.label in s.physics]
            if any(isinstance(step, Stationary) for step in solving):
                how = "stationary"
            elif setup.quasi_static and any(isinstance(step, Transient) for step in solving):
                how = "quasi-static"
            else:
                continue
            if _condition_kinds(setup) & {
                BoundaryConditionKind.DIRICHLET,
                BoundaryConditionKind.ROBIN,
            }:
                continue
            names = _listing(c.name for c in constrained)
            problems.append(
                (
                    f"physics {setup.label}: with the periodic constraint(s) {names} and no "
                    f"Dirichlet or Robin condition, a {how} solve fixes the field only up "
                    "to a constant; prescribe the field on a boundary (or at a point) outside "
                    "the periodic sides",
                    ("physics", str(setup.label), "boundary_conditions"),
                )
            )
        return problems

    def _check_reads(self) -> list[Located]:
        """Check that a field is read only where it is solved (ADR 0025, rule 3, X1).

        Where a physics reads the field of another one (a material table, an
        expression of a condition or a source, a coupling term), that place
        must lie inside the regions of the physics that solves the field; so
        must a value of a configurable physics' equation (ADR 0026). A
        one-sided interface counts as inside its side in the reader; an outer
        boundary of the model is not checked here (its regions are known after
        meshing). Fields that no physics or two physics solve are reported by
        :meth:`_check_field_needs`.
        """
        problems: list[Located] = []
        for setup in self.physics:
            own = self.own_fields(setup)
            base: ProblemPath = ("physics", str(setup.label))
            reader_regions = self.regions_of(setup)
            specs = [s.name for s in setup.interface.material_properties]
            problems.extend(
                self._table_reads(f"physics {setup.label}", specs, reader_regions, own)
            )
            for item in setup.varying_values:
                assert isinstance(item.value, Expression)
                places = self._places(setup, item.path)
                for name in item.value.fields:
                    if Identifier(name) in own:
                        continue
                    outside = self._outside_solver(Identifier(name), places)
                    if outside is None:
                        continue
                    solver, missing = outside
                    problems.append(
                        (
                            f"physics {setup.label}, {item.owner}: {item.name} reads {name} in "
                            f"{_listing(missing)}, but {name} is solved by physics {solver.label} "
                            f"only in {_listing(self.regions_of(solver))}",
                            (*base, *item.path),
                        )
                    )
            problems.extend(self._equation_reads(setup, own))
        for coupling in self.couplings:
            regions = self.coupling_regions(coupling)
            properties = _properties_read(coupling)
            bound = set(coupling.physics)
            for wanted in self._fields_read(coupling):
                outside = self._outside_solver(wanted, regions, exclude=bound)
                if outside is None:
                    continue
                solver, missing = outside
                problems.append(
                    (
                        f"coupling {coupling.label} reads {wanted} in {_listing(missing)}, "
                        f"but {wanted} is solved by physics {solver.label} only in "
                        f"{_listing(self.regions_of(solver))}",
                        ("couplings", str(coupling.label)),
                    )
                )
            problems.extend(
                (message, ("couplings", str(coupling.label)))
                for message, _ in self._table_reads(
                    f"coupling {coupling.label}", properties, regions, set(), exclude=bound
                )
            )
        return problems

    def _equation_reads(self, setup: PhysicsSetup, own: set[Identifier]) -> list[Located]:
        """Values of a configurable physics' equation that read a field where it is not solved.

        A value acts in the physics' regions, or in fewer when the
        specification says so (:class:`~omphys.domain.physics.PlacedSpecification`,
        e.g. a coefficient of a ``pde`` given ``by_region``); ADR 0026 and
        ADR 0025, rule 3.
        """
        specification = setup.specification
        if not isinstance(specification, ValuedSpecification):
            return []
        problems: list[Located] = []
        regions = self.regions_of(setup)
        base: ProblemPath = ("physics", str(setup.label))
        for path, name, value in specification.equation_values():
            if not isinstance(value, Expression):
                continue
            places = regions
            if isinstance(specification, PlacedSpecification):
                places = specification.value_regions(path, regions)
            for read in value.fields:
                if Identifier(read) in own:
                    continue
                outside = self._outside_solver(Identifier(read), places)
                if outside is None:
                    continue
                solver, missing = outside
                problems.append(
                    (
                        f"physics {setup.label}, equation: {name} reads {read} in "
                        f"{_listing(missing)}, but {read} is solved by physics {solver.label} "
                        f"only in {_listing(self.regions_of(solver))}",
                        (*base, *path),
                    )
                )
        return problems

    def _table_reads(
        self,
        reader: str,
        properties: Iterable[Identifier],
        regions: Iterable[Identifier],
        own: set[Identifier],
        exclude: set[Identifier] | None = None,
    ) -> list[Located]:
        """Material properties that read another physics' field where it is not solved.

        Tables in that field and expressions reading it (ADR 0045).
        """
        problems: list[Located] = []
        names = tuple(properties)
        for region in regions:
            material = self.material_of(region)
            if material is None:
                continue
            for name in names:
                if not material.has_property(name):
                    continue
                model = material.get_property(name).model
                how = "tabulated in" if isinstance(model, TabulatedModel) else "an expression of"
                for variable in model.variables:
                    if variable in own:
                        continue
                    outside = self._outside_solver(variable, (region,), exclude)
                    if outside is None:
                        continue
                    solver = outside[0]
                    label = self._assignment_of(region)
                    problems.append(
                        (
                            f"{reader}: material {material.id} in region {region}: {name} is "
                            f"{how} {variable}, which physics {solver.label} solves "
                            f"only in {_listing(self.regions_of(solver))}",
                            _property_path(label, name),
                        )
                    )
        return problems

    def _outside_solver(
        self,
        field: Identifier,
        regions: Iterable[Identifier],
        exclude: set[Identifier] | None = None,
    ) -> tuple[PhysicsSetup, tuple[Identifier, ...]] | None:
        """Return the physics that solves a field and the given regions outside it, if any.

        ``None`` when the regions lie inside, or when no physics or more than one
        solves the field (reported elsewhere). ``exclude`` drops some solvers: a
        coupling's own physics, whose regions already contain the coupling's.
        """
        solvers = [s for s in self.solvers_of(field) if not exclude or s not in exclude]
        if len(solvers) != 1:
            return None
        solver = self.physics_setup(solvers[0])
        covered = set(self.regions_of(solver))
        missing = tuple(r for r in regions if r not in covered)
        return (solver, missing) if missing else None

    def _places(self, setup: PhysicsSetup, path: tuple[str | int, ...]) -> tuple[Identifier, ...]:
        """Regions a value of a setup is evaluated in, from its path (ADR 0025, rule 3).

        A source acts in its regions (or the physics'); a condition on an
        interface sits on both of its sides when they are in the physics, on its
        inner side when one-sided; a condition on an outer boundary is checked
        after meshing (no region here); a physics parameter and an initial value
        apply to the physics' regions.
        """
        kind = path[0] if path else ""
        if kind == "sources":
            source = setup.sources[int(path[1])]
            return source.regions or self.regions_of(setup)
        if kind == "boundary_conditions":
            regions: list[Identifier] = []
            for name in setup.boundary_conditions[int(path[1])].boundaries:
                if not self.geometry.has_boundary(name):
                    continue
                sides = self.geometry.boundary(name).sides or ()
                covered = set(self.regions_of(setup))
                regions.extend(s for s in sides if s in covered and s not in regions)
            return tuple(regions)
        return self.regions_of(setup)

    def _field_dependent(
        self, setup: PhysicsSetup, index: int, where: str, path: ProblemPath
    ) -> list[Located]:
        """Report interface values that depend on a field with two values there (ADR 0020, rule 6).

        The physics' own field, a state or global variable, and the field of another physics
        that a contact condition of that physics breaks on the same interface. A field that
        is continuous across the interface has one value (ADR 0018).
        """
        faces = setup.boundary_conditions[index].boundaries
        scope = setup.scope(self.geometry.space.coordinates)
        problems: list[Located] = []
        for name, value in setup.boundary_conditions[index].parameters.items:
            if not isinstance(value, Expression):
                continue
            try:
                checked = check(value, scope)
            except ExpressionError:
                continue  # reported by _check_varying_values
            if Dependence.FIELD in checked.depends_on and not all(
                self._continuous(setup, Identifier(read), faces) for read in value.fields
            ):
                problems.append(
                    (
                        f"{where}: {name} on an interface may vary in space and time, but "
                        "not with a solved field (which side's value would it take?)",
                        (*path, str(name)),
                    )
                )
        return problems

    def _continuous(
        self, setup: PhysicsSetup, read: Identifier, faces: Iterable[Identifier]
    ) -> bool:
        """Whether a field read on some interfaces is another physics', with one value there."""
        solvers = [s for s in self.solvers_of(read) if s != setup.label]
        if read in self.own_fields(setup) or len(solvers) != 1:
            return False
        solver = self.physics_setup(solvers[0])
        broken = {
            name
            for condition in solver.boundary_conditions
            if solver.interface.boundary_condition_type(condition.type).kind.breaks_field
            for name in condition.boundaries
        }
        return not broken & set(faces)

    def _open_tables(self, setup: PhysicsSetup) -> list[Located]:
        """Refuse tables in a coordinate or a field that forbid extrapolation, where solved.

        An initial value counts when the first step of a study that solves the physics starts
        from it.
        """
        first: list[Step] = []
        solved: list[Step] = []
        for study in self.studies:
            steps = [s for s in study.steps if not s.physics or setup.label in s.physics]
            first.extend(steps[:1])
            solved.extend(steps)
        starts = not setup.quasi_static and any(isinstance(step, Transient) for step in first)
        problems: list[Located] = []
        for item in setup.varying_values:
            assert isinstance(item.value, Expression)
            if item.value.table is None or not (starts if item.path[0] == "initial" else solved):
                continue
            if refusal := open_table_refusal(item.value.table):
                where = f"physics {setup.label}, {item.owner}: {item.name}"
                path = ("physics", str(setup.label), *item.path)
                problems.append((f"{where}: {refusal}", path))
        return problems

    def _check_held_ends(self, reported: set[ProblemPath]) -> list[Located]:
        """Refuse the tables of properties the steps read that forbid extrapolation (ADR 0015).

        The solver holds the end values of a table, because the range of a field is only known
        after the solve. A property that no step reads keeps its table; a problem already
        ``reported`` at the property is enough.
        """
        problems: dict[ProblemPath, str] = {}
        for setup in self.physics:
            names = self._properties_in(setup, self._steps_of(setup.label))
            for finding in held_ends(self, setup, names):
                if finding.path not in reported:
                    problems.setdefault(finding.path, f"physics {setup.label}: {finding.message}")
        return [(message, path) for path, message in problems.items()]

    def _check_vector_reads(self) -> list[Located]:
        """Refuse a vector where a number is needed, in the values the steps evaluate.

        The conditions, sources and equation of each physics solved, the properties its steps
        read (as in :meth:`_check_held_ends`), the values of the events and of the state
        variables in a transient step, and the integrals of the output (ADR 0041, ADR 0063).
        """
        vectors = {
            str(v.name)
            for setup in self.physics
            for v in setup.interface.variables
            if v.rank is FieldRank.VECTOR
        }
        if not vectors:
            return []
        problems: dict[ProblemPath, str] = {}

        def refuse(where: str, value: Expression, path: ProblemPath, own: set[Identifier]) -> None:
            """``own``: the fields the reader does not see by component."""
            use = None if value.reading.tests else vector_use(value, vectors)
            if use is None:
                return
            read = next(name for name in value.fields if name in vectors)
            names = ", ".join(f"{read}_{c}" for c in self.geometry.space.coordinates)
            instead = f"take norm({read})"
            if Identifier(read) not in own:
                instead = f"read a component ({names}) or {instead}"
            text = f"the value {value} {use}, a number is needed; {instead}"
            problems.setdefault(path, f"{where}: {text}")

        for setup in self.physics:
            steps = self._steps_of(setup.label)
            if not steps:
                continue
            base: ProblemPath = ("physics", str(setup.label))
            own = self.own_fields(setup)
            for item in setup.varying_values:
                if isinstance(item.value, Expression) and item.path[0] != "initial":
                    where = f"physics {setup.label}, {item.owner}: {item.name}"
                    refuse(where, item.value, (*base, *item.path), own)
            if isinstance(setup.specification, ValuedSpecification):
                for at, name, value in setup.specification.equation_values():
                    if isinstance(value, Expression):
                        refuse(
                            f"physics {setup.label}, equation: {name}", value, (*base, *at), own
                        )
            for name in self._properties_in(setup, steps):
                for region, material, given in models_of(self, setup, name):
                    for part in scalar_parts(given) if given is not None else ():
                        where = f"physics {setup.label}: material {material.id}: {name}"
                        path = self.property_path(region, name)
                        if isinstance(part, ExpressionModel):
                            refuse(where, part.expression, path, own)
                        elif isinstance(part, TabulatedModel) and str(part.variable) in vectors:
                            names = ", ".join(
                                f"{part.variable}_{c}" for c in self.geometry.space.coordinates
                            )
                            msg = f"{where} is tabulated in {part.variable}, a vector"
                            if part.variable not in own:
                                msg += f"; use a component ({names})"
                            problems.setdefault(path, msg)
        marched = {
            setup.label
            for setup in self.physics
            if any(isinstance(step, Transient) for step in self._steps_of(setup.label))
        }
        for spec in self.state_variables:
            if spec.physics in marched:
                key, definition = spec.definition
                path = spec.origin or ("state_variables", str(spec.name), key)
                refuse(f"state variable {spec.name}: {key}", definition, path, set())
        for event in self.events:
            if event.physics in marched:
                path = ("events", str(event.name), "value")
                refuse(f"event {event.name}: value", event.value, path, set())
        integrals: tuple[RegionIntegral | BoundaryIntegral, ...] = (
            *self.output.region_integrals,
            *self.output.boundary_integrals,
        )
        for integral in integrals:
            steps = self._steps_of(self.integral_physics(integral).label)
            if any(not isinstance(step, EigenStep) for step in steps):
                key = (
                    "region_integrals"
                    if isinstance(integral, RegionIntegral)
                    else "boundary_integrals"
                )
                path = ("output", key, str(integral.name), "expression")
                refuse(integral.label, integral.expression, path, set())
        return [(message, path) for path, message in problems.items()]

    def _check_steady_states(self) -> list[Located]:
        """Refuse an equation that reads, in a stationary step, a value the step gives after it.

        A variable with a steady value (:attr:`StateVariableSpec.steady`) gets it from the
        field once the carrier is solved, alone or in a coupled group on the same mesh. What
        counts is in the equation for sure: the conditions other than prescribed values, the
        sources and the required properties; the solver looks at the assembled equation
        (ADR 0061).
        """
        settled = {str(s.name): s for s in self.state_variables if s.steady is not None}
        if not settled:
            return []
        problems: dict[ProblemPath, str] = {}
        for study in self.studies:
            for number, step in enumerate(study.steps, start=1):
                if not isinstance(step, Stationary):
                    continue
                for reader in self.physics:
                    if step.physics and reader.label not in step.physics:
                        continue
                    together = {reader.label, *(self.solved_with(reader.label, step) or ())}
                    unknown = {
                        name
                        for name, spec in settled.items()
                        if spec.physics in together
                        and set(self.regions_of(self.physics_setup(spec.physics)))
                        == set(self.regions_of(reader))
                    }
                    if not unknown:
                        continue
                    where = f"physics {reader.label}: study {study.name}, step {number}"
                    for value, path in self._values_in_equation(reader):
                        for name in sorted(unknown & fields_in_effect(value)):
                            text = unknown_until_solved(name, "an equation reads it")
                            problems.setdefault(path, f"{where}: {text}")
        return [(message, path) for path, message in problems.items()]

    def _values_in_equation(self, setup: PhysicsSetup) -> Iterator[tuple[Expression, ProblemPath]]:
        """Yield expressions the equation of a physics holds in every step, with their place.

        Left out: a source that brings a state variable, which is off in a stationary step.
        Of a configurable equation, all but what multiplies a time derivative, by its rules
        without fields of other physics (ADR 0026).
        """
        base: ProblemPath = ("physics", str(setup.label))
        off = {("sources", spec.origin[-1]) for spec in setup.source_states()}
        for item in setup.varying_values:
            if item.path[0] == "initial" or item.path[:2] in off:
                continue
            if item.path[0] == "boundary_conditions":
                condition = setup.boundary_conditions[int(item.path[1])]
                if setup.interface.boundary_condition_type(condition.type).kind.is_essential:
                    continue
            assert isinstance(item.value, Expression)
            yield item.value, (*base, *item.path)
        if isinstance(setup.specification, ValuedSpecification):
            for at, _, value in setup.specification.equation_values():
                if isinstance(value, Expression):
                    yield value, (*base, *at)
        for spec in setup.interface.material_properties:
            if not spec.required:
                continue
            for region, _, given in models_of(self, setup, str(spec.name)):
                if given is None:
                    continue
                for part in scalar_parts(given):
                    if isinstance(part, ExpressionModel):
                        path = self.property_path(region, spec.name)
                        yield part.expression, path

    def _steps_of(self, label: Identifier) -> list[Step]:
        """Return the steps of every study that solve a physics."""
        return [
            step
            for study in self.studies
            for step in study.steps
            if not step.physics or label in step.physics
        ]

    @staticmethod
    def _properties_in(setup: PhysicsSetup, steps: Sequence[Step]) -> list[str]:
        """Return the properties the steps of a physics read, by its interface."""
        stored = any(
            isinstance(step, EigenStep) or (isinstance(step, Transient) and not setup.quasi_static)
            for step in steps
        )
        return [
            str(spec.name)
            for spec in setup.interface.material_properties
            if steps and (spec.required or (stored and spec.needed_by_transient))
        ]

    def _uncovered_times(self, setup: PhysicsSetup, points: tuple[Quantity, ...]) -> list[str]:
        """List the times a physics is solved at that a time table does not cover.

        A transient step solves its span; a stationary step solves at the end of
        the previous step of its study, or at 0 s (ADR 0015, answer 6).
        """
        low, high = points[0].si_value, points[-1].si_value
        problems = []
        for study in self.studies:
            now = 0.0
            for number, step in enumerate(study.steps, start=1):
                if isinstance(step, Transient):
                    first, last = step.span.start.si_value, step.span.end.si_value
                else:
                    first = last = now
                solves = not step.physics or setup.label in step.physics
                if solves and (first < low or last > high):
                    problems.append(
                        f"its table covers {low:g} s to {high:g} s with extrapolation "
                        f"error, but study {study.name}, step {number} needs {first:g} s "
                        f"to {last:g} s"
                    )
                if isinstance(step, Transient):
                    now = last
        return problems

    def _check_transient_properties(
        self,
        where: str,
        in_step: list[PhysicsSetup],
        reported: set[tuple[Identifier, Identifier, Identifier]],
        needed_by: str = "transient steps",
    ) -> list[Located]:
        """Report properties needed by transient steps that a material lacks.

        Each (physics, region, property) is reported once, at the first
        transient step that needs it. Regions that are unknown or have no
        material were already reported by ``_check_material_properties``.
        Eigenvalue steps need the same properties (those of the mass form,
        ADR 0028); ``needed_by`` names the step in the message.
        """
        problems: list[Located] = []
        for setup in in_step:
            if needed_by == "transient steps" and setup.quasi_static:
                continue  # no time derivative in a transient step
            specs = [s for s in setup.interface.material_properties if s.needed_by_transient]
            for region in self.regions_of(setup):
                material = self.material_of(region)
                if material is None or not self.geometry.has_region(region):
                    continue
                for spec in specs:
                    key = (setup.label, region, spec.name)
                    if material.has_property(spec.name) or key in reported:
                        continue
                    reported.add(key)
                    label = self._assignment_of(region)
                    problems.append(
                        (
                            f"{where}: physics {setup.label}: material {material.id} in region "
                            f"{region} lacks {spec.name} (needed by {needed_by})",
                            _property_path(label, spec.name),
                        )
                    )
        return problems


def _property_path(label: Identifier | None, name: Identifier | str) -> ProblemPath:
    """Where a problem with a material property points: the property in its assignment.

    The key may be absent from the file (a library material, or a missing
    property); the line then falls back to the assignment.
    """
    return ("materials", str(label), "properties", str(name)) if label else ()


def _condition_kinds(
    setup: PhysicsSetup, *conditions: BoundaryCondition
) -> set[BoundaryConditionKind]:
    """Kinds of some conditions of a physics (default: all); unknown types are left out."""
    kinds = set()
    for condition in conditions or setup.boundary_conditions:
        try:
            kinds.add(setup.interface.boundary_condition_type(condition.type).kind)
        except DomainError:
            continue  # reported by the setup itself
    return kinds


def _transform_problems(where: str, constraint: PeriodicConstraint, space: Space) -> list[str]:
    """Check that the map of a constraint fits the space (ADR 0052, decision 2)."""
    transform = constraint.transform
    if isinstance(transform, Rotation):
        if space in (Space.LINE, Space.AXISYMMETRIC):
            return [
                f"{where}: a rotation does not apply to a {space.value} model; use a translation"
            ]
        if transform.dimension != space.dimension:
            return [
                f"{where}: the rotation center has {transform.dimension} coordinates; a "
                f"{space.value} model needs {space.dimension}"
            ]
        return []
    if transform.dimension != space.dimension:
        return [
            f"{where}: the translation has {transform.dimension} components; a {space.value} "
            f"model needs {space.dimension}"
        ]
    if space is Space.AXISYMMETRIC and transform.si_vector[0] != 0.0:
        return [
            f"{where}: on a 2d_axisymmetric model a translation must be along the axis "
            "(its r component zero)"
        ]
    return []


def _misplaced(where: str, boundary: Identifier, placement: Placement) -> str:
    if placement is Placement.INTERFACE:
        return (
            f"{where}: {boundary} is an outer boundary, but this condition applies only to "
            "interfaces between two regions (geometry.interfaces)"
        )
    return (
        f"{where}: {boundary} is an interface between two regions, but this condition "
        "applies only to outer boundaries"
    )


def _check_property(
    setup: PhysicsSetup,
    region: Identifier,
    material: Material,
    spec: ParameterSpec,
    fields: Mapping[Identifier, FieldVariable] | None = None,
    scope: Scope | None = None,
    space: Space | None = None,
) -> list[str]:
    """Check a material property a physics reads: present if required, table points, bounds.

    The points of a table must have the dimension of the field it is in: a
    field of the physics or, through ``fields``, of another physics of the
    model (ADR 0018, section 5). An expression (ADR 0045) must be valid in
    ``scope`` (:meth:`SimulationModel.property_scope`) and have the dimension
    of the property; its values are not checked against the bounds (ADR 0015).
    A tensor (ADR 0048) must be allowed by ``spec.tensor`` and fit ``space``;
    see :func:`_check_tensor`.
    """
    where = f"physics {setup.label}: material {material.id} in region {region}"
    if not material.has_property(spec.name):
        return [f"{where} lacks {spec.name}"] if spec.required else []
    prop: Property = material.get_property(spec.name)
    model = prop.model
    if isinstance(model, TensorModel | PrincipalModel):
        return _check_tensor(where, setup, spec, model, fields, scope, space)
    return _check_scalar(where, setup, spec, model, fields, scope)


def _check_scalar(
    where: str,
    setup: PhysicsSetup,
    spec: ParameterSpec,
    model: ScalarModel,
    fields: Mapping[Identifier, FieldVariable] | None,
    scope: Scope | None,
    what: str = "",
) -> list[str]:
    """Check a scalar property model (or one principal value) against its specification."""
    name = f"{spec.name}{what}"
    if isinstance(model, ExpressionModel):
        try:
            checked = check(model.expression, scope)
        except DomainError as error:
            return [f"{where}: {name}: {error}"]
        expected = Quantity.of(1, spec.unit).dimension
        if checked.dimension != expected:
            return [
                f"{where}: the expression of {name} has the dimension of "
                f"{checked.dimension}, not that of {spec.unit!r}"
            ]
        return []
    if isinstance(model, TabulatedModel):
        solved = {**(fields or {}), **{v.name: v for v in setup.interface.variables}}
        variable = solved.get(model.variable)
        if variable is not None and not model.points[0].has_dimension_of(variable.unit):
            return [
                f"{where}: the table of {name} is in {model.variable}, which has the "
                f"dimension of {variable.unit!r}, but its points are {model.points[0]}"
            ]
    values: tuple[Quantity, ...] = (
        (model.value,) if isinstance(model, ConstantModel) else model.values
    )
    try:
        for value in values:
            spec.check(value)
    except DomainError as error:
        return [f"{where}: {error}{what}"]
    return []


def _check_tensor(
    where: str,
    setup: PhysicsSetup,
    spec: ParameterSpec,
    model: TensorModel | PrincipalModel,
    fields: Mapping[Identifier, FieldVariable] | None,
    scope: Scope | None,
    space: Space | None,
) -> list[str]:
    """Check an anisotropic property (ADR 0048, section 4).

    The physics must allow it (``spec.tensor``); never in 1D; ``d x d`` (or ``d``
    principal values) with ``d`` the size of the gradient, 2 in plane and
    axisymmetric models (where 3 is accepted, the third along theta, with no
    helical terms), 3 in 3D; the eigenvalues of a full tensor and each principal
    value meet the scalar bounds; the orientation fits the space and reads only
    the coordinates.
    """
    if not spec.tensor:
        return [
            f"{where}: {spec.name} is given as a tensor, but physics {setup.label} "
            f"({setup.interface.name}) takes it only as a scalar (isotropic)"
        ]
    if space is None:
        return []
    if space is Space.LINE:
        return [f"{where}: {spec.name} is a tensor, but in 1D the property is a scalar"]
    d = space.dimension
    axisymmetric = space is Space.AXISYMMETRIC
    sizes = (2, 3) if axisymmetric else (d,)
    form = "tensor" if isinstance(model, TensorModel) else "principal values"
    if model.size not in sizes:
        wanted = " or ".join(str(n) for n in sizes)
        shape = f"{wanted} x {wanted}" if isinstance(model, TensorModel) else wanted
        return [
            f"{where}: {spec.name} in a {space.value} model needs {shape} {form}, got {model.size}"
        ]
    if isinstance(model, TensorModel):
        return _check_full_tensor(where, spec, model, axisymmetric)
    problems: list[str] = []
    for index, value in enumerate(model.values, start=1):
        problems.extend(
            _check_scalar(where, setup, spec, value, fields, scope, f" (principal value {index})")
        )
    orientation = model.orientation
    allowed = SPACE_ORIENTATIONS if d == 3 else PLANE_ORIENTATIONS
    if not isinstance(orientation, allowed):
        how = "axes or angles (3D)" if d == 3 else "an angle (2D and axisymmetric)"
        problems.append(
            f"{where}: the orientation of {spec.name} in a {space.value} model is given by {how}"
        )
        return problems
    for expression in orientation.expressions:
        try:
            checked = check(expression, Scope(coordinates=space.coordinates))
        except DomainError as error:
            problems.append(
                f"{where}: orientation of {spec.name}: {error} (an orientation may read only "
                "the coordinates and the model's parameters)"
            )
            continue
        if checked.depends_on - {Dependence.SPACE}:
            problems.append(
                f"{where}: orientation of {spec.name} ({expression}) may vary only in space"
            )
        elif checked.dimension != Quantity.dimensionless(1).dimension:
            problems.append(
                f"{where}: orientation of {spec.name} ({expression}) must be dimensionless "
                f"(a direction or an angle in rad), got the dimension of {checked.dimension}"
            )
    return problems


def _check_full_tensor(
    where: str, spec: ParameterSpec, model: TensorModel, axisymmetric: bool
) -> list[str]:
    """Dimension, helical terms (axisymmetric) and eigenvalues of a full tensor."""
    first = model.components[0][0].value
    if not first.has_dimension_of(spec.unit):
        return [f"{where}: {spec.name} must have the dimension of {spec.unit!r}, got {first}"]
    matrix = model.matrix
    largest = max(abs(x) for row in matrix for x in row)
    if axisymmetric and model.size == 3 and (matrix[0][2] != 0 or matrix[1][2] != 0):
        return [
            f"{where}: {spec.name} in (r, z, theta) has K_r_theta or K_z_theta not zero "
            "(helical anisotropy), not supported (ADR 0048, open question 3)"
        ]
    problems: list[str] = []
    for value in model.eigenvalues():
        snapped = 0.0 if abs(value) <= 1e-12 * largest else value
        try:
            spec.check(Quantity(snapped, model.si_unit))
        except DomainError as error:
            kind = "positive definite" if spec.exclusive_minimum else "positive semi-definite"
            problems.append(
                f"{where}: {spec.name} tensor: an eigenvalue fails: {error} (the tensor must "
                f"be {kind} within the property's bounds)"
            )
            break
    return problems


def _several_fields_in_step(setup: PhysicsSetup, step: Step) -> list[Located]:
    """Say what of a step a physics with several fields does not take (ADR 0033).

    Each path is relative to the step. Empty for a physics with one field.
    """
    if not setup.several_fields:
        return []
    if isinstance(step, EigenStep):
        refusal = setup.several_fields_refusal("in an eigenvalue step")
        return [(refusal, ())] if refusal else []
    found: list[Located] = []
    chosen = step.solver.linear_solver
    iterative = chosen is LinearSolver.ITERATIVE and setup.interface.iterative_fields
    if chosen is not LinearSolver.DIRECT and not iterative:
        others = "direct or iterative" if setup.interface.iterative_fields else "direct"
        message = (
            f"physics {setup.label}: linear_solver {chosen.value} is not available "
            f"for a physics with several fields yet (its matrix is indefinite); use {others}, in "
            "a step of its own if other physics need another solver (ADR 0033)"
        )
        found.append((message, ("solver", "linear_solver")))
    if isinstance(step, Transient) and step.scheme not in SEVERAL_FIELDS_SCHEMES:
        why = (
            ", as it makes a field without a time derivative oscillate"
            if step.scheme is TimeScheme.CRANK_NICOLSON
            else ""
        )
        message = (
            f"physics {setup.label}: scheme {step.scheme.value} is not available for a physics "
            f"with several fields{why}; choose "
            f"{' or '.join(s.value for s in SEVERAL_FIELDS_SCHEMES)} (ADR 0033)"
        )
        found.append((message, ("scheme",)))
    return found


def _check_fieldsplit(
    where: str,
    path: ProblemPath,
    plan: SolvePlan,
    split: FieldSplitSettings,
    *,
    several_fields: bool = False,
) -> list[Located]:
    """Check that a field-split linear solver has monolithic coupled groups to split (ADR 0018).

    It preconditions the block system of a monolithic group, one block per
    physics: the step must be solved by the monolithic strategy and have a
    coupled group; the physics named in ``fieldsplit.blocks`` must be in one;
    ``schur`` splits groups of exactly two physics. With a physics of ``several_fields``
    in the step nothing is said here: :func:`_several_fields_in_step` already refuses the
    solver.
    """
    solver: ProblemPath = (*path, "solver")
    if several_fields:
        return []
    if plan.strategy is not CouplingStrategy.MONOLITHIC:
        return [
            (
                f"{where}: linear_solver fieldsplit preconditions the block system of the "
                f"monolithic strategy, and the step is solved {plan.strategy.value}; set "
                "coupling_strategy: monolithic, or use linear_solver: iterative",
                (*solver, "linear_solver"),
            )
        ]
    coupled = plan.coupled
    if not coupled:
        return [
            (
                f"{where}: linear_solver fieldsplit splits the block system of a coupled "
                "group, and no physics of the step are coupled; use linear_solver: iterative",
                (*solver, "linear_solver"),
            )
        ]
    problems: list[Located] = []
    members = [label for group in coupled for label in group]
    for label, _ in split.blocks:
        if label not in members:
            problems.append(
                (
                    f"{where}: fieldsplit block {label} is not a physics of a coupled group "
                    f"of the step; coupled: {_listing(members)}",
                    (*solver, "fieldsplit", "blocks", str(label)),
                )
            )
    if split.type is FieldSplitType.SCHUR:
        for group in coupled:
            if len(group) != 2:
                problems.append(
                    (
                        f"{where}: fieldsplit type schur splits a group of two physics, and "
                        f"{' + '.join(str(x) for x in group)} has {len(group)}; use "
                        "multiplicative or additive",
                        (*solver, "fieldsplit", "type"),
                    )
                )
    return problems


def _check_absolute_tolerance(
    where: str, step: Transient, in_step: Iterable[PhysicsSetup], path: ProblemPath
) -> list[Located]:
    """Report an adaptive absolute tolerance whose unit is that of no solved field.

    With fields of several units (a temperature and a displacement in a coupled
    group) it bounds those of its unit; the others are measured relative to their
    size (``AdaptiveStepping.for_unit``).
    """
    if step.adaptive is None or step.adaptive.absolute_tolerance is None:
        return []
    value = step.adaptive.absolute_tolerance
    fields = [
        (f"{setup.label}.{variable.name} ({variable.unit})", variable.unit)
        for setup in in_step
        for variable in setup.interface.variables
    ]
    if not fields or any(value.has_dimension_of(unit) for _, unit in fields):
        return []
    return [
        (
            f"{where}: adaptive absolute_tolerance ({value}) must have the unit of the "
            f"fields it bounds: {', '.join(name for name, _ in fields)}",
            (*path, "adaptive", "absolute_tolerance"),
        )
    ]


def _check_initial_values(
    where: str, in_step: list[PhysicsSetup], solved: set[Identifier]
) -> list[str]:
    problems = []
    for setup in in_step:
        if setup.label in solved or setup.quasi_static:
            continue  # starts from the previous step's result, or has no time derivative
        given = {
            target.variable.name
            for ic in setup.initial_conditions
            if not (target := setup.interface.initial_target(ic.variable)).rate
        }
        # A second-order field starts at rest (zero) unless given (ADR 0028).
        missing = [
            v.name for v in setup.interface.variables if v.name not in given and v.time_order == 1
        ]
        if missing:
            problems.append(
                f"{where}: physics {setup.label} needs an initial value for "
                f"{_listing(missing)} (or a previous step that solves it)"
            )
    return problems


def _second_order(
    where: str,
    step: Transient,
    in_step: list[PhysicsSetup],
    with_several: Container[Identifier],
) -> list[str]:
    """Check a transient step against the time order of its fields (ADR 0028).

    Fields with a second time derivative (a displacement with inertia) use the
    generalized-alpha scheme whatever the step's ``scheme``; the step's scheme is
    for the first-order fields, so ``generalized_alpha`` is refused on a step that
    solves one. ``bdf2`` is for a physics with several fields and those solved together with
    it, ``with_several``.
    """
    problems = []
    first = [
        setup
        for setup in in_step
        if not setup.several_fields  # their schemes: _several_fields_in_step
        and not setup.quasi_static
        and any(v.time_order == 1 for v in setup.interface.variables)
    ]
    if step.scheme is TimeScheme.GENERALIZED_ALPHA and first:
        problems.append(
            f"{where}: scheme generalized_alpha is for second-order fields; physics "
            f"{_listing(s.label for s in first)} has first-order fields: choose "
            "backward_euler or crank_nicolson (second-order fields always use "
            "generalized-alpha)"
        )
    apart = [s.label for s in first if s.label not in with_several]
    if step.scheme is TimeScheme.BDF2 and apart:
        problems.append(
            f"{where}: scheme bdf2 is not available for physics {_listing(apart)} yet, only for "
            "a flow and the physics solved together with it (ADR 0033): choose backward_euler "
            "or crank_nicolson"
        )
    return problems


def _buckling_physics(
    where: str, in_step: list[PhysicsSetup], solved: set[Identifier]
) -> list[str]:
    """Physics of a buckling step without a geometric stiffness or that no earlier step solves.

    The geometric stiffness is that of the stress of the previous solution of
    the physics (the reference load), so an earlier step must solve it (ADR 0051, section 3).
    """
    problems = []
    for setup in in_step:
        if setup.several_fields:  # no eigenvalue step solves it: _several_fields_in_step
            continue
        if refusal := setup.buckling_refusal():
            problems.append(f"{where}: {refusal}")
        elif setup.label not in solved:
            problems.append(
                f"{where}: buckling needs the reference load: physics {setup.label} must be "
                "solved by an earlier step of the study (a stationary step with the loads)"
            )
    return problems


def _prestress_physics(
    where: str, in_step: list[PhysicsSetup], solved: set[Identifier]
) -> list[str]:
    """Physics of a prestressed eigenfrequency step that no earlier step solves (ADR 0051).

    ``prestress: previous`` takes the stress (or the tangent) about the previous
    solution of the physics, so an earlier step must solve it.
    """
    return [
        f"{where}: prestress: previous needs the prestress state: physics {setup.label} must "
        "be solved by an earlier step of the study (a stationary step with the loads)"
        for setup in in_step
        if setup.label not in solved
    ]


def _damped_physics(where: str, in_step: list[PhysicsSetup]) -> list[str]:
    """Physics whose Rayleigh damping a step with ``damped: true`` cannot use (ADR 0051)."""
    problems = []
    for setup in in_step:
        if setup.damping is None:
            problems.append(
                f"{where}: damped: true uses the Rayleigh damping of the physics, and "
                f"{setup.label} has none; give it damping: {{rayleigh: ...}}, or leave damped out "
                "(a damping coefficient of the equation itself is always used)"
            )
        elif setup.mixed and setup.damping.stiffness.si_value:
            problems.append(
                f"{where}: physics {setup.label}: damped: true does not take a "
                "stiffness-proportional damping in formulation mixed, as transient steps do "
                "not; give the mass-proportional one only (ADR 0051)"
            )
    return problems


def _eigen_physics(
    where: str, step: Eigenfrequency | Eigenvalue, in_step: list[PhysicsSetup]
) -> list[str]:
    """Physics an eigenvalue step cannot solve: no time derivative, or the other time order.

    ``eigenfrequency`` is for second-order fields (natural frequencies),
    ``eigenvalue`` for first-order ones (decay rates); the message names the
    other type (ADR 0028).
    """
    kind, other = (
        ("eigenfrequency", "eigenvalue")
        if isinstance(step, Eigenfrequency)
        else ("eigenvalue", "eigenfrequency")
    )
    problems = []
    for setup in in_step:
        if setup.several_fields:  # no eigenvalue step solves it: _several_fields_in_step
            continue
        # A quasi-static physics has no mass form, unless its field is second order: its
        # inertia exists for eigenfrequency steps even when transients ignore it (ADR 0028).
        second_order = any(v.time_order == 2 for v in setup.interface.variables)
        if setup.quasi_static and not second_order:
            problems.append(
                f"{where}: physics {setup.label} has no time derivative (quasi-static), so it "
                f"has no {kind}s"
            )
            continue
        wrong = [
            v.name for v in setup.interface.variables if v.time_order not in (0, step.time_order)
        ]
        if wrong:
            what = "first" if step.time_order == 2 else "second"
            problems.append(
                f"{where}: physics {setup.label} has a {what}-order time derivative of "
                f"{_listing(wrong)}; use an {other} step for it"
            )
    return problems

"""Physics interfaces (what a physics offers) and their setup in a model."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field, replace
from enum import Enum
from functools import cache
from typing import TYPE_CHECKING

from omphys.domain.expressions import (
    CONSTANTS,
    COORDINATES,
    DIFF,
    FUNCTIONS,
    TABLE_TIME,
    TIME,
    Expression,
    Scope,
)
from omphys.domain.geometry import Space
from omphys.domain.physics.bodies import Body
from omphys.domain.physics.conditions import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Source,
    SourceType,
)
from omphys.domain.physics.damping import RayleighDamping
from omphys.domain.physics.discretization import (
    DEFAULT_DEGREE,
    Discretization,
    DiscretizationSection,
    check_degree,
)
from omphys.domain.physics.options import PhysicsOption
from omphys.domain.physics.parameters import (
    Parameters,
    ParameterSpec,
    ParameterValue,
    check_parameters,
)
from omphys.domain.physics.state import StateCoupling, StateVariableSpec
from omphys.domain.physics.variables import (
    FieldRank,
    FieldVariable,
    InitialCondition,
    InitialTarget,
    initial_target,
)
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
    did_you_mean,
)
from omphys.domain.shared.titles import check_area, check_synonyms, check_title
from omphys.domain.study import Step

if TYPE_CHECKING:  # the model imports this package
    from omphys.domain.model import SimulationModel
    from omphys.domain.physics.solved import SolvedField

ValuePath = tuple[str | int, ...]

MATERIAL_TEMPERATURE = "material_temperature"
"""What any physics takes as the temperature of its materials (ADR 0094)."""


@cache
def material_temperature_spec() -> ParameterSpec:
    """Return what :attr:`PhysicsSetup.material_temperature` takes, with its default (ADR 0094).

    Made when it is asked for: a unit read on import would build the registry of pint.
    """
    return ParameterSpec(
        Identifier(MATERIAL_TEMPERATURE),
        "K",
        required=False,
        minimum=Quantity.of(0, "K"),
        exclusive_minimum=True,
        default=Quantity.of(20, "degC"),
    )


RESERVED_FIELD_NAMES = frozenset({*COORDINATES, TIME, TABLE_TIME, DIFF, *CONSTANTS, *FUNCTIONS})
"""Names a renamed field may not take (ADR 0035): they mean something else in expressions."""

"""Where a value sits in a physics setup, e.g. ``("boundary_conditions", 0, "temperature")``."""


class Dynamics(Enum):
    """How a transient step treats the inertia of a second-order field (ADR 0028).

    Attributes
    ----------
    QUASI_STATIC
        No inertia: the field is solved as a stationary problem at each instant
        of the step, with that instant's data (thermal stress, slow loads).
    DYNAMIC
        With inertia: generalized-alpha on the formulation's mass (elastodynamics).
    """

    QUASI_STATIC = "quasi_static"
    DYNAMIC = "dynamic"


class Severity(Enum):
    """How much a :class:`Finding` of a physics rule matters.

    Attributes
    ----------
    ERROR
        The model is invalid.
    WARNING
        Legal but suspicious; reported without stopping the model.
    NOTE
        Information for the validation summary (e.g. the radiation
        enclosures and their surfaces).
    """

    ERROR = "error"
    WARNING = "warning"
    NOTE = "note"


@dataclass(frozen=True, slots=True)
class Finding:
    """Something a physics rule found in a setup.

    Parameters
    ----------
    message : str
        What was found, without the physics label (the model adds it).
    path : ValuePath, optional
        Where, under the setup (e.g. ``("boundary_conditions", 2, "enclosure")``),
        so it is reported at its own field; empty for the setup as a whole.
    severity : Severity, optional
        Error (default), warning or note.
    """

    message: str
    path: ValuePath = ()
    severity: Severity = Severity.ERROR


SetupRule = Callable[["PhysicsSetup", Space], Iterable[Finding]]
"""A rule of a physics that needs more than one condition or the model's space.

The model calls each rule of each setup with the space of its geometry, once
every part of the model is valid; errors make the model invalid. Rules are
pure domain code of the module (no geometry, no mesh): checks that need the
mesh run when the model is solved.
"""

StepRule = Callable[["PhysicsSetup", Step], Iterable[Finding]]
"""A rule of a physics that looks at a study step that solves it (ADR 0026, rule 8).

The model calls each one with every step that solves the setup (all steps
when a step names no physics); the model locates the findings at the setup's
fields and names the study and step in the message. Example: a time term a
transient step cannot integrate yet.
"""

ModelRule = Callable[["SimulationModel", "PhysicsSetup", Step], Iterable[Finding]]
"""A rule of a physics that looks at the whole model, for a step that solves it (ADR 0026).

The model calls each one with itself, the setup and every step that solves the setup, once
nothing else is wrong in the model, so a rule may follow its references. The path of a finding
is that of the model file, **from its root**: the value at fault may be a material's. The same
finding in several steps is reported once, at the first. Example: a value that reads a field
solved in the same step.
"""

PropertyRule = Callable[["PhysicsSetup", str, Step], bool]
"""Whether a step that solves a setup may read one of its material properties.

Only what is certain counts as not read: ``False`` lets the model have there a value that could
not be read, such as a table in a field that nothing solves.
"""

ResultRule = Callable[["SimulationModel", "PhysicsSetup", Step, "SolvedField"], Iterable[str]]
"""A rule of a physics about a field it solved (ADR 0086): the texts of its notes.

The solver calls each one once per step and per field of the physics, after the last instant,
and puts the label of the physics in front of the text. It never stops a run: a problem that has
no solution is refused before it is solved (:attr:`PhysicsInterface.level_advice`).
"""


@dataclass(frozen=True, slots=True)
class SetupValue:
    """One value given in a physics setup: a condition or source parameter, or an initial value.

    Parameters
    ----------
    path : ValuePath
        Keys and indices under the setup, following the model file.
    owner : str
        What it belongs to, for messages (e.g. ``"boundary condition temperature"``).
    name : Identifier
        Parameter or field name.
    value : Quantity or Expression
        The value.
    """

    path: ValuePath
    owner: str
    name: Identifier
    value: ParameterValue


def check_initial_value(
    variable: FieldVariable | InitialTarget,
    value: ParameterValue,
    *,
    context: str = "",
    scope: Scope | None = None,
) -> None:
    """Check an initial value against its field: dimension and, for expressions, dependences.

    Raises
    ------
    UnitError
        If a constant has the wrong dimension.
    ExpressionError
        If an expression is not allowed or not acceptable.
    """
    where = f"{context}: " if context else ""
    if isinstance(value, Expression):
        spec = ParameterSpec(
            Identifier(f"initial_{variable.name}"),
            variable.unit,
            varies_in=variable.initial_varies_in,
        )
        spec.check(value, context=context, scope=scope)
        return
    if not value.has_dimension_of(variable.unit):
        msg = (
            f"{where}initial {variable.name} must have the dimension of {variable.unit!r}, "
            f"got {value}"
        )
        raise UnitError(msg)


def _repeated(items: Iterable[object]) -> list[str]:
    return sorted(str(item) for item, count in Counter(items).items() if count > 1)


def _listing(names: Iterable[object]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"


@dataclass(frozen=True, slots=True)
class PhysicsInterface:
    """Declarative description of a physics, published by a module.

    It states what the physics solves for and what a model may set: boundary
    condition types, source types and the material properties it reads. The
    core validates models against it; the module's infrastructure turns it
    into weak forms (ADR 0008).

    Parameters
    ----------
    name : Identifier
        Physics identifier used in the model file and in the module manifest
        (e.g. ``heat_transfer``).
    variables : tuple of FieldVariable
        Fields solved for; at least one, unique names.
    boundary_condition_types : tuple of BoundaryConditionType, optional
        Unique names.
    source_types : tuple of SourceType, optional
        Unique names.
    material_properties : tuple of ParameterSpec, optional
        Material properties the physics reads, with their dimensions; unique names.
    description : str, optional
        One line.
    renamable_field : bool, optional
        A model may give each setup of the physics its own name for the
        field (the setup's ``field`` key, ADR 0035), so that several setups
        of it (several species) are told apart and read by one another; the
        formulation then takes the name from the setup. Only for a physics
        with one field; ``False`` by default.
    degrees : tuple of int, optional
        Finite-element degrees a model may choose for this physics
        (``discretization.degree``, ADR 0017); unique, each at least 1. Only
        P1 by default: a module lists a higher degree once its formulation
        builds its spaces with the model's degree and its verification (MMS)
        covers it.
    preferred_degree : int, optional
        Degree of a model that gives none, one of ``degrees``. ``None`` (the default): 1, or
        the lowest offered without it.
    quasi_static : bool, optional
        The physics has no time derivative (electric currents, ADR 0018): a
        transient step solves it as a stationary problem at each instant of
        its span, with the data of that instant, so it needs no initial value
        and no property ``needed_by_transient``, unless an option chosen by
        the setup gives it a time derivative (``PhysicsOption.time_dependent``,
        ADR 0044). ``False`` by default.
    discretization_sections : tuple of DiscretizationSection, optional
        Blocks of numerical settings a model may give under ``discretization``
        besides the degree (e.g. ``surface_to_surface``, ADR 0022); unique names.
    rules : tuple of SetupRule, optional
        Rules that look at several conditions together or at the model's
        space (e.g. which conditions may share a boundary, what is refused in
        1D); checked by the model, located at their own fields.
    options : tuple of PhysicsOption, optional
        Choices a model makes once per setup under the physics' ``options``
        block (e.g. a solid's ``material_model``, ADR 0034); unique names.
    step_rules : tuple of StepRule, optional
        Rules that look at each study step solving the physics (e.g. a term
        that transient steps cannot integrate yet); checked by the model.
    model_rules : tuple of ModelRule, optional
        Rules that need the whole model besides the step (e.g. which physics solves a field
        that a value reads, and when); checked by the model.
    static_rules : tuple of SetupRule, optional
        Rules of a physics that some step solves without its inertia or storage, where
        nothing but its own conditions holds the field: no periodic constraint on it and
        no coupling that writes into it (e.g. a solid that no condition supports).
    parameters : tuple of ParameterSpec, optional
        Parameters of the physics as a whole (ADR 0027 section 2), given once
        under the physics' ``parameters`` block of the model file (e.g. the
        blood properties of a bioheat physics); unique names. A parameter left
        out takes its ``default``, if the specification has one; the
        formulation reads them with :meth:`PhysicsSetup.parameter`.
    residual_unit : str or None, optional
        Unit of the physics' residual per unit volume (the unit of every term
        of its equation, e.g. ``W/m^3`` for a heat balance), when it is not
        fixed by the physics type: a ``pde`` physics declares its
        ``source_unit``. A coupling role written into checks it against its own
        ``residual_unit`` (ADR 0026, section 6). ``None`` (the default) for
        the dedicated modules, which satisfy their roles by construction.
    adaptive_mesh : bool, optional
        Whether the error estimate of ``mesh.adaptive`` (ADR 0062) was verified for
        this physics against an exact solution; without it a model that asks for
        an adaptive mesh is refused. An option may leave out some of its choices
        (:attr:`PhysicsOption.not_adaptive
        <omphys.domain.physics.PhysicsOption.not_adaptive>`).
    adaptive_transient : bool, optional
        Whether it was verified in a transient step too (ADR 0071).
    bodies : str, optional
        What the physics reports for each body, a named group of its regions that a model
        lists under the physics' ``bodies`` block (ADR 0049), in one line. Empty (the
        default): the physics reports nothing per body and takes no such block.
    holds_level : bool, optional
        Whether the equation itself fixes the level of the field, by a term in its value
        (the ``absorption`` of a ``pde`` physics). A cell with periodic sides then needs
        no boundary condition (ADR 0052). ``False`` (the default): only a condition fixes it.
    buckling : bool, optional
        Whether a ``buckling`` step solves the physics (ADR 0051): its formulation has a
        geometric stiffness, or a tangent that changes with the load. ``False`` (the
        default): a model that asks for one is refused.
    boundary_flows : tuple of Identifier, optional
        Names of the consistent flows of its field that the physics reports for its boundaries
        and a co-simulation may send (ADR 0053), such as ``heat_flow``; that of a vector field
        without its component. For forms and editors: nothing is checked against it. Empty
        (the default): it declares none, and they are given as free text.
    boundary_integrals : tuple of Identifier, optional
        Names of what else it reports for its boundaries, such as ``enthalpy_flow``, as in
        ``boundary_flows``. An integral that a model asks for cannot have one of these names
        (ADR 0093). Empty by default.
    iterative_fields : bool, optional
        For a physics with several fields: whether ``linear_solver: iterative`` solves it, on
        its own (ADR 0077); its formulation says how. ``False`` (the default): only the direct
        solver does.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    area : str, optional
        The field of science it belongs to, as a lowercase name (``heat``, ``solid``), by
        which an interface groups the physics. Nothing is checked against it.
    synonyms : tuple of str, optional
        Other words that find it in a search, in lowercase (``voltage`` for a potential).
    result_rules : tuple of ResultRule, optional
        Rules about the fields once they are solved, for notes of the run (ADR 0086): e.g. a
        temperature below absolute zero, or a displacement too large for a linear solid.
    level_advice : str, optional
        For a scalar field whose equation has only its derivatives: what a person may give so
        that its value is fixed (``"a temperature, convection or radiation"``). The solver then
        refuses a stationary step where fluxes alone act on a part of the domain, since any
        constant may be added there (ADR 0086). Empty (the default): it does not look.
    picard : bool, optional
        For a physics with several fields: whether its formulation says how to take Picard
        iterations before Newton's method (``solver.picard_iterations``, ADR 0033). ``False``
        (the default): a step that asks for them is refused.
    may_read : PropertyRule, optional
        Tells the material properties that a step does not read. ``None`` (the default): it may
        read them all, and a table in a field that no physics solves is refused.

    Raises
    ------
    InvariantViolationError
        If there is no variable, a name repeats, the degrees are empty,
        repeated or below 1, a quasi-static physics has a property
        ``needed_by_transient``, a material property is an identifier, or a
        physics parameter sets ``needed_by_transient`` (a material notion).
    """

    name: Identifier
    variables: tuple[FieldVariable, ...]
    boundary_condition_types: tuple[BoundaryConditionType, ...] = ()
    source_types: tuple[SourceType, ...] = ()
    material_properties: tuple[ParameterSpec, ...] = ()
    description: str = ""
    renamable_field: bool = False
    degrees: tuple[int, ...] = (1,)
    quasi_static: bool = False
    discretization_sections: tuple[DiscretizationSection, ...] = ()
    rules: tuple[SetupRule, ...] = ()
    options: tuple[PhysicsOption, ...] = ()
    step_rules: tuple[StepRule, ...] = ()
    model_rules: tuple[ModelRule, ...] = ()
    static_rules: tuple[SetupRule, ...] = ()
    parameters: tuple[ParameterSpec, ...] = ()
    residual_unit: str | None = None
    adaptive_mesh: bool = False
    adaptive_transient: bool = False
    bodies: str = ""
    holds_level: bool = False
    buckling: bool = False
    preferred_degree: int | None = None
    boundary_flows: tuple[Identifier, ...] = ()
    iterative_fields: bool = False
    title: str = ""
    area: str = ""
    synonyms: tuple[str, ...] = ()
    result_rules: tuple[ResultRule, ...] = ()
    level_advice: str = ""
    picard: bool = False
    may_read: PropertyRule | None = None
    boundary_integrals: tuple[Identifier, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"physics {self.name}")
        check_area(self.area, f"physics {self.name}")
        object.__setattr__(self, "synonyms", tuple(self.synonyms))
        check_synonyms(self.synonyms, f"physics {self.name}", str(self.name), self.title)
        if self.residual_unit is not None:
            Quantity.of(1, self.residual_unit)  # raises UnitError if unknown
        object.__setattr__(self, "degrees", tuple(self.degrees))
        object.__setattr__(self, "parameters", tuple(self.parameters))
        object.__setattr__(self, "options", tuple(self.options))
        object.__setattr__(self, "discretization_sections", tuple(self.discretization_sections))
        object.__setattr__(self, "rules", tuple(self.rules))
        object.__setattr__(self, "step_rules", tuple(self.step_rules))
        object.__setattr__(self, "model_rules", tuple(self.model_rules))
        object.__setattr__(self, "static_rules", tuple(self.static_rules))
        object.__setattr__(self, "result_rules", tuple(self.result_rules))
        object.__setattr__(self, "boundary_flows", tuple(self.boundary_flows))
        object.__setattr__(self, "boundary_integrals", tuple(self.boundary_integrals))
        if not self.degrees:
            msg = f"physics {self.name} must offer at least one element degree"
            raise InvariantViolationError(msg)
        for degree in self.degrees:
            check_degree(degree, what=f"physics {self.name}: element degree")
        if repeated := _repeated(self.degrees):
            msg = f"physics {self.name} repeats element degrees: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if self.preferred_degree is not None and self.preferred_degree not in self.degrees:
            msg = f"physics {self.name}: preferred degree {self.preferred_degree} is not offered"
            raise InvariantViolationError(msg)
        for attr in ("variables", "boundary_condition_types", "source_types"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        object.__setattr__(self, "material_properties", tuple(self.material_properties))
        if not self.variables:
            msg = f"physics {self.name} needs at least one field variable"
            raise InvariantViolationError(msg)
        groups: list[tuple[str, list[Identifier]]] = [
            ("field variables", [v.name for v in self.variables]),
            ("boundary condition types", [b.name for b in self.boundary_condition_types]),
            ("source types", [s.name for s in self.source_types]),
            ("material properties", [p.name for p in self.material_properties]),
            ("discretization sections", [s.name for s in self.discretization_sections]),
            ("options", [o.name for o in self.options]),
            ("parameters", [p.name for p in self.parameters]),
            ("boundary quantities", [*self.boundary_flows, *self.boundary_integrals]),
        ]
        if stored := [str(p.name) for p in self.parameters if p.needed_by_transient]:
            msg = (
                f"physics {self.name}: needed_by_transient is for material properties, not "
                f"physics parameters: {', '.join(stored)}"
            )
            raise InvariantViolationError(msg)
        named = [str(p.name) for p in self.material_properties if p.is_identifier]
        if named:
            msg = (
                f"physics {self.name}: a material property must be a quantity: {', '.join(named)}"
            )
            raise InvariantViolationError(msg)
        for what, names in groups:
            if repeated := _repeated(names):
                msg = f"physics {self.name} repeats {what}: {', '.join(repeated)}"
                raise InvariantViolationError(msg)
        offered = {b.name for b in self.boundary_condition_types}
        for total in self.boundary_condition_types:
            if total.total_of is not None and total.total_of not in offered - {total.name}:
                msg = (
                    f"physics {self.name}: {total.name} is the total of {total.total_of}, which "
                    "is not another of its boundary condition types"
                )
                raise InvariantViolationError(msg)
        stored = [str(p.name) for p in self.material_properties if p.needed_by_transient]
        # A second-order field keeps its inertia properties for eigenvalue steps (ADR 0028)
        # even when transient steps solve it quasi-statically.
        first_order = all(v.time_order == 1 for v in self.variables)
        # An option may give the physics a time derivative (ADR 0044): its properties for
        # that case are then needed by transient steps under that choice only.
        timed = any(option.time_dependent for option in self.options)
        if self.quasi_static and stored and first_order and not timed:
            msg = (
                f"physics {self.name} is quasi-static, so no property is needed by "
                f"transient steps: {', '.join(stored)}"
            )
            raise InvariantViolationError(msg)
        if self.renamable_field and len(self.variables) != 1:
            msg = f"physics {self.name}: only a physics with one field may let models rename it"
            raise InvariantViolationError(msg)

    def with_field(self, name: Identifier | str) -> PhysicsInterface:
        """Return this interface with its field called ``name`` (ADR 0035).

        For one setup of a physics with :attr:`renamable_field`; the unit, the
        conditions and everything else are kept.

        Raises
        ------
        InvariantViolationError
            If the physics does not let models rename its field, or the name is
            not a valid expression variable (letters, digits and ``_``; not a
            coordinate, ``t``, ``time``, a constant or a function name).
        """
        if not self.renamable_field:
            msg = (
                f"physics {self.name} does not let a model rename its field "
                f"{self.variables[0].name}"
            )
            raise InvariantViolationError(msg)
        text = str(name)
        if text in RESERVED_FIELD_NAMES or not text.isidentifier():
            msg = (
                f"field {text!r} is not a valid name for an expression variable (letters, "
                "digits and _, not a coordinate, t, time, pi or a function name)"
            )
            raise InvariantViolationError(msg)
        [variable] = self.variables
        return replace(self, variables=(replace(variable, name=Identifier(text)),))

    def option(self, name: Identifier | str) -> PhysicsOption:
        """Return the option called ``name`` (ADR 0034).

        Raises
        ------
        UnknownEntityError
            If the physics offers no such option.
        """
        wanted = Identifier(str(name))
        for option in self.options:
            if option.name == wanted:
                return option
        offered = _listing(o.name for o in self.options) if self.options else "none"
        msg = f"physics {self.name} has no option {name} (options: {offered})"
        msg += _hint(name, (o.name for o in self.options))
        raise UnknownEntityError(msg)

    def parameter(self, name: Identifier | str) -> ParameterSpec:
        """Return the specification of the physics parameter ``name`` (ADR 0027 section 2).

        Raises
        ------
        UnknownEntityError
            If the physics has no such parameter; the message lists the ones it has.
        """
        wanted = Identifier(str(name))
        for spec in self.parameters:
            if spec.name == wanted:
                return spec
        offered = _listing(p.name for p in self.parameters) if self.parameters else "none"
        msg = f"physics {self.name} has no parameter {str(wanted)!r} (parameters: {offered})"
        msg += _hint(wanted, (p.name for p in self.parameters))
        raise UnknownEntityError(msg)

    def variable(self, name: Identifier | str) -> FieldVariable:
        """Return a field variable by name.

        Raises
        ------
        UnknownEntityError
            If the physics has no such variable.
        """
        wanted = Identifier(str(name))
        for variable in self.variables:
            if variable.name == wanted:
                return variable
        names = _listing(v.name for v in self.variables)
        msg = f"physics {self.name} has no field {str(wanted)!r}; fields: {names}"
        msg += _hint(wanted, (v.name for v in self.variables))
        raise UnknownEntityError(msg)

    def initial_target(self, name: Identifier | str) -> InitialTarget:
        """Resolve the name of an initial value: a field, a component or a rate (ADR 0028).

        See :func:`~omphys.domain.physics.variables.initial_target`.

        Raises
        ------
        UnknownEntityError
            If no field, component or rate of the physics has that name.
        """
        return initial_target(self.variables, name)

    @property
    def default_degree(self) -> int:
        """Element degree of a model that gives none (:attr:`preferred_degree`)."""
        if self.preferred_degree is not None:
            return self.preferred_degree
        return DEFAULT_DEGREE if DEFAULT_DEGREE in self.degrees else min(self.degrees)

    def check_discretization(self, discretization: Discretization, *, context: str = "") -> None:
        """Check that the physics offers the element degree and the sections a model chose.

        Raises
        ------
        InvariantViolationError
            If the degree is not in :attr:`degrees`, or a section is not one of
            :attr:`discretization_sections`; the message lists what is offered.
        """
        where = f"{context}: " if context else ""
        for name, _ in discretization.sections:
            self.discretization_section(name, context=context)
        if discretization.degree in self.degrees:
            return
        offered = _listing(sorted(self.degrees))
        msg = (
            f"{where}physics {self.name} does not offer element degree "
            f"{discretization.degree}; degrees: {offered}"
        )
        raise InvariantViolationError(msg)

    def discretization_section(
        self, name: Identifier | str, *, context: str = ""
    ) -> DiscretizationSection:
        """Return a section of numerical settings the physics accepts under ``discretization``.

        Raises
        ------
        InvariantViolationError
            If the physics has no such section; the message lists the ones it has.
        """
        wanted = Identifier(str(name))
        for section in self.discretization_sections:
            if section.name == wanted:
                return section
        where = f"{context}: " if context else ""
        offered = _listing(["degree", *(s.name for s in self.discretization_sections)])
        msg = (
            f"{where}physics {self.name} has no discretization setting {str(wanted)!r}; "
            f"available: {offered}"
        )
        msg += _hint(wanted, ["degree", *(s.name for s in self.discretization_sections)])
        raise InvariantViolationError(msg)

    def scope(self, coordinates: Iterable[str] = COORDINATES) -> Scope:
        """Variables an expression of this physics may use: its fields, coordinates and time.

        Parameters
        ----------
        coordinates : iterable of str, optional
            Coordinate names of the model's space; all by default.
        """
        return Scope.of({str(v.name): v.dimension for v in self.variables}, coordinates)

    def boundary_condition_type(self, name: Identifier | str) -> BoundaryConditionType:
        """Return a boundary condition type by name.

        Raises
        ------
        UnknownEntityError
            If the physics has no such type; the message lists the valid ones.
        """
        wanted = Identifier(str(name))
        for bc_type in self.boundary_condition_types:
            if bc_type.name == wanted:
                return bc_type
        names = _listing(b.name for b in self.boundary_condition_types)
        msg = f"physics {self.name} has no boundary condition {str(wanted)!r}; available: {names}"
        raise UnknownEntityError(msg)

    def source_type(self, name: Identifier | str) -> SourceType:
        """Return a source type by name.

        Raises
        ------
        UnknownEntityError
            If the physics has no such type; the message lists the valid ones.
        """
        wanted = Identifier(str(name))
        for source_type in self.source_types:
            if source_type.name == wanted:
                return source_type
        names = _listing(s.name for s in self.source_types)
        msg = f"physics {self.name} has no source {str(wanted)!r}; available: {names}"
        raise UnknownEntityError(msg)


@dataclass(frozen=True, slots=True)
class PhysicsSetup:
    """A physics as configured in a model: where it applies and with which conditions.

    Everything that can be checked against the :class:`PhysicsInterface` is
    checked here. References to the geometry and the materials are checked by
    the model that holds the setup.

    Parameters
    ----------
    label : Identifier
        Name of this setup in the model (e.g. ``heat``); a model may hold two
        setups of the same physics under different labels.
    interface : PhysicsInterface
        The physics being set up.
    regions : tuple of Identifier, optional
        Regions where the physics applies, no repeats; empty means all regions.
    boundary_conditions : tuple of BoundaryCondition, optional
        Applied boundary conditions. A boundary with an essential (Dirichlet)
        condition takes no other condition, except types marked
        ``with_essential`` (ADR 0022), and a condition type is applied at
        most once per boundary. An interface takes at most one contact
        condition, and none together with a Dirichlet or Neumann condition
        (ADR 0020). Boundaries without a condition get the physics' natural
        condition (usually zero flux); interfaces without one are perfect
        contact.
    sources : tuple of Source, optional
        Applied volumetric sources, within ``regions`` when these are given.
    initial_conditions : tuple of InitialCondition, optional
        At most one per field variable.
    discretization : Discretization, optional
        Finite elements of the fields (ADR 0017); P1 by default. The degree
        must be one the physics offers.
    other_fields : tuple of FieldVariable, optional
        Fields solved by the other physics of the model, which the
        expressions of this setup may also read (ADR 0018, section 5); unique
        names, none of them a field of this physics. The model checks that
        another physics solves each one.
    specification : object, optional
        What a configurable physics made of the model's ``equation`` block
        besides the interface (ADR 0026): read by the module's formulation,
        opaque to the core. ``None`` for the other physics.
    equation_regions : tuple of (Identifier, ValuePath), optional
        Regions named inside the ``equation`` block (e.g. coefficients per
        region), each with its path under the setup; like the regions of a
        source, they must lie within ``regions`` when these are given, and
        the model checks that they exist.
    dynamics : Dynamics or None, optional
        For a physics with a second-order field (``FieldVariable.time_order``
        2): whether transient steps solve it with inertia; ``None`` (the
        default) keeps the physics' own choice (:attr:`PhysicsInterface.quasi_static`).
    damping : RayleighDamping or None, optional
        Rayleigh damping of a physics with a second-order field, used when a
        transient step solves it with inertia; none by default.
    options : tuple of (Identifier, str), optional
        Choices of the physics' options (ADR 0034), by name; each must be an
        option of the interface and one of its choices, at most once. Options
        left out take their default (:meth:`option`).
    parameters : Parameters, optional
        Values of the physics parameters (ADR 0027 section 2), checked against
        :attr:`PhysicsInterface.parameters` (names, units, bounds; expressions
        only where the specification allows them, in this setup's scope). Read
        them with :meth:`parameter`, which falls back on the default.
    bodies : tuple of Body, optional
        Groups of regions the physics reports something for (:attr:`PhysicsInterface.bodies`,
        ADR 0049), with unique names, within ``regions`` when these are given.
    material_temperature : Quantity or None, optional
        Temperature at which the tables of the materials are read in a model that does not
        calculate it (ADR 0094); ``None`` (the default) is that of
        :func:`material_temperature_spec`, 20 degC.

    Raises
    ------
    UnknownEntityError
        If a condition, source or variable is not offered by the physics.
    InvariantViolationError
        If parameters are missing, unknown or out of bounds, conditions
        conflict, the physics does not offer the element degree, or
        ``dynamics`` or ``damping`` is given for a physics without a
        second-order field, or ``bodies`` for one that reports nothing per body.
    UnitError
        If a value has the wrong dimension.
    """

    label: Identifier
    interface: PhysicsInterface
    regions: tuple[Identifier, ...] = ()
    boundary_conditions: tuple[BoundaryCondition, ...] = ()
    sources: tuple[Source, ...] = ()
    initial_conditions: tuple[InitialCondition, ...] = ()
    discretization: Discretization = field(default_factory=Discretization)
    other_fields: tuple[FieldVariable, ...] = ()
    specification: object = None
    equation_regions: tuple[tuple[Identifier, ValuePath], ...] = ()
    dynamics: Dynamics | None = None
    damping: RayleighDamping | None = None
    options: tuple[tuple[Identifier, str], ...] = ()
    parameters: Parameters = field(default_factory=Parameters)
    bodies: tuple[Body, ...] = ()
    material_temperature: Quantity | None = None

    def __post_init__(self) -> None:
        """Validate the setup against its physics interface."""
        if self.material_temperature is not None:
            material_temperature_spec().check(
                self.material_temperature, context=f"physics {self.label}"
            )
        second = any(v.time_order == 2 for v in self.interface.variables)
        for name in ("dynamics", "damping"):
            if getattr(self, name) is not None and not second:
                msg = (
                    f"physics {self.label}: {name} applies to fields with a second time "
                    f"derivative; {self.interface.name} has none"
                )
                raise InvariantViolationError(msg)
        for attr in (
            "regions",
            "boundary_conditions",
            "sources",
            "initial_conditions",
            "other_fields",
            "equation_regions",
            "options",
            "bodies",
        ):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        if repeated := _repeated(name for name, _ in self.options):
            msg = f"physics {self.label} gives options more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        for key, choice in self.options:
            self.interface.option(key).check(choice, context=f"physics {self.label}")
        if repeated := _repeated(self.regions):
            msg = f"physics {self.label} lists regions more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if repeated := _repeated(f.name for f in self.other_fields):
            msg = f"physics {self.label} lists other fields more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        own = {v.name for v in self.interface.variables}
        if clashing := sorted(str(f.name) for f in self.other_fields if f.name in own):
            msg = (
                f"physics {self.label}: {', '.join(clashing)} is a field of the physics itself, "
                "not of another one"
            )
            raise InvariantViolationError(msg)
        self.interface.check_discretization(self.discretization, context=f"physics {self.label}")
        check_parameters(
            self.parameters,
            self.interface.parameters,
            context=f"physics {self.label}, parameters",
            scope=self.scope(),
        )
        self._check_boundary_conditions()
        self._check_sources()
        self._check_initial_conditions()
        self._check_bodies()
        outside = [
            str(r) for r, _ in self.equation_regions if self.regions and r not in self.regions
        ]
        if outside:
            msg = (
                f"physics {self.label}, equation: regions {_listing(sorted(set(outside)))} are "
                f"outside the physics regions ({_listing(self.regions)})"
            )
            raise InvariantViolationError(msg)

    def _check_bodies(self) -> None:
        """Refuse bodies the physics has no use for, repeated or outside its regions."""
        if self.bodies and not self.interface.bodies:
            msg = (
                f"physics {self.label}: {self.interface.name} reports nothing per body and "
                "takes no 'bodies'"
            )
            raise InvariantViolationError(msg)
        if repeated := _repeated(b.name for b in self.bodies):
            msg = f"physics {self.label} lists bodies more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        for body in self.bodies:
            outside = [r for r in body.regions if self.regions and r not in self.regions]
            if outside:
                msg = (
                    f"physics {self.label}, body {body.name}: regions {_listing(outside)} are "
                    f"outside the physics regions ({_listing(self.regions)})"
                )
                raise InvariantViolationError(msg)

    @property
    def temperature_of_materials(self) -> Quantity:
        """:attr:`material_temperature`, or its default (ADR 0094)."""
        default = material_temperature_spec().default
        assert default is not None
        return self.material_temperature or default

    @property
    def quasi_static(self) -> bool:
        """Whether transient steps solve the physics without a time derivative.

        :attr:`dynamics` when given, otherwise :attr:`PhysicsInterface.quasi_static`,
        unless a chosen option gives the physics a time derivative
        (``PhysicsOption.time_dependent``, ADR 0044).
        """
        if self.dynamics is None:
            timed = any(
                self.option(option.name) in option.time_dependent
                for option in self.interface.options
            )
            return self.interface.quasi_static and not timed
        return self.dynamics is Dynamics.QUASI_STATIC

    @property
    def inertial(self) -> bool:
        """Whether transient steps solve the physics with inertia (generalized-alpha, ADR 0028)."""
        return not self.quasi_static and any(v.time_order == 2 for v in self.interface.variables)

    @property
    def several_fields(self) -> bool:
        """Whether the physics solves more than one field, so with one block per field."""
        return len(self.interface.variables) > 1

    def several_fields_refusal(self, where: str, advice: str | None = None) -> str | None:
        """Say why a physics with several fields is not solved ``where`` (ADR 0033).

        ``None`` for a physics with one field. The validation and the solver both use it,
        so they refuse a model with the same words.

        Parameters
        ----------
        where : str
            What is refused, after "is not solved": ``"in an eigenvalue step"``.
        advice : str, optional
            What to do instead; by default, to solve the physics on its own.
        """
        if not self.several_fields:
            return None
        names = ", ".join(str(v.name) for v in self.interface.variables)
        advice = advice or (
            "solve it on its own, in a stationary or transient step (ADR 0033): "
            "a later step may read its fields (ADR 0063)"
        )
        return (
            f"physics {self.label}: a physics with several fields ({names}) is not solved "
            f"{where} yet; {advice}"
        )

    @property
    def mixed(self) -> bool:
        """Whether a chosen option solves the field in a mixed space (ADR 0037)."""
        return any(self.option(o.name) in o.mixed for o in self.interface.options)

    def mixed_refusal(self, where: str, advice: str = "") -> str | None:
        """Say why a mixed formulation is not solved ``where`` (ADR 0037).

        ``None`` for a physics that is not :attr:`mixed`. The validation and the solver
        both use it.

        Parameters
        ----------
        where : str
            What is refused, after "is not solved": ``"in a co-simulation"``.
        advice : str, optional
            What to do instead; by default, another formulation or the physics on its own.
        """
        if not self.mixed:
            return None
        chosen = ", ".join(
            f"{o.name}: {self.option(o.name)}"
            for o in self.interface.options
            if self.option(o.name) in o.mixed
        )
        return (
            f"physics {self.label}: a mixed formulation ({chosen}) is not solved {where} yet "
            f"(ADR 0037); {advice or 'choose another, or solve the physics on its own'}"
        )

    @property
    def solves_vector(self) -> bool:
        """Whether a field of the physics is a vector (a displacement, a velocity)."""
        return any(v.rank is FieldRank.VECTOR for v in self.interface.variables)

    @property
    def breaking_conditions(self) -> tuple[Identifier, ...]:
        """Types of its conditions that break the field on an interface, without repeats."""
        used = dict.fromkeys(condition.type for condition in self.boundary_conditions)
        return tuple(
            t for t in used if self.interface.boundary_condition_type(t).kind.breaks_field
        )

    def broken_refusal(self, where: str, advice: str | None = None) -> str | None:
        """Say why a field that jumps on an interface is not solved ``where`` (ADR 0020).

        ``None`` for a physics without a condition that breaks its field. The validation
        and the solver both use it.

        Parameters
        ----------
        where : str
            What is refused, after "is not solved": ``"in an eigenvalue step"``.
        advice : str, optional
            What to do instead; by default, to leave the condition out or mesh the layer.
        """
        if not self.breaking_conditions:
            return None
        advice = advice or (
            "leave the condition out (the field is then continuous), or mesh the layer it "
            "stands for (ADR 0020)"
        )
        return (
            f"physics {self.label}: a physics with a condition that breaks its field on an "
            f"interface ({_listing(self.breaking_conditions)}) is not solved {where} yet; {advice}"
        )

    def buckling_refusal(self) -> str | None:
        """Say why a buckling step does not solve the physics (ADR 0051), or ``None``.

        The validation and the solver both use it.
        """
        if self.interface.buckling:
            return None
        return (
            f"physics {self.label}: a buckling step needs a geometric stiffness, which "
            f"{self.interface.name} does not offer (ADR 0051); list in the step's physics "
            "only those that offer one"
        )

    def option(self, name: Identifier | str) -> str:
        """Return the choice of an option: the one given, else the option's default.

        Raises
        ------
        UnknownEntityError
            If the physics offers no such option.
        """
        spec = self.interface.option(name)
        return next((choice for key, choice in self.options if key == spec.name), spec.default)

    @property
    def options_used(self) -> dict[str, str]:
        """Every option with its choice, but for a default that does not count here.

        That is one left out by the model whose :attr:`PhysicsOption.only_with
        <omphys.domain.physics.PhysicsOption.only_with>` is not met.
        """
        given = {key for key, _ in self.options}
        return {
            str(o.name): self.option(o.name)
            for o in self.interface.options
            if o.name in given
            or o.only_with is None
            or self.option(o.only_with[0]) == o.only_with[1]
        }

    def parameter(self, name: Identifier | str) -> ParameterValue | None:
        """Return a physics parameter (ADR 0027 section 2): the value given, else the default.

        ``None`` for an optional parameter left out that has no default.

        Raises
        ------
        UnknownEntityError
            If the physics has no such parameter.
        """
        spec = self.interface.parameter(name)
        if spec.name in self.parameters:
            return self.parameters.value(spec.name)
        return spec.default

    def scope(self, coordinates: Iterable[str] = COORDINATES) -> Scope:
        """Variables an expression of this setup may use (ADR 0015, ADR 0018 section 5).

        The physics' own fields, the fields of the other physics of the model
        (:attr:`other_fields`), the coordinates and time.

        Parameters
        ----------
        coordinates : iterable of str, optional
            Coordinate names of the model's space; all by default.
        """
        fields = {str(f.name): f.dimension for f in self.other_fields}
        fields.update({str(v.name): v.dimension for v in self.interface.variables})
        return Scope.of(fields, coordinates)

    def value_scope(self, item: SetupValue, scope: Scope) -> Scope:
        """Return the scope ``item`` (from :meth:`values`) is checked in.

        ``scope`` extended with the test functions and derivatives the
        parameter's specification allows (:meth:`ParameterSpec.scope_for`, a
        weak contribution of ADR 0026); ``scope`` itself for other values.
        """
        try:
            if item.path[0] == "boundary_conditions":
                bc = self.boundary_conditions[int(item.path[1])]
                bc_type = self.interface.boundary_condition_type(bc.type)
                specs = bc_type.parameters
            elif item.path[0] == "sources":
                source = self.sources[int(item.path[1])]
                specs = self.interface.source_type(source.type).parameters
            else:
                return scope
        except (UnknownEntityError, IndexError, ValueError):
            return scope
        spec = next((s for s in specs if s.name == item.name), None)
        return scope if spec is None else spec.scope_for(scope)

    def _check_boundary_conditions(self) -> None:
        applied: defaultdict[Identifier, list[BoundaryConditionType]] = defaultdict(list)
        for bc in self.boundary_conditions:
            bc_type = self.interface.boundary_condition_type(bc.type)
            context = f"physics {self.label}, boundary condition {bc.type}"
            check_parameters(
                bc.parameters, bc_type.parameters, context=context, scope=self.scope()
            )
            for boundary in bc.boundaries:
                applied[boundary].append(bc_type)
        for boundary, types in applied.items():
            if repeated := _repeated(t.name for t in types):
                msg = (
                    f"physics {self.label}: boundary {boundary} gets "
                    f"{', '.join(repeated)} more than once"
                )
                raise InvariantViolationError(msg)
            given = {t.name for t in types}
            for total in types:
                if total.total_of in given:
                    msg = (
                        f"physics {self.label}: boundary {boundary} has {total.name} and also "
                        f"{total.total_of}; give the total or the value per unit area, not both"
                    )
                    raise InvariantViolationError(msg)
            essential = [t.name for t in types if t.kind.is_essential]
            clashing = [t.name for t in types if not t.kind.is_essential and not t.with_essential]
            if essential and (len(essential) > 1 or clashing):
                others = _listing([*essential[1:], *clashing])
                msg = (
                    f"physics {self.label}: boundary {boundary} has the essential condition "
                    f"{essential[0]} and also {others}"
                )
                raise InvariantViolationError(msg)
            self._check_contact(boundary, types)

    def _check_contact(self, boundary: Identifier, types: list[BoundaryConditionType]) -> None:
        """At most one contact condition per interface, without Dirichlet or Neumann (rule 4)."""
        contact = [t.name for t in types if t.kind.breaks_field]
        if not contact:
            return
        if len(contact) > 1:
            msg = (
                f"physics {self.label}: interface {boundary} has more than one contact "
                f"condition: {_listing(contact)}"
            )
            raise InvariantViolationError(msg)
        excluded = (BoundaryConditionKind.DIRICHLET, BoundaryConditionKind.NEUMANN)
        clashing = [t.name for t in types if t.kind in excluded]
        if clashing:
            msg = (
                f"physics {self.label}: interface {boundary} has the contact condition "
                f"{contact[0]} and also {_listing(clashing)}; a contact condition takes no "
                "fixed value or surface source on the same interface (to model a source "
                "between two contact resistances, mesh the layer)"
            )
            raise InvariantViolationError(msg)

    def _check_sources(self) -> None:
        for source in self.sources:
            source_type = self.interface.source_type(source.type)
            context = f"physics {self.label}, source {source.type}"
            check_parameters(
                source.parameters,
                source_type.parameters,
                context=context,
                scope=self.scope(),
            )
            outside = [r for r in source.regions if self.regions and r not in self.regions]
            if outside:
                msg = (
                    f"{context}: regions {_listing(outside)} are outside the physics "
                    f"regions ({_listing(self.regions)})"
                )
                raise InvariantViolationError(msg)

    def _check_initial_conditions(self) -> None:
        if repeated := _repeated(ic.variable for ic in self.initial_conditions):
            msg = f"physics {self.label}: more than one initial value for {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        targets = [self.interface.initial_target(ic.variable) for ic in self.initial_conditions]
        wholes = {t.quantity for t in targets if t.component is None}
        if mixed := sorted(str(t.name) for t in targets if t.component and t.quantity in wholes):
            msg = (
                f"physics {self.label}: initial values {', '.join(mixed)} repeat a component "
                "of a vector given whole"
            )
            raise InvariantViolationError(msg)
        for ic, target in zip(self.initial_conditions, targets, strict=True):
            check_initial_value(
                target, ic.value, context=f"physics {self.label}", scope=self.scope()
            )

    def source_states(self) -> tuple[StateVariableSpec, ...]:
        """State variables the sources bring (:attr:`SourceType.state`, ADR 0061), in order."""
        field = str(self.interface.variables[0].name)
        found = []
        for index, source in enumerate(self.sources):
            state = self.interface.source_type(source.type).state
            if state is None:
                continue
            given = None
            if state.parameter in source.parameters:
                given = str(source.parameters.identifier(state.parameter))
            name = state.name(given, field)
            law = state.law(source, field, str(name))
            found.append(
                StateVariableSpec(
                    name,
                    self.label,
                    state.unit,
                    law.rate,
                    law.initial,
                    source.regions,
                    coupling=StateCoupling.IMPLICIT,
                    steady=law.steady,
                    origin=("physics", str(self.label), "sources", index),
                )
            )
        return tuple(found)

    def values(self) -> Iterator[SetupValue]:
        """Every physics parameter, parameter of the conditions and sources, then initial value."""
        for name, value in self.parameters.items:
            yield SetupValue(("parameters", str(name)), "physics parameter", name, value)
        for index, bc in enumerate(self.boundary_conditions):
            for name, value in bc.parameters.items:
                owner = f"boundary condition {bc.type}"
                yield SetupValue(("boundary_conditions", index, str(name)), owner, name, value)
        for index, source in enumerate(self.sources):
            for name, value in source.parameters.items:
                owner = f"source {source.type}"
                yield SetupValue(("sources", index, str(name)), owner, name, value)
        for ic in self.initial_conditions:
            path: ValuePath = ("initial", str(ic.variable))
            yield SetupValue(path, "initial value", ic.variable, ic.value)

    def findings(self, space: Space) -> tuple[Finding, ...]:
        """Return what the physics' rules (:attr:`PhysicsInterface.rules`) find here.

        Parameters
        ----------
        space : Space
            The space of the model's geometry.
        """
        axes = space.coordinates
        components = tuple(
            Finding(
                f"initial value {ic.variable} names the component {target.component}, but the "
                f"components of a {space.value} model are {', '.join(axes)}",
                ("initial", str(ic.variable)),
            )
            for ic in self.initial_conditions
            if (target := self.interface.initial_target(ic.variable)).component is not None
            and target.component not in axes
        )
        return components + tuple(
            finding for rule in self.interface.rules for finding in rule(self, space)
        )

    @property
    def varying_values(self) -> tuple[SetupValue, ...]:
        """Values given as expressions or tables (ADR 0015), in :meth:`values` order."""
        return tuple(v for v in self.values() if isinstance(v.value, Expression))

    @property
    def referenced_boundaries(self) -> tuple[Identifier, ...]:
        """Boundaries named by the boundary conditions, sorted, without repeats."""
        return tuple(sorted({b for bc in self.boundary_conditions for b in bc.boundaries}))

    @property
    def referenced_regions(self) -> tuple[Identifier, ...]:
        """Regions named by the setup (sources, equation, bodies), sorted, without repeats."""
        named = set(self.regions) | {r for s in self.sources for r in s.regions}
        named |= {r for r, _ in self.equation_regions}
        named |= {r for body in self.bodies for r in body.regions}
        return tuple(sorted(named))


def _hint(wanted: object, valid: Iterable[object]) -> str:
    """``; did you mean ...?`` when a valid name is close to the one written (RNF-11)."""
    hint = did_you_mean(wanted, valid)
    return f"; {hint}" if hint else ""

"""Physics interfaces (what a physics offers) and their setup in a model."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from omphys.domain.expressions import COORDINATES, Expression, Scope
from omphys.domain.physics.conditions import (
    BoundaryCondition,
    BoundaryConditionKind,
    BoundaryConditionType,
    Source,
    SourceType,
)
from omphys.domain.physics.discretization import Discretization, check_degree
from omphys.domain.physics.parameters import ParameterSpec, ParameterValue, check_parameters
from omphys.domain.physics.variables import FieldVariable, InitialCondition
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    UnitError,
    UnknownEntityError,
)

ValuePath = tuple[str | int, ...]
"""Where a value sits in a physics setup, e.g. ``("boundary_conditions", 0, "temperature")``."""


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
    variable: FieldVariable,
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
    degrees : tuple of int, optional
        Finite-element degrees a model may choose for this physics
        (``discretization.degree``, ADR 0017); unique, each at least 1. Only
        P1 by default: a module lists a higher degree once its formulation
        builds its spaces with the model's degree and its verification (MMS)
        covers it.
    quasi_static : bool, optional
        The physics has no time derivative (electric currents, ADR 0018): a
        transient step solves it as a stationary problem at each instant of
        its span, with the data of that instant, so it needs no initial value
        and no property ``needed_by_transient``. ``False`` by default.

    Raises
    ------
    InvariantViolationError
        If there is no variable, a name repeats, the degrees are empty,
        repeated or below 1, or a quasi-static physics has a property
        ``needed_by_transient``.
    """

    name: Identifier
    variables: tuple[FieldVariable, ...]
    boundary_condition_types: tuple[BoundaryConditionType, ...] = ()
    source_types: tuple[SourceType, ...] = ()
    material_properties: tuple[ParameterSpec, ...] = ()
    description: str = ""
    degrees: tuple[int, ...] = (1,)
    quasi_static: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "degrees", tuple(self.degrees))
        if not self.degrees:
            msg = f"physics {self.name} must offer at least one element degree"
            raise InvariantViolationError(msg)
        for degree in self.degrees:
            check_degree(degree, what=f"physics {self.name}: element degree")
        if repeated := _repeated(self.degrees):
            msg = f"physics {self.name} repeats element degrees: {', '.join(repeated)}"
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
        ]
        for what, names in groups:
            if repeated := _repeated(names):
                msg = f"physics {self.name} repeats {what}: {', '.join(repeated)}"
                raise InvariantViolationError(msg)
        stored = [str(p.name) for p in self.material_properties if p.needed_by_transient]
        if self.quasi_static and stored:
            msg = (
                f"physics {self.name} is quasi-static, so no property is needed by "
                f"transient steps: {', '.join(stored)}"
            )
            raise InvariantViolationError(msg)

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
        raise UnknownEntityError(msg)

    def check_discretization(self, discretization: Discretization, *, context: str = "") -> None:
        """Check that the physics offers the element degree a model chose.

        Raises
        ------
        InvariantViolationError
            If the degree is not in :attr:`degrees`; the message lists them.
        """
        if discretization.degree in self.degrees:
            return
        where = f"{context}: " if context else ""
        offered = _listing(sorted(self.degrees))
        msg = (
            f"{where}physics {self.name} does not offer element degree "
            f"{discretization.degree}; degrees: {offered}"
        )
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
        condition takes no other condition, and a condition type is applied at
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

    Raises
    ------
    UnknownEntityError
        If a condition, source or variable is not offered by the physics.
    InvariantViolationError
        If parameters are missing, unknown or out of bounds, conditions
        conflict, or the physics does not offer the element degree.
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

    def __post_init__(self) -> None:
        """Validate the setup against its physics interface."""
        for attr in ("regions", "boundary_conditions", "sources", "initial_conditions"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        if repeated := _repeated(self.regions):
            msg = f"physics {self.label} lists regions more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        self.interface.check_discretization(self.discretization, context=f"physics {self.label}")
        self._check_boundary_conditions()
        self._check_sources()
        self._check_initial_conditions()

    def _check_boundary_conditions(self) -> None:
        applied: defaultdict[Identifier, list[BoundaryConditionType]] = defaultdict(list)
        for bc in self.boundary_conditions:
            bc_type = self.interface.boundary_condition_type(bc.type)
            context = f"physics {self.label}, boundary condition {bc.type}"
            check_parameters(
                bc.parameters, bc_type.parameters, context=context, scope=self.interface.scope()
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
            essential = [t.name for t in types if t.kind.is_essential]
            if essential and len(types) > 1:
                others = _listing(t.name for t in types if t.name != essential[0])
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
                scope=self.interface.scope(),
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
        for ic in self.initial_conditions:
            variable = self.interface.variable(ic.variable)
            check_initial_value(
                variable, ic.value, context=f"physics {self.label}", scope=self.interface.scope()
            )

    def values(self) -> Iterator[SetupValue]:
        """Every parameter of the conditions and sources, then every initial value."""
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
        """Regions named by the setup and its sources, sorted, without repeats."""
        named = set(self.regions) | {r for s in self.sources for r in s.regions}
        return tuple(sorted(named))

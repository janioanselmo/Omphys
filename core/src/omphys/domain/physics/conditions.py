"""Boundary conditions and sources: the types a physics offers and their use in a model."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from omphys.domain.physics.parameters import Parameters, ParameterSpec
from omphys.domain.physics.state import SourceState
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.shared.titles import check_symbol, check_synonyms, check_title


class BoundaryConditionKind(Enum):
    """Mathematical kind of a boundary condition (RF-18).

    Attributes
    ----------
    DIRICHLET
        Prescribes the field (e.g. temperature). Essential condition.
    NEUMANN
        Prescribes the flux (e.g. heat flux). Natural condition.
    ROBIN
        Flux depends on the field (e.g. convection, linearised radiation).
    CONTACT
        On an interface, the flux depends on the jump of the field across it
        (e.g. a thermal contact resistance); the field is broken along the
        interface (ADR 0020). Only on interfaces.

    Periodic conditions are not boundary conditions: they are model-level
    constraints between two boundaries (:class:`~omphys.domain.physics.PeriodicConstraint`,
    ADR 0052).
    """

    DIRICHLET = "dirichlet"
    NEUMANN = "neumann"
    ROBIN = "robin"
    CONTACT = "contact"

    @property
    def is_essential(self) -> bool:
        """Whether the condition prescribes the field itself."""
        return self is BoundaryConditionKind.DIRICHLET

    @property
    def breaks_field(self) -> bool:
        """Whether the field may jump across the faces the condition is on."""
        return self is BoundaryConditionKind.CONTACT


class Placement(Enum):
    """Where a boundary condition type may be applied (ADR 0020).

    Attributes
    ----------
    OUTER
        Only on outer boundaries (e.g. convection to the surroundings).
    INTERFACE
        Only on interfaces between two regions (e.g. a surface heat source,
        a contact resistance).
    ANY
        On both (e.g. a fixed temperature).
    """

    OUTER = "outer"
    INTERFACE = "interface"
    ANY = "any"

    def allows(self, *, interface: bool) -> bool:
        """Whether a condition with this placement may go on an interface or outer boundary."""
        if self is Placement.ANY:
            return True
        return (self is Placement.INTERFACE) == interface


def _check_unique(names: tuple[Identifier, ...], what: str, owner: str) -> None:
    if len(set(names)) != len(names):
        msg = f"{owner} lists a {what} more than once"
        raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class BoundaryConditionType:
    """A boundary condition a physics offers, such as ``convection`` in heat transfer.

    Parameters
    ----------
    name : Identifier
        Name used in the model file.
    kind : BoundaryConditionKind
        Dirichlet, Neumann, Robin or contact.
    parameters : tuple of ParameterSpec
        Parameters it takes; unique names.
    description : str, optional
        One line.
    placement : Placement, optional
        Where it may be applied: outer boundaries (default), interfaces or
        both (ADR 0020). A contact condition goes only on interfaces.
    unsolved : str, optional
        Why ``omphys run`` cannot solve the condition yet, for a type that
        ``omphys validate`` already checks while its solver is being built
        (e.g. ``"... ADR 0022 PR 4"``); ``omphys run`` refuses a model that
        uses it, with this text. Empty (the default): the condition is solved.
    with_essential : bool, optional
        Whether it may share a boundary with an essential (Dirichlet)
        condition. ``False`` by default: a fixed field leaves nothing for a
        flux condition to set. A condition whose boundary also acts on other
        boundaries sets it ``True``: a surface at a fixed temperature still
        radiates to the surfaces it sees (ADR 0022). An essential type
        cannot set it.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    synonyms : tuple of str, optional
        Other words that find it in a search, in lowercase (``voltage`` for a potential).
    symbol : str, optional
        What a drawing of the model shows where it is, a lowercase name; by its ``kind`` when
        empty. Those that the interface draws: ``fixed``, ``guided`` (slides, does not leave),
        ``wall``, ``temperature``, ``heat``, ``voltage``, ``ground``, ``concentration``,
        ``value``, ``flux``, ``exchange``, ``contact``, and those with a direction. ``force``
        and ``velocity`` point along the vector of the parameters that end in ``_x``, ``_y``,
        ``_z`` and ``_r``; ``pressure``, and a ``velocity`` given by one parameter without an
        axis, point into the body where the value is positive.
    total_of : Identifier or None, optional
        For a condition that gives a total over its boundaries together (a force in N), the type
        that gives the same per unit area (a traction in Pa). The two may not share a boundary.

    Raises
    ------
    InvariantViolationError
        If a parameter name repeats, a contact condition is not placed only
        on interfaces, or an essential condition sets ``with_essential``.
    """

    name: Identifier
    kind: BoundaryConditionKind
    parameters: tuple[ParameterSpec, ...]
    description: str = ""
    placement: Placement = Placement.OUTER
    unsolved: str = ""
    with_essential: bool = False
    title: str = ""
    synonyms: tuple[str, ...] = ()
    symbol: str = ""
    total_of: Identifier | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"boundary condition type {self.name}")
        check_symbol(self.symbol, f"boundary condition type {self.name}")
        object.__setattr__(self, "synonyms", tuple(self.synonyms))
        check_synonyms(
            self.synonyms, f"boundary condition type {self.name}", str(self.name), self.title
        )
        object.__setattr__(self, "parameters", tuple(self.parameters))
        names = tuple(p.name for p in self.parameters)
        _check_unique(names, "parameter", f"boundary condition type {self.name}")
        if self.kind.breaks_field and self.placement is not Placement.INTERFACE:
            msg = (
                f"boundary condition type {self.name}: a {self.kind.value} condition "
                "must be placed only on interfaces"
            )
            raise InvariantViolationError(msg)
        if self.kind.is_essential and self.with_essential:
            msg = (
                f"boundary condition type {self.name}: an essential condition sets no "
                "with_essential"
            )
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class CarryingVelocity:
    """The velocity by which a source carries the field of its physics (ADR 0063).

    Parameters
    ----------
    prefix : str
        Its components are the parameters ``<prefix>_<coordinate>``.
    high_degree : str
        What is only approximate when the velocity is that of a flow and the field has a
        higher degree than the flow's pressure, for the warning and the run's note.
    """

    prefix: str
    high_degree: str


@dataclass(frozen=True, slots=True)
class SourceType:
    """A volumetric source a physics offers, such as ``heat_source`` in heat transfer.

    Parameters
    ----------
    name : Identifier
        Name used in the model file.
    parameters : tuple of ParameterSpec
        Parameters it takes; unique names.
    description : str, optional
        One line.
    state : SourceState or None, optional
        The state variable each source of the type brings (ADR 0061); none by default.
    carrier : CarryingVelocity or None, optional
        The velocity that carries the field, for an advection; none by default.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    synonyms : tuple of str, optional
        Other words that find it in a search, in lowercase (``voltage`` for a potential).

    Raises
    ------
    InvariantViolationError
        If a parameter name repeats, or ``state`` is named by a parameter that is not an
        optional identifier parameter of the type.
    """

    name: Identifier
    parameters: tuple[ParameterSpec, ...]
    description: str = ""
    state: SourceState | None = None
    carrier: CarryingVelocity | None = None
    title: str = ""
    synonyms: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"source type {self.name}")
        object.__setattr__(self, "synonyms", tuple(self.synonyms))
        check_synonyms(self.synonyms, f"source type {self.name}", str(self.name), self.title)
        object.__setattr__(self, "parameters", tuple(self.parameters))
        names = tuple(p.name for p in self.parameters)
        _check_unique(names, "parameter", f"source type {self.name}")
        if self.state is not None and not any(
            p.name == self.state.parameter and p.is_identifier and not p.required
            for p in self.parameters
        ):
            msg = (
                f"source type {self.name}: {self.state.parameter}, which names its state "
                "variable, must be an optional identifier parameter"
            )
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class BoundaryCondition:
    """A boundary condition applied in a model.

    Parameters
    ----------
    type : Identifier
        Name of a :class:`BoundaryConditionType` of the physics.
    boundaries : tuple of Identifier
        Boundaries it applies to; at least one, no repeats.
    parameters : Parameters, optional
        Values of the condition's parameters.

    Raises
    ------
    InvariantViolationError
        If no boundary is given or one repeats.
    """

    type: Identifier
    boundaries: tuple[Identifier, ...]
    parameters: Parameters = field(default_factory=Parameters)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "boundaries", tuple(self.boundaries))
        if not self.boundaries:
            msg = f"boundary condition {self.type} needs at least one boundary"
            raise InvariantViolationError(msg)
        _check_unique(self.boundaries, "boundary", f"boundary condition {self.type}")


@dataclass(frozen=True, slots=True)
class Source:
    """A volumetric source applied in a model.

    Parameters
    ----------
    type : Identifier
        Name of a :class:`SourceType` of the physics.
    regions : tuple of Identifier, optional
        Regions it applies to, no repeats; empty means every region of the physics.
    parameters : Parameters, optional
        Values of the source's parameters.

    Raises
    ------
    InvariantViolationError
        If a region repeats.
    """

    type: Identifier
    regions: tuple[Identifier, ...] = ()
    parameters: Parameters = field(default_factory=Parameters)

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "regions", tuple(self.regions))
        _check_unique(self.regions, "region", f"source {self.type}")

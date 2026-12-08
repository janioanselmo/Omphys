"""Boundary conditions and sources: the types a physics offers and their use in a model."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from omphys.domain.physics.parameters import Parameters, ParameterSpec
from omphys.domain.shared import Identifier, InvariantViolationError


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

    Periodic conditions and contact between regions come with the physics
    that need them.
    """

    DIRICHLET = "dirichlet"
    NEUMANN = "neumann"
    ROBIN = "robin"

    @property
    def is_essential(self) -> bool:
        """Whether the condition prescribes the field itself."""
        return self is BoundaryConditionKind.DIRICHLET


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
        Dirichlet, Neumann or Robin.
    parameters : tuple of ParameterSpec
        Parameters it takes; unique names.
    description : str, optional
        One line.

    Raises
    ------
    InvariantViolationError
        If a parameter name repeats.
    """

    name: Identifier
    kind: BoundaryConditionKind
    parameters: tuple[ParameterSpec, ...]
    description: str = ""

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "parameters", tuple(self.parameters))
        names = tuple(p.name for p in self.parameters)
        _check_unique(names, "parameter", f"boundary condition type {self.name}")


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

    Raises
    ------
    InvariantViolationError
        If a parameter name repeats.
    """

    name: Identifier
    parameters: tuple[ParameterSpec, ...]
    description: str = ""

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "parameters", tuple(self.parameters))
        names = tuple(p.name for p in self.parameters)
        _check_unique(names, "parameter", f"source type {self.name}")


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

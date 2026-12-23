"""What a co-simulated step exchanges, and where (ADR 0053)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from omphys.domain.shared import Dimension, Identifier, InvariantViolationError, Quantity


@dataclass(frozen=True, slots=True)
class ExternalField:
    """A scalar field on a boundary, given by the other program at each step.

    Parameters
    ----------
    name : Identifier
        Name in the expressions of the boundary conditions. A vector is one field per
        component.
    unit : str
        Its unit; it fixes the dimension. The values exchanged are in SI.

    Raises
    ------
    UnitError
        If the unit is unknown.
    """

    name: Identifier
    unit: str

    def __post_init__(self) -> None:
        """Check the unit."""
        _ = self.dimension

    @property
    def dimension(self) -> Dimension:
        """Dimension of the values."""
        return Quantity.of(1, self.unit, difference=True).dimension


@dataclass(frozen=True, slots=True)
class CoSimulationInterface:
    """Named boundaries of one physics through which data are exchanged.

    Parameters
    ----------
    name : Identifier
        Name of the interface, for messages and the manifest.
    physics : Identifier
        Label of the physics whose field lives there.
    boundaries : tuple of Identifier
        Outer boundaries of the model; at least one.
    reads : tuple of ExternalField, optional
        The external fields its conditions read.
    """

    name: Identifier
    physics: Identifier
    boundaries: tuple[Identifier, ...]
    reads: tuple[ExternalField, ...] = ()

    def __post_init__(self) -> None:
        """Check that there is a boundary."""
        object.__setattr__(self, "boundaries", tuple(self.boundaries))
        object.__setattr__(self, "reads", tuple(self.reads))
        if not self.boundaries:
            msg = f"co-simulation interface {self.name} needs at least one boundary"
            raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class CoSimulation:
    """The co-simulated step of a model.

    Parameters
    ----------
    type : str
        Name of the co-simulation type; an installed module provides it.
    study : Identifier
        Study that holds the step.
    interfaces : tuple of CoSimulationInterface
        Where data are exchanged; at least one.
    step : int, optional
        Number of the step in the study, from 1.
    settings : object, optional
        Settings of the module that provides ``type``; the core never reads them.
    """

    type: str
    study: Identifier
    interfaces: tuple[CoSimulationInterface, ...]
    step: int = 1
    settings: object = None

    def __post_init__(self) -> None:
        """Check that there is an interface."""
        object.__setattr__(self, "interfaces", tuple(self.interfaces))
        if not self.interfaces:
            msg = "a co-simulation needs at least one interface"
            raise InvariantViolationError(msg)

    @property
    def external(self) -> Mapping[str, Dimension]:
        """Dimension of every external field, by name (see ``Expression.with_external``)."""
        return {str(f.name): f.dimension for i in self.interfaces for f in i.reads}

    @property
    def physics(self) -> tuple[Identifier, ...]:
        """Labels of the physics that exchange data, without repeats."""
        return tuple(dict.fromkeys(i.physics for i in self.interfaces))

"""What a co-simulated step exchanges, and where (ADR 0053)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from omphys.domain.shared import Dimension, Identifier, InvariantViolationError, Quantity


@dataclass(frozen=True, slots=True)
class ExternalField:
    """A scalar given by the other program at each step.

    On an interface of boundaries it is a field there, read by the boundary conditions.
    On an interface of regions (ADR 0065) it is one number, the same in all of them, read
    by the sources.

    Parameters
    ----------
    name : Identifier
        Name in the expressions of the boundary conditions or of the sources. A vector is
        one field per component.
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
    """Named boundaries, or regions, of one physics through which data are exchanged.

    An interface is on boundaries (ADR 0053: fields on a surface) or on regions (ADR 0065:
    one number per quantity, for a program without space), never on both.

    Parameters
    ----------
    name : Identifier
        Name of the interface, for messages and the manifest.
    physics : Identifier
        Label of the physics whose field lives there.
    boundaries : tuple of Identifier
        Outer boundaries of the model; at least one, or none with ``regions``.
    reads : tuple of ExternalField, optional
        The external fields its conditions, or its sources, read.
    regions : tuple of Identifier, optional
        Regions of the model, in place of the boundaries.
    """

    name: Identifier
    physics: Identifier
    boundaries: tuple[Identifier, ...]
    reads: tuple[ExternalField, ...] = ()
    regions: tuple[Identifier, ...] = ()

    def __post_init__(self) -> None:
        """Check that there are boundaries or regions, and not both."""
        object.__setattr__(self, "boundaries", tuple(self.boundaries))
        object.__setattr__(self, "reads", tuple(self.reads))
        object.__setattr__(self, "regions", tuple(self.regions))
        if self.boundaries and self.regions:
            msg = (
                f"co-simulation interface {self.name} names boundaries and regions; "
                "use one interface for each"
            )
            raise InvariantViolationError(msg)
        if not self.boundaries and not self.regions:
            msg = f"co-simulation interface {self.name} needs at least one boundary or region"
            raise InvariantViolationError(msg)

    @property
    def on_regions(self) -> bool:
        """Whether the interface is on regions (ADR 0065) instead of boundaries."""
        return bool(self.regions)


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

    def several_physics_refusal(self) -> str | None:
        """Say why interfaces of several physics are not solved; ``None`` with one physics.

        The validation and the solver both use it, as :meth:`group_refusal`.
        """
        if len(self.physics) < 2:
            return None
        return (
            f"co-simulation through interfaces of several physics "
            f"({', '.join(map(str, self.physics))}) is not available yet (ADR 0053); keep the "
            "interfaces of one physics"
        )

    def group_refusal(self, labels: Iterable[object]) -> str | None:
        """Say why coupled physics are not co-simulated; ``None`` if none exchanges data.

        Parameters
        ----------
        labels : iterable of Identifier or str
            Physics the co-simulated step solves by the coupled path
            (:meth:`SimulationModel.solved_coupled
            <omphys.domain.model.SimulationModel.solved_coupled>`).
        """
        names = [str(label) for label in labels]
        if not {str(label) for label in self.physics} & set(names):
            return None
        return (
            f"coupled physics {', '.join(names)}: co-simulation of a coupled group is not "
            "available yet (ADR 0053); the physics that exchanges data must be alone: no "
            "coupling into it, and no field read from or by another physics of the step"
        )

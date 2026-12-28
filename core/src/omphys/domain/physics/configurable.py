"""Physics whose interface is built from the model file (ADR 0026, I2).

Most physics publish a fixed :class:`~omphys.domain.physics.PhysicsInterface`.
A *configurable* physics, such as a user-written PDE (module ``omphys-pde``),
does not know its field, its units or its conditions until a model says them:
it publishes a :class:`ConfigurablePhysics` instead, whose ``configure``
receives the model's ``equation`` block (an :class:`EquationBlock`) and the
model's space, and returns a :class:`ConfiguredPhysics`: the interface the
setup is validated against, plus an opaque *specification* that the module's
formulation reads.

The core knows nothing of any equation form: it turns the block written in the
model file into an :class:`EquationBlock` (names, numbers, texts, lists and
nested blocks, with expressions and tables already read as
:class:`~omphys.domain.expressions.Expression`) and stores the specification
on the :class:`~omphys.domain.physics.PhysicsSetup` without looking into it.
``configure`` reports a problem with a
:class:`~omphys.domain.physics.SettingsError` carrying the path inside the
block, so the model file's line is found.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from omphys.domain.expressions import Expression
from omphys.domain.geometry import Space
from omphys.domain.physics.interface import PhysicsInterface, PhysicsSetup, ValuePath
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.shared.titles import check_area, check_synonyms, check_title

type EquationValue = str | int | float | Expression | tuple[EquationValue, ...] | EquationBlock
"""A node of an equation block: a text (a name, a unit or a quantity such as
``"2e-10 m^2/s"``), a bare number, an expression or table (ADR 0015), a list
(a tuple) or a nested block."""


@dataclass(frozen=True, slots=True)
class EquationBlock:
    """An ``equation`` block of the model file, as plain immutable data.

    Parameters
    ----------
    entries : tuple of (str, EquationValue)
        The keys of the block and their values, in the order of the file;
        unique keys.

    Raises
    ------
    InvariantViolationError
        If a key repeats.
    """

    entries: tuple[tuple[str, EquationValue], ...] = ()

    def __post_init__(self) -> None:
        """Check that the keys are unique."""
        object.__setattr__(self, "entries", tuple(self.entries))
        keys = [key for key, _ in self.entries]
        if len(set(keys)) != len(keys):
            msg = "a key of an equation block is given more than once"
            raise InvariantViolationError(msg)

    @classmethod
    def of(cls, entries: dict[str, EquationValue]) -> EquationBlock:
        """Build a block from a mapping (in its order)."""
        return cls(tuple(entries.items()))

    @property
    def keys(self) -> tuple[str, ...]:
        """The keys, in the order of the file."""
        return tuple(key for key, _ in self.entries)

    def get(self, key: str) -> EquationValue | None:
        """Return the value of a key, or ``None`` if the block has no such key."""
        return next((value for k, value in self.entries if k == key), None)

    def __contains__(self, key: object) -> bool:
        """Whether the block has the key."""
        return any(k == key for k, _ in self.entries)

    def __iter__(self) -> Iterator[str]:
        """Iterate over the keys."""
        return iter(self.keys)

    def __len__(self) -> int:
        """Return the number of keys."""
        return len(self.entries)


@dataclass(frozen=True, slots=True)
class ConfiguredPhysics:
    """What a configurable physics makes of one model's ``equation`` block.

    Parameters
    ----------
    interface : PhysicsInterface
        The interface the setup is validated against (fields, conditions,
        degrees, rules); its name is the physics type (e.g. ``pde``), so the
        formulation is found by that name as for any physics.
    specification : object
        Everything else the module's formulation needs (the coefficients, for
        a PDE); immutable, opaque to the core.
    regions : tuple of (Identifier, ValuePath), optional
        Regions the block names (e.g. coefficients given per region), each
        with the path under the setup where it first appears; the model
        checks that they exist and lie in the physics' regions.
    """

    interface: PhysicsInterface
    specification: object
    regions: tuple[tuple[Identifier, ValuePath], ...] = ()

    def __post_init__(self) -> None:
        """Store the regions as a tuple."""
        object.__setattr__(self, "regions", tuple(self.regions))


Configure = Callable[[EquationBlock, Space], ConfiguredPhysics]
"""``configure(equation, space)``: build the physics of one model's ``equation`` block.

Raises :class:`~omphys.domain.physics.SettingsError` with the path inside the
block (other domain errors are reported at the block itself).
"""


@dataclass(frozen=True, slots=True)
class ConfigurablePhysics:
    """A physics configured by the model's ``equation`` block (ADR 0026, I2).

    Published in the ``omphys.physics`` entry-point group like a
    :class:`~omphys.domain.physics.PhysicsInterface`.

    Parameters
    ----------
    name : Identifier
        Physics type used in the model file (e.g. ``pde``).
    configure : Configure
        Builds the interface and the specification from an equation block.
    description : str, optional
        One line.
    boundary_flows : tuple of Identifier, optional
        As in :class:`~omphys.domain.physics.PhysicsInterface`, for every model.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    area : str, optional
        The field of science it belongs to, as a lowercase name (``heat``, ``solid``), by
        which an interface groups the physics. Nothing is checked against it.
    synonyms : tuple of str, optional
        Other words that find it in a search, in lowercase (``voltage`` for a potential).
    """

    name: Identifier
    configure: Configure
    description: str = ""
    boundary_flows: tuple[Identifier, ...] = ()
    title: str = ""
    area: str = ""
    synonyms: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Store the flows as a tuple."""
        check_title(self.title, f"physics {self.name}")
        check_area(self.area, f"physics {self.name}")
        object.__setattr__(self, "synonyms", tuple(self.synonyms))
        check_synonyms(self.synonyms, f"physics {self.name}", str(self.name), self.title)
        object.__setattr__(self, "boundary_flows", tuple(self.boundary_flows))

    def configured(self, equation: EquationBlock, space: Space) -> ConfiguredPhysics:
        """Call ``configure`` and check that the interface has the physics' name.

        Raises
        ------
        SettingsError
            From ``configure``, with the path inside the block.
        InvariantViolationError
            If the interface ``configure`` returns has another name.
        """
        result = self.configure(equation, space)
        if result.interface.name != self.name:
            msg = (
                f"physics {self.name}: configure returned the interface "
                f"{result.interface.name}; the names must match"
            )
            raise InvariantViolationError(msg)
        return result


@runtime_checkable
class RecordedSpecification(Protocol):
    """A specification that describes itself for the run manifest (ADR 0026, section 7)."""

    def record(self, setup: PhysicsSetup) -> dict[str, object]:
        """Return the equation as solved: plain JSON data (texts, numbers, lists, mappings).

        Parameters
        ----------
        setup : PhysicsSetup
            The setup the specification belongs to (its conditions may hold terms too).
        """
        ...


@runtime_checkable
class ValuedSpecification(Protocol):
    """A specification holding values that may read other physics' fields (ADR 0026).

    The model looks at them to order the solves (ADR 0018): a coefficient
    that reads the field of another physics makes the physics need it.
    """

    def equation_values(self) -> Iterable[tuple[ValuePath, str, object]]:
        """Return every value: its path under the setup, its name and the value."""
        ...


@runtime_checkable
class PlacedSpecification(Protocol):
    """A valued specification whose values act only in some of the physics' regions (ADR 0026).

    The model checks that a value reading another physics' field is evaluated
    only where that field is solved (ADR 0025, rule 3); without this protocol
    every value is taken to act in all of the physics' regions.
    """

    def value_regions(
        self, path: ValuePath, regions: tuple[Identifier, ...]
    ) -> tuple[Identifier, ...]:
        """Return the regions where the value at ``path`` acts.

        Parameters
        ----------
        path : ValuePath
            A path from ``equation_values``.
        regions : tuple of Identifier
            The physics' regions.
        """
        ...


@runtime_checkable
class SeparableSpecification(Protocol):
    """A specification whose terms can be verified one at a time (``omphys verify --per-term``)."""

    def separated(self) -> tuple[tuple[str, object], ...]:
        """Return ``(name, specification)`` pairs, each with one term of the equation.

        Each specification keeps what the equation needs to stay well posed
        (e.g. the diffusion); the name says which term it checks. The first
        pair is that base term alone: the natural boundary conditions are
        verified one at a time with it. Empty when the equation has a single
        term.
        """
        ...


__all__ = [
    "ConfigurablePhysics",
    "Configure",
    "ConfiguredPhysics",
    "EquationBlock",
    "EquationValue",
    "PlacedSpecification",
    "RecordedSpecification",
    "SeparableSpecification",
    "ValuedSpecification",
]

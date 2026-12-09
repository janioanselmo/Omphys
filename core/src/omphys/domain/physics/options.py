"""Physics options: a choice among named alternatives, made once per physics setup (ADR 0031).

A physics may offer choices that are neither a quantity nor a numerical setting:
the constitutive model of a solid (``material_model: neo_hookean``), for
example. It declares each in :attr:`PhysicsInterface.options
<omphys.domain.physics.PhysicsInterface.options>` as a :class:`PhysicsOption`
(name, the allowed choices, the default); a model picks one under the physics'
``options`` block, and the module's formulation reads the choice with
:meth:`PhysicsSetup.option <omphys.domain.physics.PhysicsSetup.option>`. The
core checks the name and the choice and knows nothing of what they mean.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError

_CHOICE = re.compile(r"^[a-z][a-z0-9_]*$")


@dataclass(frozen=True, slots=True)
class PhysicsOption:
    """A choice a physics offers, made once per setup.

    Parameters
    ----------
    name : Identifier
        Key under the physics' ``options`` block (e.g. ``material_model``).
    choices : tuple of str
        Allowed values: lowercase names (letters, digits, ``_``), unique, at least one.
    default : str
        The choice of a setup that does not give one; one of ``choices``.
    description : str, optional
        One line, with what each choice means.

    Raises
    ------
    InvariantViolationError
        If there is no choice, one repeats or is not a lowercase name, or the
        default is not among them.
    """

    name: Identifier
    choices: tuple[str, ...]
    default: str
    description: str = ""

    def __post_init__(self) -> None:
        """Check the choices and the default."""
        object.__setattr__(self, "choices", tuple(self.choices))
        if not self.choices:
            msg = f"option {self.name} needs at least one choice"
            raise InvariantViolationError(msg)
        bad = [c for c in self.choices if not _CHOICE.match(c)]
        if bad:
            msg = f"option {self.name}: choices must be lowercase names, got {', '.join(bad)}"
            raise InvariantViolationError(msg)
        if len(set(self.choices)) != len(self.choices):
            msg = f"option {self.name} repeats a choice"
            raise InvariantViolationError(msg)
        if self.default not in self.choices:
            msg = (
                f"option {self.name}: the default {self.default} is not one of "
                f"{', '.join(self.choices)}"
            )
            raise InvariantViolationError(msg)

    def check(self, choice: str, *, context: str = "") -> None:
        """Raise if ``choice`` is not one of the allowed choices.

        Raises
        ------
        InvariantViolationError
            With the allowed choices.
        """
        if choice not in self.choices:
            where = f"{context}: " if context else ""
            msg = (
                f"{where}option {self.name} is {choice!r}; choose one of {', '.join(self.choices)}"
            )
            raise InvariantViolationError(msg)


__all__ = ["PhysicsOption"]

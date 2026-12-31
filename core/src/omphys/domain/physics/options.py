"""Physics options: a choice among named alternatives, made once per physics setup (ADR 0034).

A physics may offer choices that are neither a quantity nor a numerical setting:
the constitutive model of a solid (``material_model: neo_hookean``), for
example. It declares each in :attr:`PhysicsInterface.options
<omphys.domain.physics.PhysicsInterface.options>` as a :class:`PhysicsOption`
(name, the allowed choices, the default); a model picks one under the physics'
``options`` block, and the module's formulation reads the choice with
:meth:`PhysicsSetup.option <omphys.domain.physics.PhysicsSetup.option>`. The
core checks the name and the choice and knows nothing of what they mean.

An option of a quasi-static physics may name choices that give it a time
derivative (:attr:`PhysicsOption.time_dependent`, ADR 0044): the
electroquasistatic formulation of electric currents, whose displacement
current needs a first-order time integration. Under such a choice the setup is
no longer quasi-static (:attr:`PhysicsSetup.quasi_static
<omphys.domain.physics.PhysicsSetup.quasi_static>`), so transient steps
integrate it with the step's scheme, it needs an initial value and its
materials the properties ``needed_by_transient``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.shared.titles import check_title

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
    time_dependent : tuple of str, optional
        Choices under which a quasi-static physics
        (:attr:`PhysicsInterface.quasi_static
        <omphys.domain.physics.PhysicsInterface.quasi_static>`) has a
        first-order time derivative (ADR 0044); each one of ``choices``. Empty
        by default: the option does not change how time is treated.
    not_adaptive : tuple of str, optional
        Choices for which the error estimate of ``mesh.adaptive`` (ADR 0062) was not
        verified, in a physics that says ``adaptive_mesh=True``; each one of ``choices``.
    not_adaptive_transient : tuple of str, optional
        Further choices for which it was not verified in a transient step (ADR 0071), in a
        physics that says ``adaptive_transient=True``; each one of ``choices``.
    mixed : tuple of str, optional
        Choices under which the formulation solves the field together with auxiliary
        unknowns in one mixed space (ADR 0037); each one of ``choices``. The model then
        refuses what the solver does with one field only
        (:meth:`PhysicsSetup.mixed_refusal
        <omphys.domain.physics.PhysicsSetup.mixed_refusal>`).
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    choice_titles : tuple of (str, str), optional
        The same for some of the choices, each with its title.
    only_with : tuple of (str, str), optional
        Another option of the physics and the choice of it under which this one counts. With
        another choice the default says nothing about the model, and the manifest leaves it out.

    Raises
    ------
    InvariantViolationError
        If there is no choice, one repeats or is not a lowercase name, the
        default is not among them, or a ``time_dependent``, ``not_adaptive``,
        ``not_adaptive_transient`` or ``mixed`` choice is not one of them.
    """

    name: Identifier
    choices: tuple[str, ...]
    default: str
    description: str = ""
    time_dependent: tuple[str, ...] = ()
    not_adaptive: tuple[str, ...] = ()
    not_adaptive_transient: tuple[str, ...] = ()
    mixed: tuple[str, ...] = ()
    title: str = ""
    choice_titles: tuple[tuple[str, str], ...] = ()
    only_with: tuple[str, str] | None = None

    def __post_init__(self) -> None:
        """Check the choices and the default."""
        check_title(self.title, f"option {self.name}")
        object.__setattr__(self, "choice_titles", tuple(self.choice_titles))
        for choice, title in self.choice_titles:
            check_title(title, f"option {self.name}, choice {choice}")
            if choice not in self.choices:
                msg = f"option {self.name}: a title is given to {choice}, which is no choice"
                raise InvariantViolationError(msg)
        object.__setattr__(self, "choices", tuple(self.choices))
        object.__setattr__(self, "time_dependent", tuple(self.time_dependent))
        object.__setattr__(self, "not_adaptive", tuple(self.not_adaptive))
        object.__setattr__(self, "not_adaptive_transient", tuple(self.not_adaptive_transient))
        object.__setattr__(self, "mixed", tuple(self.mixed))
        for key in ("time_dependent", "not_adaptive", "not_adaptive_transient", "mixed"):
            if unknown := [c for c in getattr(self, key) if c not in self.choices]:
                msg = (
                    f"option {self.name}: {key} choices {', '.join(unknown)} are not "
                    f"among {', '.join(self.choices)}"
                )
                raise InvariantViolationError(msg)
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

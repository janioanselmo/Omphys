"""Identifiers that name things in a model (regions, boundaries, materials, physics)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from omphys.domain.shared.errors import InvariantViolationError

_IDENTIFIER_PATTERN = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
MAX_IDENTIFIER_LENGTH = 64


@dataclass(frozen=True, slots=True, order=True)
class Identifier:
    """Name of a model entity, used to cross-reference it in the model file.

    Parameters
    ----------
    value : str
        Starts with a letter and contains only letters, digits, ``_``, ``-`` or
        ``.``; at most :data:`MAX_IDENTIFIER_LENGTH` characters. Case-sensitive.

    Raises
    ------
    InvariantViolationError
        If ``value`` is malformed.

    Examples
    --------
    >>> str(Identifier("copper_wire"))
    'copper_wire'
    """

    value: str

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if len(self.value) > MAX_IDENTIFIER_LENGTH:
            start = f"'{self.value[:40]}...'"
            msg = f"identifier {start} is longer than {MAX_IDENTIFIER_LENGTH} characters"
            raise InvariantViolationError(msg)
        if not _IDENTIFIER_PATTERN.match(self.value):
            msg = (
                f"invalid identifier {self.value!r}: start with a letter and use only "
                "letters, digits, '_', '-' or '.'"
            )
            raise InvariantViolationError(msg)

    def __str__(self) -> str:
        """Return the bare name."""
        return self.value

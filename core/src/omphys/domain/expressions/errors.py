"""Errors and warnings about expressions, with the column where they are (ADR 0015)."""

from __future__ import annotations

from dataclasses import dataclass

from omphys.domain.shared import InvariantViolationError

_EXCERPT_WIDTH = 76
"""Longest excerpt shown under a message; longer texts are cut around the column."""


def excerpt(text: str, start: int, end: int | None = None) -> str:
    """Return the text on one line and a line of carets under ``[start, end)``.

    Line breaks and tabs become spaces, so that columns match the text as a
    single line. Long texts are cut around ``start`` and marked with ``...``.

    Examples
    --------
    >>> print(excerpt("20[degC] + 5[K/min]", 9))
    20[degC] + 5[K/min]
             ^
    """
    line = "".join(" " if ch in "\r\n\t" else ch for ch in text)
    stop = start + 1 if end is None or end <= start else end
    if len(line) > _EXCERPT_WIDTH:
        first = max(0, min(start - _EXCERPT_WIDTH // 2, len(line) - _EXCERPT_WIDTH))
        last = first + _EXCERPT_WIDTH
        prefix = "..." if first > 0 else ""
        suffix = "..." if last < len(line) else ""
        shown = prefix + line[first:last] + suffix
        start = start - first + len(prefix)
        stop = min(stop - first, last - first) + len(prefix)
        line = shown
    marks = "^" * max(1, min(stop, len(line) + 1) - start)
    return f"{line}\n{' ' * start}{marks}"


class ExpressionError(InvariantViolationError):
    """An expression is malformed, uses unknown names or has inconsistent units.

    Parameters
    ----------
    message : str
        What is wrong, without the position.
    text : str, optional
        The expression; empty for tables, which are not text.
    start, end : int or None, optional
        0-based span of the problem in ``text``; ``None`` when it concerns
        the value as a whole.

    Attributes
    ----------
    column : int or None
        1-based column of the problem, or ``None``.
    """

    def __init__(
        self, message: str, text: str = "", start: int | None = None, end: int | None = None
    ) -> None:
        self.message = message
        self.text = text
        self.start = start
        self.end = end
        super().__init__(f"column {self.column}: {message}" if self.column else message)

    @property
    def column(self) -> int | None:
        """1-based column of the problem in the text, or ``None``."""
        return None if self.start is None or not self.text else self.start + 1

    @property
    def excerpt(self) -> str:
        """The text with carets under the problem; empty when there is no position."""
        if self.start is None or not self.text:
            return ""
        return excerpt(self.text, self.start, self.end)


@dataclass(frozen=True, slots=True)
class ExpressionWarning:
    """Something legal but probably not meant, such as ``temperature + 5[degC]``.

    Parameters
    ----------
    message : str
        What looks wrong and how to write it instead.
    text : str
        The expression.
    start, end : int
        0-based span in ``text``.
    """

    message: str
    text: str
    start: int
    end: int

    @property
    def column(self) -> int:
        """1-based column."""
        return self.start + 1

    @property
    def excerpt(self) -> str:
        """The text with carets under the span."""
        return excerpt(self.text, self.start, self.end)

    def __str__(self) -> str:
        """Return ``"column N: message"``."""
        return f"column {self.column}: {self.message}"

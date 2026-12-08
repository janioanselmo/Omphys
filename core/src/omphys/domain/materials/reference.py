"""Bibliographic references for material data (RNF-04)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError

_DOI_PATTERN = re.compile(r"^10\.\d{4,9}/\S+$")
_URL_PATTERN = re.compile(r"^https?://\S+$")


@dataclass(frozen=True, slots=True)
class Reference:
    """Citable source of one or more property values.

    Parameters
    ----------
    key : Identifier
        Short key that properties use to cite this reference (e.g. ``incropera2007``).
    citation : str
        Human-readable citation: author, title, publisher or journal, year.
    doi : str or None, optional
        DOI without the ``https://doi.org/`` prefix (e.g. ``"10.1000/xyz123"``).
        Preferred over ``url``.
    url : str or None, optional
        ``http`` or ``https`` link, for sources without a DOI.

    Raises
    ------
    InvariantViolationError
        If the citation is empty, or the DOI or URL is malformed.
    """

    key: Identifier
    citation: str
    doi: str | None = None
    url: str | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        if not self.citation.strip():
            msg = f"reference {self.key} needs a citation"
            raise InvariantViolationError(msg)
        if self.doi is not None and not _DOI_PATTERN.match(self.doi):
            msg = (
                f"reference {self.key}: invalid DOI {self.doi!r}; expected '10.<prefix>/<suffix>'"
            )
            raise InvariantViolationError(msg)
        if self.url is not None and not _URL_PATTERN.match(self.url):
            msg = f"reference {self.key}: invalid URL {self.url!r}; expected http(s)://..."
            raise InvariantViolationError(msg)

    @property
    def link(self) -> str | None:
        """Best link to the source: the DOI resolver if there is a DOI, else the URL."""
        if self.doi is not None:
            return f"https://doi.org/{self.doi}"
        return self.url

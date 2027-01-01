"""Which of two versions came first: one rule for all that compares versions (ADR 0074)."""

from __future__ import annotations

import re

_VERSION = re.compile(r"([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})(.*)")
_BEFORE = re.compile(r"[-_.]?(a|b|c|rc|alpha|beta|pre|preview|dev)[-_.]?([0-9]{0,9})\b")
_STAGES = {"dev": 0, "a": 1, "alpha": 1, "b": 2, "beta": 2}
_CANDIDATE, _FINAL = 3, 4


def version_key(version: str) -> tuple[int, int, int, int, int, str] | None:
    """Return what orders versions, or ``None`` for one without a number (a development one).

    Examples
    --------
    >>> version_key("1.10.0") > version_key("1.9.3") > version_key("1.9.3rc1")
    True
    >>> version_key("2.0.0rc10") > version_key("2.0.0rc2") > version_key("2.0.0b3")
    True
    >>> version_key("1.9.3+local") > version_key("1.9.3")
    True
    >>> version_key("dev-1a2b3c4") is None
    True
    """
    found = _VERSION.fullmatch(version.strip())
    if found is None:
        return None
    major, minor, patch, rest = found.groups()
    stage, number = _FINAL, 0
    before = _BEFORE.match(rest)
    if before is not None:
        stage, number = _STAGES.get(before[1], _CANDIDATE), int(before[2] or 0)
        rest = rest[before.end() :]
    return int(major), int(minor), int(patch), stage, number, rest


def is_older(version: str, than: str) -> bool:
    """Whether a version came before another; never, if one of them has no number."""
    one, other = version_key(version), version_key(than)
    return one is not None and other is not None and one < other


def is_before_release(version: str) -> bool:
    """Whether a version is a candidate, or comes before one: only who asked for it gets it."""
    key = version_key(version)
    return key is not None and key[3] < _FINAL

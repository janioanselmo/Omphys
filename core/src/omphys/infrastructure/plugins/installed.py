"""The entry points of the installed packages, read once per process.

``importlib.metadata.entry_points`` opens the metadata of every installed package at each
call, about 80 ms of processor time; checking and solving a model asks for several groups,
some of them more than once per step.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from importlib import metadata


def entry_points(group: str) -> metadata.EntryPoints:
    """Return the entry points of a group, as ``importlib.metadata.entry_points`` does.

    The packages are read again only when ``sys.path`` changes: one installed while the
    process runs is found by the next process.

    Parameters
    ----------
    group : str
        The entry-point group.
    """
    return _installed(tuple(sys.path)).select(group=group)


@lru_cache(maxsize=1)
def _installed(path: tuple[str, ...]) -> metadata.EntryPoints:
    """Read every group; ``path`` is only the key of the cache."""
    return metadata.entry_points()

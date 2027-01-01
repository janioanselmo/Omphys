"""The mesh nodes that each named boundary and region of a run has (no Qt).

The run writes them once, in ``<model>_names.npz``, and ``names`` of its manifest says which name
each number is. Runs of Omphys 1.6 and before have neither, and nothing is then known here.
"""

from __future__ import annotations

import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from omphys_gui.model.results import RunResults

_KINDS = {"boundary": ("boundaries", "interfaces"), "region": ("regions",)}
"""The entries of ``names`` that the numbers of each kind in the file are in."""


@dataclass(frozen=True, slots=True)
class Held:
    """Which of some places a name has.

    Parameters
    ----------
    here : numpy.ndarray of bool
        For each place, whether it is a node of the boundary or region.
    whole : bool
        Whether all the nodes of it are among the places.
    """

    here: Any
    whole: bool


class NamedNodes:
    """The nodes of the named boundaries and regions.

    Parameters
    ----------
    boundaries, regions : mapping of str to numpy.ndarray
        The places (n x 3, in m) of the nodes of each. There are no regions where the geometry has
        only one.
    """

    def __init__(self, boundaries: Mapping[str, Any], regions: Mapping[str, Any]) -> None:
        self._places = {"boundary": dict(boundaries), "region": dict(regions)}
        self._last: tuple[Any, float, dict[str, dict[str, Held]]] | None = None

    def boundaries(self, points: Any, near: float) -> dict[str, Held]:
        """Return the places that each boundary has; ``near`` is how far a node may be, in m."""
        return self._held(points, near)["boundary"]

    def regions(self, points: Any, near: float) -> dict[str, Held]:
        """Return the places that each region has. Where two meet, both have them."""
        return self._held(points, near)["region"]

    def _held(self, points: Any, near: float) -> dict[str, dict[str, Held]]:
        """Compare the nodes with places, once for all the instants of a field."""
        import numpy as np

        last = self._last  # another thread may put its own there
        if last is not None and last[1] == near and np.array_equal(last[0], points):
            return last[2]
        points = np.array(points, dtype=float)
        different, of_point = np.unique(_numbers(points, near), return_inverse=True)
        found: dict[str, dict[str, Held]] = {}
        for kind, names in self._places.items():
            found[kind] = {}
            for name, places in names.items():
                own = _numbers(places, near)
                at = np.minimum(np.searchsorted(different, own), len(different) - 1)
                there = different[at] == own
                held = np.zeros(len(different), dtype=bool)
                held[at[there]] = True
                found[kind][name] = Held(held[of_point.ravel()], bool(there.all()))
        self._last = points, near, found
        return found


def _numbers(points: Any, near: float) -> Any:
    """Return a number for each place, the same for two that differ by round-off only.

    That of the box of side ``near`` that has it. No node is at the edge of one but by a rare
    chance, which costs a name and never gives a wrong one.
    """
    import numpy as np

    boxes = np.floor(np.asarray(points) / (near or 1.0) + (0.37, 0.61, 0.83)).astype(np.int64)
    factors = np.array([0x9E3779B97F4A7C15, 0xC2B2AE3D27D4EB4F, 0x165667B19E3779F9], np.uint64)
    return (boxes.astype(np.uint64) * factors).sum(axis=1, dtype=np.uint64)


def named_nodes(results: RunResults) -> NamedNodes | None:
    """Return the nodes of the names of a run; ``None`` if it does not say, or cannot be read."""
    names = results.manifest.get("names")
    if not isinstance(names, dict) or not isinstance(names.get("file"), str):
        return None
    file = results.file(names["file"])
    known = tuple(
        (kind, str(name), tag)
        for kind, entries in _KINDS.items()
        for entry in entries
        if isinstance(names.get(entry), dict)
        for name, tag in names[entry].items()
        if isinstance(tag, int)
    )
    try:
        return _read(file, file.stat().st_mtime_ns, known)
    except OSError:
        return None


@lru_cache(maxsize=4)  # the run shown and the one that it is compared with
def _read(file: Path, _written: int, known: tuple[tuple[str, str, int], ...]) -> NamedNodes | None:
    import numpy as np

    found: dict[str, dict[str, Any]] = {kind: {} for kind in _KINDS}
    try:
        with np.load(file, allow_pickle=False) as data:
            points = np.asarray(data["points"], dtype=float).reshape(-1, 3)
            for kind, name, tag in known:
                own = data[f"{kind}_nodes"][data[f"{kind}_tags"] == tag]
                if len(own):
                    found[kind][name] = points[own]
    except (OSError, ValueError, KeyError, IndexError, EOFError, zipfile.BadZipFile, zlib.error):
        return None
    return NamedNodes(found["boundary"], found["region"])

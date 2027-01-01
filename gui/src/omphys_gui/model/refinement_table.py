"""The table of the zones with smaller cells, ``mesh.refinements``, without Qt.

Each row is a zone: where it is, the size of the cells there and the length over which they grow to
the size of the others. A zone is some regions, some boundaries or interfaces, or a box between two
corners. As in :mod:`omphys_gui.model.geometry_tables`, a change of a cell is one edit of the
document, and what a table cannot hold is shown as a YAML text, as it is.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.builder import split_list
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.geometry import flow, unused_name
from omphys_gui.model.geometry_tables import is_shared, is_simple_map
from omphys_gui.model.language import tr

REFINEMENTS: KeyPath = ("mesh", "refinements")

_ZONES = ("regions", "boundaries", "box")
_SIZE = re.compile(r"\s*(\d+\.?\d*(?:[eE][-+]?\d+)?)\s*([^\d\s].*)")
_PARAMETER = re.compile(r"\$(?:\((.+)\)|(\w+))")


@dataclass(frozen=True, slots=True)
class RefinementRow:
    """A zone with smaller cells.

    Parameters
    ----------
    name : str
        What the file calls it: any name, that nothing else uses.
    zone : str
        ``regions``, ``boundaries`` or ``box``; empty where it is not said yet.
    where : tuple of str
        The names, or the two corners of the box, each as ``[x, y, z]``.
    size : str
        The size of the cells, as written.
    transition : str
        Over what length they grow; empty for the one that the engine chooses.
    """

    name: str
    zone: str
    where: tuple[str, ...]
    size: str
    transition: str

    @property
    def path(self) -> KeyPath:
        """Where the zone is in the model."""
        return (*REFINEMENTS, self.name)


def read_refinements(value: Any) -> tuple[RefinementRow, ...] | None:
    """Return the rows of ``refinements``, or ``None`` where a table cannot hold it."""
    if value is None:
        return ()
    if not is_simple_map(value):
        return None
    rows = []
    for name, entry in value.items():
        if not is_simple_map(entry) or not set(entry) <= {*_ZONES, "size", "transition"}:
            return None
        zones = [zone for zone in _ZONES if entry.get(zone) is not None]
        size, transition = (_length(entry.get(key)) for key in ("size", "transition"))
        where = _where(zones[0], entry[zones[0]]) if zones else ()
        if len(zones) > 1 or where is None or size is None or transition is None:
            return None
        rows.append(RefinementRow(name, zones[0] if zones else "", where, size, transition))
    return tuple(rows)


def _length(value: Any) -> str | None:
    """Return a length as written, empty for none, or ``None`` for what is not one."""
    if value is None:
        return ""
    plain = isinstance(value, str | int | float) and not isinstance(value, bool)
    return str(value) if plain and not is_shared(value) else None


def _where(zone: str, value: Any) -> tuple[str, ...] | None:
    if zone != "box" and isinstance(value, str):
        return None if is_shared(value) else (str(value),)
    if not isinstance(value, Sequence) or isinstance(value, str) or is_shared(value):
        return None
    if zone != "box":
        named = all(isinstance(name, str) and not is_shared(name) for name in value)
        return tuple(map(str, value)) if named else None
    corners = []
    for corner in value:
        if not isinstance(corner, Sequence) or isinstance(corner, str) or is_shared(corner):
            return None
        lengths = [_length(each) for each in corner]
        if not all(lengths):
            return None
        corners.append(f"[{', '.join(map(str, lengths))}]")
    return tuple(corners) if len(corners) == 2 else None


# ---------------------------------------------------------------------- where
def places(geometry: Any) -> dict[str, tuple[str, str]]:
    """Return where the cells can be smaller: what a person reads, and the zone and the name.

    Parameters
    ----------
    geometry : Any
        The ``geometry`` of the model.

    Examples
    --------
    >>> places({"regions": ["plate"], "boundaries": ["hole", "plate"]})
    {'hole': ('boundaries', 'hole'), 'plate (boundary)': ('boundaries', 'plate'), \
'plate (region)': ('regions', 'plate')}
    """
    written = geometry if isinstance(geometry, Mapping) else {}
    found = {key: _names(written.get(key)) for key in ("regions", "boundaries", "interfaces")}
    faces = list(dict.fromkeys((*found["boundaries"], *found["interfaces"])))
    both = set(faces) & set(found["regions"])
    boundary, region = tr("{0} (boundary)"), tr("{0} (region)")
    return {
        **{(boundary.format(n) if n in both else n): ("boundaries", n) for n in faces},
        **{(region.format(n) if n in both else n): ("regions", n) for n in found["regions"]},
    }


def say_where(row: RefinementRow, known: Mapping[str, tuple[str, str]]) -> str:
    """Return where a zone is, as :func:`set_where` reads it."""
    words = {place: text for text, place in known.items()}
    return ", ".join(words.get((row.zone, name), name) for name in row.where)


def _names(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value,)
    return tuple(map(str, value)) if isinstance(value, Mapping | Sequence) else ()


def set_where(document: ModelDocument, row: RefinementRow, text: str) -> None:
    """Put a zone elsewhere: the names of regions or of boundaries, or ``[x, y], [x, y]``.

    Raises
    ------
    DocumentError
        If a name is not in the geometry, if regions and boundaries are mixed or if the box has
        not two corners.
    """
    items = [item for item in split_list(text) if item]
    if not items:
        raise DocumentError(tr("say where the cells are smaller"))
    if any(item.startswith("[") for item in items):
        corners = [split_list(item[1:-1]) for item in items if re.fullmatch(r"\[.+\]", item)]
        if len(items) != 2 or len(corners) != 2 or not all(all(corner) for corner in corners):
            raise DocumentError(tr("a box has two opposite corners: [0 mm, 0 mm], [5 mm, 2 mm]"))
        zone, value = "box", flow(corners)
    else:
        known = places(document.value(("geometry",)))
        found = []
        for item in items:
            if item not in known:
                text = tr("{0} is not a region, a boundary or an interface of the geometry")
                raise DocumentError(text.format(item))
            found.append(known[item])
        if len({kind for kind, _ in found}) > 1:
            raise DocumentError(tr("regions and boundaries need a row each"))
        zone = found[0][0]
        names = list(dict.fromkeys(name for _, name in found))
        value = names[0] if len(names) == 1 else flow(names)
    document.set_value((*row.path, zone), value)
    if row.zone and row.zone != zone:
        document.remove((*row.path, row.zone))


# ---------------------------------------------------------------------- the other edits
def add_refinement(document: ModelDocument) -> int:
    """Add a zone at a place without one, with cells a quarter of the others; return its row.

    Raises
    ------
    DocumentError
        If the geometry has no region and no boundary yet.
    """
    rows = read_refinements(document.value(REFINEMENTS)) or ()
    known = places(document.value(("geometry",)))
    if not known:
        raise DocumentError(tr("the geometry has no region and no boundary yet"))
    taken = {(row.zone, name) for row in rows for name in row.where}
    zone, name = next((p for p in known.values() if p not in taken), next(iter(known.values())))
    size = smaller(document.value(("mesh", "max_size")))
    entry = flow({zone: name, "size": size})
    document.set_value((*REFINEMENTS, unused_name([r.name for r in rows], "refinement")), entry)
    return len(rows)


def smaller(size: Any) -> str:
    """Return a quarter of a size; 1 mm, to be changed, where there is none to divide.

    Examples
    --------
    >>> smaller("2 cm"), smaller("$h"), smaller("$(L/2)"), smaller(None)
    ('0.5 cm', '$(h/4)', '$((L/2)/4)', '1 mm')
    """
    text = str(size or "")
    if found := _SIZE.fullmatch(text):
        return f"{float(found[1]) / 4:g} {found[2].strip()}"
    if found := _PARAMETER.fullmatch(text.strip()):
        return f"$(({found[1]})/4)" if found[1] else f"$({found[2]}/4)"
    return "1 mm"


def set_length(document: ModelDocument, row: RefinementRow, key: str, text: str) -> None:
    """Write the ``size`` or the ``transition`` of a zone; an empty transition goes away."""
    if text:
        document.set_value((*row.path, key), text)
    elif key == "transition":
        document.remove((*row.path, key))


def remove_refinement(document: ModelDocument, row: RefinementRow) -> None:
    """Take a zone out."""
    document.cut(row.path)

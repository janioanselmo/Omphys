"""Where in the model file the cause of a geometry or mesh error is (RNF-11).

The Gmsh adapters raise :class:`~omphys.application.ports.simulation.SimulationError`
with the key path of the value at fault, such as ``("geometry", "source",
"sides", "hot")``; the use cases add the line of the file. An error that no
single key explains (Gmsh failed, the engine is missing) has no location.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from pydantic import ValidationError

from omphys.application.dto.keys import in_document, key_message
from omphys.application.dto.quantities import meters as meters
from omphys.application.dto.selectors import SOURCE as SOURCE
from omphys.application.dto.selectors import read_place
from omphys.application.ports.documents import Location, dotted
from omphys.application.ports.simulation import SimulationError

_MISSING = object()


def in_source(source: Mapping[str, Any] | None, *keys: str | int) -> Location:
    """Location of a value of ``geometry.source``, without the index of an item not in a list.

    A list of one name may be written as the name alone (``sides: {hot: xmin}``):
    the index the checked source gives it is then not a key of the file.
    """
    location = SOURCE
    value: Any = source
    for key in keys:
        if isinstance(key, int) and not isinstance(value, list):
            break
        location = (*location, key)
        value = _child(value, key)
    return location


def _child(value: Any, key: str | int) -> Any:
    if isinstance(value, Mapping):
        return value.get(key, _MISSING)
    if isinstance(value, list) and isinstance(key, int) and 0 <= key < len(value):
        return value[key]
    return _MISSING


def malformed(error: ValidationError, source: Mapping[str, Any]) -> SimulationError:
    """Turn the first Pydantic error of ``geometry.source`` into a located error.

    Pydantic also puts the names of the alternatives tried in its location
    (``regions.steel.BoxSelector.box``); they are not keys of the file, so the
    location has only those that are, and the key that is missing when it is
    the whole mistake.
    """
    first = error.errors()[0]
    written = in_document(first["loc"], source)
    if written and (message := key_message(first, written[-1])):
        return SimulationError(message, (*SOURCE, *written))
    if place := _misplaced(source, first["loc"]):
        return place
    location = SOURCE
    value: Any = source
    alternatives = False
    for position, part in enumerate(first["loc"]):
        child = _child(value, part)
        if child is not _MISSING:
            location, value = (*location, part), child
        elif first["type"] == "missing" and position == len(first["loc"]) - 1 and not alternatives:
            location = (*location, part)
        else:
            alternatives = True
    return SimulationError(f"{dotted(location)}: {first['msg']}", location)


def _misplaced(source: Mapping[str, Any], at: tuple[int | str, ...]) -> SimulationError | None:
    """Say what is wrong in a selector by place, which Pydantic reports for each kind of them."""
    if len(at) < 2 or not {"cad", "freecad", "mesh"} & set(source):
        return None
    what, name = at[:2]
    value = _child(_child(source, what), name)
    if what not in ("regions", "boundaries", "interfaces") or not isinstance(value, Mapping):
        return None
    where: Location = (*SOURCE, what, name)
    try:
        read_place(value, where)
    except SimulationError as error:
        return error
    msg = f"{dotted(where)}: {next(iter(value))} is not for {what} here; use names"
    return SimulationError(f"{msg} or box" if "cad" in source else msg, where)


def names_location(block: Location, missing: Collection[str], extra: Collection[str]) -> Location:
    """Location of wrong names in a block: the one extra name, or else the whole block."""
    if len(extra) == 1 and not missing:
        return (*block, *extra)
    return block


def check_declared(what: str, declared: Iterable[object], given: Iterable[str]) -> None:
    """Raise if ``geometry.source.<what>`` has names the model does not declare.

    Raises
    ------
    SimulationError
        Naming them.
    """
    unknown = sorted(set(given) - {str(name) for name in declared})
    if unknown:
        msg = f"geometry.source.{what} names undeclared {what}: {', '.join(unknown)}"
        raise SimulationError(msg, names_location((*SOURCE, what), (), unknown))


@contextmanager
def located(location: Location) -> Iterator[None]:
    """Give ``location`` to a :class:`SimulationError` of the block that has none."""
    try:
        yield
    except SimulationError as error:
        if not error.location:
            error.location = location
        raise

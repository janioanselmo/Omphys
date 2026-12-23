"""Reader of the mesh in Nastran bulk data (``.bdf``, ``.nas``): grid points and elements.

The three formats of a card are read: free (commas), small (fields of 8 columns) and large
(fields of 16, with ``*`` after the name), with their continuation lines. The groups are the
property numbers: group ``3`` has the elements of property (PID) 3. The bulk data has no
names for them; the comments some programs write them in are not part of the format.

Loads, supports, materials, properties, parameters and the definitions of coordinate systems
are skipped and counted; a grid point placed in one of those systems is refused. Any other
card is refused with its line, since it may change the mesh: elements that are not simplices
of order 1 or 2, rigid elements, ``INCLUDE``. What comes before ``BEGIN BULK`` and after
``ENDDATA`` is not read.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from omphys.infrastructure.io.meshes.imported import (
    LINE,
    TETRAHEDRON,
    TETRAHEDRON10,
    TRIANGLE,
    TRIANGLE6,
    Element,
    ImportedMesh,
    MeshFileError,
    Simplex,
)

_KINDS = {
    **dict.fromkeys(("CBAR", "CBEAM", "CROD", "CTUBE"), LINE),
    **dict.fromkeys(("CTRIA3", "CTRIAR", "CPLSTN3", "CPLSTS3", "CTRAX3"), TRIANGLE),
    **dict.fromkeys(("CTRIA6", "CPLSTN6", "CPLSTS6", "CTRAX6"), TRIANGLE6),
    "CTETRA": TETRAHEDRON,  # or TETRAHEDRON10, by its number of grid points
}
"""Elements read; their grid points come after EID and PID, vertices first."""

_NOT_MESH = re.compile(
    r"P(SOLID|LSOLID|SHELL|COMP|COMPG|BAR|BARL|BEAM|BEAML|ROD|TUBE|LPLANE|ARAM|LOAD|LOAD[124])"
    r"|MAT([1-9]|1[0-9]|T[1-9]|S1|HP|G)|TABLE.*|TEMP(D|P1|RB)?|CREEP"
    r"|SPC(1|D|ADD)?|MPCADD|SUPORT1?|FORCE[12]?|MOMENT[12]?|LOAD|GRAV|RFORCE|DLOAD|[RT]LOAD[12]"
    r"|CORD[123][RCS]"
    r"|QBDY[1-3]|QVOL|QHBDY|CONV|PCONV|RADM|RADBC|EIG(R|RL|B|C|P)|TSTEP(NL)?|NLPARM|FREQ[1-5]?"
)
"""Cards that say nothing of the mesh: property, material, load, support, solution. The
coordinate systems are here because only grid points in the basic one are read."""


def _fields(line: str) -> tuple[bool, list[str], str]:
    """Whether a line has large fields, its fields, and the last one (the continuation's name)."""
    line = line.split("$", 1)[0].rstrip()
    if "," in line:
        fields = [item.strip() for item in line.split(",")]
        large = "*" in fields[0]
        last = 5 if large else 9
        if len(fields) > last + 1:
            msg = f"a line of {len(fields)} fields; a card has at most {last + 1} on each line"
            raise MeshFileError(msg)
        return large, fields[:last], "".join(fields[last:])
    line = line.expandtabs(8)
    first = line[:8].strip()
    large = "*" in first
    width, count = (16, 4) if large else (8, 8)
    starts = range(8, 8 + width * count, width)
    return large, [first, *(line[i : i + width].strip() for i in starts)], line[72:80].strip()


def _cards(text: str, file: str) -> Iterator[tuple[int, str, list[str]]]:
    """Cards of the bulk data: line, name and data fields, with the continuations joined."""
    lines = text.splitlines()
    bulk = [i for i, s in enumerate(lines, start=1) if re.match(r"\s*BEGIN\s+BULK", s, re.I)]
    start = bulk[0] if bulk else 0
    for number, raw in enumerate(lines[:start], start=1):
        if re.match(r"\s*INCLUDE\b", raw, re.IGNORECASE):
            msg = f"{file}, line {number}: INCLUDE takes data from another file; write all in one"
            raise MeshFileError(msg)
    line, name, data, size, goes_on = 0, "", list[str](), 0, ""
    for number, raw in enumerate(lines[start:], start=start + 1):
        if not raw.split("$", 1)[0].strip():
            continue
        try:
            large, (first, *fields), last = _fields(raw)
        except MeshFileError as error:
            msg = f"{file}, line {number}: {error}"
            raise MeshFileError(msg) from error
        if first[:1] in ("", "+", "*"):  # a continuation
            if not name or goes_on.strip("+* ") != first.strip("+* "):
                msg = f"{file}, line {number}: it continues a card that is not the one before it"
                raise MeshFileError(msg)
            goes_on = last
            data += [""] * (size - len(data)) + fields
            size += 4 if large else 8
            continue
        if name:
            yield line, name, data
        line, name, data, size = number, first.rstrip("* ").upper(), fields, 4 if large else 8
        goes_on = last
        if name == "ENDDATA":
            return
    if name:
        yield line, name, data


def _real(text: str) -> float:
    """Read a real number: blank is 0, ``D`` is an exponent and ``1.5-3`` is 1.5e-3."""
    text = text.upper().replace("D", "E")
    return float(re.sub(r"(?<=[\d.])([+-])", r"E\1", text) or 0)


def _count(text: str) -> tuple[int, dict[str, int]]:
    """Count the grid points and the elements of each name apart from the reader, to check it."""
    bulk = re.split(r"(?im)^\s*BEGIN\s+BULK.*$", text, maxsplit=1)[-1]
    bulk = re.split(r"(?im)^\s*ENDDATA", bulk, maxsplit=1)[0]
    names = [n.upper() for n in re.findall(r"(?m)^[ \t]*([A-Za-z][A-Za-z0-9]*)", bulk)]
    return names.count("GRID"), {kind: names.count(kind) for kind in _KINDS if kind in names}


def parse_nastran(text: str, name: str) -> ImportedMesh:
    """Read the mesh of Nastran bulk data from its text; ``name`` is for the messages.

    Raises
    ------
    MeshFileError
        With the line, for what is wrong or not read (see the module).
    """
    mesh = ImportedMesh("Nastran bulk data")
    read: dict[str, int] = {}
    for line, card, fields in _cards(text, name):
        try:
            if card == "GRID":
                _grid(mesh, fields)
            elif card in _KINDS:
                _element(mesh, card, fields)
                read[card] = read.get(card, 0) + 1
            elif card == "GRDSET":
                if fields[1:2] and fields[1] not in ("", "0"):
                    msg = f"GRDSET puts the grid points in coordinate system {fields[1]}"
                    raise MeshFileError(msg)
            elif _NOT_MESH.fullmatch(card):
                mesh.skipped[card] = mesh.skipped.get(card, 0) + 1
            elif card == "ENDDATA":
                break
            else:
                msg = (
                    f"{card} is not known here and may change the mesh; the elements read are "
                    f"{', '.join(_KINDS)}"
                )
                raise MeshFileError(msg)
        except ValueError as error:  # MeshFileError is one
            why = str(error)
            if not isinstance(error, MeshFileError):
                why = f"{card} has a field that is not a number ({error})"
            msg = f"{name}, line {line}: {why}"
            raise MeshFileError(msg) from error
    points, elements = _count(text)
    for card, there in elements.items():
        if read.get(card, 0) != there:
            msg = f"{name}: {read.get(card, 0)} {card} read, but the file has {there}"
            raise MeshFileError(msg)
    return mesh.check(name, points, sum(elements.values()))


def _grid(mesh: ImportedMesh, fields: list[str]) -> None:
    """Take a grid point: ID, CP, X1, X2, X3."""
    label, system, *x = (*fields, "", "", "", "", "")[:5]
    if system not in ("", "0"):
        msg = f"grid point {label} is in coordinate system {system}; only the basic one is read"
        raise MeshFileError(msg)
    if int(label) in mesh.points:
        msg = f"grid point {label} is defined twice"
        raise MeshFileError(msg)
    mesh.points[int(label)] = (_real(x[0]), _real(x[1]), _real(x[2]))


def _element(mesh: ImportedMesh, card: str, fields: list[str]) -> None:
    """Take an element: EID, PID and its grid points."""
    label = int(fields[0])
    if label in mesh.elements:
        msg = f"element {label} is defined twice"
        raise MeshFileError(msg)
    kind: Simplex = _KINDS[card]
    given = fields[2:]
    if card == "CTETRA" and any(given[4:10]):
        kind = TETRAHEDRON10
    nodes = [n for n in given[: kind.nodes] if n]
    if len(nodes) != kind.nodes:
        msg = f"{card} {label}: a {kind.name} needs {kind.nodes} grid points, not {len(nodes)}"
        raise MeshFileError(msg)
    mesh.elements[label] = Element(kind, tuple(int(n) for n in nodes))
    group = str(int(fields[1] or label))  # without a PID it is the EID
    mesh.groups.setdefault(group, []).append(label)

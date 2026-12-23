"""Reader of the mesh in an Abaqus input file (``.inp``): nodes, elements, sets and surfaces.

Read: ``*NODE``, ``*ELEMENT`` (simplices of order 1 and 2), ``*ELSET`` (with ``GENERATE``
and the names of other sets) and ``*SURFACE`` of element faces (``S1``, ...; ``SPOS`` and
``SNEG`` for elements that are the faces themselves). The groups are the element sets and
the surfaces. Names are compared without regard to case, as Abaqus does, and keep the
spelling of their first use. A part with one instance that is not moved is read as a flat
file.

Keywords about materials, sections, loads and output, and all between ``*STEP`` and
``*END STEP``, are skipped and counted. Any other keyword is refused with its line: it may
change the mesh or its sets.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field

from omphys.infrastructure.io.meshes.imported import (
    LINE,
    LINE3,
    TETRAHEDRON,
    TETRAHEDRON10,
    TRIANGLE,
    TRIANGLE6,
    Element,
    ImportedMesh,
    MeshFileError,
    Simplex,
)

_PLANE = r"CPS|CPE|CPEG|CAX|CGAX|DC2D|DCAX|AC2D|ACAX|M3D|SFM3D|DS"
_TYPES = (
    (TETRAHEDRON, r"(C|DC|AC)3D4[A-Z]*"),
    (TETRAHEDRON10, r"(C|DC|AC)3D10[A-Z]*"),
    (TRIANGLE, rf"({_PLANE}|R3D|S|STRI)3[A-Z]*"),
    (TRIANGLE6, rf"({_PLANE})6[A-Z]*|STRI65"),
    (LINE, r"(T2D|T3D|R2D|RAX|DC1D)2[A-Z]*|B[23]1[A-Z]*|SAX1"),
    (LINE3, r"(T2D|T3D|DC1D)3[A-Z]*|B[23]2[A-Z]*|SAX2"),
)
"""Element types that are simplices of order 1 or 2 (the letters after only change physics)."""

_NOT_MESH = """
HEADING, PREPRINT, RESTART, PHYSICAL CONSTANTS, AMPLITUDE, TIME POINTS, STEP,
MATERIAL, DENSITY, ELASTIC, PLASTIC, EXPANSION, CONDUCTIVITY, SPECIFIC HEAT, LATENT HEAT,
DAMPING, HYPERELASTIC, HYPERFOAM, VISCOELASTIC, CREEP, DIFFUSIVITY, SOLUBILITY, DEPVAR,
ELECTRICAL CONDUCTIVITY, JOULE HEAT FRACTION, INELASTIC HEAT FRACTION, DIELECTRIC,
USER MATERIAL, UNIAXIAL TEST DATA, BIAXIAL TEST DATA, PLANAR TEST DATA,
SOLID SECTION, SHELL SECTION, MEMBRANE SECTION, SURFACE SECTION, BEAM SECTION,
BEAM GENERAL SECTION, SHELL GENERAL SECTION, TRANSVERSE SHEAR STIFFNESS,
HOURGLASS STIFFNESS, SECTION CONTROLS, ORIENTATION, TRANSFORM,
BOUNDARY, INITIAL CONDITIONS, CLOAD, DLOAD, DSLOAD, CFLUX, DFLUX, DSFLUX, FILM, SFILM,
RADIATE, SRADIATE, TEMPERATURE, FIELD, FILM PROPERTY,
OUTPUT, NODE OUTPUT, ELEMENT OUTPUT, NODE PRINT, EL PRINT, NODE FILE, EL FILE, FILE FORMAT
"""
_SKIPPED = frozenset(keyword.strip() for keyword in _NOT_MESH.split(","))
"""Keywords that say nothing of the mesh: heading, material, section, load and output."""


def _simplex(kind: str) -> Simplex | None:
    """Return the simplex of an element type; ``None`` for any other element."""
    return next((s for s, pattern in _TYPES if re.fullmatch(pattern, kind.upper())), None)


_FACES = {"S1": 0, "S2": 1, "S3": 2, "S4": 3}

_Data = list[tuple[int, list[str]]]


@dataclass(slots=True)
class _Set:
    """An element set while it is read: labels, names of other sets, where it is defined."""

    spelling: str
    scope: str
    labels: list[tuple[int, int]] = field(default_factory=list)
    others: list[tuple[str, int]] = field(default_factory=list)


@dataclass(slots=True)
class _Reader:
    name: str
    mesh: ImportedMesh = field(default_factory=lambda: ImportedMesh("Abaqus input file"))
    sets: dict[str, _Set] = field(default_factory=dict)
    surfaces: dict[str, tuple[str, _Data]] = field(default_factory=dict)
    scope: str = ""
    parts: int = 0
    instances: list[str] = field(default_factory=list)

    def fail(self, line: int, why: str) -> MeshFileError:
        return MeshFileError(f"{self.name}, line {line}: {why}")

    def numbers(self, line: int, items: list[str]) -> list[int]:
        try:
            return [int(i) for i in items]
        except ValueError as error:
            raise self.fail(line, f"expected whole numbers, got {', '.join(items)}") from error

    # ------------------------------------------------------------------ keywords

    def block(self, line: int, keyword: str, options: dict[str, str], data: _Data) -> None:
        """Read one keyword and its data lines."""
        if keyword in _SKIPPED:
            self.mesh.skipped[f"*{keyword}"] = self.mesh.skipped.get(f"*{keyword}", 0) + 1
            return
        if keyword == "INCLUDE" or "INPUT" in options:
            raise self.fail(line, f"*{keyword} takes data from another file; write all in one")
        if keyword == "NODE":
            self.nodes(line, options, data)
        elif keyword == "ELEMENT":
            self.elements(line, options, data)
        elif keyword == "ELSET":
            self.element_set(line, options, data)
        elif keyword == "NSET":
            name = options.get("NSET", "")
            self.mesh.unusable[name] = "a node set, which does not say which facets it means"
        elif keyword == "SURFACE":
            self.surface(line, options, data)
        elif keyword in ("PART", "ASSEMBLY", "INSTANCE", "END PART", "END ASSEMBLY"):
            self.assembly(line, keyword, options, data)
        elif keyword != "END INSTANCE":
            why = (
                f"*{keyword} is not known here and may change the mesh or its sets; "
                "take it out of the file if it does not"
            )
            raise self.fail(line, why)

    def assembly(self, line: int, keyword: str, options: dict[str, str], data: _Data) -> None:
        """Follow the parts and instances; only one of each, not moved, is read."""
        flat = "write the mesh as a flat file, without parts and assembly"
        if keyword == "PART":
            self.parts += 1
            if self.parts > 1:
                raise self.fail(line, f"a second part is not read; {flat}")
        if keyword == "INSTANCE":
            self.instances.append(options.get("NAME", "").upper())
            if len(self.instances) > 1:
                raise self.fail(line, f"a second instance is not read; {flat}")
            if data:
                raise self.fail(line, f"an instance that is moved is not read; {flat}")
            return
        self.scope = "" if keyword.startswith("END") else keyword.lower()

    def nodes(self, line: int, options: dict[str, str], data: _Data) -> None:
        if options.get("SYSTEM", "R").upper() != "R":
            raise self.fail(line, "only rectangular coordinates (SYSTEM=R) are read")
        for where, items in data:
            label = self.numbers(where, items[:1])[0]
            if label in self.mesh.points:
                raise self.fail(where, f"node {label} is defined twice")
            try:
                values = [float(i.upper().replace("D", "E") or 0) for i in items[1:4]]
            except ValueError as error:
                why = f"node {label} has a coordinate that is not a number"
                raise self.fail(where, why) from error
            x, y, z = (values + [0.0] * 3)[:3]
            self.mesh.points[label] = (x, y, z)

    def elements(self, line: int, options: dict[str, str], data: _Data) -> None:
        kind = options.get("TYPE", "").upper()
        simplex = _simplex(kind)
        if simplex is None:
            why = (
                f"elements of type {kind or '(none)'} are not lines, triangles or tetrahedra "
                "of first or second order, the only ones read"
            )
            raise self.fail(line, why)
        labels = []
        pending: list[int] = []
        for where, items in data:
            pending += self.numbers(where, [i for i in items if i])
            if items[-1] == "" and len(pending) <= simplex.nodes:
                continue  # a line ending with a comma goes on in the next one
            if len(pending) != simplex.nodes + 1:
                why = f"an element {kind} has {simplex.nodes} nodes, not {len(pending) - 1}"
                raise self.fail(where, why)
            label, *nodes = pending
            pending = []
            if label in self.mesh.elements:
                raise self.fail(where, f"element {label} is defined twice")
            self.mesh.elements[label] = Element(simplex, tuple(nodes))
            labels.append((label, where))
        if pending:
            raise self.fail(data[-1][0], f"element {pending[0]} is not complete")
        if "ELSET" in options:
            self.named(line, options["ELSET"]).labels += labels

    def named(self, line: int, name: str) -> _Set:
        """Return the element set of a name, new or to be added to."""
        if not name:
            raise self.fail(line, "a set without a name")
        found = self.sets.setdefault(name.upper(), _Set(name, self.scope))
        if found.scope != self.scope:
            why = f"set {name} is defined both in the part and in the assembly; rename one"
            raise self.fail(line, why)
        return found

    def element_set(self, line: int, options: dict[str, str], data: _Data) -> None:
        target = self.named(line, options.get("ELSET", ""))
        for where, items in data:
            entries = [i for i in items if i]
            if "GENERATE" in options:
                values = self.numbers(where, entries)
                if len(values) not in (2, 3) or values[-1] < 1:
                    raise self.fail(where, "GENERATE needs first, last and a positive increment")
                step = values[2] if len(values) == 3 else 1
                target.labels += [(i, where) for i in range(values[0], values[1] + 1, step)]
                continue
            for entry in entries:
                if entry.isdecimal():
                    target.labels.append((int(entry), where))
                else:
                    target.others.append((entry, where))

    def surface(self, line: int, options: dict[str, str], data: _Data) -> None:
        name = options.get("NAME", "")
        if name.upper() in self.surfaces:
            raise self.fail(line, f"surface {name} is defined twice")
        if options.get("TYPE", "ELEMENT").upper() != "ELEMENT" or "COMBINE" in options:
            self.mesh.unusable[name] = "a surface that is not made of element faces"
            return
        self.surfaces[name.upper()] = (name, data)

    # ----------------------------------------------------------------------- end

    def resolve(self, entry: str, line: int, seen: tuple[str, ...] = ()) -> list[int]:
        """Labels of the elements of an entry: a label, or the name of a set."""
        prefix, dot, rest = entry.rpartition(".")
        if dot and prefix.upper() in self.instances:
            entry = rest
        if entry.isdecimal():
            found = _Set(entry, "", [(int(entry), line)])
        elif entry.upper() not in self.sets or entry.upper() in seen:
            why = "contains itself" if entry.upper() in seen else "is not in the file"
            raise self.fail(line, f"element set {entry} {why}")
        else:
            found = self.sets[entry.upper()]
        for label, where in found.labels:
            if label not in self.mesh.elements:
                raise self.fail(where, f"element {label} of a set is not in the file")
        labels = [label for label, _ in found.labels]
        for other, where in found.others:
            labels += self.resolve(other, where, (*seen, entry.upper()))
        return labels

    def finish(self, nodes: int, elements: int) -> ImportedMesh:
        """Resolve the sets and surfaces, which may name what comes after them, and check."""
        mesh = self.mesh
        for found in self.sets.values():
            labels = self.resolve(found.spelling, 0)
            if not found.spelling.startswith("_"):  # internal sets, as those of a surface
                mesh.groups[found.spelling] = list(dict.fromkeys(labels))
                mesh.unusable.pop(found.spelling, None)  # a node set of the same name
        for key, (name, data) in self.surfaces.items():
            mesh.surfaces[name] = []
            skin: list[int] = []
            why = ""
            for line, items in data:
                face = items[1].upper() if len(items) > 1 else ""
                for label in self.resolve(items[0], line):
                    d = mesh.elements[label].kind.dimension
                    if d > 1 and face in _FACES and _FACES[face] <= d:
                        mesh.surfaces[name].append((label, _FACES[face]))
                    elif face in ("SPOS", "SNEG"):
                        skin.append(label)
                    else:
                        what = f"face {face}" if face else "no face"
                        why = (
                            f"line {line} gives {what} for a {mesh.elements[label].kind.name}; "
                            "the faces read are S1 to S4, SPOS and SNEG"
                        )
            if key in self.sets:
                why = "the name of both an element set and a surface"
                mesh.groups.pop(self.sets[key].spelling, None)
            elif skin:
                mesh.groups[name] = list(dict.fromkeys(skin))
            mesh.unusable.pop(name, None)  # a node set with the name of a surface
            if why:
                mesh.unusable[name] = why
                del mesh.surfaces[name]
                mesh.groups.pop(name, None)
        if mesh.dimension == 1 and any(e.kind is LINE3 for e in mesh.elements.values()):
            msg = (
                f"{self.name}: second-order lines are read only as boundaries of a 2D mesh, "
                "not as its cells"
            )
            raise MeshFileError(msg)
        return mesh.check(self.name, nodes, elements)


def _keyword(text: str) -> tuple[str, dict[str, str]]:
    """Name and options of a keyword line, in capitals (not the values)."""
    name, *rest = (part.strip() for part in text[1:].split(","))
    options = {}
    for part in rest:
        if part:
            key, _, value = part.partition("=")
            options[key.strip().upper()] = value.strip().strip('"')
    return " ".join(name.upper().split()), options


def _blocks(text: str) -> Iterator[tuple[int, str, dict[str, str], _Data]]:
    """Keywords of the file, each with its line number, options and data lines."""
    number, header, data = 0, "", _Data()
    goes_on = in_step = False
    for i, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("**"):
            continue
        if line.startswith("*"):
            name = _keyword(line)[0]
            if in_step:
                in_step = name != "END STEP"
                continue
            if header:
                yield number, *_keyword(header), data
            number, header, data = i, line, []
            in_step = name == "STEP"
            goes_on = line.endswith(",")
        elif goes_on:  # a keyword line ending with a comma goes on in the next one
            header += line
            goes_on = line.endswith(",")
        elif not in_step:
            data.append((i, [item.strip() for item in line.split(",")]))
    if header:
        yield number, *_keyword(header), data


def _count(text: str) -> tuple[int, int]:
    """Count the nodes and elements of the text apart from the reader, to check it."""
    nodes = elements = 0
    text = re.sub(r"^\s*\*\*.*$", "", text, flags=re.MULTILINE)
    text = re.sub(r",\s*$\s*(?=[A-Za-z]+\s*=)", ",", text, flags=re.MULTILINE)
    for header, body in re.findall(r"^\s*\*([^*\n]*)$([^*]*)", text, flags=re.MULTILINE):
        keyword = header.split(",")[0].strip().upper()
        if keyword == "NODE":
            nodes += len([line for line in body.splitlines() if line.strip()])
        elif keyword == "ELEMENT":
            kind = _simplex(_keyword("*" + header)[1].get("TYPE", ""))
            if kind is not None:
                elements += len(re.findall(r"\d+", body)) // (kind.nodes + 1)
    return nodes, elements


def parse_abaqus(text: str, name: str) -> ImportedMesh:
    """Read the mesh of an Abaqus input file from its text; ``name`` is for the messages.

    Raises
    ------
    MeshFileError
        With the line, for what is wrong or not read (see the module).
    """
    reader = _Reader(name)
    for line, keyword, options, data in _blocks(text):
        reader.block(line, keyword, options, data)
    return reader.finish(*_count(text))

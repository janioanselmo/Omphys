"""Reader of FreeCAD documents (``.FCStd``), without FreeCAD (ADR 0067).

A document is a ZIP file with ``Document.xml`` (the objects, their labels, properties and
dependencies) and the shape of each object in OpenCASCADE's BREP text format. Lengths are in mm.

The shape of an object has the object's own placement but not those of the containers
(``App::Part``, ``PartDesign::Body``) that hold it; :class:`Shape` lists them.

The file is not trusted: nothing is extracted to a path that it names, sizes are limited and
XML entities are refused. What the file lacks, or what FreeCAD did not recompute, is an error,
never a guess.
"""

from __future__ import annotations

import math
import re
import zipfile
import zlib
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

from omphys.infrastructure.freecad.cells import Cell
from omphys.infrastructure.freecad.errors import FreeCadError as FreeCadError
from omphys.infrastructure.io.xml_text import XmlError, parse_xml

SUFFIX = ".fcstd"
"""Suffix of a FreeCAD document, in lower case."""

MAX_DOCUMENT_BYTES = 128 * 1024**2
"""Largest ``Document.xml`` read, uncompressed."""

MAX_SHAPE_BYTES = 1024**3
"""Largest shape read, uncompressed."""

_DOCUMENT = "Document.xml"
_SCHEMA = "4"
_BINDER = "PartDesign::SubShapeBinder"
_PLACED = ("App::GeoFeatureGroupExtension", "App::OriginGroupExtension")
"""Extensions of the containers whose placement moves what they hold (also ``...Python``)."""

_GROUP = "App::GroupExtension"
_NOT_OPERANDS = {"AttachmentSupport", "Support", "Group", "Origin"}
"""Properties that refer to another object without making the shape out of it."""

_NUMBERS = {"BindMode": "Integer", "Offset": "Float"}
"""Numeric properties of a binder that are read, and the XML element of each."""

_FACE = re.compile(r"Face[0-9]+")
_HAS_SOLID = re.compile(rb"\nSo\r?\n")
"""A solid in the list of shapes of a BREP text file."""


@dataclass(frozen=True, slots=True)
class Placement:
    """A rotation about the origin, then a translation.

    Parameters
    ----------
    translation : tuple of float
        In mm.
    axis : tuple of float
        Direction of the axis of rotation, of length 1.
    angle : float
        In radians.
    """

    translation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    axis: tuple[float, float, float] = (0.0, 0.0, 1.0)
    angle: float = 0.0

    @property
    def is_identity(self) -> bool:
        """Whether it moves nothing."""
        return self.angle == 0.0 and not any(self.translation)


@dataclass(frozen=True, slots=True)
class Link:
    """A reference to another object: its name, the parts of it, and the file it is in."""

    property: str
    target: str
    parts: tuple[str, ...]
    file: str


@dataclass(frozen=True, slots=True)
class DocumentObject:
    """An object of the document, as saved.

    Parameters
    ----------
    name, label, kind : str
        Internal name, label shown in the tree, and FreeCAD type.
    shape : str
        Entry of the ZIP file with its shape; empty if it has none.
    placement : Placement
        Its own position, already in its shape.
    members : tuple of str or None
        Names of what a container or a group holds; ``None`` for other objects.
    placed : bool
        Whether its placement moves its members.
    visible, touched : bool
        Whether it is shown, and whether it was waiting to be recomputed.
    problem : str or None
        FreeCAD's message if the object could not be computed.
    links : tuple of Link
        The objects its properties refer to.
    numbers : Mapping of str to float
        Its properties of :data:`_NUMBERS`.
    """

    name: str
    label: str
    kind: str
    shape: str = ""
    placement: Placement = field(default_factory=Placement)
    members: tuple[str, ...] | None = None
    placed: bool = False
    visible: bool = True
    touched: bool = False
    problem: str | None = None
    links: tuple[Link, ...] = ()
    numbers: Mapping[str, float] = field(default_factory=dict)

    @property
    def is_link(self) -> bool:
        """Whether it stands for another object (``App::Link``), so it has no shape of its own."""
        return self.kind.startswith("App::Link")

    @property
    def is_binder(self) -> bool:
        """Whether it is a ``SubShapeBinder``."""
        return self.kind.startswith(_BINDER)


@dataclass(frozen=True, slots=True)
class Shape:
    """A shape to import: its entry in the file and how to put it in place.

    Parameters
    ----------
    name, label : str
        Of its object.
    entry : str
        Entry of the ZIP file.
    placements : tuple of Placement
        Those of the containers that hold the object, the innermost first.
    faces : int, optional
        Number of faces a binder refers to; 0 for a solid.
    """

    name: str
    label: str
    entry: str
    placements: tuple[Placement, ...] = ()
    faces: int = 0


@dataclass(slots=True)
class FreeCadDocument:
    """A document read by :func:`read_document`.

    Parameters
    ----------
    path : Path
        The file.
    program : str
        Version of FreeCAD that saved it.
    objects : dict of str to DocumentObject
        By internal name, in the order of the file.
    dependencies : dict of str to tuple of str
        Names of the objects that each one depends on directly.
    cells : tuple of Cell, optional
        The cells of its Spreadsheets that have an alias.
    """

    path: Path
    program: str
    objects: dict[str, DocumentObject]
    dependencies: dict[str, tuple[str, ...]]
    cells: tuple[Cell, ...] = ()
    _solid: dict[str, bool] = field(default_factory=dict)
    _operands: set[str] | None = None

    # ------------------------------------------------------------ what the model asks for
    def solids(self, label: str) -> tuple[Shape, ...]:
        """Return the solids that a label stands for: an object, or what a group holds.

        In a group, an object that is hidden because another solid is made out of it (the
        operand of a boolean) is left out, as FreeCAD does.

        Raises
        ------
        FreeCadError
            If the label is missing or repeated, there is no solid, a hidden solid of a group
            is not an operand, something is a link, or FreeCAD did not recompute it.
        """
        found = self._labelled(label, self.solid_labels(), "solids and groups")
        if found.is_link:
            raise self._link_refused(found)
        if found.shape:
            if not self.has_solid(found):
                raise self._error(f"{label} has no solid")
            chosen = [found]
        elif found.members is not None:
            chosen = self._solids_of_group(found)
            if not chosen:
                raise self._error(f"the group {label} has no solid")
        else:
            raise self._error(f"{label} ({found.kind}) has no solid")
        for item in chosen:
            self._check_state(item)
        return tuple(self._shape(item) for item in chosen)

    def faces(self, label: str) -> Shape:
        """Return the faces that a ``SubShapeBinder`` refers to.

        Raises
        ------
        FreeCadError
            If the label is missing or repeated, the object is not a binder, it does not refer to
            faces only, it does not follow them, or FreeCAD did not recompute it.
        """
        found = self._labelled(label, self.binder_labels(), "SubShapeBinders")
        if not found.is_binder:
            msg = (
                f"{label} is a {found.kind}; faces are named by a SubShapeBinder "
                "(or selected by plane or box)"
            )
            raise self._error(msg)
        if found.numbers.get("BindMode", 0) != 0:
            msg = (
                f"the binder {label} does not follow its faces: set its Bind Mode to Synchronized"
            )
            raise self._error(msg)
        if found.numbers.get("Offset", 0) != 0:
            raise self._error(f"the binder {label} has an Offset, which takes it off its faces")
        support = [link for link in found.links if link.property == "Support"]
        parts = [part for link in support for part in link.parts]
        lost = [part for part in parts if "?" in part]
        whole = [part for part in parts if not _FACE.fullmatch(part.rsplit(".", 1)[-1])]
        if lost or whole or not parts:
            msg = (
                f"the binder {label} must refer to faces only, and it refers to "
                f"{_references(support)}; a face that no longer exists leaves the whole object: "
                "create the binder again from the faces"
            )
            raise self._error(msg)
        self._check_state(found, support)
        if not found.shape:
            raise self._error(f"the binder {label} has no shape")
        return self._shape(found, len(parts))

    def cell(self, key: str) -> Cell:
        """Return the cell of an alias, given as ``alias`` or ``Label.alias``.

        Raises
        ------
        FreeCadError
            If no cell has it, or cells of two Spreadsheets do.
        """
        label, _, alias = key.rpartition(".")
        found = [c for c in self.cells if c.alias == alias and label in ("", c.label)]
        if len(found) == 1:
            return found[0]
        if not found:
            listed = ", ".join(f"{c.label}.{c.alias}" for c in self.cells) or "(none)"
            raise self._error(f"no cell has the alias {key}; aliases of the file: {listed}")
        names = ", ".join(f"{c.label}.{c.alias}" for c in found)
        advice = "give each Spreadsheet its own label" if label else "write one of these names"
        raise self._error(f"{len(found)} cells have the alias {key} ({names}); {advice}")

    def is_driven_by(self, name: str, sheet: str) -> bool:
        """Whether an object, or the position of a container around it, depends on a sheet."""
        item = self.objects[name]
        holders = [holder.name for holder in self._holders(item)]
        return sheet in self._closure(name) or any(
            sheet in self._closure(other)
            for holder in holders
            for other in self.dependencies.get(holder, ())
            if other not in (self.objects[holder].members or ()) or other == sheet
        )

    def check_alone(self) -> None:
        """Raise if any object, used or not, refers to another file: FreeCAD would open that too.

        Raises
        ------
        FreeCadError
            Naming the object and the file, which may be anywhere, also on a network.
        """
        for item in self.objects.values():
            for link in item.links:
                if link.file:
                    msg = (
                        f"{item.label} refers to another file ({link.file}), which FreeCAD would "
                        "open to recompute the document; bring the object into this document"
                    )
                    raise self._error(msg)

    def check_recomputed(self, used: Iterable[str], lifeless: Iterable[str]) -> None:
        """Raise if a used object is, or depends on, one that lost its class in FreeCAD.

        Raises
        ------
        FreeCadError
            Naming the first one.
        """
        dead = set(lifeless)
        for name in used:
            around = {holder.name for holder in self._holders(self.objects[name])}
            for other in sorted((self._closure(name) | around) & dead):
                msg = (
                    f"{self.objects[other].label} could not be recomputed: FreeCAD did not load "
                    "the add-on that makes it, and it kept its earlier shape; install the add-on "
                    "in that FreeCAD"
                )
                raise self._error(msg)

    def not_used(self, used: Iterable[str]) -> tuple[str, ...]:
        """Labels of the solids that are neither in ``used`` (names) nor part of those.

        An object that a used one depends on, or holds, is part of it.
        """
        known: set[str] = set()
        for name in used:
            known.update(self._closure(name))
        return tuple(
            item.label
            for item in self.objects.values()
            if item.name not in known
            and not self.is_operand(item)
            and not self._inside_body(item)
            and not item.is_binder
            and self.has_solid(item)
        )

    # ------------------------------------------------------------------------ shapes
    def read_shape(self, shape: Shape) -> bytes:
        """Return a shape, in OpenCASCADE's BREP text format.

        Raises
        ------
        FreeCadError
            If it is missing, too large, or in the binary format.
        """
        return self._brep(shape.label, shape.entry)

    def has_solid(self, item: DocumentObject) -> bool:
        """Whether the shape of an object has a solid."""
        if not item.shape:
            return False
        if item.name not in self._solid:
            text = self._brep(item.label, item.shape)
            self._solid[item.name] = _HAS_SOLID.search(text) is not None
        return self._solid[item.name]

    def _brep(self, label: str, entry: str) -> bytes:
        if entry.lower().endswith(".bin"):
            msg = (
                f"the shape of {label} is in OpenCASCADE's binary format; save the document "
                "with the option for binary shapes (SaveBinaryBrep) off"
            )
            raise self._error(msg)
        with _opened(self.path) as archive:
            data = _entry(archive, self.path, entry, MAX_SHAPE_BYTES)
        if data and not data.lstrip().startswith(b"CASCADE Topology"):
            raise self._error(f"the shape of {label} is not in OpenCASCADE's text format")
        return data

    def _shape(self, item: DocumentObject, faces: int = 0) -> Shape:
        return Shape(item.name, item.label, item.shape, self._containers(item), faces)

    def _containers(self, item: DocumentObject) -> tuple[Placement, ...]:
        """Placements of the containers around an object, the innermost first."""
        holders = self._holders(item)
        return tuple(h.placement for h in holders if not h.placement.is_identity)

    def _holders(self, item: DocumentObject) -> list[DocumentObject]:
        """Return the containers around an object, the innermost first."""
        holders: list[DocumentObject] = []
        seen = {item.name}
        current = item
        while (container := self._container(current)) is not None:
            if container.name in seen:
                raise self._error(f"the container {container.label} is inside itself")
            seen.add(container.name)
            holders.append(container)
            current = container
        return holders

    def _container(self, item: DocumentObject) -> DocumentObject | None:
        """Return the nearest container with a placement; plain groups are looked through."""
        found: dict[str, DocumentObject] = {}
        seen: set[str] = set()
        todo = [item.name]
        while todo:
            name = todo.pop()
            for holder in self.objects.values():
                if name not in (holder.members or ()) or holder.name in seen:
                    continue
                seen.add(holder.name)
                if holder.placed:
                    found[holder.name] = holder
                else:
                    todo.append(holder.name)
        if len(found) > 1:
            names = ", ".join(holder.label for holder in found.values())
            raise self._error(f"{item.label} is in more than one container: {names}")
        return next(iter(found.values()), None)

    # ------------------------------------------------------------------------ groups
    def _solids_of_group(self, group: DocumentObject) -> list[DocumentObject]:
        solids: list[DocumentObject] = []
        for item, hidden in self._leaves(group, False, {group.name}):
            if item.is_link:
                raise self._link_refused(item, group)
            if item.is_binder or item in solids or not self.has_solid(item):
                continue
            if hidden:
                if self.is_operand(item):
                    continue
                msg = (
                    f"{item.label}, in the group {group.label}, is hidden; show it, take it out "
                    "of the group, or name the solids themselves"
                )
                raise self._error(msg)
            solids.append(item)
        return solids

    def _leaves(
        self, group: DocumentObject, hidden: bool, seen: set[str]
    ) -> Iterator[tuple[DocumentObject, bool]]:
        """Members of a group and of the groups in it, each with whether it is hidden."""
        for name in group.members or ():
            item = self.objects.get(name)
            if item is None:
                msg = f"the group {group.label} holds {name}, which is not in the file"
                raise self._error(msg)
            if item.shape or item.is_link or item.members is None:
                yield item, hidden or not item.visible
            elif name not in seen:
                seen.add(name)
                yield from self._leaves(item, hidden or not item.visible, seen)

    def is_operand(self, item: DocumentObject) -> bool:
        """Whether another solid is made out of this one (a boolean, a fillet, a mirror...)."""
        if self._operands is None:
            self._operands = {
                link.target
                for other in self.objects.values()
                if not other.is_binder and self.has_solid(other)
                for link in other.links
                if link.property not in _NOT_OPERANDS and not link.file
            }
        return item.name in self._operands

    def _inside_body(self, item: DocumentObject) -> bool:
        """Whether it is a step of a ``PartDesign::Body``, whose shape is the result."""
        return any(
            item.name in (holder.members or ()) and holder.shape
            for holder in self.objects.values()
        )

    # ------------------------------------------------------------------------- state
    def _check_state(self, item: DocumentObject, support: Iterable[Link] = ()) -> None:
        """Raise unless FreeCAD computed the object, and what it depends on, before saving."""
        names = self._closure(item.name)
        names.update(holder.name for holder in self._holders(item))  # they move it
        for link in support:  # a face of an object in a container: Part, "Box.Face1"
            for part in link.parts:
                for step in part.split(".")[:-1]:
                    names.update(self._closure(self._step(item, step)))
        for name in self.objects:  # in the order of the file
            if name not in names:
                continue
            other = self.objects[name]
            because = "" if name == item.name else f", which {item.label} depends on,"
            for link in other.links:
                if link.file:
                    msg = (
                        f"{other.label}{because} refers to {link.target} in another file "
                        f"({link.file}); bring that object into this document"
                    )
                    raise self._error(msg)
            if other.problem is not None:
                msg = (
                    f"{other.label}{because} could not be computed by FreeCAD: "
                    f"{other.problem or 'no message'}; its shape is an earlier one"
                )
                raise self._error(msg)
            if other.touched and (other.shape or other.members is None):
                msg = (
                    f"{other.label}{because} was changed and not recomputed; "
                    "recompute the document in FreeCAD and save it"
                )
                raise self._error(msg)

    def _step(self, item: DocumentObject, step: str) -> str:
        """Name of an object in a path such as ``Holder.Box.Face1``, by name or ``$label``."""
        if step in self.objects:
            return step
        for other in self.objects.values():
            if step.startswith("$") and other.label == step[1:]:
                return other.name
        raise self._error(f"{item.label} refers to {step}, which is not in the file")

    def _closure(self, name: str) -> set[str]:
        """Return an object and all it depends on, without what other containers hold.

        A binder to a face of an object in a container depends on the container; the rest of
        what is in there does not matter to it.
        """
        found: set[str] = set()
        todo = [name]
        while todo:
            current = todo.pop()
            if current in found or current not in self.objects:
                continue
            found.add(current)
            item = self.objects[current]
            if item.members is None or item.shape:
                todo.extend(self.dependencies.get(current, ()))
        return found

    # ------------------------------------------------------------------------ labels
    def _labelled(self, label: str, available: Iterable[str], what: str) -> DocumentObject:
        found = [item for item in self.objects.values() if item.label == label]
        if len(found) == 1:
            return found[0]
        if found:
            names = ", ".join(item.name for item in found)
            msg = f"{len(found)} objects are labelled {label} ({names}); give each its own label"
            raise self._error(msg)
        listed = ", ".join(dict.fromkeys(available)) or "(none)"
        raise self._error(f"no object is labelled {label}; {what} of the file: {listed}")

    def solid_labels(self) -> Iterator[str]:
        """Labels that may stand for solids: objects, bodies and groups. Reads every shape."""
        for item in self.objects.values():
            if item.kind == "App::Origin" or item.is_binder or self._inside_body(item):
                continue
            if self.has_solid(item) or (not item.shape and item.members is not None):
                yield item.label

    def binder_labels(self) -> Iterator[str]:
        """Labels of the binders."""
        return (item.label for item in self.objects.values() if item.is_binder)

    # ------------------------------------------------------------------------ errors
    def _error(self, text: str) -> FreeCadError:
        return FreeCadError(f"{self.path.name}: {text}")

    def _link_refused(
        self, item: DocumentObject, group: DocumentObject | None = None
    ) -> FreeCadError:
        where = f", in the group {group.label}," if group else ""
        return self._error(
            f"{item.label}{where} is a link ({item.kind}), which is not read; "
            "replace it by a copy of the object"
        )


def _references(support: Iterable[Link]) -> str:
    """Say what a binder refers to, for a message."""
    texts = [
        f"{link.target}{f'.{part}' if part else ' (whole)'}"
        for link in support
        for part in link.parts
    ]
    return ", ".join(texts) or "nothing"


# --------------------------------------------------------------------------- the file
def read_document(path: Path) -> FreeCadDocument:
    """Read the objects of a FreeCAD document; the shapes are read when they are asked for.

    Raises
    ------
    FreeCadError
        If the file is not a FreeCAD document of the known layout.
    """
    with _opened(path) as archive:
        data = _entry(archive, path, _DOCUMENT, MAX_DOCUMENT_BYTES)
    try:
        root = parse_xml(data)
    except XmlError as error:
        msg = f"{path.name}: {_DOCUMENT}: {error}"
        raise FreeCadError(msg) from error
    if root.tag != "Document" or root.get("SchemaVersion") != _SCHEMA:
        msg = (
            f"{path.name}: expected a FreeCAD document of schema {_SCHEMA}, "
            f"got {root.get('SchemaVersion') or '(none)'}"
        )
        raise FreeCadError(msg)
    listed, properties = root.find("Objects"), root.find("ObjectData")
    if listed is None or properties is None or listed.get("Dependencies") != "1":
        msg = (
            f"{path.name}: it does not say what its objects are and depend on; "
            "save it with a newer FreeCAD"
        )
        raise FreeCadError(msg)
    try:
        described = {_need(node, "name"): node for node in properties.findall("Object")}
        objects: dict[str, DocumentObject] = {}
        cells: list[Cell] = []
        for node in listed.findall("Object"):
            name = _need(node, "name")
            if name not in described or name in objects:
                msg = f"object {name} is not described once"
                raise FreeCadError(msg)
            objects[name] = _object(node, described[name])
            cells.extend(_cells(objects[name], described[name]))
        dependencies = {
            _need(node, "Name"): tuple(_need(dep, "Name") for dep in node.findall("Dep"))
            for node in listed.findall("ObjectDeps")
        }
        if missing := sorted(set(objects) - set(dependencies)):
            msg = f"it does not say what {', '.join(missing)} depend on"
            raise FreeCadError(msg)
    except FreeCadError as error:
        msg = f"{path.name}: {error}"
        raise FreeCadError(msg) from error
    return FreeCadDocument(
        path, root.get("ProgramVersion", ""), objects, dependencies, tuple(cells)
    )


def _opened(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile, ValueError, NotImplementedError) as error:
        msg = f"{path.name}: it is not a FreeCAD document, or it is damaged: {error}"
        raise FreeCadError(msg) from error


def _entry(archive: zipfile.ZipFile, path: Path, name: str, limit: int) -> bytes:
    """Return an entry of the file, in memory, if it is not larger than ``limit``."""
    try:
        with archive.open(name) as stream:
            data = stream.read(limit + 1)
    except KeyError as error:
        msg = f"{path.name}: it has no {name}; it is not a FreeCAD document, or it is damaged"
        raise FreeCadError(msg) from error
    except (OSError, EOFError, RuntimeError, ValueError, zipfile.BadZipFile, zlib.error) as error:
        msg = f"{path.name}: cannot read {name}: {error}"  # RuntimeError: it has a password
        raise FreeCadError(msg) from error
    if len(data) > limit:
        msg = f"{path.name}: {name} is larger than {limit // 1024**2} MiB"
        raise FreeCadError(msg)
    return data


def _object(listed: ElementTree.Element, node: ElementTree.Element) -> DocumentObject:
    name, kind = _need(listed, "name"), _need(listed, "type")
    properties = {_need(p, "name"): p for p in node.iterfind("Properties/Property")}
    extensions = {
        _need(e, "type").removesuffix("Python") for e in node.iterfind("Extensions/Extension")
    }
    placed = not extensions.isdisjoint(_PLACED)
    members = None
    if placed or _GROUP in extensions:
        group = properties.get("Group")
        members = tuple(link.target for link in _links("Group", group))
    label = _child(properties.get("Label"), "String")
    visible = _child(properties.get("Visibility"), "Bool")
    part = _child(properties.get("Shape"), "Part")
    invalid = listed.get("Invalid") == "1"
    return DocumentObject(
        name=name,
        label=name if label is None else label.get("value", name),
        kind=kind,
        shape="" if part is None else part.get("file", ""),
        placement=_placement(name, _child(properties.get("Placement"), "PropertyPlacement")),
        members=members,
        placed=placed,
        visible=visible is None or visible.get("value") != "false",
        touched=listed.get("Touched") == "1",
        problem=listed.get("Error", "") if invalid else None,
        links=tuple(link for key, value in properties.items() for link in _links(key, value)),
        numbers={
            key: _number(name, key, child.get("value"))
            for key, tag in _NUMBERS.items()
            if (child := _child(properties.get(key), tag)) is not None
        },
    )


def _cells(item: DocumentObject, node: ElementTree.Element) -> Iterator[Cell]:
    """Yield the cells of a Spreadsheet that have an alias."""
    for cell in node.iterfind("Properties/Property[@name='cells']/Cells/Cell"):
        if alias := cell.get("alias"):
            content = cell.get("content", "")
            yield Cell(item.name, item.label, _need(cell, "address"), alias, content)


def _links(key: str, node: ElementTree.Element | None) -> Iterator[Link]:
    """Yield the references of a property to objects, whatever the kind of link."""
    for child in node.iter() if node is not None else ():
        if child.tag not in ("Link", "LinkSub", "XLink"):
            continue
        target = child.get("name") or child.get("obj") or child.get("value") or ""
        file = child.get("file", "")
        if target or file:
            nested = tuple(sub.get("value", "") for sub in child.findall("Sub"))
            yield Link(key, target, nested or (child.get("sub", ""),), file)


def _placement(name: str, node: ElementTree.Element | None) -> Placement:
    if node is None:
        return Placement()
    x, y, z, q0, q1, q2, q3 = (
        _number(name, "Placement", node.get(key)) for key in ("Px", "Py", "Pz", *_QUATERNION)
    )
    length = math.hypot(q0, q1, q2)
    if length == 0.0:
        return Placement((x, y, z))
    axis = (q0 / length, q1 / length, q2 / length)
    return Placement((x, y, z), axis, 2.0 * math.atan2(length, q3))


_QUATERNION = ("Q0", "Q1", "Q2", "Q3")


def _child(node: ElementTree.Element | None, tag: str) -> ElementTree.Element | None:
    return None if node is None else node.find(tag)


def _need(node: ElementTree.Element, key: str) -> str:
    value = node.get(key)
    if not value:
        msg = f"a {node.tag} has no {key}"
        raise FreeCadError(msg)
    return value


def _number(name: str, key: str, text: str | None) -> float:
    try:
        value = float(text or "")
    except ValueError:
        value = math.nan
    if not math.isfinite(value):
        msg = f"{key} of {name} is not a number: {text!r}"
        raise FreeCadError(msg)
    return value

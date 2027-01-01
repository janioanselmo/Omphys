"""What the tools of the geometry's bar can do with what is selected (ADR 0066), without Qt.

The bar brings the operations of :mod:`~omphys_gui.model.builder` and the transformations of
:mod:`~omphys_gui.model.transforms` next to the view. Here is what each would act on, or what is
missing for it, in words: a tool that is off always says why.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from omphys_gui.model import drawing, transforms
from omphys_gui.model.builder import (
    BOUNDARIES,
    OPERATIONS,
    REGIONS,
    SHAPES,
    SOURCE,
    describe,
    leaves,
    names,
    to_shapes,
)
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.geometry import flow, source_kind
from omphys_gui.model.language import tr

CREATE = "create"
IMPORT = "import"
"""The entry of *Create* that takes the geometry from a file."""
DRAW = "draw"
TRANSFORMS = ("move", "rotate", "mirror", "repeat")
"""The tools that change one shape."""

_FIRST = {"rotate": "angle", "mirror": "normal", "repeat": "count"}
"""The field of each transformation that is filled in first."""


@dataclass(frozen=True, slots=True)
class Tool:
    """What a tool would do now.

    Parameters
    ----------
    text : str
        What it acts on (``block - hole``), or what is missing for it to work.
    targets : tuple of KeyPath
        The shapes and regions it acts on; empty when it cannot work.
    ready : bool
        Whether it can be used.
    """

    text: str = ""
    targets: tuple[KeyPath, ...] = ()
    ready: bool = False


def tools(document: ModelDocument, selection: Sequence[KeyPath]) -> dict[str, Tool]:
    """Say what each tool of the bar would do with the selection.

    Parameters
    ----------
    document : ModelDocument
        The model.
    selection : sequence of KeyPath
        What is selected among the shapes, regions and boundaries, in the order it was.

    Returns
    -------
    dict of str to Tool
        One for :data:`CREATE`, :data:`IMPORT` and :data:`DRAW`, each boolean operation and each of
        :data:`TRANSFORMS`.
    """
    every = (CREATE, IMPORT, DRAW, *OPERATIONS, *TRANSFORMS)
    if refusal := _refusal(document):
        found = dict.fromkeys(every, Tool(refusal))
        if document.data is not None:  # another file can take the place of the geometry
            found[IMPORT] = Tool(ready=True)
        return found
    there = tuple(p for p in selection if document.value(p) is not None)
    found = {CREATE: Tool(ready=True), IMPORT: Tool(ready=True), DRAW: Tool(ready=True)}
    if not drawing.kinds(document.value(("geometry", "space"))):
        found[DRAW] = Tool(tr("A model of one dimension has no outline: create an interval"))
    found |= {operation: _combination(document, operation, there) for operation in OPERATIONS}
    shape = _one_shape(document, there)
    found |= dict.fromkeys(TRANSFORMS, shape)
    if shape.ready and transforms.dimension(document.value(("geometry", "space"))) == 1:
        found["rotate"] = Tool(tr("A model of one dimension has nothing to rotate"))
    return found


def while_drawing() -> dict[str, Tool]:
    """Return the tools while an outline is drawn: none works until it ends."""
    wait = Tool(tr("Close the outline first, or give it up (Esc)"))
    return dict.fromkeys((CREATE, IMPORT, DRAW, *OPERATIONS, *TRANSFORMS), wait)


def _refusal(document: ModelDocument) -> str:
    """Say why no tool works on this geometry; nothing when they do."""
    if document.data is None:
        return tr("The YAML text has an error: correct it first")
    source = document.value(SOURCE)
    if not source or source_kind(source) == "shapes":
        return ""
    if source_kind(source) != "primitive":
        return tr("This geometry comes from a file: change it in the program that made it")
    if "layers" in source:
        return tr("This geometry is made of layers: change it in the form")
    return ""


def _combination(document: ModelDocument, operation: str, selection: Sequence[KeyPath]) -> Tool:
    """Find what an operation takes.

    A shape selected alone, that no region uses yet, is combined with the only region.
    """
    if any(path[:-1] == BOUNDARIES for path in selection):
        return Tool(tr("Select shapes or regions, not boundaries"))
    chosen = tuple(path for path in selection if path[:-1] in (SHAPES, REGIONS))
    if len(chosen) < 2:
        regions = names(document, REGIONS)
        used = {s for r in regions for _, s in leaves(document.value((*REGIONS, r)))}
        shapes = names(document, SHAPES)
        alone = chosen and chosen[0][:-1] == SHAPES and chosen[0][-1] not in used
        if alone and len(regions) == 1:
            chosen = ((*REGIONS, regions[0]), *chosen)
        elif len(shapes) < 2:
            return Tool(tr("Create another shape first"))
        else:
            return Tool(tr("Select two or more shapes on the left (Ctrl + click)"))
    return Tool(describe({operation: [str(path[-1]) for path in chosen]}), chosen, ready=True)


def _one_shape(document: ModelDocument, selection: Sequence[KeyPath]) -> Tool:
    """Find the shape to transform: the one selected, that of a region, or the only one."""
    source = document.value(SOURCE)
    if source_kind(source) == "primitive":
        name = str(source["primitive"])  # what it is called once it is a shape
        return Tool(name, ((*SHAPES, name),), ready=True)
    shapes = names(document, SHAPES)
    if not shapes:
        return Tool(tr("Create a shape first"))
    chosen = [path for path in selection if path[:-1] in (SHAPES, REGIONS)]
    if len(chosen) > 1:
        return Tool(tr("Select only one shape"))
    if not chosen:
        if len(shapes) > 1:
            return Tool(tr("Select a shape on the left"))
        name = shapes[0]
    elif chosen[0][:-1] == SHAPES:
        name = str(chosen[0][-1])
    else:
        made_of = document.value(chosen[0])
        if made_of not in shapes:
            return Tool(tr("This region is made of several shapes: select one of them"))
        name = str(made_of)
    return Tool(name, ((*SHAPES, name),), ready=True)


def start(document: ModelDocument, shape: KeyPath, key: str) -> KeyPath:
    """Turn a transformation of a shape on, if it is off; return the field to fill in first.

    A geometry that is one primitive becomes one of shapes, with its region and boundaries.
    """
    to_shapes(document)
    path = (*shape, key)
    space = transforms.document_space(document)
    if document.value(path) is None:
        if key == "move":
            zero = f"0 {transforms.length_unit(document.value(shape))}"
            document.set_value(path, flow([zero] * transforms.dimension(space)))
        else:
            document.set_value(path, transforms.starting(key, space))
    if key == "move":
        return path
    grid = key == "repeat" and not isinstance(document.value(path), Mapping)
    return (*path, 0, _FIRST[key]) if grid else (*path, _FIRST[key])


def first_field(shape: Any) -> str:
    """Return the field of a new shape to fill in first: its first size, or its outline."""
    return next((str(key) for key in shape if key != "primitive"), "primitive")

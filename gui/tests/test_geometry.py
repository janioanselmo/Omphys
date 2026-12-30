"""The geometry model: preview data, picks, selector proposals and source edits (no Qt)."""

from __future__ import annotations

import json
import subprocess
from functools import cache
from pathlib import Path
from typing import Any

import pytest

from omphys_gui.model import language
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.geometry import (
    NO_TAG,
    CadFace,
    Preview,
    Proposal,
    add_boundaries,
    add_boundary,
    add_interfaces,
    declared,
    import_source,
    outcome_from_json,
    primitive_source,
    primitives_for,
    propose,
    propose_common,
    propose_selector,
    propose_side,
    run_preview,
    selected,
    set_source,
    side_word,
    source_kind,
    unused_name,
)

PAD = 1e-7  # OpenCASCADE's padding of bounding boxes


def _face(tag: int, low: tuple[float, ...], high: tuple[float, ...], *between: str) -> CadFace:
    return CadFace(
        2,
        tag,
        "",
        (low[0] - PAD, low[1] - PAD, low[2] - PAD),
        (high[0] + PAD, high[1] + PAD, high[2] + PAD),
        between,
    )


def _layers() -> tuple[CadFace, ...]:
    """The inventory of examples/thermal/layered_plate/layers.step (two stacked plates, m)."""
    w, t, top = 0.1, 0.005, 0.025
    return (
        CadFace(3, 1, "AluminiumPlate", (-PAD,) * 3, (w + PAD, w + PAD, t + PAD)),
        CadFace(3, 2, "Insulation", (-PAD, -PAD, t - PAD), (w + PAD, w + PAD, top + PAD)),
        _face(1, (0, 0, 0), (0, w, t)),
        _face(2, (w, 0, 0), (w, w, t)),
        _face(3, (0, 0, 0), (w, 0, t)),
        _face(4, (0, w, 0), (w, w, t)),
        _face(5, (0, 0, 0), (w, w, 0)),
        _face(6, (0, 0, t), (w, w, t), "AluminiumPlate", "Insulation"),
        _face(7, (0, 0, t), (0, w, top)),
        _face(8, (w, 0, t), (w, w, top)),
        _face(9, (0, 0, t), (w, 0, top)),
        _face(10, (0, w, t), (w, w, top)),
        _face(11, (0, 0, top), (w, w, top)),
    )


def test_a_flat_face_alone_in_its_plane_gets_a_plane() -> None:
    proposal = propose_selector(_layers(), 5, "3d")
    assert proposal == Proposal({"plane": {"z": "0 mm"}}, (5,), "plane z = 0 mm")
    assert propose_selector(_layers(), 11, "3d").selector == {"plane": {"z": "25 mm"}}


def test_a_face_sharing_its_plane_gets_a_box_that_takes_only_it() -> None:
    # x = 0 holds faces 1 (plate) and 7 (insulation): a plane would take both.
    proposal = propose_selector(_layers(), 1, "3d")
    assert proposal.selector == {"box": [["0 mm", "0 mm", "0 mm"], ["0 mm", "100 mm", "5 mm"]]}
    assert proposal.takes == (1,)
    assert propose_selector(_layers(), 8, "3d").selector == {
        "box": [["100 mm", "0 mm", "5 mm"], ["100 mm", "100 mm", "25 mm"]]
    }


def test_the_selector_check_is_the_meshers_rule() -> None:
    inventory = _layers()
    # The plane x = 0 widened by the tolerance: the two faces at x = 0, no interface.
    assert selected(inventory, (0, -PAD, -PAD), (0, 0.1 + PAD, 0.025 + PAD)) == (1, 7)
    # The whole part: every outer face, never the face between the layers.
    assert 6 not in selected(inventory, (-1, -1, -1), (1, 1, 1))


def test_a_face_between_two_solids_is_an_interface_not_a_boundary() -> None:
    proposal = propose_selector(_layers(), 6, "3d")
    assert not proposal.ok
    assert "between AluminiumPlate and Insulation" in proposal.message
    assert not propose_selector(_layers(), 99, "3d").ok


def test_no_selector_when_neither_plane_nor_box_isolates_the_face() -> None:
    # Face 12 lies inside face 1's box (as a curved face can): nothing takes face 1 alone.
    inventory = (*_layers(), _face(12, (0, 0, 0), (0, 0.05, 0.005)))
    proposal = propose_selector(inventory, 1, "3d")
    assert not proposal.ok
    assert proposal.takes == (1, 12)
    assert "no plane or box takes only face #1" in proposal.message


def test_faces_that_fit_one_plane_or_box_share_a_selector() -> None:
    inventory = _layers()
    assert propose_common(inventory, (7, 1), "3d") == Proposal(
        {"plane": {"x": "0 mm"}}, (1, 7), "plane x = 0 mm"
    )
    sides = propose_common(inventory, (7, 8, 9, 10), "3d")  # their box holds the top too
    assert not sides.ok and sides.takes == (7, 8, 9, 10, 11)
    assert "only faces #7, #8, #9, #10" in sides.message
    plate = propose_common(inventory, (1, 2, 3, 4, 5), "3d")
    assert plate.selector == {"box": [["0 mm", "0 mm", "0 mm"], ["100 mm", "100 mm", "5 mm"]]}
    assert "between AluminiumPlate" in propose_common(inventory, (1, 6), "3d").message
    assert "#99" in propose_common(inventory, (1, 99), "3d").message


def test_several_sides_share_a_name_and_a_bad_name_writes_nothing() -> None:
    preview = _square()
    both = propose(preview, (2, 4))
    assert (both.selector, both.key) == (["xmax", "xmin"], "sides")
    document = ModelDocument(
        "geometry:\n  boundaries: [bottom]\n  source: {primitive: rectangle}\n"
    )
    before = document.text
    one = propose(preview, (2,))
    for wanted in ([("a", one), ("a", one)], [("bottom", one)], [("", one)]):
        with pytest.raises(DocumentError):
            add_boundaries(document, wanted)
    assert document.text == before
    add_boundaries(document, [("walls", both)])
    assert document.value(("geometry", "source", "sides", "walls")) == ["xmax", "xmin"]
    assert document.value(("geometry", "boundaries")) == ["bottom", "walls"]


def test_planar_models_get_line_selectors_with_their_axes() -> None:
    edge = 1e-7
    inventory = (
        CadFace(2, 1, "Steel", (-edge, -edge, -edge), (0.02 + edge, 0.05 + edge, edge)),
        CadFace(1, 1, "", (0.01 - edge, -edge, -edge), (0.01 + edge, 0.05 + edge, edge)),
        CadFace(1, 2, "", (-edge, -edge, -edge), (0.02 + edge, edge, edge)),
    )
    assert propose_selector(inventory, 1, "2d_axisymmetric").selector == {"line": {"r": "10 mm"}}
    assert propose_selector(inventory, 2, "2d").selector == {"line": {"y": "0 mm"}}


def _square() -> Preview:
    """A unit square (2D): two triangles in region 1 and its four edges, two named."""
    return Preview.from_json(
        {
            "dimension": 2,
            "points": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            "cells": [[0, 1, 2], [0, 2, 3], [0, 1], [1, 2], [2, 3], [3, 0]],
            "cell_dimension": [2, 2, 1, 1, 1, 1],
            "entity": [1, 1, 1, 2, 3, 4],
            "region": [1, 1, 1, 1, 1, 1],
            "boundary": [0, 0, 1, 0, 2, 0],
            "interface": [0, 0, 0, 0, 0, 0],
            "region_tags": {"plate": 1},
            "boundary_tags": {"bottom": 1, "top": 2},
            "interface_tags": {},
            "source_kind": "primitive",
            "primitive": "rectangle",
            "space": "2d",
        }
    )


def test_a_pick_says_what_the_cell_is() -> None:
    preview = _square()
    pick = preview.pick(2)
    assert (pick.entity, pick.facet, pick.region, pick.boundary) == (1, True, "plate", "bottom")
    assert pick.name_for("boundaries") == "bottom"
    assert pick.name_for("regions") == "plate"
    assert pick.name_for("interfaces") == ""
    assert "boundary bottom" in pick.text
    inside = preview.pick(0)
    assert not inside.facet
    assert inside.boundary == ""
    with pytest.raises(IndexError):
        preview.pick(6)


def test_cells_of_a_name_and_the_unnamed_facets() -> None:
    preview = _square()
    assert preview.cells_named("boundaries", "top") == (4,)
    assert preview.cells_named("regions", "plate") == (0, 1)
    assert preview.cells_named("boundaries", "nothing") == ()
    assert preview.unnamed_facets() == (2, 4)
    assert preview.cells_of_entity(2, 1) == (3,)
    assert preview.name_of("boundaries", NO_TAG) == ""


def test_an_unnamed_side_of_a_primitive_gets_its_side_name() -> None:
    preview = _square()
    assert propose_side(preview, 2) == Proposal("xmax", (2,), "side xmax", "sides")
    assert propose_side(preview, 4).selector == "xmin"
    round_one = Preview.from_json({**_square_json(), "primitive": "disk"})
    assert not propose_side(round_one, 2).ok


def _square_json() -> dict[str, Any]:
    preview = _square()
    return {
        "dimension": preview.dimension,
        "points": preview.points,
        "cells": preview.cells,
        "cell_dimension": preview.cell_dimension,
        "entity": preview.entity,
        "region": preview.region,
        "boundary": preview.boundary,
        "interface": preview.interface,
        "region_tags": preview.region_tags,
        "boundary_tags": preview.boundary_tags,
    }


def test_source_kinds() -> None:
    assert source_kind({"cad": "part.step"}) == "cad"
    assert source_kind({"cad": "part.STL"}) == "stl"
    assert source_kind({"cad": ["a.stl", "b.stl"]}) == "stl"
    assert source_kind({"mesh": "m.msh"}) == "mesh"
    assert source_kind({"primitive": "box"}) == "primitive"
    assert source_kind({"shapes": {}}) == "shapes"
    assert source_kind(None) == ""


def test_an_imported_file_is_written_relative_to_the_model(tmp_path: Path) -> None:
    (tmp_path / "parts").mkdir()
    assert import_source(tmp_path / "parts" / "a.step", tmp_path) == {"cad": "parts/a.step"}
    assert import_source(tmp_path / "b.brep", tmp_path) == {"cad": "b.brep", "unit": "mm"}
    assert import_source(tmp_path / "c.stl", tmp_path) == {"cad": "c.stl", "unit": "mm"}
    assert import_source(tmp_path / "d.msh", tmp_path) == {"mesh": "d.msh"}
    for name in ("m.inp", "m.bdf", "m.nas", "m.vtk", "m.vtu", "m.xdmf"):
        assert import_source(tmp_path / name, tmp_path) == {"mesh": name, "unit": "mm"}
    outside = import_source(tmp_path / "a.step", tmp_path / "parts")
    assert Path(outside["cad"]).is_absolute()
    with pytest.raises(ValueError, match=r"does not read \.obj"):
        import_source(tmp_path / "e.obj", tmp_path)


def test_primitives_fit_the_models_space() -> None:
    assert primitives_for("3d") == ("box", "cylinder", "sphere")
    assert "rectangle" in primitives_for("2d_axisymmetric")
    assert len(primitives_for(None)) == 7
    assert primitive_source("box") == {
        "primitive": "box",
        "size": ["10 cm", "10 cm", "1 cm"],
        "sides": {},
    }
    with pytest.raises(ValueError, match="no primitive"):
        primitive_source("cone")


MODEL = """\
schema_version: 1
name: part   # a comment that stays
geometry:
  space: 3d
  regions: [plate]
  boundaries: [heated]
  source:
    cad: layers.step
    boundaries:
      heated: {plane: {z: 0 m}}
"""


def test_a_new_boundary_is_declared_and_selected() -> None:
    document = ModelDocument(MODEL)
    add_boundary(document, "side", propose_selector(_layers(), 1, "3d"))
    assert declared(document, "boundaries") == ("heated", "side")
    text = document.text
    assert "boundaries: [heated, side]" in text
    assert "side: {box: [[0 mm, 0 mm, 0 mm], [0 mm, 100 mm, 5 mm]]}" in text
    assert "# a comment that stays" in text
    with pytest.raises(DocumentError, match="already"):
        add_boundary(document, "side", propose_selector(_layers(), 2, "3d"))
    with pytest.raises(DocumentError):
        add_boundary(document, "other", Proposal(None, message="nothing"))


def test_a_side_goes_under_sides_and_names_do_not_clash() -> None:
    document = ModelDocument("geometry:\n  space: 2d\n  boundaries: left\n")
    set_source(document, primitive_source("rectangle"))
    add_boundary(document, "right", Proposal("xmax", (2,), "side xmax", "sides"))
    assert document.value(("geometry", "source", "sides", "right")) == "xmax"
    assert declared(document, "boundaries") == ("left", "right")
    assert unused_name(("face_2", "face_2_2"), "face_2") == "face_2_3"
    assert unused_name((), "face_2") == "face_2"


def test_a_primitive_source_sets_the_space_of_a_model_without_one() -> None:
    document = ModelDocument("schema_version: 1\n")
    set_source(document, primitive_source("sphere"))
    assert document.value(("geometry", "space")) == "3d"
    assert "primitive: sphere" in document.text
    set_source(document, import_source(Path("x.step").resolve(), Path.cwd()))
    assert document.value(("geometry", "source", "primitive")) is None


def _fake_runner(data: dict[str, Any] | None, seen: list[list[str]]) -> Any:
    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        model = Path(command[-3])
        assert model.is_file(), "the model must be on disk while the preview runs"
        if data is not None:
            Path(command[-2]).write_text(json.dumps(data), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0 if data else 1, "", "Traceback: boom\n")

    return run


def test_an_unsaved_model_is_previewed_from_a_hidden_file_beside_it(tmp_path: Path) -> None:
    seen: list[list[str]] = []
    data = {"version": 1, "problems": [], "preview": _square_json(), "space": "2d"}
    outcome = run_preview(
        "name: x\n", None, tmp_path, saved=False, runner=_fake_runner(data, seen)
    )
    assert outcome.ok
    assert outcome.preview is not None
    assert outcome.preview.space == "2d"
    written = Path(seen[0][-3])
    assert written.parent == tmp_path.resolve()
    assert written.name.startswith(".omphys-preview-")
    assert list(tmp_path.iterdir()) == []  # removed afterwards


def test_a_failed_preview_process_is_reported(tmp_path: Path) -> None:
    outcome = run_preview("name: x\n", None, tmp_path, saved=False, runner=_fake_runner(None, []))
    assert not outcome.ok
    assert "boom" in outcome.problems[0].message

    def slow(command: list[str], **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    late = run_preview("name: x\n", None, tmp_path, saved=False, timeout=3, runner=slow)
    assert "longer than 3 s" in late.problems[0].message


def test_problems_from_the_preview_process_keep_their_place() -> None:
    outcome = outcome_from_json(
        {"problems": [{"message": "bad", "location": ["geometry", "source"], "line": 7}]}
    )
    assert not outcome.ok
    assert outcome.problems[0].location == ("geometry", "source")
    assert outcome.problems[0].line == 7


def test_a_geometry_only_preview_is_marked() -> None:
    assert not outcome_from_json({"preview": None}).geometry_only
    outcome = outcome_from_json({"preview": _square_json(), "geometry_only": True})
    assert outcome.ok and outcome.geometry_only


# ---------------------------------------------------------------------- with Gmsh
@cache
def gmsh_loads() -> bool:
    """Whether Gmsh's library loads here (its wheel needs X and OpenGL libraries on Linux)."""
    try:
        import gmsh  # noqa: F401
    except Exception:  # noqa: BLE001 (ImportError, or OSError from the shared library)
        return False
    return True


needs_gmsh = pytest.mark.skipif(not gmsh_loads(), reason="Gmsh does not load here")


@needs_gmsh
def test_pick_a_face_of_the_example_cad_and_get_its_boundary(examples: Path) -> None:
    """ADR 0036, PR 9: pick a face of an example's CAD file and get its boundary."""
    model = examples / "thermal" / "layered_plate" / "model.yaml"
    document = ModelDocument.open(model)
    outcome = run_preview(document.text, model, model.parent, saved=True)
    assert outcome.ok, outcome.problems
    preview = outcome.preview
    assert preview is not None
    assert preview.source_kind == "cad"
    assert {e.tag for e in preview.inventory if e.dim == 2} == set(range(1, 12))
    heated = preview.cells_named("boundaries", "heated")
    assert heated
    pick = preview.pick(heated[0])
    assert (pick.boundary, pick.region) == ("heated", "plate")
    # An unnamed side: the proposed selector, written into a copy of the model, names it.
    side = next(
        e
        for e in preview.unnamed_facets()
        if propose_selector(preview.inventory, e, preview.space).ok
    )
    add_boundary(document, "side", propose_selector(preview.inventory, side, preview.space))
    again = run_preview(document.text, None, model.parent, saved=False)
    assert again.ok, again.problems
    assert again.preview is not None
    cells = again.preview.cells_of_entity(side, 2)
    assert {again.preview.pick(c).boundary for c in cells} == {"side"}
    assert again.preview.cells_named("boundaries", "heated") == heated


DRAFT = """\
schema_version: 1
name: draft
geometry:
  space: 2d
  regions: [plate]
  boundaries: [left]
  source: {primitive: rectangle, size: [2 cm, 1 cm], sides: {left: xmin}}
physics:
  heat: {type: heat_transfer}
"""
"""A model being written: its geometry is right; no material, no condition, no study."""


@needs_gmsh
def test_a_model_that_does_not_validate_is_previewed_from_its_geometry(tmp_path: Path) -> None:
    """ADR 0036, addendum of 2026-12-13: the 3D view works before the model validates."""
    outcome = run_preview(DRAFT, None, tmp_path, saved=False)
    assert outcome.ok, outcome.problems
    assert outcome.geometry_only
    assert outcome.preview is not None
    assert set(outcome.preview.region_tags) == {"plate"}
    assert set(outcome.preview.boundary_tags) == {"left"}
    broken = DRAFT.replace("regions: [plate]", "regions: []")
    failed = run_preview(broken, None, tmp_path, saved=False)
    assert not failed.ok and failed.geometry_only
    assert failed.problems[0].location == ("geometry", "regions")
    assert failed.problems[0].line == 5


@needs_gmsh
def test_regions_that_touch_without_an_interface_are_found(examples: Path) -> None:
    model = examples / "thermal" / "layered_plate" / "model.yaml"
    document = ModelDocument.open(model)
    before = set(model.parent.iterdir())
    outcome = run_preview(document.text, model, model.parent, saved=True)
    assert outcome.preview is not None, outcome.problems
    assert set(model.parent.iterdir()) == before  # the probe model is gone
    (pair,) = outcome.preview.touching
    assert pair.between == ("plate", "insulation")
    assert {outcome.preview.entity[c] for c in pair.cells} == {6}  # the face they share
    add_interfaces(document, [("joint", pair.between)])
    assert "joint: {between: [plate, insulation]}" in document.text
    assert "# STEP faces have no names" in document.text
    again = run_preview(document.text, None, model.parent, saved=False)
    assert again.preview is not None, again.problems
    assert again.preview.touching == ()
    assert again.preview.cells_named("interfaces", "joint") == pair.cells


def test_interfaces_with_a_bad_name_write_nothing() -> None:
    document = ModelDocument("geometry:\n  regions: [a, b, c]\n  boundaries: [left]\n")
    text = document.text
    for names in (("ab", "left"), ("ab", "ab"), ("ab", "")):
        with pytest.raises(DocumentError):
            add_interfaces(document, [(names[0], ("a", "b")), (names[1], ("b", "c"))])
        assert document.text == text


def _flat(*lines: tuple[tuple[float, float], tuple[float, float]]) -> Preview:
    """Return a flat preview with these straight sides, one entity each."""
    points = tuple((x, y, 0.0) for line in lines for x, y in line)
    count = len(lines)
    return Preview(
        dimension=2,
        points=points,
        cells=tuple((2 * i, 2 * i + 1) for i in range(count)),
        cell_dimension=(1,) * count,
        entity=tuple(range(1, count + 1)),
        region=(0,) * count,
        boundary=(0,) * count,
        interface=(0,) * count,
    )


def test_a_side_has_a_word_only_where_it_is_clear() -> None:
    square = _flat(((0, 0), (2, 0)), ((2, 0), (2, 1)), ((2, 1), (0, 1)), ((0, 1), (0, 0)))
    assert [side_word(square, n) for n in (1, 2, 3, 4)] == [
        "bottom_side",
        "right_side",
        "top_side",
        "left_side",
    ]
    assert side_word(square, 9) == ""
    # Two tops at the same height, and a slanted side: no word is clear.
    towers = _flat(((0, 1), (1, 1)), ((2, 1), (3, 1)), ((3, 1), (4, 0)), ((0, 0), (4, 0)))
    assert [side_word(towers, n) for n in (1, 2, 3, 4)] == ["", "", "", "bottom_side"]


def test_the_word_of_a_side_is_a_name_in_every_language() -> None:
    square = _flat(((0, 0), (2, 0)), ((2, 0), (2, 1)), ((2, 1), (0, 1)), ((0, 1), (0, 0)))
    language.use("pt_BR")
    try:
        said = [side_word(square, n) for n in (1, 2, 3, 4)]
    finally:
        language.use("en")
    assert said == ["base", "direita", "topo", "esquerda"]

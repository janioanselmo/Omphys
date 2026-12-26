"""FreeCAD documents: labels, groups, positions, state, and files not to be trusted (ADR 0067).

No Gmsh and no FreeCAD here. The documents were saved by FreeCAD 1.1.4
(``core/tests/data/freecad/make_documents.py``); the ones it does not save are edited copies.
"""

from __future__ import annotations

import json
import math
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.freecad import document as reader
from omphys.infrastructure.freecad.document import FreeCadError, read_document
from omphys.infrastructure.gmsh.cad import inventory
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import validate, validate_text

DATA = Path(__file__).parents[2] / "data" / "freecad"
PART, BROKEN = DATA / "part.FCStd", DATA / "broken.FCStd"

Edit = Callable[[str], str]


def _edited(folder: Path, edit: Edit, entries: dict[str, bytes] | None = None) -> Path:
    """Copy ``part.FCStd`` with its ``Document.xml`` edited, and other entries replaced."""
    path = folder / "edited.FCStd"
    changed = entries or {}
    with zipfile.ZipFile(PART) as source, zipfile.ZipFile(path, "w") as target:
        for name in source.namelist():
            data = changed.get(name, source.read(name))
            if name == "Document.xml":
                text = data.decode()
                data = edit(text).encode()
                assert name in changed or data.decode() != text
            target.writestr(name, data)
    return path


def _swap(old: str, new: str) -> Edit:
    return lambda text: text.replace(old, new)


def _in_object(name: str, old: str, new: str) -> Edit:
    """Replace text in the properties of one object."""

    def edit(text: str) -> str:
        start = text.index(f'<Object name="{name}"')
        end = text.index("</Object>", start)
        assert old in text[start:end]
        return text[:start] + text[start:end].replace(old, new) + text[end:]

    return edit


SHOWN = (
    '<Property name="Visibility" type="App::PropertyBool" status="648">\n{0}<Bool value="{1}"/>'
)
_INDENT = " " * 20


def _visibility(name: str, value: bool) -> Edit:
    words = ("false", "true") if value else ("true", "false")
    old, new = (SHOWN.format(_INDENT, word) for word in words)
    return _in_object(name, old, new)


# ------------------------------------------------------------------------- what it reads
def test_a_label_is_an_object_a_body_or_a_group() -> None:
    document = read_document(PART)
    assert document.program.startswith("1.1")
    assert [s.name for s in document.solids("Plate")] == ["Cut"]
    assert [s.name for s in document.solids("Pin")] == ["Body"]
    assert [s.label for s in document.solids("Stack")] == ["Plate", "Foam"]  # not the operands
    assert [s.label for s in document.solids("Holder")] == ["Pin"]  # through a nested one
    assert [s.label for s in document.solids("Block")] == ["Block"]  # hidden, but asked for


def test_containers_give_their_positions_innermost_first() -> None:
    document = read_document(PART)
    [pin] = document.solids("Pin")
    arm, holder = pin.placements
    assert arm.translation == (0, 20, 0)
    assert arm.axis == pytest.approx((0, 0, 1))
    assert arm.angle == pytest.approx(math.pi / 4)
    assert holder.translation == (80, 5, 3)
    assert holder.axis == pytest.approx((math.sqrt(0.5), math.sqrt(0.5), 0))
    assert holder.angle == pytest.approx(math.pi / 6)
    assert document.faces("PinTop").placements == (arm, holder)  # the binder is in there
    assert document.faces("PinBottom").placements == ()  # and this one is not
    assert document.solids("Plate")[0].placements == ()


def test_binders_say_how_many_faces_they_have() -> None:
    document = read_document(PART)
    assert document.faces("Heated").faces == 1
    assert document.faces("Front").faces == 2


def test_the_solids_left_out_are_known() -> None:
    document = read_document(PART)
    assert document.not_used(["Cut"]) == ("Foam", "Pin")
    assert document.not_used(["Cut", "Box", "Body"]) == ()


def test_a_binder_through_a_container_ignores_the_rest_of_it() -> None:
    assert read_document(BROKEN).faces("Side").faces == 1


# ------------------------------------------------------------------------ what it refuses
@pytest.mark.parametrize(
    ("label", "message"),
    [
        ("Plate", "Drill, which Plate depends on, could not be computed by FreeCAD: Radius of"),
        ("Stale", "Stale was changed and not recomputed"),
        ("Copy", r"Copy is a link \(App::Link\), which is not read"),
        ("Side", "Side has no solid"),
        ("Nope", "no object is labelled Nope; solids and groups of the file: Good, Block"),
    ],
)
def test_solids_that_are_refused(label: str, message: str) -> None:
    with pytest.raises(FreeCadError, match=message):
        read_document(BROKEN).solids(label)


@pytest.mark.parametrize(
    ("label", "message"),
    [
        ("Lost", r"must refer to faces only, and it refers to Pierced \(whole\)"),
        ("Frozen", "does not follow its faces: set its Bind Mode to Synchronized"),
        ("Shifted", "has an Offset"),
        ("Elsewhere", r"refers to Far in another file \(other.FCStd\); bring that object"),
        ("Good", "Good is a Part::Box; faces are named by a SubShapeBinder"),
        ("Nope", "no object is labelled Nope; SubShapeBinders of the file: Lost, Side"),
    ],
)
def test_faces_that_are_refused(label: str, message: str) -> None:
    with pytest.raises(FreeCadError, match=message):
        read_document(BROKEN).faces(label)


def test_a_repeated_label_is_refused(tmp_path: Path) -> None:
    path = _edited(tmp_path, _swap('<String value="Foam"/>', '<String value="Plate"/>'))
    with pytest.raises(FreeCadError, match=r"2 objects are labelled Plate \(Cut, Box\)"):
        read_document(path).solids("Plate")


def test_a_hidden_solid_of_a_group_is_not_left_out_in_silence(tmp_path: Path) -> None:
    path = _edited(tmp_path, _visibility("Box", False))
    with pytest.raises(FreeCadError, match="Foam, in the group Stack, is hidden"):
        read_document(path).solids("Stack")


def test_an_operand_that_is_shown_is_a_solid_of_the_group(tmp_path: Path) -> None:
    path = _edited(tmp_path, _visibility("Block", True))  # it then overlaps the plate
    assert [s.label for s in read_document(path).solids("Stack")] == ["Block", "Plate", "Foam"]


def test_a_lost_face_kept_by_name_is_refused(tmp_path: Path) -> None:
    path = _edited(tmp_path, _in_object("Hole", 'sub="Face', 'sub="?Face'))
    with pytest.raises(FreeCadError, match="must refer to faces only"):
        read_document(path).faces("Hole")


def test_shapes_in_binary_are_refused(tmp_path: Path) -> None:
    path = _edited(tmp_path, _swap("Cut.Shape.brp", "Cut.Shape.bin"))
    with pytest.raises(FreeCadError, match="binary format"):
        read_document(path).solids("Plate")


def test_a_shape_that_is_something_else_is_refused(tmp_path: Path) -> None:
    path = _edited(tmp_path, _swap("Plate", "Slab"), {"Cut.Shape.brp": b"solid x\n"})
    with pytest.raises(FreeCadError, match="not in OpenCASCADE's text format"):
        read_document(path).solids("Slab")


# --------------------------------------------------------------------- a file not to trust
def test_files_that_are_not_documents(tmp_path: Path) -> None:
    path = tmp_path / "x.FCStd"
    path.write_bytes(b"not a zip")
    with pytest.raises(FreeCadError, match="it is not a FreeCAD document"):
        read_document(path)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("other.xml", "<a/>")
    with pytest.raises(FreeCadError, match=r"it has no Document\.xml"):
        read_document(path)


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (lambda _: "<Document", "damaged"),
        (lambda t: '<!DOCTYPE d [<!ENTITY e "x">]>' + t.split("?>", 1)[1], "XML entities"),
        (_swap('SchemaVersion="4"', 'SchemaVersion="9"'), "schema 4, got 9"),
        (_swap(' Dependencies="1"', ""), "save it with a newer FreeCAD"),
        (_swap('<ObjectDeps Name="Cut"', '<Other Name="Cut"'), "damaged"),
        (_swap('<Object name="Cut"', '<Object name="Cat"'), "Cut is not described once"),
        (_swap('Px="80.0000000000000000"', 'Px="nan"'), "Placement of Holder is not a number"),
    ],
)
def test_documents_of_another_layout(tmp_path: Path, edit: Edit, message: str) -> None:
    with pytest.raises(FreeCadError, match=message):
        read_document(_edited(tmp_path, edit))


def test_sizes_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    document = read_document(PART)
    monkeypatch.setattr(reader, "MAX_SHAPE_BYTES", 1024)
    with pytest.raises(FreeCadError, match=r"Cut\.Shape\.brp is larger than"):
        document.solids("Plate")
    monkeypatch.setattr(reader, "MAX_DOCUMENT_BYTES", 1024)
    with pytest.raises(FreeCadError, match=r"Document\.xml is larger than"):
        read_document(PART)


def test_nothing_is_written_where_the_file_says(tmp_path: Path) -> None:
    """An entry may name any path: it is only a key of the file."""
    evil = "../evil.brp"
    folder = tmp_path / "in"
    folder.mkdir()
    path = folder / "x.FCStd"
    with zipfile.ZipFile(PART) as source, zipfile.ZipFile(path, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "Document.xml":
                data = data.replace(b"Cut.Shape.brp", evil.encode())
            target.writestr(evil if name == "Cut.Shape.brp" else name, data)
    document = read_document(path)
    [plate] = document.solids("Plate")
    assert document.read_shape(plate).lstrip().startswith(b"CASCADE Topology")
    assert not (tmp_path / "evil.brp").exists()


# ------------------------------------------------------------------------- the model file
def _model(source: Any, **geometry: Any) -> dict[str, Any]:
    block = {"space": "3d", "regions": ["plate"], "boundaries": ["heated", "cooled"], **geometry}
    return {
        "schema_version": 1,
        "name": "part",
        "geometry": {**block, "source": source},
        "materials": {
            "steel": {
                "regions": block["regions"],
                "properties": {"thermal_conductivity": "16 W/(m*K)"},
            }
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "boundary_conditions": [
                    {"type": "temperature", "boundaries": ["heated"], "temperature": "400 K"},
                    {"type": "temperature", "boundaries": ["cooled"], "temperature": "300 K"},
                ],
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }


SOURCE = {
    "freecad": "part.FCStd",
    "regions": {"plate": "Plate"},
    "boundaries": {"heated": "Heated", "cooled": {"plane": {"x": "40 mm"}}},
}


def _problems(source: Any, folder: Path = DATA, **geometry: Any) -> list[Any]:
    report = validate_text(json.dumps(_model(source, **geometry)), folder)
    assert report.ok is not bool(report.problems)
    return [(p.location, p.message) for p in report.problems]


def test_a_valid_model(tmp_path: Path) -> None:
    assert _problems(SOURCE) == []
    path = tmp_path / "model.yaml"
    path.write_text(json.dumps(_model({**SOURCE, "freecad": str(PART)})), encoding="utf-8")
    assert validate(path).ok


def test_names_are_labels_by_default(tmp_path: Path) -> None:
    edit = _swap('<String value="Plate"/>', '<String value="plate"/>')
    path = _edited(tmp_path, lambda t: edit(t).replace('"Heated"/>', '"heated"/>'))
    source = {"freecad": path.name, "boundaries": {"cooled": {"plane": {"x": "40 mm"}}}}
    # the link to the object of the binder has its name, not its label
    assert _problems(source, tmp_path) == []


@pytest.mark.parametrize(
    ("change", "where", "message"),
    [
        ({"freecad": "none.FCStd"}, ["freecad"], "file not found"),
        ({"freecad": "part.step"}, ["freecad"], "expected a FreeCAD document"),
        ({"unit": "mm"}, ["unit"], "Extra inputs"),
        ({"regions": {"plate": "Slab"}}, ["regions", "plate"], "no object is labelled Slab"),
        ({"regions": {"plate": []}}, ["regions", "plate"], "Input should be"),
        ({"regions": {"other": "Foam"}}, ["regions", "other"], "undeclared regions: other"),
        (
            {"boundaries": {"heated": "Heated"}},
            ["boundaries", "cooled"],
            "no object is labelled cooled; SubShapeBinders of the file: Heated",
        ),
        (
            {"boundaries": {**SOURCE["boundaries"], "heated": "Foam"}},  # type: ignore[dict-item]
            ["boundaries", "heated"],
            "Foam is a Part::Box",
        ),
        (
            {"boundaries": {"heated": "Heated", "cooled": {"line": {"x": "0 m"}}}},
            ["boundaries", "cooled"],
            "",
        ),
    ],
)
def test_problems_are_found_by_validate(
    change: dict[str, Any], where: list[str], message: str
) -> None:
    [(location, text)] = _problems({**SOURCE, **change})
    assert location[: 2 + len(where)] == ("geometry", "source", *where)
    assert message in text


def test_a_solid_belongs_to_one_region() -> None:
    source = {**SOURCE, "regions": {"plate": "Plate", "all": "Stack"}}
    [(location, text)] = _problems(source, regions=["plate", "all"])
    assert location == ("geometry", "source", "regions", "all")
    assert text == "Plate is in both regions plate and all"


def test_only_3d_for_now() -> None:
    [(location, text)] = _problems(SOURCE, space="2d")
    assert location == ("geometry", "space")
    assert "in space 3d only" in text


def test_the_run_gives_the_same_message() -> None:
    from omphys.application.ports.simulation import SimulationError

    report = validate_text(json.dumps(_model(SOURCE)), DATA)
    assert report.model is not None
    wrong = {**SOURCE, "regions": {"plate": "Slab"}}
    with pytest.raises(SimulationError, match="no object is labelled Slab") as caught:
        GmshMesher().mesh(report.model, wrong, DATA)
    assert caught.value.location == ("geometry", "source", "regions", "plate")


def test_the_cad_source_points_to_this_one() -> None:
    from omphys.application.ports.simulation import SimulationError

    with pytest.raises(SimulationError, match=r"read as geometry\.source\.freecad"):
        inventory(PART)

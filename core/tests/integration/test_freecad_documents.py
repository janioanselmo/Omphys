"""FreeCAD documents read without FreeCAD (ADR 0067), against the same geometry from STEP.

``core/tests/data/freecad`` has the document and the STEP file with its solids where FreeCAD
puts them, both written by ``make_documents.py``.
"""

from __future__ import annotations

import json
import math
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.gmsh.mesher import builder_for
from omphys.interfaces.api import preview

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
gmsh = pytest.importorskip("gmsh")

DATA = Path(__file__).parents[1] / "data" / "freecad"
PIN_AREA = math.pi * 4e-3**2

CAD_BOUNDARIES = {
    "heated": {"box": [["0 mm", "0 mm", "0 mm"], ["0 mm", "20 mm", "10 mm"]]},
    "cooled": {"box": [["40 mm", "0 mm", "10 mm"], ["40 mm", "20 mm", "15 mm"]]},
}


def _write(folder: Path, geometry: Mapping[str, Any]) -> Path:
    """Write a model with a geometry only, for its preview (JSON is YAML too)."""
    path = folder / "model.yaml"
    model = {"schema_version": 1, "name": "part", "geometry": {"space": "3d", **geometry}}
    path.write_text(json.dumps(model), encoding="utf-8")
    return path


def _report(folder: Path, geometry: Mapping[str, Any]) -> Mapping[str, Any]:
    outcome = preview(_write(folder, geometry), geometry_only=True)
    assert outcome.preview is not None, [str(p) for p in outcome.problems]
    return outcome.preview.report


def _problem(folder: Path, geometry: Mapping[str, Any]) -> Any:
    outcome = preview(_write(folder, geometry), geometry_only=True)
    [problem] = outcome.problems
    return problem


def _freecad(regions: Any, boundaries: Any, **more: Any) -> dict[str, Any]:
    return {
        "regions": list(regions),
        "boundaries": list(boundaries),
        "source": {
            "freecad": str(DATA / "part.FCStd"),
            "regions": regions,
            "boundaries": boundaries,
        },
        **more,
    }


def test_the_shapes_are_those_of_step(tmp_path: Path) -> None:
    named = _freecad(
        {"plate": "Plate", "foam": "Foam", "pin": "Pin"},
        {"heated": "Heated", "cooled": "Cooled", "hole": "Hole"},
    )
    step = {
        "regions": named["regions"],
        "boundaries": list(CAD_BOUNDARIES),
        "source": {
            "cad": str(DATA / "part.step"),
            "regions": named["source"]["regions"],
            "boundaries": CAD_BOUNDARIES,
        },
    }
    found, expected = _report(tmp_path, named), _report(tmp_path, step)
    for name, entry in expected["regions"].items():
        assert found["regions"][name]["solids"] == entry["solids"] == 1
        assert found["regions"][name]["volume_m3"] == pytest.approx(entry["volume_m3"], rel=1e-9)
        assert found["regions"][name]["cad_names"] == entry["cad_names"]
    for name, entry in expected["boundaries"].items():
        assert found["boundaries"][name]["faces"] == entry["faces"] == 1
        assert found["boundaries"][name]["area_m2"] == pytest.approx(entry["area_m2"], rel=1e-9)
    assert found["unselected_outer_faces"] == expected["unselected_outer_faces"] - 1  # hole
    assert found["boundaries"]["hole"]["area_m2"] == pytest.approx(2 * math.pi * 3e-3 * 10e-3)
    assert found["format"] == "freecad"
    assert found["freecad_version"].startswith("1.1")
    assert found["solids_not_used"] == []


def test_containers_put_the_body_where_freecad_does(tmp_path: Path) -> None:
    """The binders in and out of the two moved containers name the ends of the same body."""
    geometry = _freecad({"pin": "Holder"}, {"bottom": "PinBottom", "top": "PinTop"})
    shown = preview(_write(tmp_path, geometry), geometry_only=True).preview
    assert shown is not None
    for name in ("bottom", "top"):
        assert shown.report["boundaries"][name]["area_m2"] == pytest.approx(PIN_AREA)
    assert shown.report["solids_not_used"] == ["Plate", "Foam"]
    found = _centres(model=_write(tmp_path, geometry))
    expected = _centres(step=DATA / "part.step")
    assert len(found) == len(expected) == 4  # the solid, its side and its two ends
    for here, there in zip(found, expected, strict=True):
        assert here == pytest.approx(there, abs=1e-12)


def _centres(*, model: Path | None = None, step: Path | None = None) -> list[tuple[float, ...]]:
    """Centres of mass, in m, of the pin and of each of its faces, in order."""
    checked, source = None, None
    if model is not None:
        checked = preview(model, geometry_only=True).validation.model
        source = json.loads(model.read_text(encoding="utf-8"))["geometry"]["source"]
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        if checked is not None:
            builder_for(source).plan(checked, source, DATA).build(gmsh, 0)
        else:
            gmsh.option.setString("Geometry.OCCTargetUnit", "M")
            gmsh.model.occ.importShapes(str(step), highestDimOnly=True)
            gmsh.model.occ.synchronize()
        occ = gmsh.model.occ
        [pin] = [s for s in gmsh.model.getEntities(3) if occ.getCenterOfMass(*s)[0] > 0.05]
        faces = gmsh.model.getBoundary([pin], oriented=False)
        return [occ.getCenterOfMass(*pin), *sorted(occ.getCenterOfMass(*f) for f in faces)]
    finally:
        gmsh.finalize()


def test_a_group_is_its_solids_without_the_operands(tmp_path: Path) -> None:
    report = _report(tmp_path, _freecad({"stack": "Stack"}, {"front": "Front", "end": "Cooled"}))
    assert report["regions"]["stack"]["cad_names"] == ["Foam", "Plate"]
    assert report["regions"]["stack"]["solids"] == 2
    assert report["boundaries"]["front"]["faces"] == 2
    assert report["boundaries"]["front"]["area_m2"] == pytest.approx(40e-3 * 15e-3)
    assert report["solids_not_used"] == ["Pin"]


def test_a_face_between_two_solids_is_an_interface(tmp_path: Path) -> None:
    regions = {"plate": "Plate", "foam": "Foam"}
    contact = {"contact": {"between": ["plate", "foam"]}}
    geometry = _freecad(regions, {"heated": "Heated", "cooled": "Cooled"}, interfaces=contact)
    geometry["source"]["interfaces"] = {"contact": "Contact"}
    shown = preview(_write(tmp_path, geometry), geometry_only=True).preview
    assert shown is not None
    tag = shown.interface_tags["contact"]
    marked = [c for c, i in zip(shown.cells, shown.interface, strict=True) if i == tag]
    assert marked
    corners = [shown.points[p] for cell in marked for p in cell]
    assert {round(z, 9) for _, _, z in corners} == {0.01}
    assert min(math.dist(p, (0.02, 0.01, 0.01)) for p in corners) == pytest.approx(3e-3)

    geometry["boundaries"].append("wrong")
    geometry["source"]["boundaries"]["wrong"] = "Contact"
    problem = _problem(tmp_path, geometry)
    assert problem.location == ("geometry", "source", "boundaries", "wrong")
    assert "lies between two solids" in problem.message


@pytest.mark.parametrize(
    ("region", "binder"),
    [
        ("Foam", "Hole"),  # away from the solid
        ("Block", "Hole"),  # across it: the block has no hole
    ],
)
def test_a_binder_must_be_on_the_solids(tmp_path: Path, region: str, binder: str) -> None:
    problem = _problem(tmp_path, _freecad({"body": region}, {"face": binder}))
    assert problem.location == ("geometry", "source", "boundaries", "face")
    assert f"the binder {binder} has a face that is not on the solids" in problem.message


def test_a_face_inside_a_solid_is_not_on_it(tmp_path: Path) -> None:
    """The end of the pin, put inside the block, does not reach its boundary."""
    moved = tmp_path / "moved.FCStd"
    turned = 'Px="80.0000000000000000" Py="5.0000000000000000" Pz="3.0000000000000000"'
    with zipfile.ZipFile(DATA / "part.FCStd") as source, zipfile.ZipFile(moved, "w") as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "Document.xml":
                text = data.decode()
                for box in ("Holder", "Arm"):
                    start = text.index(f'<Object name="{box}"')
                    start = text.index("<PropertyPlacement", start)
                    end = text.index("/>", start)
                    assert (turned in text[start:end]) is (box == "Holder")
                    place = (20, 10, -7) if box == "Arm" else (0, 0, 0)
                    keys = ("Px", "Py", "Pz", "Q0", "Q1", "Q2", "Q3")
                    values = zip(keys, (*place, 0, 0, 0, 1), strict=True)
                    new = " ".join(f'{key}="{value}"' for key, value in values)
                    text = f"{text[:start]}<PropertyPlacement {new}{text[end:]}"
                data = text.encode()
            target.writestr(name, data)
    geometry = _freecad({"body": "Block"}, {"face": "PinTop"})
    geometry["source"]["freecad"] = str(moved)
    assert "PinTop has a face that is not on the solids" in _problem(tmp_path, geometry).message


def test_solids_that_overlap_are_refused(tmp_path: Path) -> None:
    geometry = _freecad({"a": "Plate", "b": "Block"}, {"heated": "Heated", "cooled": "Cooled"})
    problem = _problem(tmp_path, geometry)
    assert problem.location == ("geometry", "source", "freecad")
    assert "Plate" in problem.message
    assert "Block" in problem.message
    assert "overlap" in problem.message

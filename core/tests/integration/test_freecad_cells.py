"""Cells of a FreeCAD document changed by the real FreeCAD (ADR 0067 §2).

Needs Gmsh and ``freecadcmd``; skipped where there is none, unless ``OMPHYS_FREECADCMD`` names it,
as in the weekly job. Each way in which FreeCAD fails in silence has its test here.
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Quantity
from omphys.infrastructure.freecad import recompute as runner
from omphys.infrastructure.freecad.document import FreeCadError, read_document
from omphys.infrastructure.freecad.recompute import Change, find_freecad, recompute
from omphys.interfaces.api import preview

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
gmsh = pytest.importorskip("gmsh")

if not os.environ.get(runner.EXECUTABLE_VARIABLE):
    try:
        find_freecad()
    except FreeCadError as missing:
        pytest.skip(str(missing), allow_module_level=True)

DATA = Path(__file__).parents[1] / "data" / "freecad"
PART, CELLS = DATA / "part.FCStd", DATA / "cells.FCStd"
BOX = {"regions": {"box": "Block"}, "boundaries": {}}


def _preview(folder: Path, source: Mapping[str, Any]) -> Any:
    path = folder / "model.yaml"
    geometry = {
        "space": "3d",
        "regions": list(source["regions"]),
        "boundaries": list(source["boundaries"]),
        "source": source,
    }
    model = {"schema_version": 1, "name": "part", "geometry": geometry}
    path.write_text(json.dumps(model), encoding="utf-8")
    return preview(path, geometry_only=True)


def _problem(folder: Path, source: Mapping[str, Any]) -> tuple[tuple[Any, ...], str]:
    [problem] = _preview(folder, source).problems
    return problem.location[2:], problem.message


def _plate(cells: Mapping[str, str]) -> dict[str, Any]:
    faces = {"heated": "Heated", "hole": "Hole", "cooled": "Cooled"}
    regions = {"plate": "Plate", "foam": "Foam"}
    return {"freecad": str(PART), "regions": regions, "boundaries": faces, "cells": cells}


@pytest.mark.parametrize(("width", "radius"), [(40, 2.5), (50, 4), (63.7, 1)])
def test_the_part_and_its_named_faces_follow_the_cells(
    tmp_path: Path, width: float, radius: float
) -> None:
    """Exact volumes and areas, and those of the same part from a STEP file."""
    before = PART.read_bytes()
    outcome = _preview(tmp_path, _plate({"width": f"{width} mm", "hole_radius": f"{radius} mm"}))
    assert outcome.preview is not None, [str(p) for p in outcome.problems]
    report = outcome.preview.report
    sizes = [
        report["regions"]["plate"]["volume_m3"],
        report["regions"]["foam"]["volume_m3"],
        report["boundaries"]["heated"]["area_m2"],
        report["boundaries"]["hole"]["area_m2"],
        report["boundaries"]["cooled"]["area_m2"],
    ]
    exact = [
        (width * 20 * 10 - math.pi * radius**2 * 10) * 1e-9,
        width * 20 * 5 * 1e-9,
        20 * 10 * 1e-6,
        2 * math.pi * radius * 10 * 1e-6,
        20 * 5 * 1e-6,
    ]
    assert sizes == pytest.approx(exact, rel=1e-9)
    assert sizes == pytest.approx(_from_step(tmp_path, width, radius), rel=1e-9)
    assert report["cells"]["hole_radius"] == {"value": f"{radius:g} mm", "in_file": "3 mm"}
    assert report["recomputed_with"]
    assert report["freecad_version"].startswith("1.1")  # the one that saved the file
    assert PART.read_bytes() == before


def _from_step(folder: Path, width: float, radius: float) -> list[float]:
    """Sizes of the same part, written to STEP by OpenCASCADE and read as a CAD file."""
    path = folder / "part.step"
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setString("Geometry.OCCTargetUnit", "MM")  # an earlier test may leave M
        occ = gmsh.model.occ
        plate = occ.addBox(0, 0, 0, width, 20, 10)
        occ.cut([(3, plate)], [(3, occ.addCylinder(20, 10, 0, 0, 0, 10, radius))])
        occ.addBox(0, 0, 10, width, 20, 5)
        occ.synchronize()
        gmsh.write(str(path))
    finally:
        gmsh.finalize()

    def box(low: tuple[float, ...], high: tuple[float, ...]) -> dict[str, Any]:
        return {"box": [[f"{x} mm" for x in low], [f"{x} mm" for x in high]]}

    source = {
        "cad": str(path),
        "regions": {
            "plate": box((0, 0, 0), (width, 20, 10)),
            "foam": box((0, 0, 10), (width, 20, 15)),
        },
        "boundaries": {
            "heated": box((0, 0, 0), (0, 20, 10)),
            "hole": box((19.9 - radius, 9.9 - radius, 0), (20.1 + radius, 10.1 + radius, 10)),
            "cooled": box((width, 0, 10), (width, 20, 15)),
        },
    }
    outcome = _preview(folder, source)
    assert outcome.preview is not None, [str(p) for p in outcome.problems]
    report = outcome.preview.report
    areas = {name: entry["area_m2"] for name, entry in report["boundaries"].items()}
    areas["hole"] -= math.pi * radius**2 * 1e-6  # the foam over the hole is in that box too
    volumes = [report["regions"][name]["volume_m3"] for name in ("plate", "foam")]
    return [*volumes, areas["heated"], areas["hole"], areas["cooled"]]


def test_numbers_and_angles_are_set_too(tmp_path: Path) -> None:
    """The height is a number of layers of 1 mm; the box is turned about its corner."""
    cells = {"Sizes.size": "8 mm", "layers": "5", "turn": "90 deg"}
    outcome = _preview(tmp_path, {"freecad": str(CELLS), **BOX, "cells": cells})
    assert outcome.preview is not None, [str(p) for p in outcome.problems]
    volume = outcome.preview.report["regions"]["box"]["volume_m3"]
    assert volume == pytest.approx(8 * 16 * 5 * 1e-9, rel=1e-9)  # the width is twice the size
    lowest = min(point[0] for point in outcome.preview.points)
    assert lowest == pytest.approx(-16e-3, abs=1e-9)


# ----------------------------------------------------------------- what FreeCAD does not say
def test_an_exception_in_the_script_is_an_error() -> None:
    """``freecadcmd`` ends with 0 after it."""
    document = read_document(PART)
    document.path = CELLS  # which has no sheet of that name
    change = Change(document.cell("width"), Quantity.parse("41 mm"))
    with pytest.raises(FreeCadError, match="could not recompute the document: AttributeError"):
        recompute(document, [change])


def test_a_feature_that_cannot_be_computed_is_an_error(tmp_path: Path) -> None:
    """It keeps its earlier shape: the plate would still have the hole of 3 mm."""
    where, message = _problem(tmp_path, _plate({"hole_radius": "-1 mm"}))
    assert where == ("regions", "plate")
    assert message.startswith("with hole_radius = -1 mm: part.FCStd: Drill, which Plate depends")
    assert "could not be computed by FreeCAD: " in message


def test_a_binder_that_loses_its_face_is_an_error(tmp_path: Path) -> None:
    """It becomes the whole object: no hole is left when it is wider than the plate."""
    where, message = _problem(tmp_path, _plate({"hole_radius": "30 mm"}))
    assert where[0] in ("boundaries", "regions")
    assert message.startswith("with hole_radius = 30 mm: part.FCStd: ")


def test_a_negative_value_is_a_number() -> None:
    """``-1 mm`` would be a text."""
    document = read_document(PART)
    value = Quantity.parse("-1 mm")
    changed = recompute(document, [Change(document.cell("hole_radius"), value)]).document
    assert changed.cell("hole_radius").value.si_value == pytest.approx(-1e-3, rel=1e-12)


def test_an_object_of_a_missing_add_on_is_an_error(tmp_path: Path) -> None:
    """It counts as recomputed, and keeps its earlier shape."""
    source = {"freecad": str(CELLS), "regions": {"made": "Made"}, "boundaries": {}}
    outcome = _preview(tmp_path, {**source, "cells": {"Sizes.size": "10 mm"}})
    assert outcome.ok  # as in the file: its shape is good
    where, message = _problem(tmp_path, {**source, "cells": {"Sizes.size": "8 mm"}})
    assert where == ("cells",)
    assert "Made could not be recomputed: FreeCAD did not load the add-on" in message


def test_freecad_ends_at_the_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """From inside, also when it cannot be stopped from here (that of Windows, from WSL)."""
    slow = tmp_path / "slow.py"
    text = runner._SCRIPT.read_text(encoding="utf-8")
    call = "    document.recompute()\n"
    assert call in text
    wait = "    import time\n    time.sleep(300)\n"
    slow.write_text(text.replace(call, wait), encoding="utf-8")
    monkeypatch.setattr(runner, "_SCRIPT", slow)
    monkeypatch.setattr(runner, "_GRACE_S", 60)
    monkeypatch.setenv(runner.TIMEOUT_VARIABLE, "3")
    document = read_document(PART)
    with pytest.raises(FreeCadError, match="did not finish in 3 s"):
        recompute(document, [Change(document.cell("width"), Quantity.parse("77 mm"))])

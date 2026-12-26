"""Cells of a FreeCAD document set from a model: what is refused, and the external process.

No FreeCAD here: ``fake_freecadcmd.py`` stands for it (ADR 0067 §2). With the real one, see
``core/tests/integration/test_freecad_cells.py``.
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.shared import Quantity
from omphys.infrastructure.freecad import recompute as runner
from omphys.infrastructure.freecad.cells import Cell, content_of, is_read_back
from omphys.infrastructure.freecad.document import FreeCadError, read_document
from omphys.infrastructure.gmsh.freecad import FreeCadFile, parse_freecad_source, recomputed
from omphys.interfaces.api import validate_text

DATA = Path(__file__).parents[2] / "data" / "freecad"
PART, CELLS = DATA / "part.FCStd", DATA / "cells.FCStd"
FAKE = DATA / "fake_freecadcmd.py"


# ------------------------------------------------------------------------- what a cell holds
def _cell(content: str) -> Cell:
    return Cell("Sheet", "Sizes", "B2", "size", content)


@pytest.mark.parametrize(
    ("content", "value", "unit"),
    [
        ("=40 mm", 0.04, "m"),
        ("=-1 mm", -1e-3, "m"),
        ("=1e-05 mm", 1e-8, "m"),
        ("=0.5 m", 0.5, "m"),
        ("=2 cm", 0.02, "m"),
        ("=3 µm", 3e-6, "m"),
        ("=1 in", 0.0254, "m"),
        ('=5 "', 0.127, "m"),
        ("=5 '", 1.524, "m"),
        ("=1 mil", 2.54e-5, "m"),
        ("=1 thou", 2.54e-5, "m"),
        ("=2 ft", 0.6096, "m"),
        ("=1 yd", 0.9144, "m"),
        ("=1 mi", 1609.344, "m"),
        ("=180 deg", 3.141592653589793, "rad"),
        ("=180 °", 3.141592653589793, "rad"),
        ("=200 gon", 3.141592653589793, "rad"),
        ("=2 rad", 2.0, "rad"),
        ("40", 40.0, ""),
        ("-3", -3.0, ""),
        ("1.5", 1.5, ""),
    ],
)
def test_a_constant_is_a_quantity(content: str, value: float, unit: str) -> None:
    found = _cell(content).value
    assert found.si_value == pytest.approx(value, rel=1e-12)
    assert found.si_unit == unit


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("=width + 1 mm", "has the formula =width"),
        ("=A1", "has the formula =A1"),
        ("=width", "has the formula =width"),
        ("=1 / 2 in", "has the formula"),  # to FreeCAD, 1 / (2 in)
        ("=2 (mm ^ 2)", "has the formula"),
        ("=1 kg", "holds 1 kg; only lengths, angles and numbers"),
        ("'-1 mm", "holds the text '-1 mm', not a number"),
        ("", "holds nothing"),
    ],
)
def test_what_is_not_a_constant_is_refused(content: str, message: str) -> None:
    with pytest.raises(FreeCadError, match=r"has the formula|holds") as caught:
        _ = _cell(content).value
    assert message in str(caught.value)


def test_a_value_is_written_as_a_formula_in_the_units_of_freecad() -> None:
    """FreeCAD takes ``-1 mm`` for a text, and ``=-1 mm`` for a length."""
    assert content_of(Quantity.parse("-1 mm")) == "=-1 mm"
    assert content_of(Quantity.parse("0.0021 m")) == "=2.1 mm"
    assert content_of(Quantity.parse("30 deg")) == "=30 deg"
    assert content_of(Quantity.parse("4")) == "=4"


def test_a_value_is_read_back_with_its_kind_of_unit() -> None:
    value = Quantity.parse("4 mm")
    assert is_read_back(value, 4.0, "Length")
    assert not is_read_back(value, 4.0, "")
    assert not is_read_back(value, 4.0, "Angle")
    assert not is_read_back(value, 3.0, "Length")
    assert not is_read_back(value, "4 mm", "text")


def test_an_alias_of_two_sheets_needs_the_label() -> None:
    document = read_document(CELLS)
    assert document.cell("double").address == "A2"
    assert document.cell("Extra.size").content == "=5 mm"
    with pytest.raises(FreeCadError, match=r"2 cells .* \(Sizes\.size, Extra\.size\); write one"):
        document.cell("size")
    with pytest.raises(FreeCadError, match=r"no cell has the alias Extra\.turn; aliases of the f"):
        document.cell("Extra.turn")


def test_the_position_of_a_container_depends_on_a_sheet() -> None:
    document = read_document(CELLS)
    assert document.is_driven_by("Block", "Sizes")
    assert document.is_driven_by("Inner", "Sizes")  # only its container does
    assert not document.is_driven_by("Block", "Extra")


# -------------------------------------------------------------------------- the model file
def _model(cells: Any, document: Path = PART, **more: Any) -> str:
    part = document == PART
    source: dict[str, Any] = {"freecad": str(document), "cells": cells}
    source["regions"] = {"plate": "Plate" if part else "Block"}
    place = {"plane": {"x": "0 mm"}}
    source["boundaries"] = {
        "heated": "Heated" if part else place,
        "hole": "Hole" if part else {"plane": {"z": "0 mm"}},
    }
    heat = [
        {"type": "temperature", "boundaries": ["heated"], "temperature": "400 K"},
        {"type": "temperature", "boundaries": ["hole"], "temperature": "300 K"},
    ]
    conductivity = {"thermal_conductivity": "16 W/(m*K)"}
    model = {
        "schema_version": 1,
        "name": "part",
        "geometry": {
            "space": "3d",
            "regions": ["plate"],
            "boundaries": ["heated", "hole"],
            "source": source,
        },
        "materials": {"steel": {"regions": ["plate"], "properties": conductivity}},
        "physics": {"heat": {"type": "heat_transfer", "boundary_conditions": heat}},
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
        **more,
    }
    return json.dumps(model)


@pytest.mark.parametrize(
    ("cells", "document", "message"),
    [
        ({"radius": "3 mm"}, PART, "no cell has the alias radius; aliases of the file: Dim"),
        ({"width": "3"}, PART, "holds a length (40 mm), and the model gives a number"),
        ({"width": "3 K"}, PART, "holds a length (40 mm), and the model gives 3 K"),
        ({"width": "3 mn"}, PART, "unknown unit"),
        ({"size": "3 mm"}, CELLS, "2 cells have the alias size"),
        ({"Sizes.turn": "3 mm"}, CELLS, "holds an angle (30 deg), and the model gives a length"),
        ({"double": "3 mm"}, CELLS, "(A2) has the formula =size * 2, which setting the cell"),
        ({"note": "3 mm"}, CELLS, "holds the text 'a text'"),
        ({"spare": "3 mm"}, CELLS, "no solid of the model depends on the Spreadsheet Extra"),
    ],
)
def test_validate_checks_the_cells(cells: Any, document: Path, message: str) -> None:
    report = validate_text(_model(cells, document))
    [problem] = report.problems
    assert problem.location == ("geometry", "source", "cells", *cells)
    assert problem.line is not None
    assert message in problem.message


def test_a_cell_is_set_once() -> None:
    report = validate_text(_model({"width": "3 mm", "Dimensions.width": "3 mm"}))
    [problem] = report.problems
    assert problem.message == "width and Dimensions.width are the same cell"


def test_validate_says_when_freecad_is_needed() -> None:
    def notes(cells: Any, **more: Any) -> list[str]:
        report = validate_text(_model(cells, **more))
        assert report.ok, [str(p) for p in report.problems]
        assert all(n.location == ("geometry", "source", "cells") for n in report.notes)
        return [note.message for note in report.notes]

    assert notes({}) == notes({"width": "0.04 m"}) == []
    assert notes({"width": "41 mm"}) == [
        "the run needs FreeCAD, to recompute part.FCStd with other values in its cells"
    ]
    parameters = {"w": "40 mm", "k": "1 W/(m*K)"}
    swept = {"parameters": parameters, "sweep": {"parameters": {"w": ["40 mm", "41 mm"]}}}
    [note] = notes({"width": "$w"}, **swept)
    assert note.startswith("the sweep needs FreeCAD")
    swept["sweep"] = {"parameters": {"k": ["1 W/(m*K)", "2 W/(m*K)"]}}
    assert notes({"width": "$w"}, **swept) == []


def test_a_document_that_refers_to_another_file_is_not_given_to_freecad() -> None:
    document = read_document(DATA / "broken.FCStd")
    with pytest.raises(FreeCadError, match=r"refers to another file \(other\.FCStd\)"):
        document.check_alone()
    read_document(PART).check_alone()


# ------------------------------------------------------------------------- the process
Calls = Callable[[], list[dict[str, Any]]]


@pytest.fixture
def fake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Calls:
    """Put the stand-in for FreeCAD in its place; return a reader of the calls it got."""
    if os.name == "nt":
        command = tmp_path / "freecadcmd.cmd"
        command.write_text(f'@"{sys.executable}" "{FAKE}" %*\n', encoding="utf-8")
    else:
        command = tmp_path / "freecadcmd"
        command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n', encoding="utf-8")
        command.chmod(0o755)
    log = tmp_path / "calls.jsonl"
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setenv(runner.EXECUTABLE_VARIABLE, str(command))
    monkeypatch.setenv(runner.CACHE_VARIABLE, str(cache))
    monkeypatch.setenv("FAKE_FREECAD_LOG", str(log))
    monkeypatch.setenv("PYTHONPATH", "ours")
    monkeypatch.setenv("PMI_RANK", "0")

    def calls() -> list[dict[str, Any]]:
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]

    return calls


def _file(cells: Any) -> FreeCadFile:
    report = validate_text(_model(cells))
    assert report.model is not None
    assert report.document is not None
    source = report.document.geometry.source
    assert source is not None
    return parse_freecad_source(report.model, source, DATA)


def test_equal_values_do_not_call_freecad(fake: Calls) -> None:
    for cells in ({}, {"width": "40 mm"}, {"width": "0.04 m", "hole_radius": "0.3 cm"}):
        file = _file(cells)
        assert recomputed(file) is file
    assert fake() == []


def test_a_copy_is_recomputed_once_for_equal_values(fake: Calls) -> None:
    before = PART.read_bytes()
    first = recomputed(_file({"width": "50 mm", "hole_radius": "3 mm"}))
    assert first.program == "9.8.7"
    assert first.document.cell("width").content == "=50 mm"
    assert first.document.path.name == "part.FCStd"
    again = recomputed(_file({"width": "0.05 m"}))
    assert again.document.path == first.document.path
    [call] = fake()  # and only the cell that changes is set
    assert call["cells"] == [{"sheet": "Dimensions", "address": "B1", "content": "=50 mm"}]
    recomputed(_file({"width": "51 mm"}))
    assert len(fake()) == 2
    assert PART.read_bytes() == before


def test_freecad_gets_a_folder_of_its_own_and_not_our_python(fake: Calls) -> None:
    recomputed(_file({"width": "50 mm"}))
    [call] = fake()
    assert call["PYTHONPATH"] is None
    assert call["PMI_RANK"] is None
    assert call["TMPDIR"] == call["folder"]
    assert not Path(call["folder"]).exists()


@pytest.mark.parametrize(
    ("mode", "where", "message"),
    [
        ("exception", ("cells",), "FreeCAD ended without a result"),
        ("error", ("cells",), "could not recompute the document: RuntimeError: no"),
        ("nothing saved", ("cells",), "did not save the recomputed document"),
        ("text", ("cells",), "width = 50 mm was asked for, and the cell has '-1 mm' (text)"),
        ("other value", ("cells",), "width = 50 mm was asked for, and the cell has 7.0"),
        ("invalid", ("regions", "plate"), "with width = 50 mm: part.FCStd: Drill, which Plate"),
        ("lost", ("boundaries", "hole"), "with width = 50 mm: part.FCStd: the binder Hole must"),
        ("add-on", ("cells",), "Plate could not be recomputed: FreeCAD did not load the add-on"),
    ],
)
def test_the_silent_failures_of_freecad_are_errors(
    fake: Calls, monkeypatch: pytest.MonkeyPatch, mode: str, where: tuple[str, ...], message: str
) -> None:
    monkeypatch.setenv("FAKE_FREECAD", mode)
    with pytest.raises(SimulationError) as caught:
        recomputed(_file({"width": "50 mm"}))
    assert message in str(caught.value)
    assert caught.value.location == ("geometry", "source", *where)
    assert len(fake()) == 1
    if mode == "exception":
        assert "FreeCAD says something" in str(caught.value)


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        handle = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        ended = ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0
        ctypes.windll.kernel32.CloseHandle(handle)
        return not ended
    state = Path(f"/proc/{pid}/stat")  # an orphan that ended may wait for its new parent
    if Path("/proc").is_dir():
        return state.exists() and state.read_text().rpartition(")")[2].split()[0] != "Z"
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_process_that_does_not_end_is_stopped_with_its_children(
    fake: Calls, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("FAKE_FREECAD", "hang")
    monkeypatch.setenv(runner.TIMEOUT_VARIABLE, "3")
    monkeypatch.setattr(runner, "_GRACE_S", 0)
    with pytest.raises(SimulationError, match="FreeCAD did not finish in 3 s; OMPHYS_FREECAD_TI"):
        recomputed(_file({"width": "50 mm"}))
    child = int((tmp_path / "child.pid").read_text())
    limit = time.monotonic() + 5
    while _alive(child) and time.monotonic() < limit:
        time.sleep(0.05)
    assert not _alive(child)
    assert len(fake()) == 1


@pytest.mark.parametrize("text", ["soon", "-1", "nan"])
def test_the_limit_is_a_time(fake: Calls, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setenv(runner.TIMEOUT_VARIABLE, text)
    with pytest.raises(SimulationError, match="must be a time in seconds"):
        recomputed(_file({"width": "50 mm"}))
    assert fake() == []


# ----------------------------------------------------------------------- the executable
def test_the_executable_is_given_found_in_path_or_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("PROGRAMFILES", "LOCALAPPDATA"):
        monkeypatch.setenv(name, str(tmp_path / "none"))
    monkeypatch.setattr("platform.release", lambda: "6.0")  # not WSL
    monkeypatch.setenv("PATH", os.pathsep.join([str(tmp_path / "bin"), "."]))
    monkeypatch.delenv(runner.EXECUTABLE_VARIABLE, raising=False)
    monkeypatch.chdir(tmp_path)
    name = "freecadcmd.exe" if os.name == "nt" else "freecadcmd"
    (tmp_path / name).write_bytes(b"")  # in the current folder: not taken
    with pytest.raises(FreeCadError, match="FreeCAD was not found; install it, or give"):
        runner.find_freecad()
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / name).write_bytes(b"")
    assert runner.find_freecad() == tmp_path / "bin" / name
    monkeypatch.setenv(runner.EXECUTABLE_VARIABLE, str(tmp_path / name))
    assert runner.find_freecad() == tmp_path / name
    for wrong in (name, str(tmp_path / "nowhere")):
        monkeypatch.setenv(runner.EXECUTABLE_VARIABLE, wrong)
        with pytest.raises(FreeCadError, match="is not the full path of a file"):
            runner.find_freecad()


@pytest.mark.skipif(os.name != "nt", reason="the folders of Windows")
def test_the_newest_installation_of_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for version in ("1.1", "1.10", "0.21"):
        folder = tmp_path / f"FreeCAD {version}" / "bin"
        folder.mkdir(parents=True)
        (folder / "freecadcmd.exe").write_bytes(b"")
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv(runner.EXECUTABLE_VARIABLE, raising=False)
    assert runner.find_freecad() == tmp_path / "FreeCAD 1.10" / "bin" / "freecadcmd.exe"

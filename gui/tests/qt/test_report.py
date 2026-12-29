"""The report of a run in one click: written for real, and the button and row that do it."""

from __future__ import annotations

import base64
import io
import json
import re
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from PIL import Image
from PySide6.QtWidgets import QFileDialog
from pytestqt.qtbot import QtBot

from omphys_gui.model import graphics, language
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.report import ReportJob, ReportOutcome, write_report
from omphys_gui.qt import report as report_module
from omphys_gui.qt.report import ReportMaker
from omphys_gui.view3d.results_widget import ResultsView

from .test_video import draws, needs_opengl  # noqa: F401 (the mark asks for draws)

DATA = Path(__file__).resolve().parents[1] / "data"
PICTURE = re.compile(r'<img src="data:image/png;base64,([^"]+)" alt="([^"]*)"')

VIEWS = """
views:
  "Hot <corner> & more": {type: picture, field: temperature, cut: {type: clip, normal: y}}
  Gone: {type: picture, field: pressure, physics: flow}
  Along: {type: line, field: temperature, along: x, as_table: true}
  Broken: {type: picture, field: temperature, cut: {type: clip, position: middle}}
  Numbers: {type: table, table: boundary_quantities}
"""


@pytest.fixture
def model(examples: Path, tmp_path: Path) -> tuple[Path, str]:
    """Return results that keep their model, in a folder named after someone, and the model."""
    from omphys.application.use_cases.run_model import model_content, model_fingerprint
    from omphys.interfaces.api import validate_text

    text = (examples / "thermal" / "heated_plate" / "model.yaml").read_text(encoding="utf-8")
    folder = tmp_path / "ana souza" / "results"
    shutil.copytree(DATA / "heated_plate", folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    data = validate_text(text, folder).data
    manifest["model"] |= {"content": model_content(data), "sha256": model_fingerprint(data)}
    manifest["model"]["file"] = str(folder.parent / "model.yaml")
    manifest["engine"]["notes"] = [f"read {folder.parent / 'mesh.msh'}"]
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return folder, text


def _write(folder: Path, text: str, target: Path, **more: Any) -> str:
    job = ReportJob(str(folder), str(target), text, str(folder.parent), **more)
    phases: list[str] = []
    outcome = write_report(job, lambda phase, *_: phases.append(phase))
    assert outcome.ok, outcome.problem
    assert list(dict.fromkeys(phases)) == ["model", "geometry", "views", "writing"]
    return target.read_text(encoding="utf-8")


def _section(page: str, title: str) -> str:
    """Return what is under a heading, up to the next one."""
    start = page.index(f">{title}</h")
    return page[start:].split("<h", 2)[1] if "<h" in page[start:] else page[start:]


@needs_opengl
def test_the_report_has_the_model_the_saved_views_and_the_numbers(
    model: tuple[Path, str], tmp_path: Path
) -> None:
    folder, text = model
    page = _write(folder, text + VIEWS, tmp_path / "r.html")
    heads = re.findall(r"<h3>(.*?)</h3>", page)
    names = ["Hot &lt;corner&gt; &amp; more", "Gone", "Along", "Broken", "Numbers"]
    start = heads.index(names[0])
    assert heads[start : start + 5] == names  # in their order
    pictures = {alt: data for data, alt in PICTURE.findall(page)}
    assert {"Hot &lt;corner&gt; &amp; more", "Along"} <= pictures.keys()
    assert "Gone" not in pictures and "Broken" not in pictures
    assert "Not shown. These results do not have pressure (flow)." in page
    assert "Not shown. This view cannot be read." in page
    for data in pictures.values():
        with Image.open(io.BytesIO(base64.b64decode(data))) as picture:
            pixels = np.asarray(picture.convert("RGB"))
        assert (pixels[2, 2] == 255).all()  # on white
        assert len(np.unique(pixels.reshape(-1, 3), axis=0)) > 20
    for words in ("Heat transfer", "Thermal conductivity", "308 cells", "Fingerprint"):
        assert words in page
    assert "changed after this run" not in page


@needs_opengl
def test_the_report_does_not_tell_who_and_where(model: tuple[Path, str], tmp_path: Path) -> None:
    folder, text = model
    page = PICTURE.sub("", _write(folder, text + VIEWS, tmp_path / "r.html"))
    assert "read mesh.msh" in page
    for told in ("ana souza", str(Path.home()), Path.home().name, "/tmp", "Linux", "microsoft"):
        assert told not in page, told
    assert not re.search(r"https?://|file:|<script|<link", page)


FOLDERS = {
    "windows": "F:\\Meus Clientes\\Cliente Secreto\\Ana Conceição",
    "slashes": "C:/Users/Fulano da Silva/Cliente Secreto",
    "share": "\\\\servidor\\Cliente Secreto\\Ana Conceição",
    "engine": "/mnt/c/Users/Fulano da Silva/Cliente Secreto",
    "home": "/home/fulano/Cliente Secreto/Ana Conceição",
}
SECRETS = re.compile(
    r"clientes?\b|secreto|\bana\b|concei|fulano|silva|servidor|users|/mnt|/home|[A-Z]:[\\\\/]",
    re.IGNORECASE,
)


def _with_paths(manifest: dict[str, Any], folder: str) -> None:
    """Put a folder in every place of a manifest that may hold a path."""
    sep = "/" if "/" in folder else "\\"
    file = f"{folder}{sep}peça um.step"
    told = [
        f"read {file} now",
        f"read '{file}' now",
        f"read {file!r}",
        f"cannot write in {folder}",
        f"cannot write in '{folder}': full",
        f"{sep.join(folder.split(sep)[:3])}",
        f"Cliente Secreto{sep}partes",
    ]
    manifest["model"]["file"] = f"{folder}{sep}model.yaml"
    manifest["files"] = [file, *manifest.get("files", ())]
    engine = manifest["engine"]
    engine["notes"] = told
    engine["adaptive"] = {"target_reached": False, "warning": f"stopped: {told[0]}"}
    manifest["library_materials"] = {"plate": {"library": file, "sha256": "0"}}
    manifest["warnings"] = [
        {"physics": "heat", "field": "temperature", "material": file, "property": "density"},
        {"physics": "heat", "field": "temperature", "coupling": folder, "regions": [file]},
    ]
    content = manifest["model"]["content"]
    content["description"] = f"The part of {file}, from {folder}"
    content["geometry"]["source"] = {"file": file, "unit": "mm"}
    material = next(iter(content["materials"].values()))
    material["library"] = file
    material["references"] = {"own": {"citation": f"measured, {file}"}}
    material["properties"]["density"] = {"value": "1 kg/m^3", "reference": "own"}
    material["properties"]["specific_heat"] = {"file": file, "column": folder}
    content["parameters"] = {"from": file, "where": folder}
    physics = next(iter(content["physics"].values()))
    physics["boundary_conditions"][0]["name"] = f"read {file}"
    physics["boundary_conditions"][0]["table"] = {"file": file}
    manifest.setdefault("probes", []).append(
        {"study": "steady", "step": 1, "physics": "heat", "field": "temperature", "file": file}
        | {"probe": folder, "min": 1.0, "max": 2.0, "unit": "K"}
    )


def _all_but_pictures(page: str) -> str:
    return re.sub(r"base64,[^\"]*", "", page)


@pytest.mark.parametrize("folder", FOLDERS.values(), ids=FOLDERS)
def test_no_folder_and_no_user_is_anywhere_in_the_page(
    model: tuple[Path, str], tmp_path: Path, folder: str
) -> None:
    results, text = model
    file = results / "manifest.json"
    manifest = json.loads(file.read_text(encoding="utf-8"))
    _with_paths(manifest, folder)
    file.write_text(json.dumps(manifest), encoding="utf-8")
    page = _all_but_pictures(
        _write(results, text, tmp_path / "r.html", no_pictures=f"cannot draw in {folder}")
    )
    assert not SECRETS.findall(page)
    assert page.count("um.step") >= 6  # the files are told, so the places were read
    assert "Notes left out" in page and "not the one of the run any more" in page


@needs_opengl
def test_the_pictures_carry_no_text_of_their_own(model: tuple[Path, str], tmp_path: Path) -> None:
    folder, text = model
    page = _write(folder, text + VIEWS, tmp_path / "r.html")
    pictures = PICTURE.findall(page)
    assert len(pictures) >= 3
    for data, _ in pictures:
        with Image.open(io.BytesIO(base64.b64decode(data))) as picture:
            picture.load()
            assert set(picture.info) <= {"dpi"}, picture.info


@needs_opengl
def test_a_model_changed_after_the_run_is_told_at_the_top(
    model: tuple[Path, str], tmp_path: Path
) -> None:
    folder, text = model
    changed = text.replace("name: heated_plate", "name: heated_plate\ndescription: Another now.")
    changed = re.sub(r"^description: (?!Another).*\n", "", changed, flags=re.MULTILINE)
    page = _write(folder, changed, tmp_path / "r.html")
    assert page.index("The model was changed after this run") < page.index("<h2>")
    assert "Another now." not in page


@needs_opengl
def test_the_report_in_portuguese(model: tuple[Path, str], tmp_path: Path) -> None:
    folder, text = model
    language.use("pt_BR")
    try:
        page = _write(folder, text + VIEWS, tmp_path / "r.html")
    finally:
        language.use("en")
    assert '<html lang="pt-BR">' in page
    for words in ("O que foi modelado", "Condutividade térmica", "Não mostrada.", "23/12/2026"):
        assert words in page
    for words in ("Results", "Boundary", "Checks"):
        assert f">{words}<" not in page


def test_a_machine_that_cannot_draw_still_writes_the_rest(
    model: tuple[Path, str], tmp_path: Path
) -> None:
    folder, text = model
    page = _write(folder, text + VIEWS, tmp_path / "r.html", no_pictures="No pictures here.")
    assert "Not shown. No pictures here." in page
    assert [alt for _, alt in PICTURE.findall(page)] == ["Along"]  # a plot needs no OpenGL
    assert "Heat transfer" in page


@needs_opengl
@pytest.mark.parametrize("sides", [(1.0, 20.0), (20.0, 1.0), (1.0, 1.0), (20.0, 0.0)])
def test_a_flat_geometry_fills_its_picture_and_is_never_cut(sides: tuple[float, float]) -> None:
    import pyvista as pv

    from omphys_gui.view3d.report_views import mesh_png

    width, height = sides
    mesh = (
        pv.Plane(center=(3, 4, 0), i_size=width, j_size=height)
        if height
        else pv.Line((0, 0, 0), (width, 0, 0))
    )
    with Image.open(io.BytesIO(mesh_png(mesh))) as picture:
        pixels = np.asarray(picture.convert("RGB")).astype(int)
    up, across = pixels.shape[:2]
    pixels[int(0.7 * up) :, : int(0.22 * across)] = 255  # the axes
    rows, columns = np.nonzero((pixels < 250).any(axis=2))
    assert rows.min() > 0.02 * up and rows.max() < 0.98 * up
    assert columns.min() > 0.02 * across and columns.max() < 0.98 * across
    assert max(np.ptp(rows) / up, np.ptp(columns) / across) > 0.7


# ---------------------------------------------------------------------- the window
@pytest.fixture
def maker(qtbot: QtBot, model: tuple[Path, str], tmp_path: Path) -> ReportMaker:
    folder, text = model
    view = ResultsView(render=False)
    qtbot.addWidget(view)
    path = folder.parent / "model.yaml"
    path.write_text(text, encoding="utf-8")
    opened: list[Path] = []
    logged: list[str] = []
    made = ReportMaker(
        view, lambda: ModelDocument.open(path), lambda p: not opened.append(p), logged.append
    )
    made.opened, made.logged = opened, logged  # type: ignore[attr-defined]
    assert not view.report_button.isEnabled()  # nothing to report yet
    view.open(folder)
    return made


def test_the_button_asks_where_writes_and_opens(
    qtbot: QtBot, maker: ReportMaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = maker.view
    asked: list[str] = []

    def ask(_parent: object, _title: str, name: str, _kinds: str) -> tuple[str, str]:
        asked.append(name)
        return name.removesuffix(".html"), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", ask)
    view.report_button.click()
    assert view.report_row.busy and not view.report_button.isEnabled()
    qtbot.waitUntil(lambda: not view.report_row.busy, timeout=180_000)
    target = Path(asked[0])
    assert target.name == "heated_plate_report.html" and target.parent.name == "ana souza"
    assert target.is_file(), view.report_row.label.text()
    assert maker.opened == [target]  # type: ignore[attr-defined]
    assert "Save view" in view.report_row.label.text()  # how to choose the pictures
    assert view.report_button.isEnabled()


def test_results_never_drawn_on_a_machine_that_cannot_draw_still_give_a_report(
    qtbot: QtBot, maker: ReportMaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window has not asked for the OpenGL check yet: it does not know that it cannot."""
    monkeypatch.setenv("OMPHYS_GUI_3D", "off")
    monkeypatch.setattr(graphics, "_STARTED", None)
    assert maker.view.canvas.graphics is None
    target = tmp_path / "r.html"
    monkeypatch.setattr(maker, "ask_target", lambda: target)
    maker.view.report_button.click()
    row = maker.view.report_row
    qtbot.waitUntil(lambda: not row.busy, timeout=180_000)
    page = target.read_text(encoding="utf-8")
    assert "Not shown. The computer that wrote this report cannot draw pictures" in page
    assert "Heat transfer" in page and "Boundary quantities" in page
    assert "could not draw" in row.label.text() and maker.opened == [target]  # type: ignore[attr-defined]
    (line,) = maker.logged  # type: ignore[attr-defined]
    assert line.startswith("Report: the pictures could not be drawn: ") and line not in page


def test_nothing_is_written_when_no_file_is_chosen(
    maker: ReportMaker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: ("", ""))
    maker.view.report_button.click()
    assert not maker.view.report_row.busy and maker.view.report_row.isHidden()


def test_a_report_that_is_cancelled_leaves_nothing_and_opens_nothing(
    qtbot: QtBot, maker: ReportMaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "r.html"
    monkeypatch.setattr(maker, "ask_target", lambda: target)
    row = maker.view.report_row
    maker.view.report_button.click()
    row.button.click()
    qtbot.waitUntil(lambda: not row.busy, timeout=60_000)
    assert "nothing was written" in row.label.text()
    assert not target.exists() and maker.opened == []  # type: ignore[attr-defined]


def test_a_report_that_fails_says_why(
    qtbot: QtBot, maker: ReportMaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "r.html"
    monkeypatch.setattr(maker, "ask_target", lambda: target)
    monkeypatch.setattr(
        report_module, "write_report", lambda *_: ReportOutcome(target, problem="no luck")
    )
    maker.view.report_button.click()
    qtbot.waitUntil(lambda: not maker.view.report_row.busy, timeout=10_000)
    assert "Not saved: no luck" in maker.view.report_row.label.text()
    assert maker.opened == []  # type: ignore[attr-defined]


def test_a_report_that_no_program_opens_says_where_it_is(
    qtbot: QtBot, maker: ReportMaker, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "r.html"
    maker.open_file = lambda _path: False
    monkeypatch.setattr(maker, "ask_target", lambda: target)
    monkeypatch.setattr(report_module, "write_report", lambda *_: ReportOutcome(target))
    maker.view.report_button.click()
    qtbot.waitUntil(lambda: not maker.view.report_row.busy, timeout=10_000)
    assert "No program opened it" in maker.view.report_row.label.text()

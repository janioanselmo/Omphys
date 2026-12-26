"""Do the steps of the tutorial *First model in the interface* and save its pictures.

Run from the repository root, on a computer with OpenGL and an engine::

    uv run python docs/tutorials/first_model_in_the_gui.py [--distribution Ubuntu-26.04]

Without options the engine is the one of the engine file (``Run > Engine settings``); with
``--distribution``, the ``omphys`` micromamba environment of that WSL distribution. The steps
use the same widgets as the reader; each is checked, so a change of the interface that breaks
the tutorial stops here. The window is not shown on the screen.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QApplication

from omphys_gui.model.builder import SHAPES
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.forms import FieldEditor
from omphys_gui.qt.main_window import MainWindow

HERE = Path(__file__).resolve().parent
IMAGES = HERE / "images"
PAGE = HERE / "first-model-in-the-gui.md"
SIZE = (1280, 800)


def rest_of_the_model() -> str:
    """Return the YAML that the reader copies from the page (the block after the marker)."""
    text = PAGE.read_text(encoding="utf-8")
    block = text.split("% the rest of the model\n", 1)[1]
    return block.split("```yaml\n", 1)[1].split("```", 1)[0]


def wait(condition: Callable[[], bool], what: str, seconds: float = 120.0) -> None:
    """Run the window's events until ``condition``."""
    end = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > end:
            sys.exit(f"timeout: {what}")
        QApplication.processEvents()
        time.sleep(0.01)


def settle(seconds: float = 0.6) -> None:
    """Let the delayed updates (text, check, drawing) happen."""
    end = time.monotonic() + seconds
    wait(lambda: time.monotonic() > end, "settle")


def save(window: MainWindow, name: str) -> None:
    """Save the window as a picture, with the 3D scene that Qt cannot grab drawn in its place."""
    settle()
    picture = window.grab()
    ratio = picture.devicePixelRatio()
    plotters: list[Any] = [window.view.plotter, window.results_view.canvas.plotter]
    for plotter in plotters:
        if plotter is None or not plotter.isVisible():
            continue
        scene = plotter.screenshot(return_img=True)[..., :3].copy()
        height, width = scene.shape[:2]
        image = QImage(scene.data, width, height, 3 * width, QImage.Format.Format_RGB888)
        place = plotter.mapTo(window, QPoint(0, 0))
        painter = QPainter(picture)
        painter.drawImage(place, image.scaled(plotter.size() * ratio))
        painter.end()
    IMAGES.mkdir(exist_ok=True)
    picture.toImage().scaledToWidth(SIZE[0], Qt.TransformationMode.SmoothTransformation).save(
        str(IMAGES / f"{name}.png")
    )
    print(f"{name}.png")


def write(window: MainWindow, path: tuple[str | int, ...], text: str) -> None:
    """Type a value into a field of the form."""
    assert window.form is not None
    editor = window.form.editor(path)
    assert isinstance(editor, FieldEditor), path
    editor.line.setText(text)  # type: ignore[attr-defined]
    editor.line.editingFinished.emit()  # type: ignore[attr-defined]


def preview(window: MainWindow) -> Any:
    """Update the 3D view and return what it shows."""
    before = window.last_preview
    window.update_preview()
    wait(lambda: window.last_preview is not before, "preview")
    assert window.last_preview is not None
    shown = window.last_preview.preview
    assert shown is not None, window.last_preview.problems
    return shown


def click_face(window: MainWindow, side: str, name: str) -> None:
    """Click the face of the box at ``xmin`` or ``xmax`` and give it a name."""
    shown = window.view.preview
    assert shown is not None
    centre = {
        number: sum(shown.points[point][0] for point in cell) / len(cell)
        for number, cell in enumerate(shown.cells)
        if shown.cell_dimension[number] == shown.dimension - 1
    }
    cell = (min if side == "xmin" else max)(centre, key=centre.__getitem__)
    window.ask_boundary_name = lambda _default, _proposal: name  # type: ignore[method-assign]
    window.view.pick_cell(cell)
    settle()


def main() -> None:
    """Do the steps."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--distribution", help="WSL distribution with the omphys environment")
    chosen = parser.parse_args().distribution
    settings = (
        EngineSettings(use_engine_file=False, mode="wsl", wsl_distribution=chosen)
        if chosen
        else EngineSettings()
    )
    application = QApplication([])
    application.setStyle("Fusion")
    folder = Path(tempfile.mkdtemp(prefix="omphys-tutorial-"))
    window = MainWindow(engine_settings=settings)
    window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
    window.confirm_discard = lambda: True  # type: ignore[method-assign]
    window.report_error = lambda message: sys.exit(f"the window says: {message}")  # type: ignore[method-assign]
    window.auto_preview = False
    window.resize(*SIZE)
    window.show()
    try:
        steps(window, folder / "steel_wall.yaml")
    finally:
        window.close()
        shutil.rmtree(folder, ignore_errors=True)


def steps(window: MainWindow, path: Path) -> None:
    """Follow the page, section by section."""
    wait(lambda: window.schema_index is not None, "forms")
    # 1. The box
    window.new_model()
    window.select_path(())
    write(window, ("name",), "steel_wall")
    window.select_path(("geometry",))
    write(window, ("geometry", "regions"), "wall")
    assert window.add_shape("box")
    write(window, (*SHAPES, "box", "size"), "10 cm, 20 cm, 20 cm")
    preview(window)
    # 2. The names of the faces
    click_face(window, "xmin", "hot_face")
    preview(window)
    click_face(window, "xmax", "cooled_face")
    preview(window)
    window.view.color_box.setCurrentIndex(window.view.color_box.findData("boundaries"))
    window.select_path(("geometry", "source", "boundaries", "cooled_face"))
    save(window, "gui-geometry")
    # 3. The rest of the model
    text = window.document.text
    window.yaml_editor.setPlainText(text[: text.index("mesh:")] + rest_of_the_model())
    settle()
    wait(lambda: window.last_result is not None and window.last_result.ok, "a valid model", 30.0)
    assert window.save_as(path)
    condition = ("physics", "heat", "boundary_conditions", 1)
    window.select_path(condition)
    preview(window)
    save(window, "gui-form")
    # 4. A mistake
    good = window.document.text
    window.yaml_editor.setPlainText(good.replace("50 W/(m^2*K)", "50 W/m^2"))
    settle()
    wait(lambda: bool(window.findings), "the problem")
    window.select_path(condition)
    save(window, "gui-problem")
    window.yaml_editor.setPlainText(good)
    settle()
    wait(lambda: window.last_result is not None and window.last_result.ok, "a valid model")
    # 5. The run and its results
    assert window.run_model()
    wait(lambda: not window.running, "the run", 600.0)
    settle()
    outcome = window.last_outcome
    results = window.results_view
    if outcome is None or not outcome.ok or not outcome.manifest or results.field is None:
        sys.exit(window.log.toPlainText())
    (field,) = json.loads(results.results.folder.joinpath("manifest.json").read_text("utf-8"))[
        "fields"
    ]
    flux = (200 - 20) / (0.1 / 14.9 + 1 / 50)
    cooled = 20 + flux / 50 + 273.15
    print(f"cooled face: {field['min']:.4f} K, by hand {cooled:.4f} K")
    assert abs(field["min"] - cooled) < 1e-3
    wait(lambda: results.canvas.plotter is not None and not results.busy, "the picture")
    results.canvas.plotter.reset_camera()
    save(window, "gui-results")
    # 6. The line
    results.pages.setCurrentWidget(results.line_page)
    lines = results.line_page.line_box
    lines.setCurrentIndex(lines.findText("Along x, through the middle"))
    settle(5.0)
    save(window, "gui-line")


if __name__ == "__main__":
    main()

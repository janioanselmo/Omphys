"""Do the steps of the tutorial *First model in the interface* and save its pictures.

Run from the repository root, on a computer with OpenGL and an engine::

    uv run python docs/tutorials/first_model_in_the_gui.py [--distribution Ubuntu-26.04]

Without options the engine is the one of the engine file (``Run > Engine settings``); with
``--distribution``, the ``omphys`` micromamba environment of that WSL distribution. The steps
use the same widgets as the reader; each is checked, so a change of the interface that breaks
the tutorial stops here. The window is not shown on the screen. With ``QT_QPA_PLATFORM=offscreen``
Qt does not touch the screen at all; on Windows its letters are then a little different.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFont, QFontDatabase, QImage, QPainter
from PySide6.QtWidgets import QApplication, QMenu

from omphys_gui.model.builder import SHAPES
from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.forms import FieldEditor, QuantityEditor
from omphys_gui.qt.main_window import MainWindow

HERE = Path(__file__).resolve().parent
IMAGES = HERE / "images"
PAGE = HERE / "first-model-in-the-gui.md"
SIZE = (1280, 800)


def rest_of_the_model() -> str:
    """Return the YAML that the page says the reader has (the block after the marker)."""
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


def picture_of(plotter: Any) -> Any:
    """Return the colours of the 3D scene; offscreen, Qt has no window for VTK to draw in."""
    if QApplication.platformName() != "offscreen":
        return plotter.screenshot(return_img=True)[..., :3].copy()
    from pyvista import wrap
    from vtkmodules.vtkRenderingCore import vtkRenderWindow, vtkWindowToImageFilter

    own, other = plotter.render_window, vtkRenderWindow()
    own.SetSize(plotter.width(), plotter.height())
    other.SetOffScreenRendering(1)
    other.SetNumberOfLayers(own.GetNumberOfLayers())
    other.SetSize(plotter.width(), plotter.height())
    renderers = list(own.GetRenderers())
    for renderer in renderers:
        own.RemoveRenderer(renderer)
        other.AddRenderer(renderer)
    other.Render()  # the scene fits the size at the start of a drawing: it shows in the next
    grab = vtkWindowToImageFilter()
    grab.SetInput(other)
    grab.ReadFrontBufferOff()
    grab.Update()
    image = wrap(grab.GetOutput())
    width, height, _ = image.dimensions
    for renderer in renderers:
        other.RemoveRenderer(renderer)
        own.AddRenderer(renderer)
    return image.active_scalars.reshape(height, width, -1)[::-1, :, :3].copy()


class _Screen:
    """A desktop's screen: the one of the offscreen platform is smaller than the window."""

    def availableGeometry(self) -> QRect:  # noqa: N802 (Qt's name)
        return QRect(0, 0, 1920, 1040)


def like_a_desktop() -> None:
    """Give the offscreen platform a screen and letters."""
    if sys.platform == "win32":
        QApplication.setFont(QFont("Segoe UI", 9))
        fixed = QFont("Consolas", 9)
        QFontDatabase.systemFont = staticmethod(lambda _kind: QFont(fixed))  # type: ignore[method-assign,assignment]
    MainWindow.screen = lambda _self: _Screen()  # type: ignore[method-assign,assignment,return-value]


def save(window: MainWindow, name: str) -> None:
    """Save the window as a picture, with the 3D scene that Qt cannot grab drawn in its place."""
    settle()
    picture = window.grab()
    ratio = picture.devicePixelRatio()
    plotters: list[Any] = [window.view.plotter, window.results_view.canvas.plotter]
    for plotter in plotters:
        if plotter is None or not plotter.isVisible():
            continue
        scene = picture_of(plotter)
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


def quantity(window: MainWindow, path: tuple[str | int, ...], number: str, unit: str) -> None:
    """Type a number and choose its unit in a field of the form."""
    assert window.form is not None
    editor = window.form.editor(path)
    assert isinstance(editor, QuantityEditor), path
    editor.unit.setCurrentText(unit)
    editor.number.setText(number)
    editor.number.editingFinished.emit()


def add(window: MainWindow, kind: str, text: str) -> tuple[str | int, ...]:
    """Choose an entry of *Edit > Add*, as in the buttons of the step; return its place."""
    menu = window.model_menu
    menu.aboutToShow.emit()
    inner = next(a.menu() for a in menu.actions() if a.text().replace("&", "") == kind)
    assert isinstance(inner, QMenu)
    inner.aboutToShow.emit()
    next(a for a in inner.actions() if a.text().replace("&", "") == text).trigger()
    settle(0.1)
    assert window.selected_path is not None
    return window.selected_path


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
    if sys.platform == "win32":  # where the offscreen platform looks for letters
        os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ["SYSTEMROOT"], "Fonts")))
    application = QApplication([])
    application.setStyle("Fusion")
    if application.platformName() == "offscreen":
        like_a_desktop()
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
    window.show_start()
    save(window, "gui-start")
    window.start_page.cards["3d"].click()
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
    window.select_path(("mesh",))
    write(window, ("mesh", "max_size"), "2 cm")
    add(window, "Material", "With its own properties")
    window.ask_new_name = lambda _old: "steel"  # type: ignore[method-assign]
    window.model_panel.rename_button.click()
    material = window.selected_path
    assert material == ("materials", "steel")
    add(window, "Physics", "Heat transfer")
    condition = add(window, "Boundary condition of Heat transfer", "Temperature")
    write(window, (*condition, "boundaries"), "hot_face")
    quantity(window, (*condition, "temperature"), "200", "degC")
    condition = add(window, "Boundary condition of Heat transfer", "Convection")
    write(window, (*condition, "boundaries"), "cooled_face")
    quantity(window, (*condition, "heat_transfer_coefficient"), "50", "W/(m^2*K)")
    quantity(window, (*condition, "external_temperature"), "20", "degC")
    add(window, "Study", "Stationary")
    window.select_path(material)
    properties = (*material, "properties")
    quantity(window, (*properties, "thermal_conductivity"), "14.9", "W/(m*K)")
    made = window.document.text
    expected = text[: text.index("mesh:")] + rest_of_the_model()
    # The blank line after ``mesh`` goes with the level that the size took the place of.
    assert made.split() == expected.split(), made
    wait(lambda: window.last_result is not None and window.last_result.ok, "a valid model", 30.0)
    assert window.save_as(path)
    window.select_path(condition)
    preview(window)
    save(window, "gui-form")
    # 4. A mistake
    window.yaml_editor.setPlainText(made.replace("50 W/(m^2*K)", "50 W/m^2"))
    settle()
    wait(lambda: bool(window.findings), "the problem")
    window.select_path(condition)
    window.footer.count_button.click()
    save(window, "gui-problem")
    window.problems_dock.hide()
    window.yaml_editor.setPlainText(made)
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
    window.log_dock.hide()  # it came with the run, and names folders of this machine
    save(window, "gui-results")
    # 6. The line
    results.pages.setCurrentWidget(results.line_page)
    lines = results.line_page.line_box
    lines.setCurrentIndex(lines.findText("Along x, through the middle"))
    settle(5.0)
    save(window, "gui-line")


if __name__ == "__main__":
    main()

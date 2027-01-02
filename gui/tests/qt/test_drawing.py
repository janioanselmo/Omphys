"""Drawing an outline on the sheet, by real events of the mouse and the keyboard (ADR 0066)."""

from __future__ import annotations

import math
from statistics import median
from typing import Any

import pytest
from PySide6.QtCore import QLocale, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QPalette, QWheelEvent
from PySide6.QtWidgets import QApplication, QLineEdit
from pytestqt.qtbot import QtBot

from omphys_gui.model import outline_edit
from omphys_gui.model.builder import REGIONS, SHAPES
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.drawing import ground_of
from omphys_gui.model.geometry import Preview, PreviewOutcome
from omphys_gui.model.steps import Step
from omphys_gui.qt.main_window import MainWindow

from .test_accessibility import nameless
from .test_view3d import needs_gmsh

KEY = Qt.Key
CM = 0.01
ELL = [(0, 0), (6, 0), (6, 1), (1, 1), (1, 4), (0, 4)]
PLATE = """\
schema_version: 2
name: plate   # mine
geometry:
  space: 2d
  regions: [plate]
  source:
    shapes:
      block: {primitive: rectangle, size: [8 cm, 4 cm]}
    regions: {plate: block}
    boundaries: {}
"""


def _empty(space: str) -> str:
    return f"schema_version: 2\nname: part   # mine\ngeometry:\n  space: {space}\n"


class Hand:
    """The mouse and the keyboard on the sheet, in cm."""

    def __init__(self, window: MainWindow, qtbot: QtBot) -> None:
        self.window, self.qtbot = window, qtbot
        self.panel, self.sheet = window.view.sheet, window.view.sheet.sheet

    def at(self, x: float, y: float) -> QPoint:
        px, py = self.sheet.paper.pixel((x * CM, y * CM))
        return QPoint(round(px), round(py))

    def move(self, x: float, y: float) -> None:
        self.qtbot.mouseMove(self.sheet, self.at(x, y))

    def click(self, x: float, y: float) -> None:
        self.move(x, y)
        self.qtbot.mouseClick(self.sheet, Qt.MouseButton.LeftButton, pos=self.at(x, y))

    def press(
        self, *keys: Qt.Key, with_: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier
    ) -> None:
        for key in keys:
            focus = QApplication.focusWidget()
            assert focus is not None
            self.qtbot.keyClick(focus, key, with_)

    def type(self, text: str) -> None:
        """Type where the keyboard is, and press Enter."""
        self.qtbot.keyClicks(QApplication.focusWidget(), text)
        self.press(KEY.Key_Return)

    @property
    def points(self) -> list[tuple[float, float]]:
        """The points put, in cm."""
        return [(round(x / CM, 9), round(y / CM, 9)) for x, y in self.panel.drawing.points]


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.resize(1300, 800)
    main.show()
    main.activateWindow()
    return main


def _draw(window: MainWindow, qtbot: QtBot, text: str) -> Hand:
    """Press *Draw* on a model."""
    window.set_document(ModelDocument(text))
    button = window.geometry_bar.buttons["draw"]
    assert button.isVisible() and button.isEnabled(), button.toolTip()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert window.view.sheet.isVisible() and not window.view.canvas.isVisible()
    return Hand(window, qtbot)


def _shape(window: MainWindow, name: str = "polygon") -> dict[str, Any]:
    return dict(window.document.value((*SHAPES, name)))


def _corners(shape: dict[str, Any]) -> list[tuple[float, float]]:
    """Return the corners as a run reads them, in cm."""
    outline = outline_edit.drawing(shape)
    assert not outline.problem, outline.problem
    return [
        (round(s.points[0][0] / CM, 9), round(s.points[0][1] / CM, 9)) for s in outline.segments
    ]


def test_an_ell_in_eight_clicks_and_a_single_undo(window: MainWindow, qtbot: QtBot) -> None:
    """*Draw*, six corners and the first one again."""
    text = _empty("2d")
    hand = _draw(window, qtbot, text)
    for x, y in ELL:
        hand.click(x + 0.1, y - 0.1)  # a hand is not exact: the grid is
    assert hand.points == ELL
    assert window.document.text == text  # nothing is written before the end
    hand.click(0.1, 0.1)
    shape = _shape(window)
    assert _corners(shape) == ELL
    assert outline_edit.drawing(shape).area == pytest.approx(9 * CM**2, rel=1e-12)
    assert window.document.value(REGIONS) == {"polygon": "polygon"}
    assert window.selected_path == (*SHAPES, "polygon")
    assert "# mine" in window.document.text
    assert window.view.drawing is None and not window.view.sheet.isVisible()
    assert window.geometry_bar.buttons["draw"].isEnabled()
    window.undo()
    assert window.document.text == text and not window.undo_action.isEnabled()


def test_lengths_are_typed_the_way_the_mouse_points(window: MainWindow, qtbot: QtBot) -> None:
    hand = _draw(window, qtbot, _empty("2d"))
    hand.click(0, 0)
    for way, length in (
        ((5, 0.3), "6,25"),  # a decimal comma, and a hand not quite level
        ((6.2, 3), "10 mm"),
        ((2, 1.2), "5.25"),
        ((1.1, 5), "3"),
        ((-1, 4), "1"),
    ):
        hand.move(*way)
        hand.type(length)
        assert hand.panel.field.text() == "" and hand.panel.field.hasFocus()
    corners = [(0, 0), (6.25, 0), (6.25, 1), (1, 1), (1, 4), (0, 4)]
    assert hand.points == corners
    hand.press(KEY.Key_Return)
    shape = _shape(window)
    assert _corners(shape) == corners
    assert shape["points"][1] == ["6.25 cm", "0 cm"]


def test_the_keyboard_alone_draws(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(_empty("2d")))
    hand = Hand(window, qtbot)
    window.geometry_bar.buttons["draw"].setFocus()
    hand.press(KEY.Key_Space)
    assert hand.panel.field.hasFocus()
    hand.type("0, 0")
    hand.press(KEY.Key_Right)  # the way, then how far
    hand.type("6")
    hand.qtbot.keyClicks(hand.panel.field, "2")  # or how far, then the way
    hand.press(KEY.Key_Up, KEY.Key_Return)
    assert hand.points == [(0, 0), (6, 0), (6, 2)]
    step = hand.sheet.paper.step("cm")
    hand.press(KEY.Key_Left, with_=Qt.KeyboardModifier.ShiftModifier)
    hand.press(KEY.Key_Left, KEY.Key_Up, KEY.Key_Space)
    assert hand.points[-1] == pytest.approx((6 - 6 * step, 2 + step))
    hand.press(KEY.Key_Return)
    assert len(_corners(_shape(window))) == 4


def test_a_value_typed_wins_over_the_place_of_the_click(window: MainWindow, qtbot: QtBot) -> None:
    hand = _draw(window, qtbot, _empty("2d"))
    hand.click(0, 0)
    hand.move(5, 0)
    qtbot.keyClicks(hand.panel.field, "3")
    assert hand.sheet.target is not None and hand.sheet.target.point == (0.03, 0.0)
    hand.click(5, 0)
    assert hand.points == [(0, 0), (3, 0)]


def test_a_point_is_taken_back_by_the_keys_and_the_buttons(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(PLATE))
    window.add_shape("disk")  # something that Ctrl+Z must not take
    text = window.document.text
    hand = _draw(window, qtbot, text)
    for x, y in ELL:
        hand.click(x, y)
    hand.press(KEY.Key_Backspace)
    hand.press(KEY.Key_Z, with_=Qt.KeyboardModifier.ControlModifier)
    qtbot.mouseClick(hand.panel.back_button, Qt.MouseButton.LeftButton)
    window.undo()
    assert hand.points == ELL[:2] and hand.panel.field.hasFocus()
    qtbot.keyClicks(hand.panel.field, "12")
    hand.press(KEY.Key_Backspace)
    assert hand.panel.field.text() == "1" and hand.points == ELL[:2]
    hand.press(KEY.Key_Z, with_=Qt.KeyboardModifier.ControlModifier)  # of the text
    assert hand.panel.field.text() != "1" and hand.points == ELL[:2]
    assert not hand.panel.close_button.isEnabled()
    assert window.document.text == text


def test_escape_clears_what_is_typed_and_then_gives_up(window: MainWindow, qtbot: QtBot) -> None:
    hand = _draw(window, qtbot, PLATE)
    hand.click(1, 1)
    hand.click(3, 1)
    qtbot.keyClicks(hand.panel.field, "12")
    hand.press(KEY.Key_Escape)
    assert hand.panel.field.text() == "" and window.view.drawing is not None
    hand.press(KEY.Key_Escape)
    assert window.view.drawing is None and window.view.canvas.isVisible()
    assert window.document.text == PLATE
    assert window.geometry_bar.buttons["draw"].isEnabled()
    again = _draw(window, qtbot, PLATE)
    assert again.points == []


def test_a_line_that_crosses_is_not_put_and_the_sheet_says_why(
    window: MainWindow, qtbot: QtBot
) -> None:
    hand = _draw(window, qtbot, _empty("2d"))
    for x, y in ((0, 0), (4, 0), (4, 4), (2, 4)):
        hand.click(x, y)
    hand.move(2, -1)
    assert "side 1" in hand.panel.message.text()  # before the click
    hand.click(2, -1)
    assert len(hand.points) == 4
    hand.move(1, 3)
    assert "side" not in hand.panel.message.text()
    hand.type("abc")
    assert "'abc' is not a length" in hand.panel.message.text()
    assert hand.panel.field.text() == "abc"  # to be corrected
    assert "'abc'" in hand.panel.field.accessibleDescription()


def test_an_outline_without_an_area_or_with_two_points_stays_open(
    window: MainWindow, qtbot: QtBot
) -> None:
    text = _empty("2d")
    hand = _draw(window, qtbot, text)
    hand.press(KEY.Key_Return)
    assert "three points" in hand.panel.message.text()
    for x in (0, 2, 5):
        hand.click(x, 0)
    hand.press(KEY.Key_Return)
    assert "no area" in hand.panel.message.text()
    assert window.view.drawing is not None and window.document.text == text


def test_two_quick_clicks_put_one_point(window: MainWindow, qtbot: QtBot) -> None:
    hand = _draw(window, qtbot, _empty("2d"))
    hand.click(2, 2)
    qtbot.mouseDClick(hand.sheet, Qt.MouseButton.LeftButton, pos=hand.at(2, 2))
    hand.click(2, 2)
    assert hand.points == [(2, 2)] and "✖" not in hand.panel.message.text()


def test_nothing_crosses_the_axis_of_an_axisymmetric_model(
    window: MainWindow, qtbot: QtBot
) -> None:
    hand = _draw(window, qtbot, _empty("2d_axisymmetric"))
    hand.click(-2, 0)
    hand.click(3, 0)
    hand.click(3, 5)
    hand.type("-1, 5")
    assert "axis" in hand.panel.message.text() and len(hand.points) == 3
    hand.press(KEY.Key_Escape)
    hand.click(-1, 5)
    hand.click(0, 0)
    assert _corners(_shape(window)) == [(0, 0), (3, 0), (3, 5), (0, 5)]


@pytest.mark.parametrize("primitive", ["extrude", "revolve"])
def test_a_solid_is_drawn_from_the_menu_of_the_button(
    window: MainWindow, qtbot: QtBot, primitive: str
) -> None:
    window.set_document(ModelDocument(_empty("3d")))
    menu = window.geometry_bar.draw_menu
    assert window.geometry_bar.buttons["draw"].menu() is menu
    next(action for action in menu.actions() if action.data() == primitive).trigger()
    hand = Hand(window, qtbot)
    assert hand.panel.drawing.axes == (("x", "y") if primitive == "extrude" else ("r", "z"))
    for x, y in ((1, 0), (4, 0), (4, 2), (1, 0)):
        hand.click(x, y)
    shape = _shape(window, primitive)
    assert _corners(shape) == [(1, 0), (4, 0), (4, 2)]
    if primitive == "extrude":  # its height is what comes next
        qtbot.waitUntil(lambda: isinstance(QApplication.focusWidget(), QLineEdit), timeout=5_000)
        QApplication.processEvents()
        hand.type("7")
        assert window.document.value((*SHAPES, primitive, "height")) == "7 cm"


def test_there_is_nothing_to_draw_in_one_dimension(window: MainWindow) -> None:
    window.set_document(ModelDocument(_empty("1d")))
    button = window.geometry_bar.buttons["draw"]
    assert not button.isEnabled() and "one dimension" in button.toolTip()


def test_the_wheel_brings_the_sheet_closer_and_the_right_button_drags_it(
    window: MainWindow, qtbot: QtBot
) -> None:
    hand = _draw(window, qtbot, _empty("2d"))
    sheet = hand.sheet
    place = hand.at(4, 2)
    before, step = sheet.paper, sheet.paper.step("cm")
    for _ in range(8):
        at = QPointF(place)
        QApplication.sendEvent(
            sheet,
            QWheelEvent(
                at,
                QPointF(sheet.mapToGlobal(place)),
                QPoint(),
                QPoint(0, 120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            ),
        )
    assert sheet.paper.step("cm") < step
    assert sheet.paper.at(place.x(), place.y()) == pytest.approx(
        before.at(place.x(), place.y()), abs=1e-9
    )
    centre = sheet.paper.centre
    qtbot.mousePress(sheet, Qt.MouseButton.RightButton, pos=place)
    qtbot.mouseMove(sheet, place + QPoint(50, 20))
    qtbot.mouseRelease(sheet, Qt.MouseButton.RightButton, pos=place + QPoint(50, 20))
    assert sheet.paper.centre == pytest.approx(
        (centre[0] - 50 * sheet.paper.per_pixel, centre[1] + 20 * sheet.paper.per_pixel)
    )
    assert hand.points == []


def test_a_point_typed_out_of_sight_widens_the_sheet(window: MainWindow, qtbot: QtBot) -> None:
    hand = _draw(window, qtbot, _empty("2d"))
    hand.type("0, 0")
    hand.type("2 m, 30")
    assert hand.points[-1] == (200, 30 * 100)  # the metres are of both
    assert all(hand.sheet.paper.shows(p) for p in hand.panel.drawing.points)


def test_the_unit_is_that_of_the_model_and_can_be_changed(
    window: MainWindow, qtbot: QtBot
) -> None:
    hand = _draw(window, qtbot, PLATE.replace("8 cm, 4 cm", "80 mm, 40 mm"))
    assert hand.panel.unit_box.currentText() == "mm"
    hand.panel.unit_box.setCurrentText("m")
    hand.type("0, 0")
    hand.type("0.5, 0")
    hand.type("0, 0.5")
    hand.press(KEY.Key_Return)
    assert _shape(window)["points"] == [["0 m", "0 m"], ["0.5 m", "0 m"], ["0 m", "0.5 m"]]


def test_the_drawing_ends_with_its_model_and_its_step(window: MainWindow, qtbot: QtBot) -> None:
    hand = _draw(window, qtbot, PLATE)
    hand.click(1, 1)
    window.go_to_step(Step.MATERIALS)
    assert window.view.drawing is None and window.view.canvas.isVisible()
    window.go_to_step(Step.GEOMETRY)
    hand = _draw(window, qtbot, PLATE)
    hand.click(1, 1)
    window.set_document(ModelDocument(_empty("3d")))
    assert window.view.drawing is None


def _square(size: float) -> Preview:
    corners = ((0.0, 0.0, 0.0), (size, 0.0, 0.0), (size, size, 0.0), (0.0, size, 0.0))
    return Preview(
        dimension=2,
        points=corners,
        cells=((0, 1, 2), (0, 2, 3)),
        cell_dimension=(2, 2),
        entity=(1, 1),
        region=(1, 1),
        boundary=(0, 0),
        interface=(0, 0),
        region_tags={"plate": 1},
    )


def test_a_preview_that_comes_meanwhile_goes_under_the_drawing(
    window: MainWindow, qtbot: QtBot
) -> None:
    hand = _draw(window, qtbot, PLATE)
    hand.click(1, 1)
    hand.click(3, 1)
    window._previewed(window._preview_generation, PreviewOutcome(_square(0.0777)))
    assert hand.points == [(1, 1), (3, 1)] and window.view.preview is None
    hand.move(7.72, 7.72)  # its corner takes the pointer, off the grid
    assert hand.sheet.target is not None and hand.sheet.target.point == (0.0777, 0.0777)
    hand.press(KEY.Key_Escape)
    qtbot.waitUntil(lambda: window.view.preview is not None, timeout=5_000)


def test_every_control_of_the_sheet_has_a_name(window: MainWindow, qtbot: QtBot) -> None:
    _draw(window, qtbot, _empty("2d"))
    assert not nameless(window)


@pytest.mark.parametrize("paper", ["#ffffff", "#202020"])
def test_the_sheet_is_drawn_on_a_light_and_on_a_dark_paper(
    window: MainWindow, qtbot: QtBot, paper: str
) -> None:
    hand = _draw(window, qtbot, _empty("2d_axisymmetric"))
    palette = QPalette(QColor(paper))
    palette.setColor(QPalette.ColorRole.Base, QColor(paper))
    hand.panel.setPalette(palette)
    hand.sheet.setPalette(palette)
    hand.sheet.show_ground(ground_of(_square(0.03)))
    for x, y in ((0, 0), (4, 0), (4, 4), (2, 4)):
        hand.click(x, y)
    hand.move(3, -0.4)
    picture = hand.sheet.grab().toImage()
    ratio = picture.devicePixelRatio()

    def seen(x: float, y: float) -> QColor:
        at = hand.at(x, y)
        return picture.pixelColor(round(at.x() * ratio), round(at.y() * ratio))

    assert seen(1, 0).red() > 1.3 * seen(1, 0).green()  # the side in the way
    assert seen(4, 1).green() > 1.3 * seen(4, 1).red()  # another
    beside = [seen(4.2 + i / 20, 2.2 + j / 20).lightnessF() for i in range(10) for j in range(10)]
    # the most of it: a length is written there too, where the font of the system puts it
    assert math.isclose(median(beside), QColor(paper).lightnessF(), abs_tol=0.05)


@needs_gmsh
def test_gmsh_builds_the_outline_that_was_drawn(window: MainWindow, qtbot: QtBot) -> None:
    window.auto_preview = True
    hand = _draw(window, qtbot, _empty("2d"))
    for x, y in (*ELL, ELL[0]):
        hand.click(x, y)
    assert hand.panel.isVisible() and window.view.drawing is None  # until the picture comes
    assert window.geometry_bar.buttons["move"].isEnabled()
    qtbot.waitUntil(lambda: window.view.preview is not None, timeout=180_000)
    assert not hand.panel.isVisible() and window.view.canvas.isVisible()
    preview = window.view.preview
    assert preview is not None
    area = 0.0
    for cell in preview.cells_named("regions", "polygon"):
        a, b, c = (preview.points[i] for i in preview.cells[cell])
        area += abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2
    assert area == pytest.approx(9 * CM**2, rel=1e-9)


@pytest.mark.parametrize("system", ["pt_BR", "en_US"])
def test_a_comma_is_read_and_a_point_is_shown_as_in_the_file(
    window: MainWindow, qtbot: QtBot, system: str
) -> None:
    before = QLocale()
    QLocale.setDefault(QLocale(system))
    try:
        hand = _draw(window, qtbot, _empty("2d"))
        hand.type("2,5; 1")
        hand.move(2.5, 1)  # the first event of a mouse only enters the sheet
        hand.move(7.5, 3)
        target = hand.sheet.target
        assert target is not None and hand.sheet.said(target) == "5.385 cm   (7.5, 3)"
        hand.type("7,5; 3")
        hand.type("2,5; 3")
        hand.press(KEY.Key_Return)
        assert "7.5 cm" in window.document.text and "7,5" not in window.document.text
        assert _corners(_shape(window)) == [(2.5, 1), (7.5, 3), (2.5, 3)]
    finally:
        QLocale.setDefault(before)

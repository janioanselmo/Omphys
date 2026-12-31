"""The Omphys icon: in the installed package, readable by Qt in every size, on every window."""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from importlib import resources
from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QImage, QPalette
from PySide6.QtWidgets import QStyleFactory, QWidget
from pytestqt.qtbot import QtBot

from omphys_gui.model.icons import AREA_ICONS, BLOCK_ICONS, VIEW_ICONS
from omphys_gui.qt import icon
from omphys_gui.qt.panels import ICON_ACCENT, ICON_INK, contrast, icon_colours

pytestmark = pytest.mark.qt

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/make_icons.py"
SIZES = [16, 24, 32, 48, 64, 128, 256]


def test_the_package_has_the_icon_and_its_drawing() -> None:
    folder = resources.files("omphys_gui") / "icons"
    assert {"omphys.ico", "omphys.svg", "omphys-16.svg"} <= {p.name for p in folder.iterdir()}


def test_qt_reads_every_size(qapp: object) -> None:
    loaded = icon.app_icon()
    assert not loaded.isNull()
    assert sorted(size.width() for size in loaded.availableSizes()) == SIZES
    for size in SIZES:
        assert loaded.pixmap(QSize(size, size), 1.0).toImage().size() == QSize(size, size)


@pytest.mark.parametrize("size", SIZES)
def test_the_ico_is_the_drawing(qapp: object, size: int) -> None:
    """Made again from the SVG; versions of Qt may differ by a shade at the edges."""
    spec = importlib.util.spec_from_file_location("omphys_make_icons", SCRIPT)
    assert spec is not None and spec.loader is not None
    make_icons = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(make_icons)
    drawn = QImage.fromData(make_icons.png(make_icons.render(size)))
    drawn = drawn.convertToFormat(QImage.Format.Format_ARGB32)
    kept = icon.app_icon().pixmap(QSize(size, size), 1.0).toImage()
    kept = kept.convertToFormat(QImage.Format.Format_ARGB32)
    apart = [
        abs(a - b) for a, b in zip(bytes(drawn.constBits()), bytes(kept.constBits()), strict=True)
    ]
    assert sum(apart) / len(apart) < 2, "run: uv run python scripts/make_icons.py"


def test_the_program_puts_it_on_its_windows_and_in_the_taskbar() -> None:
    """In a process of its own: the identity is set once, before the first window."""
    code = """
import sys
from omphys_gui.qt.main_window import MainWindow, application
app = application()
window = MainWindow()
assert not window.windowIcon().isNull()
assert window.windowIcon().cacheKey() == app.windowIcon().cacheKey()
if sys.platform == "win32":
    import ctypes
    found = ctypes.c_wchar_p()
    shell = ctypes.windll.shell32
    assert shell.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(found)) == 0
    print(found.value)
"""
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stderr
    if sys.platform == "win32":
        assert done.stdout.strip() == "Omphys.GUI"


# ------------------------------------------------------------------ actions and parts of a model
DRAWINGS = sorted(file.stem for file in icon.ACTIONS.glob("*.svg"))


def _pixels(name: str, side: int = 32, mode: QIcon.Mode = QIcon.Mode.Normal) -> set[str]:
    """Return the colours of the pixels of an icon that are fully drawn."""
    image = icon.icon(name).pixmap(QSize(side, side), 1.0, mode).toImage()
    pixels = (image.pixelColor(x, y) for x in range(side) for y in range(side))
    return {pixel.name() for pixel in pixels if pixel.alpha() == 255}


@pytest.fixture
def themes(qapp: object) -> Iterator[Callable[[bool], None]]:
    before = QGuiApplication.palette()
    palettes = {on: QPalette(QColor("#2d2d2d" if on else "#f0f0f0")) for on in (True, False)}
    yield lambda on: QGuiApplication.setPalette(palettes[on])
    QGuiApplication.setPalette(before)


def test_every_name_has_a_drawing_and_every_drawing_a_use() -> None:
    parts = {"model", *AREA_ICONS.values(), *BLOCK_ICONS.values(), *VIEW_ICONS.values()}
    assert parts <= set(DRAWINGS)
    source = Path(icon.__file__).parents[1]
    code = "".join(file.read_text(encoding="utf-8") for file in source.rglob("*.py"))
    assert not {n for n in DRAWINGS if n not in parts and f'"{n}"' not in code}
    with pytest.raises(ValueError, match="no icon"):
        icon.icon("nothing")


@pytest.mark.parametrize("name", DRAWINGS)
def test_a_drawing_has_only_the_two_colours_of_the_theme(
    name: str, themes: Callable[[bool], None]
) -> None:
    text = (icon.ACTIONS / f"{name}.svg").read_text(encoding="utf-8")
    assert set(re.findall(r"#[0-9a-fA-F]+", text)) <= {ICON_INK, ICON_ACCENT}
    for on in (False, True):
        themes(on)  # the icon was made before: it follows the theme
        assert _pixels(name, 64) & set(icon_colours(QGuiApplication.palette()))


def test_an_icon_is_seen_on_the_background_of_each_theme(themes: Callable[[bool], None]) -> None:
    for on in (False, True):
        themes(on)
        palette = QGuiApplication.palette()
        for role in (QPalette.ColorRole.Base, QPalette.ColorRole.Window):
            for colour in icon_colours(palette):
                assert contrast(QColor(colour), palette.color(role)) >= 3  # WCAG 2, 1.4.11


def test_an_icon_is_drawn_again_for_the_scale_of_the_screen(qapp: object) -> None:
    pixmap = icon.icon("mesh").pixmap(QSize(16, 16), 2.0)
    assert (pixmap.size(), pixmap.devicePixelRatio()) == (QSize(32, 32), 2.0)
    assert pixmap.toImage() != icon.icon("mesh").pixmap(QSize(16, 16), 1.0).toImage().scaled(
        32, 32
    )


def test_an_icon_says_that_it_is_selected_or_off(qapp: object) -> None:
    text = QGuiApplication.palette().color(QPalette.ColorRole.HighlightedText).name()
    assert _pixels("mesh", mode=QIcon.Mode.Selected) == {text}
    assert _pixels("mesh", mode=QIcon.Mode.Disabled) == set()  # none is fully drawn


def test_the_background_of_an_icon_is_empty(qapp: object) -> None:
    image = icon.icon("add").pixmap(QSize(20, 20), 1.0).toImage()
    assert image.pixelColor(0, 0).alpha() == 0


# ------------------------------------------------------------------ on what the style paints
LOOK = Path(__file__).with_name("look_at_icons.py")


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("style", ["windows11", "windowsvista", "Fusion"])
def test_an_icon_is_seen_on_what_the_style_paints(style: str, theme: str) -> None:
    """In the real style of the system, without a window on the screen."""
    if style != "Fusion" and (sys.platform != "win32" or style not in set(QStyleFactory.keys())):
        pytest.skip("a style of Windows")
    if style == "windowsvista" and theme == "dark":
        pytest.skip("this style has no dark theme")
    if sys.platform != "win32" and theme == "dark":
        pytest.skip("the offscreen platform has no theme to choose")
    environment = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    if sys.platform != "win32":
        environment["QT_QPA_PLATFORM"] = "offscreen"
    done = subprocess.run(
        [sys.executable, str(LOOK), style, theme],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=environment,
    )
    assert done.returncode == 0, done.stderr
    lines = [line.rsplit(" ", 1) for line in done.stdout.splitlines()]
    found = {what: float(value) for what, value in lines}
    assert len(found) == 8
    assert {what: value for what, value in found.items() if value < 3} == {}


def test_a_button_with_an_icon_alone_grows_with_the_letters(qtbot: QtBot) -> None:
    parent = QWidget()
    qtbot.addWidget(parent)
    button = icon.icon_button(parent, "remove", "Remove", "Take it out")
    font = button.font()
    font.setPointSizeF(3 * font.pointSizeF())
    button.setFont(font)
    letters = button.fontMetrics().height()
    assert button.sizeHint().height() > letters
    assert button.iconSize().height() == letters
    assert button.accessibleName() == "Remove"

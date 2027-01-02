"""Accessibility of the whole interface (ADR 0036 §8), by walking its widgets.

The checks know no control by its name, so one added later is checked too: a control without an
accessible name, out of the reach of the Tab key or that keeps the focus fails here. A dialog
that is not in ``DIALOGS`` fails as well.
"""

from __future__ import annotations

import importlib
import pkgutil
import re
import shutil
from collections.abc import Callable, Iterator, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from matplotlib.container import BarContainer
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QAccessible, QAction, QColor, QFont, QPalette
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMenu,
    QMenuBar,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QScrollBar,
    QTabBar,
    QToolBar,
    QToolButton,
    QWidget,
)
from pytestqt.qtbot import QtBot

import omphys_gui
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.freecad import Choice
from omphys_gui.model.geometry import Pick, PreviewOutcome, Proposal
from omphys_gui.model.library import library_materials
from omphys_gui.model.mesh_check import compare
from omphys_gui.model.plots import MAX_CURVES, Curve, Plot
from omphys_gui.model.results import RunResults, open_results
from omphys_gui.model.run import EngineSettings
from omphys_gui.model.search import Entry
from omphys_gui.model.steps import Step
from omphys_gui.model.uq import Bars
from omphys_gui.model.validation import Finding, Severity
from omphys_gui.qt.faces import FacesDialog
from omphys_gui.qt.forms import FieldEditor
from omphys_gui.qt.freecad import DocumentDialog
from omphys_gui.qt.interfaces import InterfacesDialog
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.materials import MaterialDialog
from omphys_gui.qt.mesh_check import MeshCheckDialog
from omphys_gui.qt.old_versions import Actions, OldVersionsDialog
from omphys_gui.qt.panels import SEVERITY_MARKS, letter_points, paint_of, severity_colour
from omphys_gui.qt.plot import PlotPanel, soft_colour
from omphys_gui.qt.preferences import PreferencesDialog
from omphys_gui.qt.run import EnginePanel
from omphys_gui.qt.search import SearchDialog
from omphys_gui.qt.uq import BarsPanel
from omphys_gui.qt.video import VideoDialog
from omphys_gui.update.old_versions import Engine, Interface, Removal

from .test_faces import MODEL, _square

DATA = Path(__file__).resolve().parents[1] / "data"

INTERACTIVE = (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSlider,
    QAbstractSpinBox,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QTabBar,
)

MODELS = (
    "bio/electroporation_needles",
    "cosim/two_slabs/steel",
    "cosim/stirred_tank",
    "electric/busbar_joint",
    "multiphysics/battery_discharge",
    "multiphysics/thermal_stress_bar",
    "pde/boundary_layer",
    "pde/manufactured",
    "species/sorption_in_a_slab",
    "thermal/radiant_oven",
    "thermal/wall_sweep",
)
"""Models that between them have every kind of node and field."""

SHAPES = """\
schema_version: 2
name: plate
geometry:
  space: 3d
  regions: [plate]
  boundaries: [base]
  source:
    shapes:
      block: {primitive: box, size: [4 cm, 4 cm, 1 cm]}
      hole:
        primitive: cylinder
        radius: 5 mm
        height: 1 cm
        repeat: {step: [1 cm, 0 cm, 0 cm], count: 2}
      part:
        primitive: extrude
        points: [[0 cm, 0 cm], [1 cm, 0 cm], [0 cm, 1 cm]]
        height: 1 cm
    regions: {plate: {difference: [block, hole]}}
    boundaries: {base: block.zmin}
"""


# ---------------------------------------------------------------------- the walk
def controls(root: QWidget) -> Iterator[QWidget]:
    """Give the visible controls under a widget: what a user acts on or reads by itself."""
    for widget in root.findChildren(QWidget):
        shown = widget.isVisibleTo(root) and not _behind(widget)
        if shown and _is_control(widget) and not _inside(widget):
            yield widget


def _behind(widget: QWidget) -> bool:
    """Whether the dock of a widget is behind another: Qt puts it outside the window."""
    dock: QWidget | None = widget
    while dock is not None and not isinstance(dock, QDockWidget):
        dock = dock.parentWidget()
    return dock is not None and dock.visibleRegion().isEmpty()


def _is_control(widget: QWidget) -> bool:
    if isinstance(widget, QScrollBar) or widget.objectName().startswith("qt_"):
        return False
    checkable = isinstance(widget, QGroupBox) and widget.isCheckable()
    takes_tab = bool(widget.focusPolicy() & Qt.FocusPolicy.TabFocus)
    return checkable or takes_tab or isinstance(widget, INTERACTIVE)


def _inside(widget: QWidget) -> bool:
    """Whether a control is a part of another: Qt's own, or the line of a box."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, QComboBox | QAbstractSpinBox | QTabBar | QToolBar):
            return True  # the actions of a tool bar are in the menus
        if isinstance(parent, QAbstractItemView) and not isinstance(widget, QComboBox):
            return True
        if isinstance(parent, QDockWidget):
            return widget.parentWidget() is parent and isinstance(widget, QAbstractButton)
        parent = parent.parentWidget()
    return False


def spoken_name(widget: QWidget) -> str:
    """Return the name that Qt gives to assistive tools."""
    interface = QAccessible.queryAccessibleInterface(widget)
    return str(interface.text(QAccessible.Text.Name)) if interface is not None else ""


def describe(widget: QWidget) -> str:
    owners = []
    parent = widget.parentWidget()
    while parent is not None:
        owners.append(type(parent).__name__)
        parent = parent.parentWidget()
    return f"{type(widget).__name__} {widget.accessibleName()!r} in {' < '.join(owners[:4])}"


def nameless(root: QWidget) -> list[str]:
    """Return the controls whose name a person could not read out (``…`` is not a name)."""
    found = [w for w in controls(root) if not isinstance(w, QTabBar)]
    found += [w for w in root.findChildren(QProgressBar) if w.isVisibleTo(root)]
    return [describe(w) for w in found if not re.search(r"\w", spoken_name(w))]


def unlabelled(root: QWidget) -> list[str]:
    """Return the labels of forms that lead to no field, and the fields that no label names."""
    wrong = []
    for form in root.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            label_item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            label = label_item.widget() if label_item is not None else None
            if isinstance(label, QLabel) and label.isVisibleTo(root):
                buddy = label.buddy()
                if buddy is None or not takes_focus(buddy):
                    wrong.append(f"label {label.text()!r}")
    named = {label.buddy() for label in root.findChildren(QLabel)}
    for editor in root.findChildren(FieldEditor):
        whole = not isinstance(editor.parent(), FieldEditor)  # one may be a part of another
        if whole and editor.isVisibleTo(root) and editor.main not in named:
            wrong.append(describe(editor))
    return wrong


def takes_focus(widget: QWidget) -> bool:
    """Whether a widget itself takes the keyboard."""
    return widget.focusPolicy() != Qt.FocusPolicy.NoFocus


def tab_walk(qtbot: QtBot, root: QWidget, key: Qt.Key = Qt.Key.Key_Tab) -> list[QWidget]:
    """Press Tab until the focus comes back to where it was; fail where it does not leave."""
    root.activateWindow()
    usable = [w for w in controls(root) if w.isEnabled() and takes_focus(w)]
    first = min(usable, key=lambda w: w.mapTo(root, QPoint(0, 0)).toTuple()[::-1])
    first.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(lambda: QApplication.focusWidget() is not None)
    walked: list[QWidget] = []
    for _ in range(500):
        now = QApplication.focusWidget()
        assert now is not None, f"the focus is lost after {describe(walked[-1])}"
        assert not walked or now is not walked[-1], f"the focus does not leave {describe(now)}"
        if now in walked:
            assert now is walked[0], f"the focus goes round without {describe(walked[0])}"
            return walked
        walked.append(now)
        QTest.keyClick(now, key)
    raise AssertionError("the focus does not come back")


def unreached(root: QWidget, walked: Sequence[QWidget]) -> list[str]:
    """Return the controls in use that the walk did not go through."""
    missed = []
    for widget in controls(root):
        if not widget.isEnabled() or any(w is widget or widget.isAncestorOf(w) for w in walked):
            continue
        group = isinstance(widget, QAbstractButton) and widget.autoExclusive()
        if group and any(isinstance(w, type(widget)) for w in walked):
            continue  # the arrows go through the others of a group
        missed.append(describe(widget))
    return missed


def _side_by_side(one: QWidget, other: QWidget, area: QWidget) -> tuple[QWidget, QWidget]:
    """Put in place of a widget that scrolls, and of the other that does not, what scrolls it."""

    def shown_by(widget: QWidget, beside: QWidget) -> QWidget:
        found, parent = widget, widget.parentWidget()
        while parent is not None and parent is not area and not parent.isAncestorOf(beside):
            if isinstance(parent, QScrollArea):
                found = parent
            parent = parent.parentWidget()
        return found

    return shown_by(one, other), shown_by(other, one)


def out_of_order(walked: Sequence[QWidget], areas: Sequence[QWidget]) -> list[str]:
    """Return where the walk comes back to an area it had left, or goes up inside one."""
    wrong, seen, last = [], [], None
    for widget in walked:
        area = next((a for a in areas if a.isAncestorOf(widget)), None)
        if area is None:
            continue  # the tabs over them
        if area is not last and area in seen:
            wrong.append(f"back to {describe(area)} at {describe(widget)}")
        seen.append(area)
        last = area
    for one, other in pairwise(walked):
        for area in areas:
            if area.isAncestorOf(one) and area.isAncestorOf(other):
                first, second = _side_by_side(one, other, area)
                above = second.mapTo(area, QPoint(0, second.height())).y()
                if above <= first.mapTo(area, QPoint(0, 0)).y():
                    wrong.append(f"up from {describe(one)} to {describe(other)}")
    return wrong


# ---------------------------------------------------------------------- the window
@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(
        schema=complete_schema,
        live_validation=False,
        engine_settings=EngineSettings(use_engine_file=False, mode="native", jobs=1),
        render_3d=False,
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.show()
    return main


def _paths(window: MainWindow) -> list[tuple[str | int, ...]]:
    return [node.path for root in window.nodes for node in root.walk()]


@pytest.mark.parametrize("model", MODELS)
def test_every_field_of_every_form_has_a_name_and_a_label(
    window: MainWindow, examples: Path, model: str
) -> None:
    [path, *_] = sorted((examples / model).glob("*.yaml"))
    assert window.open_file(path)
    for place in _paths(window):
        window.select_path(place)
        for group in window.settings.findChildren(QGroupBox):
            group.setChecked(True)  # the fields folded away too
        assert not nameless(window), place
        assert not unlabelled(window), place


def test_the_forms_of_shapes_have_names_and_labels(window: MainWindow) -> None:
    window.set_document(ModelDocument(SHAPES))
    for place in _paths(window):
        window.select_path(place)
        assert not nameless(window), place
        assert not unlabelled(window), place


def _areas(window: MainWindow) -> list[QWidget]:
    return [window.model_panel, window.settings, window.middle, window.problems, window.log]


@pytest.mark.parametrize(
    ("model", "place"),
    [
        ("thermal/wall_sweep", ("sweep",)),
        ("thermal/wall_sweep", ("physics", "heat", "boundary_conditions", 0)),
        ("bio/electroporation_needles", ("state_variables", "peak_field")),
        ("multiphysics/thermal_stress_bar", ("couplings", "expansion")),
        ("pde/boundary_layer", ("physics",)),
        ("cosim/stirred_tank", ("co_simulation", "interfaces", "wet")),
    ],
)
def test_the_tab_key_goes_through_the_window_and_back(
    window: MainWindow, qtbot: QtBot, examples: Path, model: str, place: tuple[str | int, ...]
) -> None:
    assert window.open_file(examples / model / "model.yaml")
    window.select_path(place)
    walked = tab_walk(qtbot, window)
    assert not unreached(window, walked)
    assert not out_of_order(walked, _areas(window))
    back = tab_walk(qtbot, window, Qt.Key.Key_Backtab)
    assert set(back) == set(walked)


def test_the_tab_key_after_an_edit_that_draws_the_form_again(
    window: MainWindow, qtbot: QtBot
) -> None:
    window.set_document(ModelDocument(SHAPES))
    for place in (
        ("geometry", "source", "shapes", "part"),
        ("geometry", "source", "shapes", "hole"),
    ):
        window.select_path(place)
        walked = tab_walk(qtbot, window)
        assert not unreached(window, walked)
        assert not out_of_order(walked, _areas(window))


def test_the_yaml_tab_lets_the_focus_go(window: MainWindow, qtbot: QtBot) -> None:
    window.tabs.setCurrentWidget(window.yaml_editor)
    before = window.document.text
    walked = tab_walk(qtbot, window)
    assert window.yaml_editor in walked and window.document.text == before


# ---------------------------------------------------------------------- results, sweep, study
def _results(window: MainWindow, folder: Path) -> list[QWidget]:
    window.go_to_step(Step.RESULTS)
    window.results_view.open(DATA / "ramped_wall")
    pages = window.results_view.pages
    return [pages.widget(i) for i in range(pages.count())]


def _sweep(window: MainWindow, folder: Path) -> list[QWidget]:
    shutil.copytree(DATA / "wall_sweep", folder / "sweep")
    assert window.open_results(folder / "sweep")
    return [window.sweep_panel]


def _study(window: MainWindow, folder: Path) -> list[QWidget]:
    assert window.new_study()
    window.study_panel.editor.add_input("k")
    window.study_panel.editor.add_input("h")
    pages = window.study_panel.pages
    return [pages.widget(i) for i in range(pages.count())]


@pytest.mark.parametrize("fill", [_results, _sweep, _study])
def test_the_tabs_beside_the_forms(
    window: MainWindow,
    qtbot: QtBot,
    examples: Path,
    tmp_path: Path,
    fill: Callable[[MainWindow, Path], list[QWidget]],
) -> None:
    shutil.copy(examples / "thermal" / "wall_sweep" / "model.yaml", tmp_path)
    assert window.open_file(tmp_path / "model.yaml")
    for page in fill(window, tmp_path):
        for tabs in (window.results_view.pages, window.study_panel.pages):
            if tabs.indexOf(page) >= 0:
                tabs.setCurrentWidget(page)
        qtbot.wait(50)
        assert not nameless(window) and not unlabelled(window)
        walked = tab_walk(qtbot, window)
        assert not unreached(window, walked)
    window.results_view.close_view()


# ---------------------------------------------------------------------- dialogs
def _proposals() -> list[tuple[int, Proposal]]:
    return [(n, Proposal({"plane": f"x = {n} cm"}, (n,), f"plane x = {n} cm")) for n in (1, 2)]


def _old_versions(folder: Path) -> QDialog:
    dialog = OldVersionsDialog(Actions(tuple, Removal))
    dialog.list_parts((Interface("1.4.0", folder), Engine("Omphys", "1.4.0")))
    return dialog


def _mesh_check() -> MeshCheckDialog:
    """Return the check of a mesh with its answer: the table and all the buttons of that moment."""
    results = open_results(DATA / "heated_plate")
    second = {**results.manifest, "mesh": {"cells": 1240}}
    dialog = MeshCheckDialog()
    dialog.show_comparison(compare(results, RunResults(results.folder, second, ())), again=True)
    return dialog


def _preferences(folder: Path) -> PreferencesDialog:
    """Return the preferences with the engine open: all that they have."""
    panel = EnginePanel(EngineSettings(), None, str(folder))
    dialog = PreferencesDialog(panel, vtk=True, daily=False)
    dialog.show_engine()
    return dialog


DIALOGS: dict[type[QDialog], Callable[[Path], QDialog]] = {
    DocumentDialog: lambda folder: DocumentDialog(
        [Choice("Plate", "solid", "Plate", True), Choice("Old", "solid", "Old", False, "refused")],
        [Choice("Heated", "1 face", "Heated", True)],
    ),
    FacesDialog: lambda folder: FacesDialog(_proposals(), _proposals()[0][1], ()),
    InterfacesDialog: lambda folder: InterfacesDialog([("a", "b"), ("b", "c")], (), [("a", "b")]),
    MaterialDialog: lambda folder: MaterialDialog(library_materials(folder)),
    MeshCheckDialog: lambda folder: _mesh_check(),
    OldVersionsDialog: lambda folder: _old_versions(folder),
    PreferencesDialog: lambda folder: _preferences(folder),
    SearchDialog: lambda folder: SearchDialog(
        [Entry("physics", "Heat", "Physics"), Entry("physics", "Flow", "Physics", refusal="no")]
    ),
    VideoDialog: lambda folder: VideoDialog(
        None, folder, open_results(DATA / "ramped_wall").fields[0], 0, 10
    ),
}


def _dialogs_defined() -> set[type]:
    found: set[type] = set()
    for info in pkgutil.walk_packages(omphys_gui.__path__, "omphys_gui."):
        if info.name.startswith(("omphys_gui.qt", "omphys_gui.view3d")):
            module = importlib.import_module(info.name)
            found |= {
                item
                for item in vars(module).values()
                if isinstance(item, type)
                and issubclass(item, QDialog)
                and item.__module__ == info.name
            }
    return found


def test_every_dialog_is_checked_here() -> None:
    assert _dialogs_defined() == set(DIALOGS)


@pytest.mark.parametrize("kind", DIALOGS)
def test_a_dialog(kind: type[QDialog], qtbot: QtBot, tmp_path: Path) -> None:
    dialog = DIALOGS[kind](tmp_path)
    qtbot.addWidget(dialog)
    dialog.show()
    assert not nameless(dialog) and not unlabelled(dialog)
    assert dialog.windowTitle()
    walked = tab_walk(qtbot, dialog)
    assert not unreached(dialog, walked)
    assert not out_of_order(walked, [dialog])
    assert dialog.findChildren(QDialogButtonBox), "Esc and Enter need a button box"


# ---------------------------------------------------------------------- menus
def _actions(menu: QMenu | QMenuBar) -> Iterator[QAction]:
    for action in menu.actions():
        if action.isSeparator():
            continue
        yield action
        inner = action.menu()
        if isinstance(inner, QMenu):
            inner.aboutToShow.emit()
            yield from _actions(inner)


def test_every_command_is_in_the_menus_with_a_name(window: MainWindow) -> None:
    window.set_document(ModelDocument(SHAPES))
    actions = list(_actions(window.menuBar()))
    assert all(re.search(r"\w", action.text()) for action in actions)
    shortcuts = [a.shortcut().toString() for a in actions if not a.shortcut().isEmpty()]
    assert len(shortcuts) == len(set(shortcuts))
    for bar in window.findChildren(QToolBar):
        assert all(a in actions for a in bar.actions() if not a.isSeparator())


# ---------------------------------------------------------------------- colours and letters
def _palette(base: str, text: str) -> QPalette:
    palette = QPalette()
    for role in (QPalette.ColorRole.Base, QPalette.ColorRole.Window):
        palette.setColor(role, QColor(base))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText):
        palette.setColor(role, QColor(text))
    return palette


PALETTES = {"light": _palette("#ffffff", "#000000"), "dark": _palette("#2d2d2d", "#ffffff")}


def contrast(one: QColor, other: QColor) -> float:
    """Return the contrast of two colours as WCAG 2 defines it, from 1 to 21."""

    def luminance(colour: QColor) -> float:
        parts = [colour.redF(), colour.greenF(), colour.blueF()]
        linear = [p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    low, high = sorted((luminance(one), luminance(other)))
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("theme", PALETTES)
def test_the_colours_of_text_are_read_on_their_background(theme: str) -> None:
    palette = PALETTES[theme]
    base = palette.color(QPalette.ColorRole.Base)
    texts = [severity_colour(severity.value, palette) for severity in Severity]
    texts.append(QColor(soft_colour(palette)))
    assert all(contrast(text, base) >= 4.5 for text in texts if text is not None)


@pytest.mark.parametrize("theme", PALETTES)
def test_the_texts_and_the_names_of_a_drawing_are_seen_on_its_background(theme: str) -> None:
    paint = paint_of(PALETTES[theme])
    paper = QColor(paint.paper)
    assert contrast(QColor(paint.ink), paper) >= 7
    assert all(contrast(QColor(name), paper) >= 3 for name in paint.names)


def test_only_two_places_choose_colours() -> None:
    """A colour written anywhere else would escape the test above."""
    folder = Path(omphys_gui.__file__).parent / "qt"
    chosen = re.compile(r"#[0-9a-fA-F]{6}\b|setStyleSheet|<font")
    found = {p.name for p in folder.glob("*.py") if chosen.search(p.read_text(encoding="utf-8"))}
    assert found == {"panels.py", "plot.py"}


@pytest.mark.parametrize("theme", PALETTES)
def test_a_problem_has_a_sign_beside_its_colour(window: MainWindow, theme: str) -> None:
    window.setPalette(PALETTES[theme])
    window.set_document(ModelDocument(SHAPES + "physics: {heat: {type: heat, regions: [lid]}}\n"))
    path = ("physics", "heat")
    window._show_findings(
        [
            Finding(s, "a problem", path[: n + 1])
            for n, s in enumerate((Severity.WARNING, Severity.ERROR))
        ]
    )
    assert window.problems.topLevelItemCount()
    base = window.tree.palette().color(QPalette.ColorRole.Base)
    marked = 0
    items = [window.tree_model.invisibleRootItem()]
    while items:
        item = items.pop()
        items += [item.child(row) for row in range(item.rowCount())]
        brush = item.data(Qt.ItemDataRole.ForegroundRole)
        if brush is not None:
            marked += 1
            assert any(sign in item.text() for sign in SEVERITY_MARKS.values())
            assert contrast(brush.color(), base) >= 4.5
    assert marked


def _plot(points: int, curves: int = 3) -> Plot:
    x = tuple(float(i) for i in range(points))
    drawn = tuple(Curve(f"curve {c}", tuple(c + v for v in x)) for c in range(curves))
    return Plot("T", "x", "m", "T", "K", x, drawn)


@pytest.mark.parametrize("points", [5, 200])
def test_curves_are_told_apart_without_colour(qtbot: QtBot, points: int) -> None:
    owner = QWidget()
    qtbot.addWidget(owner)
    panel = PlotPanel(owner, "plot")
    panel.show_plot(_plot(points, MAX_CURVES))
    marks = [line.get_marker() for line in panel.axes.get_lines()]
    assert len(set(marks)) == len(marks) == MAX_CURVES and "None" not in marks


def test_bars_are_told_apart_without_colour(qtbot: QtBot) -> None:
    owner = QWidget()
    qtbot.addWidget(owner)
    panel = BarsPanel(owner)
    ones = (0.5, 0.2)
    series = (("first", ones, (0.1, 0.1)), ("total", ones, (0.1, 0.1)))
    panel.show_bars(Bars("T", "index", ("k", "h"), series), "")
    fills = [
        bars[0].get_hatch() for bars in panel.axes.containers if isinstance(bars, BarContainer)
    ]
    assert len(set(fills)) == len(fills) == 2


def test_the_letters_have_the_size_set_in_the_system(
    qtbot: QtBot, examples: Path, complete_schema: dict[str, Any]
) -> None:
    before = QApplication.font()
    large = QFont(before)
    large.setPointSizeF(18.0)
    QApplication.setFont(large)
    try:
        window = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
        qtbot.addWidget(window)
        window.show()
        assert window.open_file(examples / "thermal" / "wall_sweep" / "model.yaml")
        window.select_path(("physics", "heat", "boundary_conditions", 0))
        for widget in controls(window):
            assert letter_points(widget.font()) >= 17.0, describe(widget)
            if isinstance(widget, QAbstractButton) and not isinstance(widget, QToolButton):
                assert widget.height() >= widget.fontMetrics().height(), describe(widget)
        panel = PlotPanel(window, "plot")
        panel.show_plot(_plot(5))
        sizes = [t.get_fontsize() for t in panel.axes.get_xticklabels()]
        sizes += [panel.axes.title.get_fontsize(), panel.axes.xaxis.label.get_fontsize()]
        sizes += [t.get_fontsize() for t in panel.axes.get_legend().get_texts()]
        assert min(sizes) >= 17.0 - 1e-6
    finally:
        QApplication.setFont(before)


# ---------------------------------------------------------------------- the 3D view and its list
def test_the_list_does_what_a_rectangle_does_on_the_view(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(MODEL))
    window._previewed(window._preview_generation, PreviewOutcome(_square(), (), 0.1))
    window.select_path(("physics", "heat", "boundary_conditions", 0))
    chosen: list[tuple[Pick, ...]] = []
    window.view.area_picked.connect(chosen.append)
    names = window.view.names
    unnamed = names.topLevelItem(3)
    names.setCurrentItem(unnamed.child(0))
    unnamed.child(2).setSelected(True)
    names.setFocus()
    QTest.keyClick(names, Qt.Key.Key_Return)
    assert [pick.entity for pick in chosen[0]] == [2, 4]
    assert window.view.highlighted == (3, 5)
    assert window.view.name_button.isEnabled()  # and the button names them, as after a rectangle


def test_a_field_named_by_a_problem_has_the_keyboard(window: MainWindow, qtbot: QtBot) -> None:
    window.set_document(ModelDocument(MODEL))
    place = ("physics", "heat", "boundary_conditions", 0)
    window.select_path(place)
    window.activateWindow()
    assert window.form is not None
    field = window.form.widget_of((*place, "temperature"))
    assert field is not None and takes_focus(field)
    window.settings.keep_in_sight(field)
    field.setFocus()
    assert QApplication.focusWidget() is field

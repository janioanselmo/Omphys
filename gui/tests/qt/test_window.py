"""The place of everything in the window: menus, panes, the foot and the lists that wait."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QMenu
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.forms import REMOVE
from omphys_gui.model.steps import Step
from omphys_gui.model.validation import Finding, Severity
from omphys_gui.qt.main_window import MainWindow

BEFORE = {
    "File > New": "File > New",
    "File > Open...": "File > Open...",
    "File > Save": "File > Save",
    "File > Save as...": "File > Save as...",
    "File > Quit": "File > Quit",
    "Edit > Undo": "Edit > Undo",
    "Edit > Redo": "Edit > Redo",
    "Model > Search...": "Edit > Add > Search...",
    "Model > Material": "Edit > Add > Material",
    "Model > Physics": "Edit > Add > Physics",
    "Model > Boundary condition": "Edit > Add > Boundary condition",
    "Model > Source": "Edit > Add > Source",
    "Model > Study": "Edit > Add > Study",
    "Model > Step": "Edit > Add > Step",
    "Model > Coupling": "Edit > Add > Coupling",
    "Model > Constraint": "Edit > Add > Constraint",
    "Model > Probe": "Edit > Add > Probe",
    "Model > State variable": "Edit > Add > State variable",
    "Model > Global variable": "Edit > Add > Global variable",
    "Model > Event of the run": "Edit > Add > Event of the run",
    "Model > Output (results to write)": "Edit > Add > Output (results to write)",
    "Model > Verification": "Edit > Add > Compare with an expected value",
    "Model > Co-simulation": "Edit > Add > Co-simulation",
    "Model > Parameter...": "Edit > Add > Parameter...",
    "Model > Move up": "Edit > Move up",
    "Model > Move down": "Edit > Move down",
    "Model > Rename...": "Edit > Rename...",
    "Model > Remove": "Edit > Remove",
    "Geometry > Import geometry file...": "Edit > Geometry > Import geometry file...",
    "Geometry > Primitive": "Edit > Geometry > Primitive",
    "Geometry > Add shape": "Edit > Geometry > Add shape",
    "Geometry > Name interfaces...": "Edit > Geometry > Name interfaces...",
    "Geometry > Choose from FreeCAD document...": (
        "Edit > Geometry > Choose from FreeCAD document..."
    ),
    "Geometry > Update preview": "Edit > Geometry > Update preview",
    "View > Model": "View > Model",
    "View > Problems": "View > Problems",
    "View > Log": "View > Log",
    "Run > Run model": "Run > Run model",
    "Run > Abort run": "Run > Abort run",
    "Run > New sensitivity study": "Run > New sensitivity study",
    "Run > Open sensitivity study...": "Run > Open sensitivity study...",
    "Run > Open results...": "Run > Open results...",
    "Run > Write VTK files for the results view": "Run > Write VTK files for the results view",
    "Run > Engine settings...": "Run > Engine settings...",
    "Help > About Omphys": "Help > About Omphys",
}
"""Where each command of the window of 1.3 is: the guide has the same table."""


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any], examples: Path) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    qtbot.addWidget(main)
    main.open_file(examples / "thermal" / "heated_plate" / "model.yaml")
    main.show()
    return main


def _places(menu: Any, above: str = "") -> Iterator[str]:
    for action in menu.actions():
        if action.isSeparator():
            continue
        place = above + action.text().replace("&", "").split(" of ")[0].split(" (sel")[0]
        if above.endswith("Add > ") and action.text().startswith("Even"):
            place = f"{above}Event of the run"
        yield place
        inner = action.menu()
        if isinstance(inner, QMenu) and place.count(">") < 2:
            inner.aboutToShow.emit()
            yield from _places(inner, f"{place} > ")


def test_every_command_of_before_has_a_place(window: MainWindow) -> None:
    bar = window.menuBar()
    assert [a.text().replace("&", "") for a in bar.actions()] == [
        *("File", "Edit", "View", "Run", "Help")
    ]
    assert set(BEFORE.values()) - set(_places(bar)) == set()


def test_the_view_is_between_the_tree_and_the_forms(window: MainWindow) -> None:
    tree, view, forms = (
        w.mapTo(window, QPoint(0, 0)).x() for w in (window.model_panel, window.middle, window.tabs)
    )
    assert tree < view < forms


def test_the_lists_are_closed_until_needed_and_the_foot_counts(window: MainWindow) -> None:
    assert window.problems_dock.isHidden() and window.log_dock.isHidden()
    window._show_findings(
        (
            Finding(Severity.NOTE, "a note", ("mesh",)),
            Finding(Severity.WARNING, "a warning", ("mesh",)),
            Finding(Severity.MISSING, "no material", ("materials",)),
            Finding(Severity.ERROR, "bad size", ("mesh", "max_size")),
        )
    )
    footer = window.footer
    assert footer.isVisible() and footer.message.text() == "bad size"
    assert footer.count_button.text() == "Problems: ✖ 1 · 1 missing · ⚠ 1"
    assert footer.count_button.accessibleName() == "Problems: 1 errors, 1 missing, 1 warnings"
    footer.count_button.click()
    assert window.problems_dock.isVisible()


def test_the_foot_leads_to_the_field_of_the_first_problem(window: MainWindow) -> None:
    path = ("mesh", "max_size")
    window._show_findings((Finding(Severity.ERROR, "bad size", path),))
    window.go_to_step(Step.PHYSICS)
    window.activateWindow()
    window.footer.go_button.click()
    assert window.step is Step.MESH
    assert window.form is not None
    field = window.form.widget_of(path)
    assert field is not None and window.focusWidget() is field


def test_without_problems_the_foot_says_so(window: MainWindow) -> None:
    window._show_findings((Finding(Severity.NOTE, "a note"),))
    assert window.footer.count_button.text() == "Problems: 0"
    assert not window.footer.go_button.isVisible()


def test_a_long_problem_does_not_widen_the_window(window: MainWindow) -> None:
    before = window.minimumSizeHint().width()
    window._show_findings((Finding(Severity.ERROR, "a long message " * 40, ("mesh",)),))
    assert window.footer.message.toolTip().count("long") == 40
    assert window.minimumSizeHint().width() <= max(before, 1280)


def test_what_cannot_run_opens_the_list(window: MainWindow) -> None:
    window.set_document(ModelDocument())
    window.report_error = lambda _message: None  # type: ignore[method-assign]
    assert not window.run_model()
    assert window.problems_dock.isVisible()


def test_a_field_taken_from_another_shape_says_where_to_remove_it(
    window: MainWindow, examples: Path
) -> None:
    window.open_file(examples / "bio" / "electroporation_tumor" / "model.yaml")
    said: list[str] = []
    window.report_error = said.append  # type: ignore[method-assign]
    shapes, text = ("geometry", "source", "shapes"), window.document.text
    window.select_path((*shapes, "left"))
    window._form_edited((*shapes, "left", "move"), REMOVE)
    assert said == [
        "geometry.source.shapes.left.move comes from geometry.source.shapes.right: change it there"
    ]
    assert window.document.text == text
    window._form_edited((*shapes, "right", "move"), REMOVE)
    assert len(said) == 1 and "move: [0 mm, 3.5 mm" not in window.document.text
    window.undo()
    assert window.document.text == text

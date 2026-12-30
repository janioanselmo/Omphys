from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.forms import REMOVE
from omphys_gui.model.validation import Severity
from omphys_gui.qt.forms import QuantityEditor
from omphys_gui.qt.main_window import MainWindow

CONDITION = ("physics", "tissue", "boundary_conditions", 0)
FIELD = (*CONDITION, "heat_transfer_coefficient")


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any], examples: Path) -> MainWindow:
    main = MainWindow(schema=complete_schema)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    assert main.open_file(examples / "bio" / "muscle_slab" / "model.yaml")
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=30_000)
    return main


def test_an_error_appears_at_its_field_and_clears(window: MainWindow, qtbot: QtBot) -> None:
    """ADR 0036 PR 8: an error appears at its field (tree, form, problems) and clears."""
    assert window.last_result is not None and window.last_result.ok
    window.select_path(CONDITION)
    form = window.form
    assert form is not None
    editor = form.editor(FIELD)
    assert isinstance(editor, QuantityEditor)

    editor.unit.setCurrentText("K")  # 10 W/(m^2*K) -> "10 K": no conversion, wrong dimension
    assert window.document.value(FIELD) == "10 K"
    qtbot.waitUntil(lambda: bool(window.findings), timeout=10_000)
    error = window.findings[0]
    assert error.severity is Severity.ERROR and error.path == FIELD
    assert window.problems.rows[0].where == ".".join(
        str(key) if isinstance(key, str) else f"[{key}]" for key in FIELD
    ).replace(".[", "[")
    assert window.marks[CONDITION] is Severity.ERROR
    assert window.marks[("physics",)] is Severity.ERROR
    item = window.tree_model.itemFromIndex(window.tree.currentIndex())
    assert item.text().startswith("✖")
    label = form.label(FIELD)
    assert label is not None and label.text().startswith("✖")
    assert "dimension" in label.toolTip()
    assert "dimension" in editor.accessibleDescription()
    assert "1 error" in window.statusBar().currentMessage()

    editor.unit.setCurrentText("W/(m^2*K)")
    qtbot.waitUntil(lambda: not window.findings, timeout=10_000)
    assert not window.marks
    assert not label.text().startswith("✖")
    assert not window.tree_model.itemFromIndex(window.tree.currentIndex()).text().startswith("✖")
    assert window.problems.rows == ()


def test_a_problem_of_the_node_goes_to_the_banner(window: MainWindow, qtbot: QtBot) -> None:
    window.yaml_editor.setPlainText(
        window.document.text.replace("        boundaries: surface\n", "", 1)
    )
    qtbot.waitUntil(lambda: bool(window.findings), timeout=10_000)
    window.select_path(CONDITION)
    assert window.form is not None
    paths = [finding.path for finding in window.findings]
    assert any(path[: len(CONDITION)] == CONDITION for path in paths), paths


def test_what_is_missing_is_no_error_and_keeps_the_model_from_running(
    window: MainWindow, qtbot: QtBot
) -> None:
    told: list[str] = []
    window.report_error = told.append  # type: ignore[method-assign]
    window.select_path(CONDITION)
    window._form_edited(FIELD, REMOVE)
    qtbot.waitUntil(lambda: bool(window.findings), timeout=10_000)
    assert [item.severity for item in window.findings] == [Severity.MISSING]
    row = window.problems.rows[0]
    assert (row.severity, row.message) == ("missing", 'Fill in "Heat transfer coefficient"')
    assert "missing parameters" in row.detail
    item = window.problems.topLevelItem(0)
    assert item is not None
    words = item.text(1).split(" \N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK} ")
    assert (words[0], words[2]) == ("Physics", "Boundary conditions")
    assert item.toolTip(1) == row.where and "boundary_conditions[" in row.where
    assert window.form is not None
    label = window.form.label(FIELD)
    assert label is not None and label.text().startswith("○")
    assert "1 missing" in window.statusBar().currentMessage()
    assert not window.run_model() and "not complete" in told[0]


def test_stale_results_are_dropped(window: MainWindow, qtbot: QtBot) -> None:
    from omphys_gui.model.validation import Finding, ValidationResult

    window._generation += 5
    stale = ValidationResult((Finding(Severity.ERROR, "old", ()),))
    window._validated(window._generation - 1, stale)
    assert window.findings == ()

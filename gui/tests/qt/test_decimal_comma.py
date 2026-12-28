"""Numbers typed with a point or a comma, whatever the language of the system.

A comma is never read (it may be a decimal sign or go between thousands): the text stays, the
field is marked and the message says what to write.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import KeyPath
from omphys_gui.model.forms import FieldKind, FieldSpec
from omphys_gui.model.plots import ResultsError, parse_point
from omphys_gui.qt.forms import DirectionEditor, ListEditor, NumberEditor, QuantityEditor
from omphys_gui.qt.main_window import MainWindow
from omphys_gui.qt.numbers import NumberBox, WholeBox

STEP = ("studies", "steady", "steps", 0)
CONDITION = ("physics", "heat", "boundary_conditions", 0, "temperature")


@pytest.fixture(params=["en_US", "pt_BR", "de_DE"], autouse=True)
def _language(request: pytest.FixtureRequest) -> Iterator[None]:
    before = QLocale()
    QLocale.setDefault(QLocale(request.param))
    yield
    QLocale.setDefault(before)


def typed(qtbot: QtBot, line: QLineEdit, text: str) -> None:
    line.selectAll()
    qtbot.keyClicks(line, text)
    qtbot.keyClick(line, Qt.Key.Key_Return)


@pytest.mark.parametrize("kind", [FieldKind.NUMBER, FieldKind.QUANTITY])
@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1.5", 1.5),
        ("1000.5", 1000.5),
        ("1e-6", 1e-6),
        ("1,5", "1,5"),
        ("1,500", "1,500"),
        ("1.000,5", "1.000,5"),
    ],
)
def test_a_number_goes_to_the_model_as_typed(
    qtbot: QtBot, kind: FieldKind, text: str, value: Any
) -> None:
    editor = (NumberEditor if kind is FieldKind.NUMBER else QuantityEditor)(
        FieldSpec("a", ("a",), kind, "A")
    )
    qtbot.addWidget(editor)
    line = editor.line if isinstance(editor, NumberEditor) else editor.number
    typed(qtbot, line, text)
    assert editor.value == value
    assert type(editor.value) is type(value)
    assert line.text() == text


@pytest.mark.parametrize(
    ("text", "value"), [("15", 15), ("1e3", 1000), ("1.5", 1.5), ("1,5", "1,5")]
)
def test_a_whole_number_never_loses_its_point(qtbot: QtBot, text: str, value: Any) -> None:
    editor = NumberEditor(FieldSpec("n", ("n",), FieldKind.INTEGER, "N"))
    qtbot.addWidget(editor)
    typed(qtbot, editor.line, text)
    assert editor.value == value


@pytest.mark.parametrize("editor_type", [ListEditor, DirectionEditor])
def test_values_on_a_line(qtbot: QtBot, editor_type: type[ListEditor | DirectionEditor]) -> None:
    editor = editor_type(FieldSpec("size", ("size",), FieldKind.LIST, "Size"))
    qtbot.addWidget(editor)
    for text, value in (
        ("1.5, 2 cm", [1.5, "2 cm"]),
        ("1,1,0", [1, 1, 0]),
        ("0,5 cm, 2 cm", ["0,5 cm", "2 cm"]),
        ("0,5, 1", ["0,5", 1]),
    ):
        typed(qtbot, editor.line, text)
        assert editor.value == value


@pytest.mark.parametrize(
    ("path", "text", "hint"),
    [
        ((*STEP, "solver", "relative_tolerance"), "0,5", "0.5"),
        ((*STEP, "solver", "absolute_tolerance"), "0,5", "0.5"),
        ((*STEP, "solver", "max_iterations"), "1,5", "1.5"),
        (CONDITION, "200,5", "200.5"),
        (("mesh", "max_size"), "1,5 cm", "1.5 cm"),
    ],
)
def test_the_field_is_marked_and_says_what_to_write(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    path: KeyPath,
    text: str,
    hint: str,
) -> None:
    window = MainWindow(schema=complete_schema)
    qtbot.addWidget(window)
    window.confirm_discard = lambda: True  # type: ignore[method-assign]
    assert window.open_file(examples / "thermal" / "steel_wall" / "model.yaml")
    owner = path[: 4 if path[0] == "studies" else 5 if path[0] == "physics" else 1]
    window.select_path(owner[:4] if path == CONDITION else owner)
    form = window.form
    assert form is not None
    editor = form.editor(path)
    line = editor.main
    assert isinstance(line, QLineEdit)
    typed(qtbot, line, text)
    qtbot.waitUntil(lambda: path in form.marked, timeout=20_000)
    assert window.document.value(path) == text
    assert line.text() == text
    assert f"use a point for decimals: {hint}" in form.marked[path][0].message


@pytest.mark.parametrize(
    ("box_type", "text", "value"),
    [
        (NumberBox, "1.5", 1.5),
        (NumberBox, "1000.5", 1000.5),
        (NumberBox, "1,5", 7),
        (NumberBox, "1,500", 7),
        (WholeBox, "15", 15),
        (WholeBox, "1.5", 7),
        (WholeBox, "1,5", 7),
        (WholeBox, "1.000", 7),
    ],
)
def test_a_box_keeps_its_value_when_the_text_is_no_number(
    qtbot: QtBot, box_type: type[NumberBox | WholeBox], text: str, value: float
) -> None:
    box = box_type()
    qtbot.addWidget(box)
    box.setMaximum(100_000)
    box.setValue(7)
    line = box.findChild(QLineEdit)
    assert line is not None
    line.selectAll()
    qtbot.keyClicks(box, text)
    assert line.text() == text
    qtbot.keyClick(box, Qt.Key.Key_Return)
    assert box.value() == value


def test_every_number_box_is_ours() -> None:
    """Qt's own follow the language of the system."""
    source = Path(__file__).parents[2] / "src" / "omphys_gui"
    used = {
        file.name
        for file in source.rglob("*.py")
        for name in ("QSpinBox", "QDoubleSpinBox", "QDoubleValidator", "QIntValidator")
        if name in file.read_text(encoding="utf-8")
    }
    assert used == {"numbers.py"}
    assert issubclass(NumberBox, QAbstractSpinBox)


def test_a_point_of_the_results() -> None:
    assert parse_point("1.5, 20 mm") == (1.5, 0.02, 0.0)
    with pytest.raises(ResultsError, match="use a point for decimals"):
        parse_point("0,5, 20 mm")

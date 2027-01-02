"""Qt widgets for the forms generated from the schema (ADR 0036 §3): one per field kind."""

from __future__ import annotations

import io
from collections.abc import Callable, Mapping, Sequence
from html import escape
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from ruamel.yaml import YAML

from omphys_gui.model import freecad
from omphys_gui.model.builder import TWO_WAYS, split_values, two_ways
from omphys_gui.model.document import KeyPath, SyntaxProblem, read_yaml
from omphys_gui.model.forms import (
    REMOVE,
    EntryButton,
    FieldKind,
    FieldSpec,
    FormSpec,
    names_of,
    names_value,
)
from omphys_gui.model.language import later, tr
from omphys_gui.model.messages import in_language
from omphys_gui.model.titles import plain
from omphys_gui.model.together import Together
from omphys_gui.model.units import (
    convert,
    fits,
    is_difference,
    join_quantity,
    offered,
    pointed,
    split_quantity,
    starting_unit,
)
from omphys_gui.model.validation import Finding, Severity, field_findings, worst
from omphys_gui.model.value_table import Variable
from omphys_gui.qt.materials import MaterialHead
from omphys_gui.qt.numbers import tell
from omphys_gui.qt.panels import (
    SEVERITY_MARKS,
    CompactBox,
    FieldLabel,
    UnitBox,
    severity_colour,
    with_file_name,
)
from omphys_gui.qt.plot import soft_colour
from omphys_gui.qt.value_table import ValuesTable

NamesProvider = Callable[[str], tuple[str, ...]]
"""Give the names a ``NAMES`` field may pick (``regions``, ``boundaries``...)."""

TogetherProvider = Callable[[KeyPath, str], Together]
"""Give the names that the field at a key path may take at once, of a kind."""

VariablesProvider = Callable[[FieldSpec], tuple[Variable, ...]]
"""Give what the value of a field may be tabulated against; nothing where it may not."""

PROBLEM_MARK = "✖ "

_WRONG = (Severity.ERROR, Severity.WARNING)

_TOGETHER = {
    "regions": (later("All regions"), later("Regions left")),
    "boundaries": (later("All boundaries"), later("Boundaries left")),
    "interfaces": (later("All interfaces"), later("Interfaces left")),
}
"""What the menu of names calls all of a kind, and those that nothing else has."""

_TABLES = (
    FieldKind.SWEEP,
    FieldKind.OUTLINE,
    FieldKind.SIDES,
    FieldKind.INTERFACES,
    FieldKind.REFINEMENTS,
)


class FieldEditor(QWidget):
    """The editor of one field.

    Signals
    -------
    committed(object)
        The user finished an edit: the new value, or ``REMOVE``.
    """

    committed = Signal(object)

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.spec = spec
        self.main: QWidget | None = None
        """The part that has the keyboard first."""
        self._label: QLabel | None = None
        self._value: Any = None
        self.setToolTip(_help(spec))
        self.setAccessibleName(spec.title)
        self.setAccessibleDescription(plain(spec.description))

    def set_main(self, widget: QWidget) -> None:
        """Say which part of the editor has the keyboard first: the label leads to it.

        It is no focus proxy, which Qt would stop at a second time.
        """
        self.main = widget
        self.explain(self.accessibleDescription())
        if self._label is not None:
            self._label.setBuddy(widget)

    def set_label(self, label: QLabel) -> None:
        """Take the label of the field."""
        self._label = label
        label.setBuddy(self.main or self)

    def explain(self, text: str) -> None:
        """Tell assistive tools about the field: its help, or what is wrong with it."""
        self.setAccessibleDescription(text)
        if self.main is not None:  # the part that has the keyboard is the one read out
            self.main.setAccessibleDescription(text)

    @property
    def value(self) -> Any:
        """The value the editor holds (as last set or committed)."""
        return self._value

    def set_value(self, value: Any) -> None:
        """Show a value of the model."""
        self._value = value

    def show_findings(self, findings: Sequence[Finding]) -> None:
        """Show the findings of this field inside the editor, where it has parts to mark."""

    def _commit(self, value: Any) -> None:
        if value is REMOVE and self._value is None:
            return
        if value == self._value and value is not REMOVE:
            return
        self._value = None if value is REMOVE else value
        self.committed.emit(value)


class TextEditor(FieldEditor):
    """A text (and a number, where the schema allows both, e.g. ``mesh.max_size``)."""

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.line = QLineEdit(self)
        self.line.setAccessibleName(spec.title)
        if spec.default is not None:
            self.line.setPlaceholderText(str(spec.default))
        self.line.editingFinished.connect(self._finished)
        _single(self, self.line)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self.line.setText("" if value is None else str(value))

    def _finished(self) -> None:
        text = self.line.text().strip()
        if not text:
            self._commit(REMOVE)
        elif self.spec.allows_number:
            text = pointed(text)
            self.line.setText(text)
            self._commit(join_quantity(text, "") if _is_number(text) else text)
        else:
            self._commit(text)


class ListEditor(TextEditor):
    """Values on a line, separated by commas: ``10 cm, $width``."""

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.setToolTip(_values_help(self, spec))

    def set_value(self, value: Any) -> None:  # noqa: D102
        FieldEditor.set_value(self, value)
        items = value if isinstance(value, Sequence) and not isinstance(value, str) else [value]
        self.line.setText("" if value is None else ", ".join(map(str, items)))

    def _finished(self) -> None:
        items = _items(self.line, self.line.text())
        values = [join_quantity(item, "") if _is_number(item) else item for item in items]
        self._commit(values or REMOVE)


class DirectionEditor(FieldEditor):
    """An axis by its name, chosen or typed, or a vector: ``1, 1, 0``."""

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.setToolTip(_values_help(self, spec))
        self.box = CompactBox(self)
        self.box.setEditable(True)
        self.box.setInsertPolicy(CompactBox.InsertPolicy.NoInsert)
        self.box.setAccessibleName(spec.title)
        for axis in spec.choices:
            self.box.addItem(str(axis))
        self.box.setCurrentIndex(-1)
        self.line = QLineEdit(self.box)
        self.box.setLineEdit(self.line)
        self.line.setAccessibleName(spec.title)
        if spec.default is not None:
            self.line.setPlaceholderText(str(spec.default))
        self.line.editingFinished.connect(self._finished)
        self.box.activated.connect(lambda _index: self._finished())
        _single(self, self.box)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        items = value if isinstance(value, Sequence) and not isinstance(value, str) else [value]
        self.line.setText("" if value is None else ", ".join(map(str, items)))

    def _finished(self) -> None:
        text = self.line.text().strip().strip("[]")
        items = _items(self.line, text)
        if len(items) == 1 and not _is_number(items[0]):
            self._commit(items[0])
            return
        values = [join_quantity(item, "") if _is_number(item) else item for item in items]
        self._commit(values or REMOVE)


class SuggestionEditor(FieldEditor):
    """A text, typed or taken from a list of the usual ones (a unit, the field solved)."""

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.box = CompactBox(self)
        self.box.setEditable(True)
        self.box.setInsertPolicy(CompactBox.InsertPolicy.NoInsert)
        self.box.setAccessibleName(spec.title)
        for text in spec.choices:
            self.box.addItem(str(text))
        self.box.setCurrentIndex(-1)
        self.line = QLineEdit(self.box)
        self.box.setLineEdit(self.line)
        self.line.setAccessibleName(spec.title)
        self.line.editingFinished.connect(self._finished)
        self.box.activated.connect(lambda _index: self._finished())
        _single(self, self.box)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self.line.setText("" if value is None else str(value))

    def _finished(self) -> None:
        self._commit(self.line.text().strip() or REMOVE)


class NumberEditor(FieldEditor):
    """An integer or a real number.

    A decimal comma becomes a point. What is not a number goes to the model as typed, for the
    check to refuse at this field. There is no validator of Qt: it follows the language of the
    system, and made 15 of "1,5".
    """

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.line = QLineEdit(self)
        self.line.setAccessibleName(spec.title)
        if spec.default is not None:
            self.line.setPlaceholderText(str(spec.default))
        self.line.editingFinished.connect(self._finished)
        _single(self, self.line)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self.line.setText("" if value is None else str(value))

    def _finished(self) -> None:
        text = pointed(self.line.text().strip())
        self.line.setText(text)
        if not text:
            self._commit(REMOVE)
            return
        number = join_quantity(text, "")
        if self.spec.kind is FieldKind.INTEGER and isinstance(number, float):
            number = int(number) if number.is_integer() else number
        self._commit(number)


class BooleanEditor(FieldEditor):
    """A yes or no."""

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.box = QCheckBox(self)
        self.box.setAccessibleName(spec.title)
        self.box.toggled.connect(lambda checked: self._commit(bool(checked)))
        _single(self, self.box)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self.box.blockSignals(True)
        self.box.setChecked(bool(self.spec.default if value is None else value))
        self.box.blockSignals(False)


class ChoiceEditor(FieldEditor):
    """One of a list of values (``enum``); a ``type`` changes the form's shape."""

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.combo = CompactBox(self)
        self.combo.setAccessibleName(spec.title)
        self._items: list[Any] = []
        if not spec.required:
            default = "" if spec.default is None else f" ({spec.say(spec.default)})"
            self._add(self.tr("default") + default, REMOVE)
        for choice in spec.choices:
            self._add(spec.say(choice), choice)
        self.combo.activated.connect(self._chosen)
        _single(self, self.combo)

    @property
    def items(self) -> tuple[Any, ...]:
        """The values offered, ``REMOVE`` first for an optional field."""
        return tuple(self._items)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        wanted = REMOVE if value is None else value
        index = next((i for i, item in enumerate(self._items) if _same(item, wanted)), -1)
        if index < 0:
            self._add(self.spec.say(value), value)
            index = len(self._items) - 1
        self.combo.setCurrentIndex(index)

    def choose(self, value: Any) -> None:
        """Pick a value as the user would."""
        index = next(i for i, item in enumerate(self._items) if _same(item, value))
        self.combo.setCurrentIndex(index)
        self._chosen(index)

    def _add(self, text: str, value: Any) -> None:
        self.combo.addItem(text)
        if value is not REMOVE and text != _written(value):
            help_text = with_file_name("", _written(value))
            self.combo.setItemData(len(self._items), help_text, Qt.ItemDataRole.ToolTipRole)
        self._items.append(value)

    def _chosen(self, index: int) -> None:
        self._commit(self._items[index])


class NamesEditor(FieldEditor):
    """Names of regions, boundaries, interfaces or physics: typed, or picked from a menu."""

    def __init__(
        self,
        spec: FieldSpec,
        names: NamesProvider,
        parent: QWidget | None = None,
        *,
        together: TogetherProvider | None = None,
    ) -> None:
        super().__init__(spec, parent)
        self._names = names
        self._together = together
        self.line = QLineEdit(self)
        self.line.setAccessibleName(spec.title)
        self.line.setPlaceholderText(
            self.tr("names, separated by commas")
            if spec.default is None
            else self.tr("default: {0}").format(spec.default)
        )
        self.line.editingFinished.connect(self._finished)
        self.pick = QToolButton(self)
        self.pick.setText("…")
        self.pick.setAccessibleName(self.tr("Pick {0}").format(spec.picks or spec.title))
        self.pick.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self)
        self.menu.setToolTipsVisible(True)
        self.menu.aboutToShow.connect(self._fill_menu)
        self.pick.setMenu(self.menu)
        self.pick.setVisible(bool(spec.picks))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.line, 1)
        layout.addWidget(self.pick)
        self.set_main(self.line)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self.line.setText(", ".join(names_of(value)))

    def choices(self) -> tuple[str, ...]:
        """Return the names this field may pick, as the model declares them."""
        return tuple(dict.fromkeys(n for kind in self.spec.kinds for n in self._names(kind)))

    def toggle(self, name: str, on: bool) -> None:
        """Add or take out one name (what the menu and, later, the 3D view do)."""
        names = [n for n in names_of(self.line.text()) if n != name]
        if on:
            names.append(name)
        self.line.setText(", ".join(names))
        self._finished()

    def add(self, names: Sequence[str]) -> None:
        """Add several names, those already there kept as they are."""
        before = names_of(self.line.text())
        self.replace(tuple(dict.fromkeys((*before, *names))))

    def replace(self, names: Sequence[str]) -> None:
        """Hold these names instead of those there."""
        if tuple(names) != names_of(self.line.text()):
            self.line.setText(", ".join(names))
            self._finished()

    def _fill_menu(self) -> None:
        self.menu.clear()
        self._offer_together()
        chosen = set(names_of(self.line.text()))
        for name in self.choices():
            action = QAction(name, self.menu)
            action.setCheckable(True)
            action.setChecked(name in chosen)
            action.toggled.connect(lambda on, name=name: self.toggle(name, on))
            self.menu.addAction(action)
        if not self.menu.actions():
            empty = QAction(
                self.tr("(none in the document)")
                if self.spec.picks in freecad.PICKS.values()
                else self.tr("(none declared in the geometry)"),
                self.menu,
            )
            empty.setEnabled(False)
            self.menu.addAction(empty)

    def _offer_together(self) -> None:
        """Offer all the names at once, and those that nothing else like this one has."""
        if self._together is None or not self.spec.picks:
            return
        found = self._together(self.spec.path, self.spec.picks)
        if len(found.every) < 2:
            return
        listed = self.tr("It writes the names there are now: {0}")
        whole, rest = _TOGETHER[self.spec.picks]
        offers = [(self.tr(whole), found.every)]
        if found.left is not None and found.left != found.every:
            offers.append((self.tr(rest), found.left))
        for text, names in offers:
            action = QAction(f"{text} ({len(names)})", self.menu)
            action.setEnabled(bool(names))
            action.setToolTip(
                listed.format(", ".join(names))
                if names
                else self.tr("Each one is already in another like this")
            )
            action.triggered.connect(lambda _on=False, names=names: self._take(names))
            self.menu.addAction(action)
        self.menu.addSeparator()

    def _take(self, names: Sequence[str]) -> None:
        """Hold these names; those of another kind, such as an interface, stay."""
        others = {name for kind in self.spec.also for name in self._names(kind)}
        kept = [name for name in names_of(self.line.text()) if name in others]
        self.replace((*names, *(name for name in kept if name not in names)))

    def _finished(self) -> None:
        names = names_of(self.line.text())
        if names == names_of(self._value):
            return  # a list of one name stays a list
        self._commit(names_value(names) if names else REMOVE)


class QuantityEditor(FieldEditor):
    """A value with a unit; or an expression, a table, where the quantity may vary (ADR 0015)."""

    VALUE, EXPRESSION, TABLE, YAML_TEXT = "value", "expression", "table", "yaml"

    def __init__(
        self,
        spec: FieldSpec,
        parent: QWidget | None = None,
        *,
        variables: Sequence[Variable] = (),
    ) -> None:
        super().__init__(spec, parent)
        self.mode = CompactBox(self, 5)
        self.mode.setAccessibleName(self.tr("{0}: form").format(spec.title))
        self.mode.addItem(self.tr("value"), self.VALUE)
        if spec.varies_in and not spec.tables_only:
            self.mode.addItem(self.tr("expression"), self.EXPRESSION)
        self.table = ValuesTable(spec, variables, self) if variables and not spec.plain else None
        """The rows of a table, where the quantity can be one."""
        if self.table is not None:
            self.mode.addItem(self.tr("table"), self.TABLE)
            self.table.committed.connect(self._commit)
        self.mode.addItem(self.tr("YAML"), self.YAML_TEXT)
        self.mode.activated.connect(self._mode_changed)
        self.mode.setHidden(spec.plain)
        self.number = QLineEdit(self)
        self.number.setAccessibleName(spec.title)
        if spec.default is not None:
            self.number.setPlaceholderText(str(spec.default))
        if spec.given:
            self.number.setPlaceholderText(spec.given)
            self.number.installEventFilter(self)
            self.number.textChanged.connect(lambda _text: self._show_unit())
            self._soften()
        self.number.editingFinished.connect(self._finished)
        self.unit = UnitBox(self)
        self.unit.setAccessibleName(self.tr("{0}: unit").format(spec.title))
        self._difference = spec.unit == "K" and is_difference(spec.key)
        self.unit.offer(offered(spec.unit))
        self.unit.set_unit(starting_unit(spec.key, spec.unit))
        self._fitted = ("", self.unit.unit())
        """The last number and unit that go together: where a conversion starts."""
        self._shown = ""
        """The number that this editor wrote, to tell it from one that was typed."""
        self.unit.currentTextChanged.connect(self._unit_changed)
        line = self.unit.lineEdit()
        assert line is not None
        line.editingFinished.connect(self._unit_typed)
        self.expression = QLineEdit(self)
        self.expression.setAccessibleName(self.tr("{0}: expression").format(spec.title))
        self.expression.setPlaceholderText(self.tr("e.g. 20[degC] + 5[K/min]*t"))
        self.expression.editingFinished.connect(self._finished)
        self.yaml = YamlEditor(spec, self)
        self.yaml.committed.connect(self._yaml_committed)
        tip = _help(spec)
        if spec.given:
            tip = "\n".join(filter(None, (self._given_text(), tip)))
        if spec.dimension not in ("", "dimensionless"):
            tip = f"{tip}\n[{spec.dimension}]".strip()
        if spec.varies_in:
            tip += "\n" + self.tr("May vary in: {0}").format(", ".join(spec.varies_in))
        self.setToolTip(tip)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        row.addWidget(self.mode)
        row.addWidget(self.number, 2)
        row.addWidget(self.unit, 1)
        row.addWidget(self.expression, 3)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.yaml)
        if self.table is not None:
            layout.addWidget(self.table)
        self._show_mode(self.VALUE)

    def set_value(self, value: Any) -> None:  # noqa: D102
        same = value == self._value
        super().set_value(value)
        if self.table is not None:
            if self.current_mode() == self.TABLE and self.table.pending and same:
                return  # a table that is being written is not one of the model yet
            if self.table.set_value(value):
                self._show_mode(self.TABLE)
                return
        self.unit.blockSignals(True)
        expressions = self.mode.findData(self.EXPRESSION) >= 0
        if isinstance(value, Mapping) and set(value) == {"expression"} and expressions:
            self.expression.setText(str(value["expression"]))
            self._show_mode(self.EXPRESSION)
        elif isinstance(value, Mapping):
            self.yaml.set_value(value)
            self._show_mode(self.YAML_TEXT)
        else:
            split = split_quantity(value)
            if split is None:
                self.number.setText("" if value is None else str(value))
                self.unit.set_unit("")
            else:
                self.number.setText(split.number)
                self.unit.set_unit(split.unit)
            if value is None:
                self.unit.set_unit(starting_unit(self.spec.key, self.spec.unit))
            self._show_mode(self.VALUE)
        self._shown = self.number.text()
        self._fitted = (self._shown, self.unit.unit())
        self.unit.blockSignals(False)

    def current_mode(self) -> str:
        """``value``, ``expression``, ``table`` or ``yaml``."""
        return str(self.mode.currentData())

    def _show_mode(self, mode: str) -> None:
        self.mode.setCurrentIndex(max(self.mode.findData(mode), 0))
        self.number.setVisible(mode == self.VALUE)
        self._show_unit()
        self.expression.setVisible(mode == self.EXPRESSION)
        self.yaml.setVisible(mode == self.YAML_TEXT)
        parts = {self.EXPRESSION: self.expression, self.YAML_TEXT: self.yaml.text}
        if self.table is not None:
            self.table.setVisible(mode == self.TABLE)
            parts[self.TABLE] = self.table.table
        self.set_main(parts.get(mode, self.number))

    def _show_unit(self) -> None:
        """Show the unit where there is a number, or one can be typed.

        The value of the library is written with its own: that of the box may be another.
        """
        focus = QApplication.focusWidget()
        here = focus is not None and (focus is self.number or self.unit.isAncestorOf(focus))
        here = here or focus is self.unit
        needed = not self.spec.given or bool(self.number.text()) or here
        self.unit.setVisible(self.current_mode() == self.VALUE and needed)

    def _given_text(self) -> str:
        return self.tr("In the library: {0}").format(self.spec.given)

    def explain(self, text: str) -> None:  # noqa: D102
        if self.spec.given and self._value is None and self._given_text() not in text:
            text = f"{self._given_text()}\n{text}".strip()
        super().explain(text)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt's name)
        """Show the unit while the number has the keyboard."""
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            QTimer.singleShot(0, self, self._show_unit)  # once the keyboard is where it goes
        return super().eventFilter(watched, event)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Write the value of the library in the soft colour of a new theme."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and hasattr(self, "number"):
            self._soften()

    def _soften(self) -> None:
        """Write the value of the library softer than one of the model, but to be read."""
        if self.spec.given:
            softer = QPalette(self.palette())
            softer.setColor(QPalette.ColorRole.PlaceholderText, QColor(soft_colour(softer)))
            self.number.setPalette(softer)

    def _mode_changed(self, _index: int) -> None:
        mode = self.current_mode()
        if self.table is not None and mode == self.TABLE:
            self.table.forget()
            if not self.table.set_value(self._value):
                self.table.start(self._value, self.unit.unit())
        elif mode == self.YAML_TEXT:
            self.yaml.set_value(self._value)
        self._show_mode(mode)

    def _unit_changed(self, _text: str) -> None:
        """Convert the number to the unit, from the last one that both had meaning in.

        A unit is typed a letter at a time: between kPa and MPa there are M and MP, which are
        other things or none, and say nothing about the number yet.
        """
        number, before = self._fitted
        if self.number.text() != self._shown:  # typed since then
            number = pointed(self.number.text().strip())
        unit = self.unit.unit()
        if not number:
            if fits(unit, self.spec.unit):
                self._fitted = ("", unit)
            return
        converted = convert(number, before, unit, difference=self._difference)
        line = self.unit.lineEdit()
        typing = line is not None and line.hasFocus() and line.isModified()
        if converted is None and typing:
            return
        self._fitted = (number, before)
        self._shown = number if converted is None or unit == before else converted
        self.number.setText(self._shown)
        self._write()

    def _unit_typed(self) -> None:
        """Take the unit typed, also one that does not fit: the check says so at the field."""
        if self.number.text().strip():
            self._finished()

    def _finished(self) -> None:
        if self.current_mode() == self.VALUE:
            number, unit = pointed(self.number.text().strip()), self.unit.unit()
            if number != self._shown and fits(unit, self.spec.unit):
                self._fitted, self._shown = (number, unit), number
        self._write()

    def _write(self) -> None:
        mode = self.current_mode()
        if mode == self.TABLE:
            return  # it writes by itself
        if mode == self.EXPRESSION:
            text = self.expression.text().strip()
            self._commit({"expression": text} if text else REMOVE)
            return
        number = pointed(self.number.text().strip())
        self.number.setText(number)
        if not number:
            self._commit(REMOVE)
        elif split_quantity(number) is None or not _is_number(number):
            self._commit(number)  # a parameter ($k), an expression in $(...) or a full text
        else:
            self._commit(join_quantity(number, self.unit.unit()))

    def _yaml_committed(self, value: Any) -> None:
        self._commit(value)


class YamlEditor(FieldEditor):
    """Any value as a YAML text, read when the editor loses focus or *Apply* is pressed."""

    def __init__(self, spec: FieldSpec, parent: QWidget | None = None) -> None:
        super().__init__(spec, parent)
        self.text = QPlainTextEdit(self)
        self.text.setAccessibleName(self.tr("{0} (YAML)").format(spec.title))
        self.text.setTabChangesFocus(True)
        self.text.setFixedHeight(self.text.fontMetrics().lineSpacing() * 4 + 12)
        self.apply = QPushButton(self.tr("Apply"), self)
        self.apply.setAccessibleName(self.tr("Apply {0}").format(spec.title))
        self.apply.clicked.connect(self.read)
        self.error = QLabel(self)
        self.error.setWordWrap(True)
        self.error.setVisible(False)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.text, 1)
        row.addWidget(self.apply, 0, Qt.AlignmentFlag.AlignTop)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(row)
        layout.addWidget(self.error)
        self.set_main(self.text)

    def set_value(self, value: Any) -> None:  # noqa: D102
        super().set_value(value)
        self.text.setPlainText(_yaml_text(value))
        self.error.setVisible(False)

    def read(self) -> None:
        """Read the text and commit it (or show why it cannot be read)."""
        text = self.text.toPlainText()
        if not text.strip():
            self._commit(REMOVE)
            return
        value = read_yaml(text, YAML(typ="rt").load)
        if isinstance(value, SyntaxProblem):
            self.error.setText(PROBLEM_MARK + in_language(value.message))
            self.error.setVisible(True)
            return
        self.error.setVisible(False)
        if _yaml_text(value) != _yaml_text(self._value):
            self._value = value
            self.committed.emit(value)


class Fold(QWidget):
    """Fields folded away under a button, which tells what is filled in inside.

    Parameters
    ----------
    title : str
        What the fields are.
    fields : sequence of FieldSpec
        The fields inside.
    values : Callable
        Gives the model's value at a key path.
    """

    def __init__(
        self,
        title: str,
        fields: Sequence[FieldSpec],
        values: Callable[[KeyPath], Any],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._title, self._fields, self._values = title, tuple(fields), values
        self._severity: Severity | None = None
        self.button = QToolButton(self)
        self.button.setCheckable(True)
        self.button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.button.setToolTip(", ".join(spec.title for spec in self._fields))
        self.button.setAccessibleDescription(self.button.toolTip())
        self.inside = QWidget(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.button)
        layout.addWidget(self.inside)
        self.button.toggled.connect(self._toggled)
        self.button.setChecked(bool(self.filled()))
        self._toggled(self.button.isChecked())

    def holds(self, path: KeyPath) -> bool:
        """Whether the field or the group at ``path`` is inside."""
        return any(path[: len(spec.path)] == spec.path for spec in self._fields)

    def filled(self) -> tuple[str, ...]:
        """Return the titles of the fields that the model gives a value."""
        return tuple(s.title for s in self._fields if self._values(s.path) not in (None, {}, []))

    def refresh(self, severity: Severity | None = None) -> None:
        """Say again what is inside, and open where a problem is new."""
        if severity is not None and self._severity is None:
            self.button.setChecked(True)
        self._severity = severity
        self._write()

    def _toggled(self, on: bool) -> None:
        self.button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.inside.setVisible(on)
        self._write()

    def _write(self) -> None:
        sign = f"{SEVERITY_MARKS[self._severity]} " if self._severity else ""
        filled = "" if self.button.isChecked() else ", ".join(self.filled())
        text = self.tr("{0} (filled in: {1})").format(self._title, filled) if filled else ""
        self.button.setText(sign + (text or self._title))


class FormWidget(QWidget):
    """A form drawn from a :class:`FormSpec`.

    Parameters
    ----------
    spec : FormSpec
        The fields.
    values : Callable
        Gives the model's value at a key path.
    names : NamesProvider
        Gives the names a ``NAMES`` field may pick.
    together : TogetherProvider, optional
        Gives those that such a field may take at once.
    variables : VariablesProvider, optional
        Gives what the value of a field may be tabulated against.

    Signals
    -------
    edited(object, object)
        A field was edited: its key path and the new value (or ``REMOVE``).
    """

    edited = Signal(object, object)

    def __init__(
        self,
        spec: FormSpec,
        values: Callable[[KeyPath], Any],
        names: NamesProvider,
        parent: QWidget | None = None,
        *,
        together: TogetherProvider | None = None,
        variables: VariablesProvider | None = None,
    ) -> None:
        super().__init__(parent)
        self._variables = variables
        self.spec = spec
        self.editors: dict[KeyPath, FieldEditor] = {}
        self.switches: dict[KeyPath, QGroupBox] = {}
        """The groups that can be turned on and off, by their key path."""
        self.buttons: dict[KeyPath, QPushButton] = {}
        """The buttons that add an entry to a group, or remove one, by the group's key path."""
        self.folds: list[Fold] = []
        """What is folded away: the advanced fields, the properties that no physics reads."""
        self._labels: dict[KeyPath, FieldLabel] = {}
        self._values = values
        self._names = names
        self._together = together
        self._marked: dict[KeyPath, tuple[Finding, ...]] = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.banner = QLabel(self)
        self.banner.setWordWrap(True)
        self.banner.setTextFormat(Qt.TextFormat.RichText)
        self.banner.setAccessibleName(self.tr("Problems of this node"))
        self.banner.setVisible(False)
        self.head: MaterialHead | None = None
        """What is over the fields of a material of the library: which one it is."""
        layout.addWidget(self.banner)
        self._build(spec.fields, layout)
        layout.addStretch(1)
        self.setAccessibleName(self.tr("Form: {0}").format(spec.title))

    def put_head(self, head: MaterialHead) -> None:
        """Put over the fields which material it is."""
        self.head = head
        layout = self.layout()
        assert isinstance(layout, QVBoxLayout)
        layout.insertWidget(0, head)

    def editor(self, path: KeyPath) -> FieldEditor | None:
        """Return the editor of the field at ``path``."""
        return self.editors.get(path)

    def show_again(self, path: KeyPath) -> None:
        """Show the value that a field has now: another one of the form changed it."""
        editor = self.editors.get(path)
        if editor is not None:
            editor.set_value(self._values(path))

    def label(self, path: KeyPath) -> FieldLabel | None:
        """Return the label of the field at ``path``."""
        return self._labels.get(path)

    def widget_of(self, path: KeyPath) -> QWidget | None:
        """Return what takes the keyboard for the field or the group at ``path``, unfolded."""
        for fold in self.folds:
            if fold.holds(path):
                fold.button.setChecked(True)
        editor = self.editors.get(path)
        if editor is None:
            inside = (e.main or e for p, e in self.editors.items() if p[: len(path)] == path)
            return self.switches.get(path) or self.buttons.get(path) or next(inside, None)
        return editor.main or editor

    def place_of_focus(self) -> int | None:
        """Return which editor of the form, counted from the first, has the keyboard."""
        focus = QApplication.focusWidget()
        for place, editor in enumerate(self.editors.values()):
            if focus is not None and (focus is editor or editor.isAncestorOf(focus)):
                return place
        return None

    @property
    def marked(self) -> dict[KeyPath, tuple[Finding, ...]]:
        """The findings shown at each field."""
        return dict(self._marked)

    def mark(self, findings: Sequence[Finding]) -> None:
        """Show findings at their fields; those of the node itself go to the banner on top.

        A field's label gets the severity's sign and word in its tooltip, and the editor's
        accessible description says what is wrong (never colour alone, ADR 0036 §8).
        """
        here = [item for item in findings if item.path[: len(self.spec.path)] == self.spec.path]
        by_field = self._by_field(here)
        placed = {id(item) for group in by_field.values() for item in group}
        for path, label in self._labels.items():
            spec = self.editors[path].spec
            group = by_field.get(path, ())
            severity = worst(group)
            label.show_severity(severity)
            messages = "\n".join(item.help for item in group)
            label.setToolTip("\n".join(text for text in (messages, _help(spec)) if text))
            self.editors[path].explain(messages or plain(spec.description))
            self.editors[path].show_findings(group)
        for fold in self.folds:
            fold.refresh(worst([i for path, g in by_field.items() if fold.holds(path) for i in g]))
        self._marked = by_field
        if self.head is not None:
            unfit = [i for i in here if i.path[-2:-1] == ("properties",) and i.severity in _WRONG]
            self.head.warn(next((i for i in unfit if self._values(i.path) is None), None))
        rest = [item for item in here if id(item) not in placed]
        if rest:
            self._show_banner(rest)
        self.banner.setVisible(bool(rest))

    def _show_banner(self, findings: Sequence[Finding]) -> None:
        """List problems, each with its sign; the dot of what is missing has its colour."""
        colour = severity_colour("missing", self.palette())
        name = colour.name() if colour is not None else ""
        dot = f'<span style="color:{name}">{SEVERITY_MARKS["missing"]}</span>'
        lines = [
            (dot if item.severity is Severity.MISSING else SEVERITY_MARKS[item.severity])
            + f" {escape(item.said, quote=False)}"
            for item in findings
        ]
        self.banner.setText("<br>".join(lines))
        self.banner.setAccessibleDescription("\n".join(item.said for item in findings))

    def _by_field(self, findings: Sequence[Finding]) -> dict[KeyPath, tuple[Finding, ...]]:
        """Group findings by field, those of the keys a field holds under other names too."""
        owner = {path: path for path in self._labels}
        for path in self._labels:
            owner.update(dict.fromkeys(self.editors[path].spec.holds, path))
        grouped: dict[KeyPath, tuple[Finding, ...]] = {}
        for path, items in field_findings(findings, owner).items():
            grouped[owner[path]] = (*grouped.get(owner[path], ()), *items)
        return grouped

    def _build(self, fields: tuple[FieldSpec, ...], layout: QVBoxLayout) -> None:
        folded = {id(f) for f in fields if f.unread or f.advanced}
        if len(folded) == len(fields) and not any(f.unread for f in fields):
            folded = set()  # nothing else to show
        plain = [f for f in fields if id(f) not in folded and not f.group]
        groups: dict[str, list[FieldSpec]] = {}
        for spec in fields:
            if spec.group and id(spec) not in folded:
                groups.setdefault(spec.group, []).append(spec)
        layout.addLayout(self._rows(plain))
        for title, specs in groups.items():
            box = QGroupBox(title, self)
            box_layout = QVBoxLayout(box)
            box_layout.addLayout(self._rows(specs))
            layout.addWidget(box)
        unread = [f for f in fields if f.unread]
        self._fold(self.tr("Show all: {0} more").format(len(unread)), unread, layout)
        rest = [f for f in fields if id(f) in folded and not f.unread]
        self._fold(self.tr("Advanced"), rest, layout)

    def _fold(self, title: str, fields: list[FieldSpec], layout: QVBoxLayout) -> None:
        if not fields:
            return
        fold = Fold(title, fields, self._values, self)
        inner = QVBoxLayout(fold.inside)
        inner.setContentsMargins(12, 0, 0, 0)
        inner.addLayout(self._rows(fields))
        self.folds.append(fold)
        layout.addWidget(fold)

    def _rows(self, fields: list[FieldSpec]) -> QFormLayout:
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        # A long name goes above its field where the pane is narrow.
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for spec in fields:
            if spec.kind is FieldKind.GROUP:
                box = QGroupBox(spec.title, self)
                box.setToolTip(_help(spec))
                box.setAccessibleName(spec.title)
                inner = QVBoxLayout(box)
                self._build(spec.fields, inner)
                for button in spec.buttons:
                    self._add_button(button, spec, inner)
                if spec.start is not None:
                    self._make_switch(box, spec)
                form.addRow(box)
                continue
            editor = self._editor(spec)
            editor.set_value(self._values(spec.path) if spec.shown is None else spec.shown)
            editor.committed.connect(lambda value, path=spec.path: self.edited.emit(path, value))
            label = FieldLabel(spec.title + (" *" if spec.required else ""), self)
            label.setToolTip(_help(spec))
            editor.set_label(label)
            self.editors[spec.path] = editor
            self._labels[spec.path] = label
            if spec.kind in _TABLES:  # they take the whole width
                form.addRow(label)
                form.addRow(editor)
            else:
                form.addRow(label, editor)
        return form

    def _add_button(self, button: EntryButton, spec: FieldSpec, layout: QVBoxLayout) -> None:
        """Add the button of a group that adds an entry to it, or takes it out."""
        widget = QPushButton(button.text, self)
        widget.setAccessibleName(button.name)
        widget.setToolTip(button.name)
        widget.clicked.connect(lambda _checked=False: self.edited.emit(button.path, button.edit))
        self.buttons[spec.path] = widget
        layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignLeft)

    def _make_switch(self, box: QGroupBox, spec: FieldSpec) -> None:
        """Let a group be turned on, with its starting value, and off, taking its key out."""
        box.setCheckable(True)
        box.setChecked(spec.on)
        box.setAccessibleDescription(plain(spec.description))
        box.toggled.connect(
            lambda on, spec=spec: self.edited.emit(spec.path, spec.start if on else REMOVE)
        )
        self.switches[spec.path] = box

    def _editor(self, spec: FieldSpec) -> FieldEditor:
        if spec.kind is FieldKind.TEXT:
            return TextEditor(spec, self)
        if spec.kind is FieldKind.LIST:
            return ListEditor(spec, self)
        if spec.kind is FieldKind.SUGGESTION:
            return SuggestionEditor(spec, self)
        if spec.kind is FieldKind.DIRECTION:
            return DirectionEditor(spec, self)
        if spec.kind in (FieldKind.NUMBER, FieldKind.INTEGER):
            return NumberEditor(spec, self)
        if spec.kind is FieldKind.BOOLEAN:
            return BooleanEditor(spec, self)
        if spec.kind is FieldKind.CHOICE:
            return ChoiceEditor(spec, self)
        if spec.kind is FieldKind.NAMES:
            return NamesEditor(spec, self._names, self, together=self._together)
        if spec.kind is FieldKind.QUANTITY:
            against = self._variables(spec) if self._variables is not None else ()
            return QuantityEditor(spec, self, variables=against)
        if spec.kind is FieldKind.SWEEP:
            from omphys_gui.qt.sweep_form import SweepEditor  # built on this module's editors

            return SweepEditor(spec, self._values, self)
        if spec.kind is FieldKind.OUTLINE:
            from omphys_gui.qt.outline_form import OutlineEditor

            return OutlineEditor(spec, self._values, self)
        if spec.kind in (FieldKind.SIDES, FieldKind.INTERFACES):
            from omphys_gui.qt.geometry_tables import InterfacesEditor, SidesEditor

            table = SidesEditor if spec.kind is FieldKind.SIDES else InterfacesEditor
            return table(spec, self._values, self)
        if spec.kind is FieldKind.REFINEMENTS:
            from omphys_gui.qt.refinement_table import RefinementsEditor

            return RefinementsEditor(spec, self._values, self)
        return YamlEditor(spec, self)


def _single(owner: FieldEditor, widget: QWidget) -> None:
    layout = QHBoxLayout(owner)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(widget)
    owner.set_main(widget)


def _same(a: Any, b: Any) -> bool:
    if a is REMOVE or b is REMOVE:
        return a is b
    return bool(type(a) is type(b) and a == b) or _written(a) == _written(b)


def _help(spec: FieldSpec) -> str:
    """Return the help of a field, with what the model file calls it."""
    return with_file_name(plain(spec.description), spec.in_file)


def _values_help(editor: QWidget, spec: FieldSpec) -> str:
    rule = editor.tr("Values: a comma and a space between them, a point for decimals: 1.5, 2")
    return "\n".join(filter(None, (_help(spec), rule)))


def _items(line: QLineEdit, text: str) -> list[str]:
    """Split the values typed on a line; say what to write if one can be read in two ways."""
    items = [item for item in split_values(text) if item]
    if unclear := next(filter(two_ways, items), ""):
        tell(line, tr(TWO_WAYS).format(unclear))
    return items


def _written(value: Any) -> str:
    """Text of a choice as the model file writes it: a flag is ``true`` or ``false``."""
    if value is None:
        return ""
    return str(value).lower() if isinstance(value, bool) else str(value)


def _is_number(text: str) -> bool:
    try:
        float(text)
    except ValueError:
        return False
    return True


def _yaml_text(value: Any) -> str:
    if value is None:
        return ""
    yaml = YAML(typ="rt")
    yaml.width = 4096
    stream = io.StringIO()
    yaml.dump(value, stream)
    text = stream.getvalue()
    return text[:-5] if text.endswith("\n...\n") else text

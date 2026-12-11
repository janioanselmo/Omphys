"""The main window: model tree, settings, YAML text, 3D view, problems and log (ADR 0036)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, Qt, QTimer
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QTabWidget,
    QTreeView,
    QWidget,
)

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import apply_edit, form_at, known_names
from omphys_gui.model.outline import OutlineNode, find, outline
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.qt.forms import FormWidget
from omphys_gui.qt.panels import (
    LogPanel,
    ProblemRow,
    ProblemsPanel,
    SettingsPanel,
    ViewPlaceholder,
    monospace,
)
from omphys_gui.qt.workers import SchemaLoader

PATH_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data role of the tree holding the node's key path (JSON: Qt makes tuples lists)."""

TEXT_DEBOUNCE_MS = 300
"""Wait after the last keystroke in the YAML tab before the tree is rebuilt (ADR 0036 §4)."""

MODEL_FILTER = "Omphys model (*.yaml *.yml);;All files (*)"


class MainWindow(QMainWindow):
    """The Omphys main window.

    Parameters
    ----------
    document : ModelDocument, optional
        The model to show; a new model by default.
    schema : Mapping, optional
        The complete model schema (``api.model_schema(modules=True)``). When omitted it is
        loaded in a worker thread (a few seconds: the modules are imported), and the forms
        appear when it is ready.
    load_schema : bool, optional
        Whether to load the schema when ``schema`` is not given (tests turn it off).
    """

    def __init__(
        self,
        document: ModelDocument | None = None,
        schema: Mapping[str, Any] | None = None,
        *,
        load_schema: bool = True,
    ) -> None:
        super().__init__()
        self._document = document or ModelDocument()
        self._nodes: tuple[OutlineNode, ...] = ()
        self._selected: KeyPath | None = ()
        self._shown: KeyPath | bool | None = False
        self._filling = False
        self._index: SchemaIndex | None = SchemaIndex(schema) if schema is not None else None
        self._loader: SchemaLoader | None = None

        self.tree_model = QStandardItemModel(self)
        self.tree = QTreeView(self)
        self.tree.setModel(self.tree_model)
        self.tree.setHeaderHidden(True)
        self.tree.setAccessibleName(self.tr("Model tree"))
        self.tree.selectionModel().currentChanged.connect(self._tree_current_changed)

        self.settings = SettingsPanel(self)
        self.yaml_editor = QPlainTextEdit(self)
        self.yaml_editor.setFont(monospace())
        self.yaml_editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.yaml_editor.setAccessibleName(self.tr("Model as YAML text"))
        self.yaml_editor.textChanged.connect(self._yaml_edited)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self.settings, self.tr("&Settings"))
        self.tabs.addTab(self.yaml_editor, self.tr("&YAML"))
        self.view = ViewPlaceholder(self)
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        splitter.addWidget(self.tabs)
        splitter.addWidget(self.view)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        self.setCentralWidget(splitter)

        self.problems = ProblemsPanel(self)
        self.problems.activated_problem.connect(self.go_to_problem)
        self.log = LogPanel(self)
        self.tree_dock = self._dock(
            self.tr("Model"), self.tree, Qt.DockWidgetArea.LeftDockWidgetArea
        )
        self.problems_dock = self._dock(
            self.tr("Problems"), self.problems, Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.log_dock = self._dock(
            self.tr("Log"), self.log, Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.tabifyDockWidget(self.problems_dock, self.log_dock)
        self.problems_dock.raise_()

        self._text_timer = QTimer(self)
        self._text_timer.setSingleShot(True)
        self._text_timer.setInterval(TEXT_DEBOUNCE_MS)
        self._text_timer.timeout.connect(self.refresh)

        self._make_menus()
        self.resize(1200, 800)
        self._show_document()
        if self._index is None and load_schema:
            self._loader = SchemaLoader(self)
            self._loader.loaded.connect(self.set_schema)
            self._loader.failed.connect(
                lambda message: self.log.write(self.tr("No forms: {0}").format(message))
            )
            self.log.write(self.tr("Reading the installed modules..."))
            self._loader.start()

    # ------------------------------------------------------------------ state
    @property
    def document(self) -> ModelDocument:
        """The model being edited."""
        return self._document

    @property
    def nodes(self) -> tuple[OutlineNode, ...]:
        """The top-level nodes of the tree, as shown."""
        return self._nodes

    @property
    def selected_path(self) -> KeyPath | None:
        """The key path of the selected tree node, or ``None``."""
        return self._selected

    @property
    def schema_index(self) -> SchemaIndex | None:
        """The complete model schema, once loaded."""
        return self._index

    @property
    def form(self) -> FormWidget | None:
        """The form shown for the selected node, if any."""
        form = self.settings.form
        return form if isinstance(form, FormWidget) else None

    def set_schema(self, schema: Mapping[str, Any]) -> None:
        """Use a complete model schema: the forms appear."""
        self._index = SchemaIndex(schema)
        self.log.write(self.tr("Forms ready."))
        self._show_selected(force=True)

    # ------------------------------------------------------------------ files
    def new_model(self) -> None:
        """Start a new model (after asking to save the current one if it changed)."""
        if self.confirm_discard():
            self.set_document(ModelDocument())

    def open_file(self, path: str | Path | None = None) -> bool:
        """Open a model file, asking for it when ``path`` is ``None``."""
        if not self.confirm_discard():
            return False
        if path is None:
            path = self.ask_open_path()
            if path is None:
                return False
        try:
            document = ModelDocument.open(path)
        except (OSError, UnicodeDecodeError) as error:
            self.report_error(self.tr("Cannot open {0}: {1}").format(path, error))
            return False
        self.set_document(document)
        self.log.write(self.tr("Opened {0}").format(document.path))
        return True

    def save(self) -> bool:
        """Save the model to its file, asking where for a new model."""
        if self._document.path is None:
            return self.save_as()
        return self._save_to(self._document.path)

    def save_as(self, path: str | Path | None = None) -> bool:
        """Save the model to another file, asking for it when ``path`` is ``None``."""
        if path is None:
            path = self.ask_save_path()
            if path is None:
                return False
        return self._save_to(Path(path))

    def _save_to(self, path: Path) -> bool:
        self._flush_text()
        try:
            written = self._document.save(path)
        except OSError as error:
            self.report_error(self.tr("Cannot save {0}: {1}").format(path, error))
            return False
        self.log.write(self.tr("Saved {0}").format(written))
        self._update_title()
        return True

    def set_document(self, document: ModelDocument) -> None:
        """Show another model."""
        self._document = document
        self._selected = ()
        self._show_document()

    # ------------------------------------------------------------------ dialogs
    def ask_open_path(self) -> Path | None:
        """Ask for a model file to open (a dialog; tests replace it)."""
        name, _ = QFileDialog.getOpenFileName(
            self, self.tr("Open model"), str(self._document.base_folder), self.tr(MODEL_FILTER)
        )
        return Path(name) if name else None

    def ask_save_path(self) -> Path | None:
        """Ask where to save the model (a dialog; tests replace it)."""
        start = self._document.path or self._document.base_folder / "model.yaml"
        name, _ = QFileDialog.getSaveFileName(
            self, self.tr("Save model"), str(start), self.tr(MODEL_FILTER)
        )
        return Path(name) if name else None

    def confirm_discard(self) -> bool:
        """Whether the current model may be replaced: saved, or the user says so."""
        self._flush_text()
        if not self._document.modified or self._document.text == ModelDocument().text:
            return True
        answer = QMessageBox.question(
            self,
            self.tr("Unsaved changes"),
            self.tr("Save the changes to {0}?").format(self._document.title),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def report_error(self, message: str) -> None:
        """Tell the user something failed: in the log and in a message box."""
        self.log.write(message)
        QMessageBox.warning(self, self.tr("Omphys"), message)

    # ------------------------------------------------------------------ tree
    def refresh(self) -> None:
        """Rebuild the tree and the problems from the document."""
        self._text_timer.stop()
        self._nodes = outline(self._document.data)
        self._fill_tree()
        self._show_syntax_problem()
        self._show_selected(force=True)
        self._update_title()

    def select_path(self, path: KeyPath) -> None:
        """Select the deepest tree node that holds ``path``."""
        node = find(self._nodes, path)
        if node is None:
            return
        index = self._index_of(node.path)
        if index is not None:
            self.tree.setCurrentIndex(index)
            self.tree.scrollTo(index)

    def go_to_problem(self, row: ProblemRow) -> None:
        """Show where a problem is: its node in the tree, else its line in the YAML tab."""
        if row.path:
            self.select_path(row.path)
            self.tabs.setCurrentWidget(self.settings)
        elif row.line is not None:
            self.tabs.setCurrentWidget(self.yaml_editor)
            block = self.yaml_editor.document().findBlockByLineNumber(row.line - 1)
            cursor = self.yaml_editor.textCursor()
            cursor.setPosition(block.position() + max((row.column or 1) - 1, 0))
            self.yaml_editor.setTextCursor(cursor)
            self.yaml_editor.setFocus()

    def _fill_tree(self) -> None:
        selected = self._selected
        self._filling = True
        try:
            self._fill_tree_items(selected)
        finally:
            self._filling = False
        self._selected = self._current_path()

    def _current_path(self) -> KeyPath | None:
        index = self.tree.currentIndex()
        return path_of(index.data(PATH_ROLE)) if index.isValid() else None

    def _fill_tree_items(self, selected: KeyPath | None) -> None:
        self.tree_model.clear()
        root = self.tree_model.invisibleRootItem()
        for node in self._nodes:
            root.appendRow(_item(node))
        self.tree.expandToDepth(1)
        if selected is not None:
            index = self._index_of(selected)
            if index is None:
                holder = find(self._nodes, selected)
                index = self._index_of(holder.path) if holder is not None else None
            if index is not None:
                self.tree.setCurrentIndex(index)

    def _index_of(self, path: KeyPath) -> QModelIndex | None:
        pending = [self.tree_model.item(row) for row in range(self.tree_model.rowCount())]
        while pending:
            item = pending.pop()
            if path_of(item.data(PATH_ROLE)) == path:
                return item.index()
            pending.extend(item.child(row) for row in range(item.rowCount()))
        return None

    def _tree_current_changed(self, current: QModelIndex, _previous: QModelIndex) -> None:
        if self._filling:
            return
        self._selected = path_of(current.data(PATH_ROLE)) if current.isValid() else None
        self._show_selected()

    def _show_selected(self, *, force: bool = False) -> None:
        if not force and self._shown == self._selected:
            return
        self._shown = self._selected
        node = None
        if self._selected is not None:
            node = next(
                (n for root in self._nodes for n in root.walk() if n.path == self._selected), None
            )
        value = self._document.value(node.path) if node is not None else None
        form = None
        help_text = ""
        if node is not None and self._index is not None and self._document.data is not None:
            spec = form_at(self._index, self._document.data, node.path)
            help_text = spec.description
            form = FormWidget(
                spec,
                lambda path: self._document.value(path),
                lambda picks: known_names(self._document.data, picks),
            )
            form.edited.connect(self._form_edited)
        self.settings.show_node(node, value, form, help_text)

    def _form_edited(self, path: KeyPath, value: Any) -> None:
        if self._index is None:
            return
        try:
            reshaped = apply_edit(self._document, self._index, path, value)
        except DocumentError as error:
            self.report_error(str(error))
            return
        self._sync_text()
        self._nodes = outline(self._document.data)
        self._fill_tree()
        self._update_title()
        if reshaped:
            QTimer.singleShot(0, lambda: self._show_selected(force=True))

    # ------------------------------------------------------------------ YAML tab
    def _yaml_edited(self) -> None:
        self._document.set_text(self.yaml_editor.toPlainText())
        self._update_title()
        self._text_timer.start()

    def _flush_text(self) -> None:
        if self._text_timer.isActive():
            self.refresh()

    def _show_document(self) -> None:
        self._sync_text()
        self.refresh()

    def _sync_text(self) -> None:
        """Show the document's text in the YAML tab, keeping the scroll position."""
        bar = self.yaml_editor.verticalScrollBar()
        position = bar.value()
        self.yaml_editor.blockSignals(True)
        self.yaml_editor.setPlainText(self._document.text)
        self.yaml_editor.blockSignals(False)
        bar.setValue(position)

    def _show_syntax_problem(self) -> None:
        problem = self._document.syntax_problem
        rows = []
        if problem is not None:
            rows.append(ProblemRow("error", problem.message, (), problem.line, problem.column))
        self.problems.show_problems(rows)

    # ------------------------------------------------------------------ window
    def _dock(self, title: str, widget: QWidget, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(title)
        dock.setWidget(widget)
        self.addDockWidget(area, dock)
        return dock

    def _make_menus(self) -> None:
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        for text, shortcut, slot in (
            (self.tr("&New"), QKeySequence.StandardKey.New, self.new_model),
            (self.tr("&Open..."), QKeySequence.StandardKey.Open, self.open_file),
            (self.tr("&Save"), QKeySequence.StandardKey.Save, self.save),
            (self.tr("Save &as..."), QKeySequence.StandardKey.SaveAs, self.save_as),
        ):
            action = QAction(text, self)
            action.setShortcut(shortcut)
            action.triggered.connect(lambda _checked=False, slot=slot: slot())
            file_menu.addAction(action)
        file_menu.addSeparator()
        quit_action = QAction(self.tr("&Quit"), self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        view_menu = self.menuBar().addMenu(self.tr("&View"))
        for dock in (self.tree_dock, self.problems_dock, self.log_dock):
            view_menu.addAction(dock.toggleViewAction())

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        about = QAction(self.tr("&About Omphys"), self)
        about.triggered.connect(self._about)
        help_menu.addAction(about)

    def _about(self) -> None:
        from omphys import __version__

        QMessageBox.about(
            self,
            self.tr("About Omphys"),
            self.tr(
                "Omphys {0}: open-source multiphysics simulation.\n"
                "Interface preview (ADR 0036). BSD-3-Clause."
            ).format(__version__),
        )

    def _update_title(self) -> None:
        name = self._document.path.name if self._document.path else self.tr("untitled")
        self.setWindowTitle(f"{name}[*] - Omphys")
        self.setWindowModified(self._document.modified)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt's name)
        """Ask to save a changed model before closing."""
        if self.confirm_discard():
            event.accept()
        else:
            event.ignore()


def _item(node: OutlineNode) -> QStandardItem:
    item = QStandardItem(node.label)
    item.setEditable(False)
    item.setData(json.dumps(list(node.path)), PATH_ROLE)
    item.setToolTip(node.detail or node.label)
    item.setAccessibleText(f"{node.label} {node.detail}".strip())
    for child in node.children:
        item.appendRow(_item(child))
    return item


def path_of(data: Any) -> KeyPath | None:
    """Return the key path stored in a tree item, or ``None``."""
    if not isinstance(data, str):
        return None
    return tuple(json.loads(data))


def application() -> QApplication:
    """Return the running Qt application, making one when there is none."""
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    app = QApplication([])
    app.setApplicationName("Omphys")
    app.setOrganizationName("Omphys")
    return app

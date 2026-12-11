"""The main window: model tree, settings, YAML text, 3D view, problems and log (ADR 0036)."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, QSettings, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QColor,
    QKeySequence,
    QStandardItem,
    QStandardItemModel,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDockWidget,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QSplitter,
    QTabWidget,
    QTreeView,
    QWidget,
)

from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.forms import apply_edit, form_at, known_names
from omphys_gui.model.outline import OutlineNode, find, outline
from omphys_gui.model.run import EngineSettings, RunProgress, runner_config
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.validation import Finding, Severity, ValidationResult, node_marks
from omphys_gui.qt.forms import FormWidget
from omphys_gui.qt.panels import (
    SEVERITY_MARKS,
    LogPanel,
    ProblemRow,
    ProblemsPanel,
    SettingsPanel,
    ViewPlaceholder,
    monospace,
)
from omphys_gui.qt.run import EngineDialog, RunWorker, model_arguments
from omphys_gui.qt.workers import SchemaLoader, ValidationWorker
from omphys_runner import OutputLine, RunOutcome, engine_file
from omphys_runner.progress import ProgressEvent, RunError, RunWarning

PATH_ROLE = Qt.ItemDataRole.UserRole + 1
"""Item data role of the tree holding the node's key path (JSON: Qt makes tuples lists)."""

LABEL_ROLE = Qt.ItemDataRole.UserRole + 2
"""Item data role holding the node's label without its marker."""

DETAIL_ROLE = Qt.ItemDataRole.UserRole + 3
"""Item data role holding the node's detail text."""

VALIDATION_DEBOUNCE_MS = 300
"""Wait after the last edit before the model is checked (ADR 0036 §4)."""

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
    live_validation : bool, optional
        Whether to check the model in a worker 300 ms after each edit (ADR 0036 §4).
    engine_settings : EngineSettings, optional
        How to reach the engine; read from the saved settings when omitted.
    """

    def __init__(
        self,
        document: ModelDocument | None = None,
        schema: Mapping[str, Any] | None = None,
        *,
        load_schema: bool = True,
        live_validation: bool = True,
        engine_settings: EngineSettings | None = None,
    ) -> None:
        super().__init__()
        self._document = document or ModelDocument()
        self._nodes: tuple[OutlineNode, ...] = ()
        self._selected: KeyPath | None = ()
        self._shown: KeyPath | bool | None = False
        self._filling = False
        self._index: SchemaIndex | None = SchemaIndex(schema) if schema is not None else None
        self._loader: SchemaLoader | None = None
        self._generation = 0
        self._findings: tuple[Finding, ...] = ()
        self._marks: dict[KeyPath, Severity] = {}
        self._result: ValidationResult | None = None
        self._result_generation = -1
        self._validator = ValidationWorker(self) if live_validation else None
        self._save_settings = engine_settings is None
        self.engine_settings = engine_settings or _load_engine_settings()
        self.run_popen: Callable[..., Any] | None = None
        """Process factory of runs (``subprocess.Popen``); tests put a fake engine here."""
        self.run_progress = RunProgress()
        self.last_outcome: RunOutcome | None = None
        self._run_active = False
        self._runner = RunWorker(self)
        self._runner.item.connect(self._run_item)
        self._runner.finished.connect(self._run_finished)
        self._runner.failed.connect(self._run_failed)
        if self._validator is not None:
            self._validator.finished.connect(self._validated)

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
        self._validation_timer = QTimer(self)
        self._validation_timer.setSingleShot(True)
        self._validation_timer.setInterval(VALIDATION_DEBOUNCE_MS)
        self._validation_timer.timeout.connect(self.validate_now)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setMaximumWidth(240)
        self.progress_bar.setAccessibleName(self.tr("Run progress"))
        self.progress_bar.setVisible(False)
        self.run_label = QLabel(self)
        self.run_label.setAccessibleName(self.tr("Run status"))
        self.statusBar().addPermanentWidget(self.run_label)
        self.statusBar().addPermanentWidget(self.progress_bar)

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

    @property
    def findings(self) -> tuple[Finding, ...]:
        """The problems, warnings and notes shown (the latest check)."""
        return self._findings

    @property
    def marks(self) -> dict[KeyPath, Severity]:
        """The tree nodes that carry a marker, with the worst severity under each."""
        return dict(self._marks)

    @property
    def last_result(self) -> ValidationResult | None:
        """The latest validation result, or ``None`` before the first."""
        return self._result

    def validate_now(self) -> None:
        """Check the model now, in the worker (results older than the text are dropped)."""
        self._validation_timer.stop()
        if self._validator is None:
            return
        self._generation += 1
        origin = str(self._document.path) if self._document.path else self._document.title
        self._validator.request(
            self._generation, self._document.text, self._document.base_folder, origin
        )
        self.statusBar().showMessage(self.tr("Checking the model..."))

    def _schedule_validation(self) -> None:
        self._generation += 1  # a check already running is now stale
        self._validation_timer.start()

    def _validated(self, generation: int, result: ValidationResult) -> None:
        if generation != self._generation:
            return
        self._result = result
        self._result_generation = generation
        if result.failure:
            self.log.write(self.tr("Validation failed: {0}").format(result.failure))
        self._show_findings(result.findings)
        self.statusBar().showMessage(result.summary())

    def _show_findings(self, findings: tuple[Finding, ...]) -> None:
        self._findings = findings
        self.problems.show_problems(
            [ProblemRow(i.severity.value, i.message, i.path, i.line, i.column) for i in findings]
        )
        self._marks = node_marks(findings, self._nodes)
        self._apply_marks()
        if self.form is not None:
            self.form.mark(findings)

    def _apply_marks(self) -> None:
        pending = [self.tree_model.item(row) for row in range(self.tree_model.rowCount())]
        while pending:
            item = pending.pop()
            pending.extend(item.child(row) for row in range(item.rowCount()))
            path = path_of(item.data(PATH_ROLE))
            label = str(item.data(LABEL_ROLE))
            detail = str(item.data(DETAIL_ROLE) or "")
            severity = self._marks.get(path) if path is not None else None
            if severity is None:
                item.setText(label)
                item.setToolTip(detail or label)
                item.setAccessibleText(f"{label} {detail}".strip())
                item.setData(None, Qt.ItemDataRole.ForegroundRole)
                continue
            item.setText(f"{SEVERITY_MARKS[severity]} {label}")
            item.setToolTip(f"{detail or label}\n{severity.value} here or below")
            item.setAccessibleText(f"{label} {detail}, {severity.value}".strip())
            colour = "#b00020" if severity is Severity.ERROR else "#8a5a00"
            item.setForeground(
                QBrush(QColor(colour)) if severity is not Severity.NOTE else QBrush()
            )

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

    def confirm_abort(self) -> bool:
        """Whether to abort the run going on to close the window (a dialog; tests replace it)."""
        answer = QMessageBox.question(
            self, self.tr("Run going on"), self.tr("Abort the run and close?")
        )
        return answer == QMessageBox.StandardButton.Yes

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
        problem = self._document.syntax_problem
        if problem is not None:  # at once; the check that follows says the same
            self._show_findings(
                (Finding(Severity.ERROR, problem.message, (), problem.line, problem.column),)
            )
        self._show_selected(force=True)
        self._update_title()
        self._schedule_validation()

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
        self._marks = node_marks(self._findings, self._nodes)
        self._apply_marks()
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
            form.mark(self._findings)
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
        self._schedule_validation()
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
        self._findings = ()
        self._result = None
        self.refresh()
        self.validate_now()

    def _sync_text(self) -> None:
        """Show the document's text in the YAML tab, keeping the scroll position."""
        bar = self.yaml_editor.verticalScrollBar()
        position = bar.value()
        self.yaml_editor.blockSignals(True)
        self.yaml_editor.setPlainText(self._document.text)
        self.yaml_editor.blockSignals(False)
        bar.setValue(position)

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

        run_menu = self.menuBar().addMenu(self.tr("&Run"))
        self.run_action = QAction(self.tr("&Run model"), self)
        self.run_action.setShortcut(QKeySequence(Qt.Key.Key_F5))
        self.run_action.triggered.connect(lambda _checked=False: self.run_model())
        self.abort_action = QAction(self.tr("&Abort run"), self)
        self.abort_action.setShortcut(QKeySequence("Shift+F5"))
        self.abort_action.setEnabled(False)
        self.abort_action.triggered.connect(self.abort_run)
        engine_action = QAction(self.tr("&Engine settings..."), self)
        engine_action.triggered.connect(self.edit_engine_settings)
        for action in (self.run_action, self.abort_action):
            run_menu.addAction(action)
        run_menu.addSeparator()
        run_menu.addAction(engine_action)
        toolbar = self.addToolBar(self.tr("Run"))
        toolbar.setObjectName("run")
        toolbar.addAction(self.run_action)
        toolbar.addAction(self.abort_action)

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

    # ------------------------------------------------------------------ runs
    @property
    def running(self) -> bool:
        """Whether a run is going on (from its start to its outcome, in the GUI thread)."""
        return self._run_active

    def run_model(self) -> bool:
        """Run the model in the engine (``omphys run`` or ``sweep``), after saving it.

        The model must be free of errors (live validation); a model never saved is saved
        first, a changed one is saved to its file.

        Returns
        -------
        bool
            Whether the run started.
        """
        if self.running:
            return False
        self._flush_text()
        result = self._result
        if result is None or self._result_generation != self._generation:  # edits not checked
            from omphys_gui.model.validation import validate

            result = validate(self._document.text, self._document.base_folder)
            self._validated(self._generation, result)
        if not result.ok:
            self.problems_dock.raise_()
            self.report_error(self.tr("The model has errors: fix them before running it."))
            return False
        if (self._document.path is None or self._document.modified) and not self.save():
            return False
        self.run_progress = RunProgress()
        self.last_outcome = None
        path = self._document.path
        assert path is not None
        try:
            engine = engine_file.read()
        except engine_file.EngineFileError as error:
            self.log.write(self.tr("Engine file ignored: {0}").format(error))
            engine = None
        config = runner_config(self.engine_settings, engine)
        arguments = model_arguments(path, sweep=self._document.value(("sweep",)) is not None)
        try:
            command = self._runner.start(
                config,
                arguments,
                str(path.parent),
                processes=self.engine_settings.processes,
                popen=self.run_popen,
            )
        except (OSError, ValueError) as error:
            self.report_error(self.tr("Cannot start the engine: {0}").format(error))
            return False
        self._run_active = True
        self.log.write("$ " + " ".join(command))
        self.log_dock.raise_()
        self.run_action.setEnabled(False)
        self.abort_action.setEnabled(True)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.run_label.setText(self.tr("starting the engine..."))
        return True

    def abort_run(self) -> None:
        """Stop the run and the whole process tree."""
        if self.running:
            self.log.write(self.tr("Aborting the run..."))
            self._runner.cancel()

    def edit_engine_settings(self) -> None:
        """Show the engine settings (and check the engine)."""
        try:
            engine = engine_file.read()
        except engine_file.EngineFileError:
            engine = None
        dialog = EngineDialog(self.engine_settings, engine, str(self._document.base_folder), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.engine_settings = dialog.settings()
            if self._save_settings:
                _store_engine_settings(self.engine_settings)

    def _run_item(self, item: object) -> None:
        if isinstance(item, OutputLine):
            self.log.write(item.text if item.stream == "stdout" else f"! {item.text}")
            return
        if not isinstance(item, ProgressEvent):
            return
        self.run_progress.update(item)
        if isinstance(item, RunWarning | RunError):
            self.log.write(f"{item.name}: {item.message}")
        self.progress_bar.setValue(round(self.run_progress.fraction * 1000))
        self.run_label.setText(self.run_progress.text)

    def _run_finished(self, outcome: RunOutcome) -> None:
        self.last_outcome = outcome
        self._run_ended()
        if outcome.ok:
            self.progress_bar.setValue(1000)
            where = outcome.manifest or outcome.output_dir or ""
            self.log.write(self.tr("Finished: {0}").format(where))
            self.run_label.setText(self.tr("finished"))
        elif self._runner.cancelled or outcome.process.cancelled:
            self.log.write(self.tr("Run aborted."))
            self.run_label.setText(self.tr("aborted"))
        else:
            for error in outcome.errors:
                self.log.write(f"error: {error.message}")
            code = outcome.process.code
            self.log.write(self.tr("Run failed (exit code {0}).").format(code))
            self.run_label.setText(self.tr("failed"))

    def _run_failed(self, message: str) -> None:
        self._run_ended()
        self.run_label.setText(self.tr("failed"))
        self.report_error(self.tr("The run could not be followed: {0}").format(message))

    def _run_ended(self) -> None:
        self._run_active = False
        self.run_action.setEnabled(True)
        self.abort_action.setEnabled(False)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt's name)
        """Ask to save a changed model before closing (and stop a run going on)."""
        if self.running:
            if not self.confirm_abort():
                event.ignore()
                return
            self._runner.cancel()
        if self.confirm_discard():
            self._validation_timer.stop()
            if self._validator is not None:
                self._validator.shutdown()
            event.accept()
        else:
            event.ignore()


def _item(node: OutlineNode) -> QStandardItem:
    item = QStandardItem(node.label)
    item.setEditable(False)
    item.setData(json.dumps(list(node.path)), PATH_ROLE)
    item.setData(node.label, LABEL_ROLE)
    item.setData(node.detail, DETAIL_ROLE)
    item.setToolTip(node.detail or node.label)
    item.setAccessibleText(f"{node.label} {node.detail}".strip())
    for child in node.children:
        item.appendRow(_item(child))
    return item


SETTINGS_KEY = "engine"
"""Key of the engine settings in the GUI's settings store (QSettings)."""


def _load_engine_settings() -> EngineSettings:
    raw = QSettings().value(SETTINGS_KEY, "")
    try:
        values = json.loads(str(raw)) if raw else {}
    except ValueError:
        values = {}
    return EngineSettings.from_dict(values if isinstance(values, dict) else {})


def _store_engine_settings(settings: EngineSettings) -> None:
    QSettings().setValue(SETTINGS_KEY, json.dumps(settings.to_dict()))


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

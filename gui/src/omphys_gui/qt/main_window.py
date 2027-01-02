"""The main window: model tree, settings, YAML text, 3D view, problems and log (ADR 0036)."""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QSettings,
    QSignalBlocker,
    QSize,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QAction,
    QBrush,
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
    QStandardItem,
    QStandardItemModel,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDockWidget,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QStyle,
    QTabWidget,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from omphys.interfaces import yaml_text
from omphys_gui.model import (
    builder,
    exchange_edit,
    freecad,
    geometry_tools,
    guide,
    nodes,
    placing,
    recent,
)
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument
from omphys_gui.model.drawing import Drawing, is_turned, unit_of
from omphys_gui.model.drawing import kinds as drawing_kinds
from omphys_gui.model.drawing import write as write_drawing
from omphys_gui.model.examples import open_example
from omphys_gui.model.forms import (
    REMOVE,
    SWEEP_PATH,
    DocumentEdit,
    FieldSpec,
    apply_edit,
    form_at,
    known_names,
    names_of,
)
from omphys_gui.model.freecad import Choice
from omphys_gui.model.geometry import (
    IMPORT_FILTER,
    PICK_KINDS,
    SHAPE_KINDS,
    Pick,
    Preview,
    PreviewOutcome,
    Proposal,
    add_boundaries,
    add_boundary,
    add_interfaces,
    declared,
    every_copy,
    import_source,
    propose,
    set_source,
    shape_of,
    shape_title,
    shapes_for,
    side_word,
    source_kind,
    unused_name,
)
from omphys_gui.model.graphics import GraphicsCheck
from omphys_gui.model.icons import node_icon
from omphys_gui.model.language import later, tr
from omphys_gui.model.library import (
    LibraryMaterial,
    library_folders,
    library_material,
    library_materials,
    that_have,
    with_library,
)
from omphys_gui.model.messages import in_language, log_line, of_run, translated
from omphys_gui.model.missing import explained, without_material
from omphys_gui.model.names import NAME_RULE, file_name, is_name, names_it
from omphys_gui.model.nodes import Catalog, Offer
from omphys_gui.model.outline import OutlineNode, find, outline, words_of
from omphys_gui.model.outline_edit import OUTLINE
from omphys_gui.model.results import MANIFEST_FILE, SWEEP_FILE, ResultsError, request_vtk
from omphys_gui.model.run import EngineSettings, progress_text, runner_config, sweep_plan
from omphys_gui.model.run_folders import NotKept
from omphys_gui.model.run_model_file import model_of
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.search import Entry, everything
from omphys_gui.model.steps import Step, first_node, states, step_of
from omphys_gui.model.sweep import FAILED
from omphys_gui.model.titles import choice_text, field_title, in_words, plain
from omphys_gui.model.together import Together, together
from omphys_gui.model.transforms import axes as axes_of
from omphys_gui.model.unit_table import System
from omphys_gui.model.uq import UQ_FILE, create_study, open_study
from omphys_gui.model.validation import (
    SEVERITY_WORDS,
    Finding,
    Severity,
    ValidationResult,
    node_marks,
    with_preview,
)
from omphys_gui.model.value_table import Variable, variables
from omphys_gui.qt import language, old_versions
from omphys_gui.qt.assistant import AssistantPage
from omphys_gui.qt.builder import PATH_ROLE, GeometryRows, ModelTree, is_part, path_of
from omphys_gui.qt.conditions import Conditions
from omphys_gui.qt.engine_setup import EngineSetup, this_setup
from omphys_gui.qt.faces import FacesDialog
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.footer import ProblemsFooter
from omphys_gui.qt.forms import FormWidget, NamesEditor, TextEditor
from omphys_gui.qt.freecad import DocumentDialog
from omphys_gui.qt.gallery import GalleryPage
from omphys_gui.qt.geometry_bar import GeometryBar
from omphys_gui.qt.icon import app_icon, icon, identify_to_windows
from omphys_gui.qt.interfaces import InterfacesDialog
from omphys_gui.qt.language import install as install_language
from omphys_gui.qt.materials import MaterialDialog, MaterialHead
from omphys_gui.qt.mesh_check import MeshCheck
from omphys_gui.qt.meshing import Meshing
from omphys_gui.qt.nodes import AddMenus, ModelPanel
from omphys_gui.qt.numbers import counted
from omphys_gui.qt.outline_form import OutlineEditor
from omphys_gui.qt.panels import (
    BESIDE_ROLE,
    MISSING_ROLE,
    SEVERITY_MARKS,
    BesideDelegate,
    LogPanel,
    ProblemRow,
    ProblemsPanel,
    SettingsPanel,
    monospace,
    severity_colour,
    with_file_name,
)
from omphys_gui.qt.preferences import (
    PreferencesDialog,
    choose_appearance,
    stored_appearance,
    use_appearance,
)
from omphys_gui.qt.ready_bar import OfferBar
from omphys_gui.qt.report import ReportMaker
from omphys_gui.qt.run import EnginePanel, RunWorker, model_arguments
from omphys_gui.qt.run_band import RunBand
from omphys_gui.qt.run_folders import ENDING_S, RunKeeper
from omphys_gui.qt.saved_views import SavedViews
from omphys_gui.qt.search import SearchDialog
from omphys_gui.qt.side import SidePanel
from omphys_gui.qt.start import StartPage
from omphys_gui.qt.steps import StepBar
from omphys_gui.qt.sweep import SweepPanel
from omphys_gui.qt.sweep_form import SweepEditor, ask_parameter
from omphys_gui.qt.unit_settings import choose_system, use_stored_system
from omphys_gui.qt.update_bar import UpdateBar
from omphys_gui.qt.updates import Updates
from omphys_gui.qt.updating import Updating, this_program
from omphys_gui.qt.uq import StudyPanel
from omphys_gui.qt.workers import LatestTask, PreviewWorker, SchemaLoader, ValidationWorker
from omphys_gui.view3d.results_widget import ResultsView
from omphys_gui.view3d.widget import GeometryView
from omphys_runner import (
    OutputLine,
    RunnerConfig,
    RunOutcome,
    RunProgress,
    engine_file,
    progress_arguments,
)

if TYPE_CHECKING:
    from omphys.interfaces.api import DocumentReport
from omphys_runner.engine import host_path
from omphys_runner.progress import ProgressEvent, RunError, RunWarning

LABEL_ROLE = Qt.ItemDataRole.UserRole + 2
"""Item data role holding the node's label without its marker."""

DETAIL_ROLE = Qt.ItemDataRole.UserRole + 3
"""Item data role holding the node's detail text."""

HELP_ROLE = Qt.ItemDataRole.UserRole + 4
"""Item data role holding the node's tooltip without its problems."""

VALIDATION_DEBOUNCE_MS = 300
"""Wait after the last edit before the model is checked (ADR 0036 §4)."""

TEXT_DEBOUNCE_MS = 300
"""Wait after the last keystroke in the YAML tab before the tree is rebuilt (ADR 0036 §4)."""

PREVIEW_DEBOUNCE_MS = 800
"""Wait after the last change of the geometry, mesh or parameters before a new preview."""

MODEL_FILTER = "Omphys model (*.yaml *.yml);;All files (*)"

NAMED = {
    "boundaries": later("boundaries"),
    "interfaces": later("interfaces"),
    "regions": later("regions"),
}
"""What a picked face or region may give a name to, to show with ``tr()``."""

LAST_LINES = 8
"""Lines of the engine's output shown when it ends without saying why."""

FORMS_WIDTH = 280
"""Least width of the settings: the forms fit it, long names above their fields."""

RESULTS_FILTER = "Run, sweep or study (manifest.json sweep.json uq.json);;All files (*)"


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
    render_3d : bool, optional
        Whether the 3D view draws in a VTK window (off: only its list of names).
    graphics : GraphicsCheck, optional
        The answer of the OpenGL check, given instead of running it (tests).
    """

    auto_preview = True
    """Whether the geometry preview is rebuilt by itself when the geometry changes."""

    def __init__(
        self,
        document: ModelDocument | None = None,
        schema: Mapping[str, Any] | None = None,
        *,
        load_schema: bool = True,
        live_validation: bool = True,
        engine_settings: EngineSettings | None = None,
        render_3d: bool = True,
        graphics: GraphicsCheck | None = None,
    ) -> None:
        super().__init__()
        use_stored_system()
        self._document = document or ModelDocument()
        self._nodes: tuple[OutlineNode, ...] = ()
        self._selected: KeyPath | None = ()
        self._shown: KeyPath | bool | None = False
        self._filling = False
        self._step = Step.GEOMETRY
        self._seen: dict[Step, KeyPath] = {}
        self._side_open: bool | None = None
        """Whether the user opened or folded the settings in the results, if at all."""
        self._index: SchemaIndex | None = SchemaIndex(schema) if schema is not None else None
        self._catalog = nodes.Catalog(self._index) if self._index is not None else None
        self._loader: SchemaLoader | None = None
        self._generation = 0
        self._findings: tuple[Finding, ...] = ()
        self._marks: dict[KeyPath, Severity] = {}
        self._result: ValidationResult | None = None
        self._result_generation = -1
        self._validator = ValidationWorker(self) if live_validation else None
        self._save_settings = engine_settings is None
        self.write_vtk = _setting_on(VTK_KEY)
        """Whether a run adds ``vtk`` to what the model writes, for the results view."""
        self.engine_settings = engine_settings or _load_engine_settings()
        self.run_popen: Callable[..., Any] | None = None
        """Process factory of runs (``subprocess.Popen``); tests put a fake engine here."""
        self.run_progress = RunProgress()
        self.last_outcome: RunOutcome | None = None
        self._run_active = False
        self._run_broke = False
        """Whether the last run of this model ended with an error."""
        self._at_run: tuple[tuple[str, str], tuple[QWidget | None, str]] = (("", ""), (None, ""))
        """The texts of the model, and the field with the cursor, when the run began."""
        self._its_model: ModelDocument | None = None
        """The model of the results shown, while the window has none."""
        self._log_opened = False
        """Whether the log was opened by a run that failed, not by the user."""
        self._run_document: ModelDocument | None = None
        self._run_panel: SweepPanel | StudyPanel | None = None
        self._last_lines: deque[str] = deque(maxlen=LAST_LINES)
        self._runner = RunWorker(self)
        self._runner.item.connect(self._run_item)
        self._runner.finished.connect(self._run_finished)
        self._runner.failed.connect(self._run_failed)
        if self._validator is not None:
            self._validator.finished.connect(self._validated)
        self._previewer = PreviewWorker(self)
        self._previewer.finished.connect(self._previewed)
        self._reader = LatestTask("omphys-freecad", self)
        self._reader.finished.connect(self._document_read)
        self._report: DocumentReport | None = None
        self._report_key: tuple[Path, int] | None = None
        self._choose_when_read = False
        self._preview_generation = 0
        self._preview_key: str | None = None
        self._last_preview: PreviewOutcome | None = None
        self._requested_key: str | None = None
        self._requested_shapes: Any = None
        self._drawn_shapes: Any = None
        """The shapes of the geometry that the view shows."""
        self._preview_problems: PreviewOutcome | None = None
        self._checked: tuple[Finding, ...] = ()
        self._graphics_logged = False
        self._ready = ""
        """What to say of a model that came complete, until it runs."""
        self._format = ""
        """What was done to a model of an earlier version, or why it stays as it is."""
        self._format_version: object = None
        """The version of the text that this is true of: Undo may bring the other back."""
        self._holding = False
        self._held: list[QWidget | QAction] = []
        self._leaving = False
        self._to_do_when_it_works: list[Callable[[], None]] = []
        self._hidden_at_start: list[QWidget] = []

        self.tree_model = QStandardItemModel(self)
        self.tree = ModelTree(self)
        self.tree.setModel(self.tree_model)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)  # the icons take room; the levels stay apart
        self.tree.setItemDelegate(BesideDelegate(self.tree))
        self.tree.setAccessibleName(self.tr("Model tree"))
        self.tree.selectionModel().currentChanged.connect(self._tree_current_changed)
        self.add_menus = AddMenus(
            self, lambda: self._document.data, lambda: self._selected, lambda: self._catalog
        )
        self.add_menus.add_requested.connect(self.add_node)
        self.add_menus.search_requested.connect(self.search_to_add)
        self.addAction(self.add_menus.search_action)  # its shortcut, with the menus closed
        self.geometry_menu = QMenu(self.tr("&Geometry"), self)
        self.model_panel = ModelPanel(self.tree, self.add_menus, self.geometry_menu, self)
        self.model_panel.rename_requested.connect(self.rename_selected)
        self.model_panel.remove_requested.connect(self.remove_selected)
        self.model_panel.duplicate_requested.connect(self.duplicate_selected)
        self.model_panel.move_requested.connect(self.move_selected)

        self.settings = SettingsPanel(self)
        self.builder = GeometryRows(self.tree)
        self.builder.selection_changed.connect(self._parts_selected)
        self.builder.hidden_changed.connect(self._hide_shapes)
        self.yaml_editor = QPlainTextEdit(self)
        self.yaml_editor.setFont(monospace())
        self.yaml_editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.yaml_editor.setAccessibleName(self.tr("Model as YAML text"))
        self.yaml_editor.setTabChangesFocus(True)  # and YAML takes no tab character
        self.yaml_editor.textChanged.connect(self._yaml_edited)
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self.settings, self.tr("&Settings"))
        self.tabs.addTab(self.yaml_editor, self.tr("&YAML"))
        self.tabs.setAccessibleName(self.tr("Settings and YAML text"))
        self.tabs.setMinimumWidth(FORMS_WIDTH)
        self.view = GeometryView(self, render=render_3d, graphics=graphics)
        self.view.picked.connect(self._picked)
        self.view.area_picked.connect(self._area_picked)
        self.view.takes_regions = self._picks_regions
        self.view.axis_names = lambda: axes_of(self._document.value(("geometry", "space")))
        self.view.pairs = self._interface_pairs
        self.view.all_wanted.connect(lambda: self.builder.hide_shapes(()))
        self.view.names_requested.connect(self.name_faces)
        self.view.interface_requested.connect(lambda place: self.name_interfaces([place]))
        self.geometry_bar = GeometryBar(self)
        self.geometry_bar.create_requested.connect(self.create_shape)
        self.geometry_bar.draw_requested.connect(self.draw_outline)
        self.geometry_bar.combine_requested.connect(self.combine_shapes)
        self.geometry_bar.transform_requested.connect(self.transform_shape)
        self.view.add_tools(self.geometry_bar)
        self.view.placed.connect(self._place_shape)
        self.view.drawn.connect(self._outline_drawn)
        self.view.drawing_given_up.connect(self._show_tools)
        self.meshing = Meshing(self)
        self.conditions = Conditions(self)
        self.model_panel.fill_region = self.conditions.fill_region
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.results_view = ResultsView(self, render=render_3d, graphics=graphics)
        self.results_view.open_requested.connect(self.open_results)
        self.results_view.run_requested.connect(self.run_model)
        self.results_view.readings.keep_button.clicked.connect(lambda _on=False: self.keep_probe())
        if self._index is not None:
            self.results_view.set_titles(self._index.type_title)
        self.results_pages = QTabWidget(self)
        self.results_pages.setAccessibleName(self.tr("Results, sweep and study"))
        self.results_pages.setDocumentMode(True)
        self.results_pages.addTab(self.results_view, self.tr("Resu&lts"))
        self.middle = QStackedWidget(self)
        self.middle.addWidget(self.view)
        self.middle.addWidget(self.results_pages)
        self.mesh_check = MeshCheck(self)
        self._runs = RunKeeper(self)
        self._runs.placed.connect(self._run_placed)
        self._runs.recovered.connect(self._runs_recovered)
        self._ended: RunOutcome | None = None
        self.saved_views = SavedViews(
            self.results_view,
            lambda: self._document,
            self._build,
            lambda: self.results_pages.setCurrentWidget(self.results_view),
            self,
        )
        self.report_maker = ReportMaker(
            self.results_view, lambda: self._document, log=lambda line: self.log.write(line)
        )
        self.sweep_panel = SweepPanel(self)
        self.sweep_panel.point_requested.connect(self.open_results)
        self.results_pages.addTab(self.sweep_panel, self.tr("S&weep"))
        self.study_panel = StudyPanel(lambda: self._document, self)
        self.study_panel.run_requested.connect(self.run_study)
        self.study_panel.save_requested.connect(self.save_study)
        self.study_panel.point_requested.connect(self.open_results)
        self.study_panel.failed.connect(self.report_error)
        for shows in (self.results_view, self.sweep_panel, self.study_panel):
            shows.units_changed.connect(self._show_units)
        self.study_panel.edited.connect(self._update_title)
        self.results_pages.addTab(self.study_panel, self.tr("Sensitivit&y"))
        self._show_sweep_tab(on=False)
        self._show_study_tab(on=False)
        splitter.addWidget(self.middle)
        self.side = SidePanel(self.tabs, splitter, self)
        self.side.toggled.connect(self._side_by_hand)
        self.tabs.currentChanged.connect(lambda _place: self._show_side(by_hand=None))
        splitter.addWidget(self.side)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        scroll = QScrollArea(self)  # only where the screen is too low for the controls
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scroll.setWidget(splitter)
        self.start_page = StartPage(self)
        self.start_page.new_requested.connect(self.new_model)
        self.start_page.open_requested.connect(lambda: self.open_file())
        self.start_page.example_requested.connect(self.open_example)
        self.start_page.recent_requested.connect(self.open_file)
        self.start_page.gallery_requested.connect(self.show_gallery)
        self.start_page.guide_requested.connect(self.show_assistant)
        self.start_page.back_requested.connect(self.leave_start)
        self.gallery: GalleryPage | None = None
        self.assistant: AssistantPage | None = None
        self._work = scroll
        self._pages = QStackedWidget(self)
        self._pages.addWidget(scroll)
        self._pages.addWidget(self.start_page)
        self.update_bar = UpdateBar(self)
        self.updating = Updating(self, self.update_bar, this_program())
        self.engine_setup = EngineSetup(self, self.update_bar, this_setup())
        self.updates = Updates(
            self.update_bar,
            self.engine_in_use,
            updating=self.updating,
            busy=lambda: self.engine_setup.working,
        )
        self.format_bar = OfferBar(
            self.tr("Model updated"), self.tr("Close"), self.tr("Close this message"), "", self
        )
        """What was done to a model of an earlier version, until it is saved or this is closed."""
        self.format_bar.requested.connect(lambda: self._say_format(""))
        self.ready_bar = OfferBar(
            self.tr("The model is ready"),
            self.tr("Run model"),
            self.tr("Run the model (F5)"),
            "run",
            self,
        )
        self.ready_bar.requested.connect(self.run_model)
        self.model_bar = OfferBar(
            self.tr("The model of these results"),
            self.tr("Open its model"),
            self.tr("Open the model of this run too, with these results"),
            "open",
            self,
        )
        self.model_bar.requested.connect(self.open_model_of_results)
        self.run_band = RunBand(self.results_view, self._runs.folders, self)
        """What changed since the run before, over the results."""
        self.results_pages.currentChanged.connect(lambda _place: self._show_band())
        middle = QWidget(self)
        over = QVBoxLayout(middle)
        over.setContentsMargins(0, 0, 0, 0)
        over.setSpacing(0)
        over.addWidget(self.update_bar)
        over.addWidget(self.format_bar)
        over.addWidget(self.ready_bar)
        over.addWidget(self.model_bar)
        over.addWidget(self.run_band)
        over.addWidget(self._pages, 1)
        self.setCentralWidget(middle)

        self.problems = ProblemsPanel(self)
        self.problems.activated_problem.connect(self.go_to_problem)
        self.log = LogPanel(self)
        self.tree_dock = self._dock(
            self.tr("Model"), self.model_panel, Qt.DockWidgetArea.LeftDockWidgetArea
        )
        self.problems_dock = self._dock(
            self.tr("Problems"), self.problems, Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.log_dock = self._dock(
            self.tr("Log"), self.log, Qt.DockWidgetArea.BottomDockWidgetArea
        )
        self.tabifyDockWidget(self.problems_dock, self.log_dock)
        for dock in (self.problems_dock, self.log_dock):
            dock.hide()  # until it is needed: the foot of the window counts the problems

        self._text_timer = QTimer(self)
        self._text_timer.setSingleShot(True)
        self._text_timer.setInterval(TEXT_DEBOUNCE_MS)
        self._text_timer.timeout.connect(self.refresh)
        self._validation_timer = QTimer(self)
        self._validation_timer.setSingleShot(True)
        self._validation_timer.setInterval(VALIDATION_DEBOUNCE_MS)
        self._validation_timer.timeout.connect(self.validate_now)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(PREVIEW_DEBOUNCE_MS)
        self._preview_timer.timeout.connect(self.update_preview)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 1000)
        self.progress_bar.setMaximumWidth(240)
        self.progress_bar.setAccessibleName(self.tr("Run progress"))
        self.progress_bar.setVisible(False)
        self.run_label = QLabel(self)
        self.run_label.setAccessibleName(self.tr("Run status"))
        self.footer = ProblemsFooter(self)
        self.footer.list_requested.connect(lambda: self._bring(self.problems_dock))
        self.footer.problem_requested.connect(self.go_to_problem)
        self.statusBar().addPermanentWidget(self.footer)
        self.statusBar().addPermanentWidget(self.run_label)
        self.statusBar().addPermanentWidget(self.progress_bar)

        self.step_bar = StepBar(self)
        self.step_bar.step_requested.connect(self.go_to_step)
        self._make_menus()
        self.addToolBarBreak()
        self.addToolBar(self.step_bar)
        follow_reading_order(self.model_panel, splitter, self.problems, self.log)
        self._fit_to_screen(splitter)
        self._show_document()
        if self._index is None and load_schema:
            self._loader = SchemaLoader(self)
            self._loader.loaded.connect(self.set_schema)
            self._loader.failed.connect(self._no_schema)
            self.log.write(self.tr("Reading the installed modules..."))
            self._loader.start()

    def _fit_to_screen(self, splitter: QSplitter) -> None:
        """Start as large as useful, inside the screen, with room for the forms."""
        area = self.screen().availableGeometry()
        frame = self.style().pixelMetric(self.style().PixelMetric.PM_TitleBarHeight)
        width, height = min(1280, area.width()), min(800, area.height() - frame)
        self.resize(width, height)
        room = width - self.middle.minimumSizeHint().width() - FORMS_WIDTH * 5 // 4
        tree = max(width // 6, min(self.model_panel.wanted_width(), room))
        self.resizeDocks([self.tree_dock], [tree], Qt.Orientation.Horizontal)
        forms = (width - tree) * 2 // 5
        splitter.setSizes([width - tree - forms, forms])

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
    def catalog(self) -> Catalog | None:
        """What can be added to the model; ``None`` until the modules are read."""
        return self._catalog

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

    def _place(self, finding: Finding) -> str:
        """Return where a problem is, in the words of the tree and of the forms."""

        def label(path: KeyPath) -> str:
            key = str(path[-1])
            if self._index is None:
                return in_words(key)
            schema = self._index.at(self._document.data, path)
            return str(field_title(key, schema))

        return words_of(self._nodes, finding.path, label)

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
        self._show_states()
        self._say_check(self.tr("Checking the model..."))

    def _say_check(self, text: str) -> None:
        """Say how the check goes; not on the start page, where no model is seen."""
        if not self.at_start:
            self.statusBar().showMessage(text)

    def check_model(self) -> None:
        """Check the model now and show the problems, in front of the log."""
        self._flush_text()
        self._bring(self.problems_dock)
        self.validate_now()

    def _bring(self, dock: QDockWidget) -> None:
        """Show a list of the foot of the window, in front of the other."""
        self.leave_start()
        closed = self.problems_dock.isHidden() and self.log_dock.isHidden()
        dock.show()
        dock.raise_()
        if closed:
            self.resizeDocks([dock], [self.height() // 5], Qt.Orientation.Vertical)

    def _schedule_validation(self) -> None:
        self.study_panel.check()  # its parameters are the model's
        self._generation += 1  # a check already running is now stale
        self._show_states()
        self._validation_timer.start()

    def _validated(self, generation: int, result: ValidationResult) -> None:
        if generation != self._generation:
            return
        self._result = result
        self._result_generation = generation
        if result.failure:
            self.log.write(self.tr("Validation failed: {0}").format(result.failure))
        self._show_findings(result.findings)
        self._show_sweep_size()
        if self._only_results:
            self._say_check(self.tr("Results without their model"))
        else:
            self._say_check(replace(result, findings=self._findings).summary())
        if result.earlier and result.ok and not self._text_timer.isActive():
            self._update_typed()

    def _show_findings(self, findings: tuple[Finding, ...]) -> None:
        """Show the check's findings, with what the geometry preview found besides."""
        self._checked = findings
        problem = self._document.syntax_problem
        if problem is not None and (
            problem.only_forms or not any(f.severity is Severity.ERROR for f in findings)
        ):  # else the check has said the same
            wrong = Finding(Severity.ERROR, problem.message, (), problem.line, problem.column)
            findings = (wrong, *findings)
        if self._only_results:  # there is no model yet: nothing lacks in it
            findings = ()
        if self._document.data is not None:
            document = self._document
            findings = tuple(
                exchange_edit.located(item, document.value, document.line_of) for item in findings
            )
            findings = with_preview(findings, self._preview_problems, document.line_of)
            if self._index is not None:
                findings = explained(findings, self._index, document.data, document.line_of)
        findings = translated(findings)  # the last: the steps above read the English
        self._findings = findings
        rows = [
            ProblemRow(
                i.severity.value, i.message, i.path, i.line, i.column, i.detail, self._place(i)
            )
            for i in findings
        ]
        self.problems.show_problems(rows)
        self.footer.show_problems(rows)
        self._marks = node_marks(findings, self._nodes)
        self._apply_marks()
        self._show_states()
        if self.form is not None:
            self.form.mark(findings)
        self._show_tools()
        self._show_run_state()
        self._show_ready()

    def _show_sweep_size(self) -> None:
        """Tell the sweep's editor what the latest check found: its size and values."""
        editor = self.form.editor(SWEEP_PATH) if self.form is not None else None
        result = self._result
        current = result is not None and self._result_generation == self._generation
        if isinstance(editor, SweepEditor) and result is not None and current:
            editor.show_size(result.sweep, result.axes)

    def _apply_marks(self) -> None:
        pending = [self.tree_model.item(row) for row in range(self.tree_model.rowCount())]
        while pending:
            item = pending.pop()
            pending.extend(item.child(row) for row in range(item.rowCount()))
            path = path_of(item.data(PATH_ROLE))
            label = str(item.data(LABEL_ROLE))
            detail = str(item.data(DETAIL_ROLE) or "")
            help_text = str(item.data(HELP_ROLE))
            severity = self._marks.get(path) if path is not None else None
            if path is not None and path[:-1] == builder.SHAPES:
                help_text += "\n" + self.tr("Unticked, the view hides it")
            if severity is None:
                item.setText(label)
                item.setToolTip(help_text)
                item.setAccessibleText(f"{label} {detail}".strip())
                item.setData(None, Qt.ItemDataRole.ForegroundRole)
                item.setData(None, MISSING_ROLE)
                continue
            missing = severity is Severity.MISSING  # it is drawn after the text
            item.setData(missing, MISSING_ROLE)
            item.setText(label if missing else f"{SEVERITY_MARKS[severity]} {label}")
            word = tr(SEVERITY_WORDS[severity])
            said = self.tr("{0} here or below").format(word)
            if path is not None and is_part(path):  # nothing is below: say what it is
                said = "\n".join(f.help for f in self._findings if f.path[: len(path)] == path)
            item.setToolTip(f"{help_text}\n{said}")
            item.setAccessibleText(f"{label} {detail}, {word}".strip())
            colour = None if missing else severity_colour(severity, self.tree.palette())
            item.setData(
                QBrush(colour) if colour is not None else None, Qt.ItemDataRole.ForegroundRole
            )

    def set_schema(self, schema: Mapping[str, Any]) -> None:
        """Use a complete model schema: the forms appear."""
        self._index = SchemaIndex(schema)
        self._catalog = nodes.Catalog(self._index)
        self.results_view.set_titles(self._index.type_title)
        self.log.write(self.tr("Forms ready."))
        self._nodes = self._outline()
        self._fill_tree()
        self._show_findings(self._checked)  # said again, now that the schema tells what is missing
        self._show_selected(force=True)
        self._works()

    def _other_units(self) -> None:
        """Offer and show the units chosen in *Preferences*; the model stays as it is."""
        self._show_selected(force=True)
        self._show_units()

    def _show_units(self) -> None:
        """Show the results in the units wanted now, in every view."""
        for shows in (self.results_view, self.sweep_panel, self.study_panel):
            shows.show_units()

    def _no_schema(self, message: str) -> None:
        self.log.write(self.tr("No forms: {0}").format(message))
        self._to_do_when_it_works.clear()

    def when_it_works(self, do: Callable[[], None]) -> None:
        """Call something once the window can be used, forms included; never if they fail."""
        self._to_do_when_it_works.append(do)
        if self._index is not None or self._loader is None:
            QTimer.singleShot(0, self, self._works)

    def _works(self) -> None:
        waiting, self._to_do_when_it_works = self._to_do_when_it_works, []
        for do in waiting:
            do()

    # ------------------------------------------------------------------ giving place to another
    @property
    def model_path(self) -> Path | None:
        """The file of the model shown."""
        return self._document.path

    @property
    def unsaved(self) -> bool:
        """Whether something would be lost, or asked about, if the window closed now."""
        study = self.study_panel.study
        return (
            self._text_timer.isActive()  # typed, and not yet in the model
            or (self._document.modified and not self._document.untouched)
            or (study is not None and study.modified)
        )

    def hold(self, *, on: bool) -> None:
        """Let nothing be changed, while a new version opens with the same model."""
        if not on:
            for part in self._held:
                part.setEnabled(True)
            self._held = []
        elif not self._held:
            parts: list[QWidget | QAction] = [self.menuBar(), self.statusBar(), self._pages]
            parts += self.findChildren(QToolBar)
            parts += self.findChildren(QDockWidget)
            parts += self.findChildren(QAction)  # their shortcuts
            self._held = [part for part in parts if part.isEnabled()]
            for part in self._held:
                part.setEnabled(False)

    def leave(self) -> bool:
        """Close, after :meth:`hold`: what there was to save was asked before."""
        self._leaving = True
        self._leaving = not self.close()
        return not self._leaving

    # ------------------------------------------------------------------ files
    def new_model(self, space: str = "3d") -> None:
        """Start a new model (after asking to save the current one if it changed)."""
        if self.confirm_discard():
            self.set_document(ModelDocument.new(space))

    def open_example(self, name: str) -> bool:
        """Open an example as a new model, which is saved where the user says."""
        if not self.confirm_discard():
            return False
        try:
            document = open_example(name)
        except (OSError, UnicodeDecodeError) as error:
            self.report_error(self.tr("Cannot open the example {0}: {1}").format(name, error))
            return False
        self.set_document(document)
        self.log.write(self.tr("Opened the example {0}").format(name))
        self._say_ready(
            self.tr(
                "This example is complete: just run it. Omphys asks where to save it, makes the "
                "mesh and shows the result."
            )
        )
        return True

    def _say_ready(self, text: str) -> None:
        """Say that the model came complete, until it runs or another takes its place."""
        self._ready = text
        self._show_ready()

    def _show_ready(self) -> None:
        """Show it while it is true: with something missing or wrong, the foot says what."""
        ready = not self.at_start and all(
            item.severity not in (Severity.ERROR, Severity.MISSING) for item in self._findings
        )
        self.ready_bar.say(self._ready if ready else "")
        told = not self.at_start and self._document.value(VERSION) == self._format_version
        self.format_bar.say(self._format if told else "")
        results, text = self.results_view.results, ""
        if self._its_model is not None and results is not None:
            text = self.tr("These are the results of {0}, and its model is not open.")
        offered = self._only_results and not self.at_start
        self.model_bar.say(text.format(results.model) if results and offered else "")
        self._show_band()

    def _show_band(self) -> None:
        """Say what changed since the run before only where its fields are seen."""
        results = self.middle.currentWidget() is self.results_pages
        self.run_band.show_here(results and not self.at_start and self.page is self.results_view)

    # ------------------------------------------------------------------ start page
    @property
    def at_start(self) -> bool:
        """Whether the start page or the gallery is shown, in place of the model."""
        return self._pages.currentWidget() is not self._work

    def show_start(self) -> None:
        """Show the start page; the model being edited waits behind it."""
        if self.at_start:  # perhaps the gallery
            self._pages.setCurrentWidget(self.start_page)
            return
        self._flush_text()
        page = self.start_page
        page.show_recent(_recent_files())
        page.back_button.setVisible(not self._document.untouched)
        page.draw_again()
        self._hidden_at_start = [
            part
            for part in (self.tree_dock, self.problems_dock, self.log_dock, self.step_bar)
            if not part.isHidden()
        ]
        for part in self._hidden_at_start:
            part.hide()
        self.footer.hide()
        self.ready_bar.hide()
        self.format_bar.hide()
        self.model_bar.hide()
        self.statusBar().clearMessage()
        self._pages.setCurrentWidget(page)
        self.setWindowTitle("Omphys")
        page.guided.setFocus(Qt.FocusReason.OtherFocusReason)

    def show_gallery(self) -> None:
        """Show all the examples, in place of the start page; the page is made the first time."""
        if self.gallery is None:
            self.gallery = GalleryPage(self)
            self.gallery.example_requested.connect(self.open_example)
            self.gallery.back_requested.connect(self.show_start)
            self._pages.addWidget(self.gallery)
        self.show_start()
        self._pages.setCurrentWidget(self.gallery)

    def show_assistant(self) -> None:
        """Show the three questions that make a model, in place of the start page."""
        if self.assistant is None:
            self.assistant = AssistantPage(self._library_here, self)
            self.assistant.model_made.connect(self.take_model)
            self.assistant.back_requested.connect(self.show_start)
            self._pages.addWidget(self.assistant)
        physics = self._catalog.physics({}) if self._catalog is not None else None
        self.assistant.offer({offer.name for offer in physics} if physics is not None else None)
        self.assistant.draw_again()
        self.show_start()
        self._pages.setCurrentWidget(self.assistant)
        self.assistant.goals[self.assistant.goal].setFocus(Qt.FocusReason.OtherFocusReason)

    def _library_here(self) -> tuple[LibraryMaterial, ...]:
        """Return the materials that a new model, which has no file, can have."""
        return library_materials(ModelDocument().base_folder)

    def take_model(self, document: ModelDocument) -> bool:
        """Show a model that was made complete, at its sizes and values."""
        if not self.confirm_discard():
            return False
        self.set_document(document)
        self.select_path((nodes.PARAMETERS,))
        self._say_ready(
            self.tr(
                "Your model is complete: just run it. Omphys asks where to save it, makes the "
                "mesh and shows the result. The sizes and values are in Parameters."
            )
        )
        return True

    def leave_start(self) -> None:
        """Show the model in place of the start page."""
        if not self.at_start:
            return
        self._pages.setCurrentWidget(self._work)
        for part in self._hidden_at_start:
            part.show()
        self.footer.show()
        self._show_ready()
        self._update_title()
        self.tree.setFocus(Qt.FocusReason.OtherFocusReason)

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
        except UnicodeDecodeError as error:
            problem = yaml_text.file_problem(Path(path))
            said = (
                f"{path}: {error}"
                if problem is None
                else self.tr("{0}, line {1}: {2}").format(
                    path, problem.line, in_language(problem.message)
                )
            )
            self.report_error(self.tr("Cannot open {0}").format(said))
            return False
        except OSError as error:
            self.report_error(self.tr("Cannot open {0}: {1}").format(path, error))
            return False
        self.set_document(document)
        self.log.write(self.tr("Opened {0}").format(document.path))
        if rows := document.comments_at_risk():
            self.log.write(
                self.tr(
                    "An edit in the forms may move or lose the comments of the lines {0}; one in "
                    "the YAML tab keeps them."
                ).format(", ".join(map(str, rows)))
            )
        _remember(Path(path))
        if document.path is not None and not self.running:
            self._runs.recover(document.path.parent, str(document.value(("name",))))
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
        except (OSError, DocumentError) as error:
            self.report_error(self.tr("Cannot save {0}: {1}").format(path, error))
            return False
        self._say_format("")
        self.log.write(self.tr("Saved {0}").format(written))
        _remember(written)
        self._update_title()
        return True

    def set_document(self, document: ModelDocument) -> None:
        """Show another model (and no longer the results of the one before)."""
        self._update_format(document)
        self._document = document
        self._say_ready("")
        self._its_model = None
        self.view.stop_drawing()
        self._run_broke = False
        self.results_view.clear()
        self.run_band.forget()
        self.sweep_panel.clear()
        self.study_panel.clear()
        self._show_sweep_tab(on=False)
        self._show_study_tab(on=False)
        self._selected = ()
        self._step = Step.GEOMETRY
        self._seen.clear()
        self._forget_preview()
        self._forget_run()
        self.builder.hide_shapes(())
        self._show_document()
        if self._preview_timer.isActive() and document.value(("geometry", "source")):
            self.view.show_state(self.tr("Building the geometry preview..."))
        self.leave_start()

    def _update_format(self, document: ModelDocument) -> None:
        """Bring a model of an earlier version to the present format, and say so.

        One recovered after a crash came in the present format, and its file did not.
        """
        notes = document.update()
        if document.held:
            self._format_version = document.value(VERSION)
            self._format = self.tr(
                "This model is of an earlier version of Omphys, and stays in the format of that "
                "version: {0}."
            ).format(in_language(document.held))
            self.log.write(self._format)
        elif notes is None and document.backup is None:
            self._format = ""
        else:
            self._tell_format(document, notes or ())

    def _tell_format(self, document: ModelDocument, notes: Sequence[str]) -> None:
        said = self.tr(
            "This model is of an earlier version of Omphys. It is now in the present format, "
            "with the same results, and is not saved yet."
        )
        if (backup := document.backup) is not None:
            said += " " + self.tr("Saving keeps the file as it was in {0}.").format(backup.name)
        said += " " + self.tr("Omphys 1.x does not open the saved file.")
        self._format = said
        self._format_version = document.value(VERSION)
        self.log.write(said)
        for note in notes:
            self.log.write(f"  {in_language(note)}")

    def _update_typed(self) -> None:
        """Bring to the present format a text that was pasted or put right in the YAML tab.

        It is one step with the edit before it: Undo takes back both, and not the update alone,
        which would only be made again.
        """
        notes = self._document.update()
        if notes is None:
            return
        self._sync_text(with_last=True)
        self._tell_format(self._document, notes)
        self.refresh()
        self._show_ready()
        self.validate_now()

    def _say_format(self, text: str) -> None:
        """Say over the model that it was updated, or no longer."""
        self._format = text
        self.format_bar.say(text)

    def _forget_preview(self) -> None:
        """Show no geometry: the one in the view is of another model."""
        self._preview_timer.stop()
        self._preview_generation += 1  # one going on is of the other model too
        self._preview_key = None
        self._preview_problems = None
        self._last_preview = None
        self._drawn_shapes = None
        self.view.clear()
        self.view.show_state("")

    def _forget_run(self) -> None:
        """Say nothing of a run that ended: it was of another model. One going on stays."""
        if not self._run_active:
            self.run_label.clear()
            self.progress_bar.setVisible(False)

    # ------------------------------------------------------------------ dialogs
    def _models_folder(self) -> Path:
        """Return where to open and save: by the model, else the last folder, else Documents."""
        if self._document.path is not None:
            return self._document.base_folder
        last = (each.file.parent for each in _recent_files())
        documents = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.DocumentsLocation
        )
        return next(
            (folder for folder in (*last, Path(documents)) if folder.is_dir()), Path.home()
        )

    def ask_open_path(self) -> Path | None:
        """Ask for a model file to open (a dialog; tests replace it)."""
        name, _ = QFileDialog.getOpenFileName(
            self, self.tr("Open model"), str(self._models_folder()), self.tr(MODEL_FILTER)
        )
        return Path(name) if name else None

    def ask_save_path(self) -> Path | None:
        """Ask where to save the model (a dialog; tests replace it)."""
        start = self._document.path or self._models_folder() / file_name(self._document)
        name, _ = QFileDialog.getSaveFileName(
            self, self.tr("Save model"), str(start), self.tr(MODEL_FILTER)
        )
        if not name or Path(name).suffix:
            return Path(name) if name else None
        path = Path(f"{name}.yaml")  # which the dialog did not see, nor ask about
        return path if not path.exists() or self.ask_to_replace(path) else None

    def ask_to_replace(self, path: Path) -> bool:
        """Ask whether to write over a file (a dialog; tests replace it)."""
        answer = QMessageBox.question(
            self, self.tr("Save model"), self.tr("{0} exists already. Replace it?").format(path)
        )
        return answer == QMessageBox.StandardButton.Yes

    def confirm_discard(self) -> bool:
        """Whether the model and its study may be replaced: saved, or the user says so."""
        self._flush_text()
        if self._document.modified and not self._document.untouched:
            answer = self.ask_to_save(self._document.title)
            if answer == QMessageBox.StandardButton.Cancel:
                return False
            if answer == QMessageBox.StandardButton.Save and not self.save():
                return False
        return self.confirm_discard_study()

    def confirm_discard_study(self) -> bool:
        """Whether the study may be replaced: saved, or the user says so."""
        study = self.study_panel.study
        if study is None or not study.modified:
            return True
        answer = self.ask_to_save(study.path.name if study.path is not None else "")
        if answer == QMessageBox.StandardButton.Save:
            return self.save_study()
        return answer == QMessageBox.StandardButton.Discard

    def ask_to_save(self, name: str) -> QMessageBox.StandardButton:
        """Ask whether to save changes (a dialog; tests replace it)."""
        return QMessageBox.question(
            self,
            self.tr("Unsaved changes"),
            self.tr("Save the changes to {0}?").format(name),
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )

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
    def _outline(self) -> tuple[OutlineNode, ...]:
        titles = None
        if self._index is not None:
            titles = partial(self._index.type_title, self._document.data)
        return outline(self._document.data, titles)

    def refresh(self) -> None:
        """Rebuild the tree and the problems from the document."""
        self._text_timer.stop()
        self._nodes = self._outline()
        self._fill_tree()
        if self._document.syntax_problem is not None:  # at once, before the check that follows
            self._show_findings(())
        self._show_selected(force=True)
        self._update_title()
        self._schedule_validation()
        self._maybe_preview()

    def select_path(self, path: KeyPath) -> None:
        """Select the deepest tree node that holds ``path``."""
        node = find(self._nodes, path)
        if node is None:
            return
        index = self._index_of(node.path)
        if index is not None:
            self._show_step(step_of(node.path))  # first: a hidden row cannot be scrolled to
            self.tree.setCurrentIndex(index)
            self.tree.scrollTo(index)
            if len(self.builder.selection) > 1:
                self.builder.select([node.path])

    # ------------------------------------------------------------------ steps
    @property
    def step(self) -> Step:
        """The step where the window is."""
        return self._step

    def go_to_step(self, step: Step) -> None:
        """Show a step: the node last seen there, or its first one."""
        leaving = self._step
        self._show_step(step)
        node = None
        if (seen := self._seen.get(step)) is not None:
            node = find(self._nodes, seen)
        if node is None or not node.path or step_of(node.path) is not step:
            node = self._first_node(step)
        index = self._index_of(node.path) if node is not None else None
        if index is not None:
            self.tree.setCurrentIndex(index)
            self.tree.scrollTo(index)
        else:
            self.tree.setCurrentIndex(QModelIndex())
        if step is not leaving:
            self._show_side(by_hand=None)

    @property
    def page(self) -> QWidget:
        """What is in the middle: the geometry, the results of a run, a sweep or a study."""
        shown = self.results_pages if self._step is Step.RESULTS else self.view
        return self.view if shown is self.view else self.results_pages.currentWidget()

    def _first_node(self, step: Step) -> OutlineNode | None:
        """Return what to select on arriving at a step.

        In the results that is a saved view, which is drawn: any other section of the model
        would only take room from the picture.
        """
        node = first_node(self._nodes, step)
        if step is Step.RESULTS and node is not None and node.path[:1] != ("views",):
            return None
        return node

    def _side_by_hand(self, on: bool) -> None:
        """Open or fold the settings, as the user asked with the thin tab."""
        self._show_side(by_hand=on)

    def _show_side(self, *, by_hand: bool | None) -> None:
        """Fold the settings in the results while nothing is selected, unless asked otherwise."""
        self._side_open = by_hand
        results = self._step is Step.RESULTS
        idle = self._selected is None and self.tabs.currentWidget() is self.settings
        opened = by_hand if by_hand is not None else not idle
        self.side.show_state(tab=results, folded=results and not opened)

    def _show_step(self, step: Step) -> None:
        """Mark a step in the bar and show its sections, or the whole tree if it was asked for."""
        self._step = step
        self.step_bar.show_step(step)
        self._show_page()
        whole = self.whole_tree_action.isChecked()
        self.model_panel.show_step(None if whole else step)
        self._show_tools()
        for row, node in enumerate(self._nodes):
            hidden = not whole and step_of(node.path) is not step
            self.tree.setRowHidden(row, QModelIndex(), hidden)
        if whole:
            self.tree.expandToDepth(1)
        else:
            self.tree.expandAll()  # there is room: the conditions are seen without a click

    def _show_page(self) -> None:
        """Show the results in their step, and the geometry in the others."""
        results = self._step is Step.RESULTS
        self.middle.setCurrentWidget(self.results_pages if results else self.view)
        self._show_band()

    def _show_whole_tree(self, on: bool) -> None:
        QSettings().setValue(WHOLE_TREE_KEY, on)
        self._show_step(self._step)

    def _show_states(self) -> None:
        result = self._result
        checked = (
            result is not None
            and not result.failure
            and self._result_generation == self._generation
        )
        self.step_bar.show_states(
            states(
                self._document.data,
                self._findings,
                checked=checked,
                results=any(p.results is not None for p in (self.results_view, self.sweep_panel)),
            )
        )

    def go_to_problem(self, row: ProblemRow) -> None:
        """Show where a problem is: its node in the tree, else its line in the YAML tab.

        The YAML tab goes to the line in both cases.
        """
        if row.path:
            self.select_path(row.path)
            self.tabs.setCurrentWidget(self.settings)
            field = self.form.widget_of(row.path) if self.form is not None else None
            if field is not None:
                self.settings.keep_in_sight(field)
            elif row.path in (builder.SOURCE, builder.SHAPES):
                self.geometry_bar.buttons["create"].setFocus(Qt.FocusReason.OtherFocusReason)
        if row.line is not None:
            block = self.yaml_editor.document().findBlockByLineNumber(row.line - 1)
            cursor = self.yaml_editor.textCursor()
            cursor.setPosition(block.position() + max((row.column or 1) - 1, 0))
            self.yaml_editor.setTextCursor(cursor)
            if not row.path:
                self.tabs.setCurrentWidget(self.yaml_editor)
                self.yaml_editor.setFocus()

    def _fill_tree(self) -> None:
        selected = self._selected
        self._filling = True
        try:
            with self.builder.filling():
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
        areas = self._catalog.areas() if self._catalog is not None else {}
        icon_of = partial(node_icon, self._document.data, areas=areas)
        for node in self._nodes:
            root.appendRow(_item(node, icon_of))
        self._marks = node_marks(self._findings, self._nodes)
        self._apply_marks()
        self._show_step(self._step)
        if selected is not None:
            holder = find(self._nodes, selected)
            if holder is None or (not holder.path and selected):  # its section has gone
                holder = self._first_node(self._step)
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
        if self._selected is not None:
            step = step_of(self._selected)
            self._seen[step] = self._selected
            if step is not self._step:  # in the whole tree, which stays as the user has it
                self._step = step
                self.step_bar.show_step(step)
                self._show_page()
        self._show_selected()

    def _show_selected(self, *, force: bool = False) -> None:
        if not force and self._shown == self._selected:
            return
        same, self._shown = self._shown == self._selected, self._selected
        self._show_side(by_hand=self._side_open if same else None)
        self._enable_actions()
        node = None
        if self._selected is not None:
            node = next(
                (n for root in self._nodes for n in root.walk() if n.path == self._selected), None
            )
        value = self._document.value(node.path) if node is not None else None
        form: QWidget | None = self.saved_views.panel(self._selected)
        help_text = ""
        if (
            form is None
            and node is not None
            and self._index is not None
            and self._document.data is not None
        ):
            spec = form_at(self._index, self._document.data, node.path, self._report)
            library = self._document.value((*node.path, "library"))
            head = None
            if len(node.path) == 2 and node.path[:1] == nodes.MATERIALS and library:
                material = library_material(self._document.base_folder, str(library))
                spec = with_library(spec, material)
                head = self._material_head(node.path, str(library), material)
            help_text = plain(spec.description, names=False)
            form = FormWidget(
                spec,
                lambda path: self._document.value(path),
                self._names_to_pick,
                together=self._names_together,
                variables=self._variables_of,
            )
            if head is not None:
                form.put_head(head)
            form.edited.connect(self._form_edited)
            form.mark(self._findings)
        self.settings.show_node(node, value, form, help_text)
        self._show_sweep_size()
        self._show_tools()
        self._highlight_form_names()

    def _enable_actions(self) -> None:
        """Say what can be done with what is selected in the tree."""
        path = self._selected or ()
        several = len(self.builder.selection) > 1
        self.model_panel.enable(
            rename=(is_part(path) and not several) or nodes.can_rename(path),
            remove=is_part(path) or nodes.can_remove(path),
            duplicate=nodes.can_duplicate(path),
            up=nodes.can_move(self._document.data, path, -1),
            down=nodes.can_move(self._document.data, path, 1),
        )

    def _parts_selected(self) -> None:
        """Say what can be done with the shapes, regions and boundaries selected now."""
        self._enable_actions()
        self._show_tools()

    def _material_head(
        self, path: KeyPath, library: str, material: LibraryMaterial | None
    ) -> MaterialHead:
        """Return what says which material of the library one of the model is."""
        title = material.title if material is not None else library
        own = self._document.value((*path, "name"))
        head = MaterialHead(f"{own} ({title})" if own else title, found=material is not None)
        head.change_requested.connect(lambda needed: self.change_material(path, needed))
        head.value_requested.connect(self._give_value)
        return head

    def give_material_to(self, region: str, name: str = "", *, library: bool = False) -> bool:
        """Make a region of a material: one of the model, of the library or a new one.

        Parameters
        ----------
        region : str
            The region; the material that it was of no longer has it.
        name : str, optional
            A material of the model.
        library : bool, optional
            Whether to ask for one of the library, where there is no ``name``. Without either, the
            new one has properties to fill in.

        Returns
        -------
        bool
            Whether the model changed.
        """
        chosen = ""
        if library:
            question = self.tr('What is the region "{0}" made of?').format(region)
            chosen = self.ask_library_material(question) or ""
            if not chosen:
                return False
        self._flush_text()
        before, gone = self._document.text, ""

        def give() -> KeyPath:
            nonlocal gone
            path, gone = nodes.move_region(self._document, region, name, chosen)
            return path

        said = self.tr("Material of {0}: {1}").format(
            region, name or chosen or self.tr("own properties")
        )
        if not self._build(give, said):
            return False
        if gone:
            said += self.tr(". {0} was of no other region and was taken out: Undo has it").format(
                gone
            )
        self.statusBar().showMessage(said)
        self.tabs.setCurrentWidget(self.settings)
        return self._document.text != before

    def _give_value(self, path: KeyPath) -> None:
        """Give the keyboard to a field of the form shown."""
        widget = self.form.widget_of(path) if self.form is not None else None
        if widget is not None:
            self.settings.keep_in_sight(widget)

    def change_material(self, path: KeyPath, needed: str = "") -> bool:
        """Ask for another material of the library in the place of one, on the same regions.

        ``needed`` is a property that it must have as one value, the same everywhere.
        """
        among: tuple[LibraryMaterial, ...] = ()
        if needed:
            every = library_materials(self._document.base_folder)
            among = tuple(m for m in that_have(every, (needed,)) if needed not in m.varying)
        question = self.tr("Material in the place of {0}").format(path[-1])
        chosen = self.ask_library_material(question, among)
        if not chosen or chosen == self._document.value((*path, "library")):
            return False
        typed = self._document.value((*path, "properties"))
        said = self.tr("{0} is now {1}").format(path[-1], chosen)
        if typed:
            said += self.tr(". The values typed over the other one were taken out: Undo has them")
        done = self._build(lambda: nodes.change_material(self._document, path, chosen), said)
        if done:
            self.statusBar().showMessage(said)
        return done

    def _names_to_pick(self, picks: str) -> tuple[str, ...]:
        """Return the names a field offers: the model's, the document's or the preview's sides."""
        if picks in freecad.PICKS.values():
            return freecad.labels(self._report, picks)
        if picks != "sides":
            return known_names(self._document.data, picks)
        preview = self._last_preview.preview if self._last_preview is not None else None
        return preview.side_choices() if preview is not None else ()

    def _names_together(self, path: KeyPath, kind: str) -> Together:
        """Return the names that a field may take at once, by the geometry shown."""
        preview = self.view.preview
        beside = preview.regions_beside("boundaries") if preview is not None else None
        return together(self._document.data, path, kind, beside)

    def _variables_of(self, spec: FieldSpec) -> tuple[Variable, ...]:
        """Return what the value of a field may be tabulated against."""
        if self._index is None:
            return ()
        return variables(self._index, self._document.data, spec.path, spec.varies_in)

    def _interface_pairs(self) -> dict[str, tuple[str, ...]]:
        """Return the two regions of each interface of the model."""
        every = self._document.value(("geometry", "interfaces"))
        found: dict[str, tuple[str, ...]] = {}
        for name, entry in every.items() if isinstance(every, Mapping) else ():
            between = entry.get("between") if isinstance(entry, Mapping) else None
            if isinstance(between, list) and len(between) == 2:
                found[str(name)] = (str(between[0]), str(between[1]))
        return found

    def _hide_shapes(self, names: Sequence[str]) -> None:
        """Hide shapes in the view (nothing of it goes to the model file)."""
        self.view.hide_shapes(names)
        self._show_tools()
        self.statusBar().showMessage(
            self.tr("Hidden in the view: {0}").format(", ".join(names))
            if names
            else self.tr("The view shows every shape")
        )

    @property
    def _building(self) -> bool:
        """Whether what is selected is of a geometry that is made of shapes, or may be."""
        return (
            (self._selected or ())[:1] == ("geometry",)
            and self._document.data is not None
            and builder.builds(self._document)
        )

    def _show_tools(self) -> None:
        """Show the tools of the geometry in its step, with what each can do now."""
        self.conditions.refresh()
        self.geometry_bar.setVisible(self._step is Step.GEOMETRY)
        self.meshing.show(self._step)
        self.view.show_mesh_lines(self._step is Step.MESH)
        if self._step is not Step.GEOMETRY:
            self.view.stop_drawing()
            self.view.place(None)
            return
        space, source = (self._document.value(("geometry", key)) for key in ("space", "source"))
        files = [self.import_action]
        if freecad.document_file(source, self._document.base_folder) is not None:
            files.append(self.document_action)
        if source and not builder.builds(self._document):
            files.append(self.restart_action)
        self.geometry_bar.show_primitives(shapes_for(space), files)
        self.geometry_bar.show_draws(drawing_kinds(space))
        if self.view.drawing is not None:
            self.geometry_bar.show_tools(geometry_tools.while_drawing())
            return
        tools = geometry_tools.tools(self._document, self.builder.selection)
        self.geometry_bar.show_tools(tools)
        self._show_handles(tools["move"])

    def _show_handles(self, tool: geometry_tools.Tool) -> None:
        """Give handles to the shape selected, where the view shows it."""
        path = tool.targets[0] if tool.ready else ()
        drawn = self._drawn_shapes.get(path[-1]) if path and self._drawn_shapes else None
        if drawn is None or not isinstance(self._document.value(path), Mapping):
            self.view.place(None)
            return
        shape, space = placing.of_document(self._document, path)
        self.view.place(shape, drawn, space, str(path[-1]))

    def edit_mesh(self, edit: Callable[[], None]) -> bool:
        """Make an edit of the mesh settings, one step to undo."""

        def do() -> KeyPath:
            edit()
            return ("mesh",)

        return self._build(do, self.tr("Mesh changed"))

    def _place_shape(self, new: Mapping[str, Any]) -> None:
        """Write where a handle put the shape, one step to undo."""
        tool = geometry_tools.tools(self._document, self.builder.selection)["move"]
        if not tool.ready:
            return
        path = tool.targets[0]
        selected = self._selected or path

        def edit() -> KeyPath:
            placing.write(self._document, path, new)
            return selected

        self._build(edit, f"{path[-1]}: {', '.join(new)}")

    def _form_edited(self, path: KeyPath, value: Any) -> None:
        if self._index is None:
            return
        before = self._document.text
        try:
            reshaped = apply_edit(self._document, self._index, path, value)
        except DocumentError as error:
            if self._document.text != before:
                self._document.set_text(before)  # no half-made edit
            self.report_error(str(error))
            if value is REMOVE or exchange_edit.is_data(path):  # what it still has comes back
                QTimer.singleShot(0, lambda: self._reshape(path))
            return
        self._sync_text()
        if isinstance(value, DocumentEdit) and self.form is not None:
            for changed in value.changes:
                self.form.show_again(changed)
        self._nodes = self._outline()
        self._fill_tree()
        self._update_title()
        self._schedule_validation()
        self._maybe_preview()
        self._show_tools()
        self._highlight_form_names()
        if reshaped:
            QTimer.singleShot(0, lambda: self._reshape(path))

    def _reshape(self, path: KeyPath) -> None:
        """Build the form again and go back to the field that changed it.

        Or to the one after it, where the Tab key has led and the fields are the same.
        """
        before = self.form.editor(path) if self.form is not None else None
        titles, focus = _titles(self.form), None
        if self.form is not None and isinstance(before, TextEditor):
            focus = self.form.place_of_focus()
        place = (
            (before.row, before.table.currentColumn())
            if isinstance(before, OutlineEditor)
            else None
        )
        self._show_selected(force=True)
        form = self.form
        after = form.editor(path) if form is not None else None
        if place is not None and isinstance(after, OutlineEditor):
            after.choose(*place)
        if form is not None and focus is not None and _titles(form) == titles:
            path = tuple(form.editors)[focus]
        if form is None or (widget := form.widget_of(path)) is None:
            return
        # The new form has its size once Qt has laid it out.
        QTimer.singleShot(0, widget, lambda: self.settings.keep_in_sight(widget))

    # ------------------------------------------------------------------ YAML tab
    def _yaml_edited(self) -> None:
        self._document.set_text(self.yaml_editor.toPlainText())
        self._update_title()
        self._text_timer.start()

    def _flush_text(self) -> None:
        if self._text_timer.isActive():
            self.refresh()

    def _show_document(self) -> None:
        with QSignalBlocker(self.yaml_editor):
            self.yaml_editor.setPlainText(self._document.text)  # another text: nothing to undo
        self._findings = ()
        self._result = None
        self.refresh()
        self._show_run_state()
        self.validate_now()

    def _sync_text(self, *, with_last: bool = False) -> None:
        """Show the document's text in the YAML tab, as one change that can be undone.

        Only the part that differs is replaced, so the scroll and the cursor stay. With
        ``with_last`` it is one change with the last one.
        """
        if self._holding:
            return
        old = self.yaml_editor.toPlainText()
        new = self._document.text.replace("\r\n", "\n")
        if old == new:
            return
        start = next(
            (i for i, (a, b) in enumerate(zip(old, new, strict=False)) if a != b),
            min(len(old), len(new)),
        )
        end = next(
            (
                i
                for i in range(min(len(old), len(new)) - start)
                if old[len(old) - 1 - i] != new[len(new) - 1 - i]
            ),
            min(len(old), len(new)) - start,
        )
        bar = self.yaml_editor.verticalScrollBar()
        position = bar.value()
        cursor = QTextCursor(self.yaml_editor.document())
        with QSignalBlocker(self.yaml_editor):
            if with_last:
                cursor.joinPreviousEditBlock()
            else:
                cursor.beginEditBlock()
            cursor.setPosition(_units(old[:start]))
            cursor.setPosition(_units(old[: len(old) - end]), QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(new[start : len(new) - end])
            cursor.endEditBlock()
        bar.setValue(position)

    @contextmanager
    def _one_step(self) -> Iterator[None]:
        """Make the edits inside a single change to undo."""
        self._holding = True
        try:
            yield
        finally:
            self._holding = False
            self._sync_text()

    def undo(self) -> None:
        """Take back the last change of the model, made in a form, the view or the YAML tab."""
        if self.view.drawing is not None:
            self.view.sheet.back()
            return
        self.yaml_editor.undo()
        self._flush_text()

    def redo(self) -> None:
        """Make again the change undone last."""
        self.yaml_editor.redo()
        self._flush_text()

    # ------------------------------------------------------------------ window
    def _dock(self, title: str, widget: QWidget, area: Qt.DockWidgetArea) -> QDockWidget:
        dock = QDockWidget(title, self)
        dock.setObjectName(title)
        dock.setWidget(widget)
        if widget.focusPolicy() != Qt.FocusPolicy.NoFocus:  # behind another, out of the Tab order
            dock.visibilityChanged.connect(
                lambda on: widget.setFocusPolicy(
                    Qt.FocusPolicy.StrongFocus if on else Qt.FocusPolicy.NoFocus
                )
            )
        self.addDockWidget(area, dock)
        return dock

    def _fill_recent(self) -> None:
        """List the models opened last in the menu, without looking for their files."""
        self.recent_menu.clear()
        files = _recent_files()
        for number, (file, name) in enumerate(files, start=1):
            folder = "/".join(file.parent.parts[-2:])
            text = f"{name}   ({folder})".replace("&", "&&")
            action = self.recent_menu.addAction(f"&{number}  {text}")
            action.setToolTip(str(file))
            action.triggered.connect(lambda _checked=False, file=file: self.open_file(file))
        self.recent_menu.menuAction().setEnabled(bool(files))

    def _make_menus(self) -> None:
        in_bar: list[QAction] = []
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        for text, drawing, shortcut, slot in (
            (self.tr("&New"), "new", QKeySequence.StandardKey.New, self.new_model),
            (self.tr("&Open..."), "open", QKeySequence.StandardKey.Open, self.open_file),
            (self.tr("&Save"), "save", QKeySequence.StandardKey.Save, self.save),
            (self.tr("Save &as..."), "", QKeySequence.StandardKey.SaveAs, self.save_as),
        ):
            action = QAction(text, self)
            if drawing:
                action.setIcon(icon(drawing))
                in_bar.append(action)
            action.setShortcut(shortcut)
            action.triggered.connect(lambda _checked=False, slot=slot: slot())
            file_menu.addAction(action)
            if drawing == "open":
                self.recent_menu = file_menu.addMenu(self.tr("Open &recent"))
        file_menu.aboutToShow.connect(self._fill_recent)
        self.recent_menu.setToolTipsVisible(True)
        self._fill_recent()
        self.start_action = QAction(self.tr("S&tart page"), self)
        self.start_action.setToolTip(
            self.tr(
                "A new model by three questions or by its space, the examples, the last models"
            )
        )
        self.start_action.triggered.connect(lambda _checked=False: self.show_start())
        file_menu.addAction(self.start_action)
        self.gallery_action = QAction(self.tr("&Examples"), self)
        self.gallery_action.setToolTip(self.tr("All the examples, with a picture of each"))
        self.gallery_action.triggered.connect(lambda _checked=False: self.show_gallery())
        file_menu.addAction(self.gallery_action)
        file_menu.addSeparator()
        quit_action = QAction(self.tr("&Quit"), self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        edit_menu = self.menuBar().addMenu(self.tr("&Edit"))
        edits = self.yaml_editor.document()
        self.undo_action = QAction(icon("undo"), self.tr("&Undo"), self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.setToolTip(self.tr("Take back the last change of the model"))
        self.undo_action.triggered.connect(lambda _checked=False: self.undo())
        self.redo_action = QAction(icon("redo"), self.tr("&Redo"), self)
        self.redo_action.setShortcut(QKeySequence.StandardKey.Redo)
        self.redo_action.triggered.connect(lambda _checked=False: self.redo())
        for action, available in (
            (self.undo_action, edits.undoAvailable),
            (self.redo_action, edits.redoAvailable),
        ):
            action.setEnabled(False)
            available.connect(action.setEnabled)
            edit_menu.addAction(action)

        edit_menu.addSeparator()
        self.model_menu = QMenu(self.tr("&Add"), self)
        self.model_menu.setIcon(icon("add"))
        self.model_menu.aboutToShow.connect(self._fill_add_menu)
        edit_menu.addMenu(self.model_menu)
        geometry_menu = self.geometry_menu
        geometry_menu.setIcon(icon("geometry"))
        edit_menu.addMenu(geometry_menu)
        edit_menu.addSeparator()
        panel = self.model_panel
        edit_menu.addActions(
            [
                *(panel.up_action, panel.down_action, panel.duplicate_action),
                *(panel.rename_action, panel.remove_action),
            ]
        )
        self.import_action = QAction(icon("geometry"), self.tr("&Import geometry file..."), self)
        self.import_action.setShortcut(QKeySequence("Ctrl+I"))
        self.import_action.triggered.connect(lambda _checked=False: self.import_geometry())
        geometry_menu.addAction(self.import_action)
        shape_menu = geometry_menu.addMenu(self.tr("&Add shape"))
        for name, (spaces, _) in SHAPE_KINDS.items():
            action = QAction(_shape_text(name, spaces), self)
            action.triggered.connect(lambda _checked=False, name=name: self.add_shape(name))
            shape_menu.addAction(action)
        self.interfaces_action = QAction(self.tr("&Name interfaces..."), self)
        self.interfaces_action.triggered.connect(lambda _checked=False: self.name_interfaces())
        geometry_menu.addAction(self.interfaces_action)
        self.document_action = QAction(self.tr("&Choose from FreeCAD document..."), self)
        self.document_action.triggered.connect(lambda _checked=False: self.choose_from_document())
        geometry_menu.addAction(self.document_action)
        self.restart_action = QAction(self.tr("&Remove this geometry and build another"), self)
        self.restart_action.triggered.connect(lambda _checked=False: self.restart_geometry())
        geometry_menu.addSeparator()
        self.preview_action = QAction(self.tr("&Update preview"), self)
        self.preview_action.setShortcut(QKeySequence(Qt.Key.Key_F6))
        self.preview_action.triggered.connect(self.update_preview)
        geometry_menu.addAction(self.preview_action)

        view_menu = self.menuBar().addMenu(self.tr("&View"))
        view_menu.addActions(list(self.step_bar.step_actions.values()))
        view_menu.addSeparator()
        self.whole_tree_action = QAction(self.tr("&Whole model tree"), self)
        self.whole_tree_action.setCheckable(True)
        self.whole_tree_action.setChecked(_setting_on(WHOLE_TREE_KEY, default=False))
        self.whole_tree_action.setToolTip(
            self.tr("Show every section of the model beside the forms, not those of one step")
        )
        self.whole_tree_action.toggled.connect(self._show_whole_tree)
        view_menu.addAction(self.whole_tree_action)
        view_menu.addSeparator()
        for dock in (self.tree_dock, self.problems_dock, self.log_dock):
            view_menu.addAction(dock.toggleViewAction())

        run_menu = self.menuBar().addMenu(self.tr("&Run"))
        self.run_action = QAction(icon("run"), self.tr("&Run model"), self)
        self.run_action.setShortcut(QKeySequence(Qt.Key.Key_F5))
        self.run_action.triggered.connect(lambda _checked=False: self.run_model())
        self.abort_action = QAction(icon("stop"), self.tr("&Abort run"), self)
        self.abort_action.setShortcut(QKeySequence("Shift+F5"))
        self.abort_action.setEnabled(False)
        self.abort_action.triggered.connect(self.abort_run)
        engine_action = QAction(self.tr("&Engine settings..."), self)
        engine_action.triggered.connect(lambda _checked=False: self.edit_engine_settings())
        self.check_action = QAction(icon("check"), self.tr("&Check model"), self)
        self.check_action.setShortcut(QKeySequence(Qt.Key.Key_F7))
        self.check_action.setToolTip(self.tr("Check the model now and show what it lacks"))
        self.check_action.triggered.connect(lambda _checked=False: self.check_model())
        for action in (self.check_action, self.run_action, self.abort_action):
            run_menu.addAction(action)
        run_menu.addSeparator()
        self.new_study_action = QAction(icon("sweep"), self.tr("&New sensitivity study"), self)
        self.new_study_action.triggered.connect(lambda _checked=False: self.new_study())
        self.open_study_action = QAction(self.tr("Open &sensitivity study..."), self)
        self.open_study_action.triggered.connect(lambda _checked=False: self.open_study())
        for action in (self.new_study_action, self.open_study_action):
            run_menu.addAction(action)
        run_menu.addSeparator()
        self.results_action = QAction(icon("results"), self.tr("&Open results..."), self)
        self.results_action.setShortcut(QKeySequence("Ctrl+R"))
        self.results_action.triggered.connect(lambda _checked=False: self.open_results())
        run_menu.addAction(self.results_action)
        self.mesh_check.add_to_menu(run_menu)
        run_menu.addSeparator()
        run_menu.addAction(engine_action)
        self._make_bar(in_bar)

        self._leave_start_with(edit_menu, geometry_menu, view_menu, run_menu)
        # After it: what follows is not about the model.
        self.preferences_action = QAction(self.tr("&Preferences..."), self)
        self.preferences_action.setShortcut(QKeySequence("Ctrl+,"))
        self.preferences_action.setMenuRole(QAction.MenuRole.PreferencesRole)
        self.preferences_action.setToolTip(
            self.tr("Language, units, appearance, updates and the engine")
        )
        self.preferences_action.triggered.connect(lambda _checked=False: self.edit_preferences())
        edit_menu.addSeparator()
        edit_menu.addAction(self.preferences_action)
        self.engine_setup.add_to_menu(run_menu)

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        self.guide_action = QAction(icon("help"), self.tr("&Guide in the browser"), self)
        self.guide_action.setShortcut(QKeySequence(Qt.Key.Key_F1))
        self.guide_action.triggered.connect(lambda _checked=False: self.open_guide())
        help_menu.addAction(self.guide_action)
        help_menu.addSeparator()
        self.updates.add_to_menu(help_menu)
        if old_versions.AVAILABLE:
            remove_old = QAction(self.tr("&Remove older versions..."), self)
            remove_old.triggered.connect(lambda: old_versions.show(self, self.engine_settings))
            help_menu.addAction(remove_old)
            help_menu.aboutToShow.connect(
                lambda: remove_old.setEnabled(
                    not self.updating.working and not self.engine_setup.working
                )
            )
        help_menu.addSeparator()
        about = QAction(self.tr("&About Omphys"), self)
        about.triggered.connect(self._about)
        help_menu.addAction(about)

    def _leave_start_with(self, *menus: QMenu) -> None:
        """Show the model when a command that is about it is given on the start page."""
        for action in (action for menu in menus for action in menu.actions()):
            if action.menu() is None:
                action.triggered.connect(lambda _checked=False: self.leave_start())
        self.add_menus.search_requested.connect(self.leave_start)
        self.add_menus.add_requested.connect(lambda *_: self.leave_start())

    def _fill_add_menu(self) -> None:
        self.model_menu.clear()
        self.add_menus.fill(self.model_menu)

    def _make_bar(self, files: Sequence[QAction]) -> None:
        """Make the bar of what is done most: well-known icons alone, the others with a word."""
        bar = self.addToolBar(self.tr("Actions"))
        bar.setObjectName("actions")
        side = bar.style().pixelMetric(QStyle.PixelMetric.PM_SmallIconSize) * 5 // 4
        bar.setIconSize(QSize(side, side))
        search = self.add_menus.search_action
        for action, word in (
            (search, self.tr("Add")),
            (self.check_action, self.tr("Check")),
            (self.run_action, self.tr("Run")),
            (self.abort_action, self.tr("Stop")),
        ):
            action.setIconText(word)
        runs = (self.check_action, self.run_action, self.abort_action)
        for place, group in enumerate(
            (files, (self.undo_action, self.redo_action), (search,), runs)
        ):
            if place:
                bar.addSeparator()
            for action in group:
                bar.addAction(action)
                button = bar.widgetForAction(action)
                name = action.text().replace("&", "").removesuffix("...")
                keys = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
                button.setAccessibleName(name)
                button.setToolTip(f"{name} ({keys})")
                if isinstance(button, QToolButton) and place > 1:
                    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def open_guide(self) -> None:
        """Open the guide of the site in the browser, at the step where the window is."""
        address = guide.address(None if self.at_start else self._step)
        if not QDesktopServices.openUrl(QUrl(address)):
            self.report_error(
                self.tr("The browser did not open. The guide is at {0}").format(address)
            )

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
        self.setWindowModified(self._document.modified or self.study_panel.modified)

    # ------------------------------------------------------------------ geometry
    @property
    def last_preview(self) -> PreviewOutcome | None:
        """The latest geometry preview built (or why it failed), or ``None`` before the first."""
        return self._last_preview

    def update_preview(self) -> None:
        """Build the geometry preview again, in a separate process (ADR 0036 §6)."""
        self._preview_timer.stop()
        self._flush_text()
        if self._document.data is None:
            return
        self._read_freecad()
        if not self._document.value(("geometry", "source")):
            self._preview_generation += 1
            self._drawn_shapes = None
            self.view.clear()
            self.view.show_state(
                self.tr(
                    "There is no geometry yet: Create, above, makes a shape or imports a file. "
                    "Then join, cut and place the shapes."
                )
            )
            return
        self._preview_generation += 1
        self._requested_key = self._preview_key
        shapes = self._document.value(builder.SHAPES)
        self._requested_shapes = deepcopy(shapes) if isinstance(shapes, Mapping) else None
        self.view.prepare_graphics()  # the OpenGL check runs beside the preview
        self._previewer.request(self._preview_generation, **self._as_it_is())
        self.view.show_state(self.tr("Building the geometry preview..."))

    def _as_it_is(self) -> dict[str, Any]:
        """Return the model as the process of a preview takes it."""
        document = self._document
        return {
            "text": document.text,
            "path": document.path,
            "base_folder": document.base_folder,
            "saved": document.path is not None and not document.modified,
        }

    def model_to_preview(self) -> dict[str, Any] | None:
        """Return the model to make its mesh from, or ``None``, and hold the preview due."""
        self._flush_text()
        if self._document.data is None or not self._document.value(("geometry", "source")):
            self.update_preview()  # which says why
            return None
        self._preview_timer.stop()
        self._preview_generation += 1  # one going on would take the place of the mesh
        self._requested_key = self._preview_key
        return self._as_it_is()

    def show_mesh(self, outcome: PreviewOutcome) -> None:
        """Show a mesh as the preview of the geometry it was made from."""
        self._previewed(self._preview_generation, outcome)

    def import_geometry(self, path: str | Path | None = None) -> bool:
        """Make a CAD, FreeCAD, STL or mesh file the geometry source, asking for it if not given.

        For a FreeCAD document, once it is read, what it has is offered to choose from.
        """
        if path is None:
            path = self.ask_geometry_path()
            if path is None:
                return False
        try:
            source = import_source(Path(path), self._document.base_folder)
            set_source(self._document, source)
        except (ValueError, DocumentError) as error:
            self.report_error(str(error))
            return False
        self.log.write(self.tr("Geometry source: {0}").format(Path(path).name))
        if "freecad" in source:
            self._report_key = None  # read it again, also when it is the same file
            self._choose_when_read = True
        self._document_changed()
        self.select_path(("geometry", "source"))
        return True

    def restart_geometry(self) -> bool:
        """Take the source of the geometry out, so that shapes can be made; the names stay."""
        try:
            self._document.remove(builder.SOURCE)
        except DocumentError as error:
            self.report_error(str(error))
            return False
        self.log.write(self.tr("Geometry removed: Create makes another"))
        self._document_changed()
        self.select_path(("geometry",))
        return True

    def _read_freecad(self) -> None:
        """Read the FreeCAD document of the geometry in a thread, if it is another or changed."""
        source = self._document.value(("geometry", "source"))
        file = freecad.document_file(source, self._document.base_folder)
        if file is None:
            self._reader.drop()
            self._report, self._report_key, self._choose_when_read = None, None, False
            return
        try:
            key = (file, file.stat().st_mtime_ns)
        except OSError:  # the reader says what is wrong
            key = (file, 0)
        if key == self._report_key:
            return
        if self._report_key is not None and self._report_key[0] != file:
            self._report = None
        self._report_key = key
        self._reader.request(lambda: freecad.read_report(file))

    def _document_read(self, number: int, result: object) -> None:
        """Offer what the FreeCAD document has, or say why it cannot be read."""
        if number != self._reader.number:
            return
        choose, self._choose_when_read = self._choose_when_read, False
        before = self._report
        failed = isinstance(result, Exception)
        self._report = None if failed else cast("DocumentReport", result)
        if self._report != before and self._selected == ("geometry",):
            self._show_selected(force=True)
        if self._report is None:
            text = self.tr("The FreeCAD document cannot be read: {0}").format(result)
            if choose:
                self.report_error(text)
            else:
                self.log.write(text)
            return
        for reason in freecad.refused(self._report):
            self.log.write(self.tr("Not used from the document: {0}").format(reason))
        if choose:
            self.choose_from_document()

    def choose_from_document(self) -> bool:
        """Offer the solids and named faces of the FreeCAD document as regions and boundaries.

        Returns
        -------
        bool
            Whether any was chosen. It is one edit to undo.
        """
        self._flush_text()
        self._read_freecad()
        report = self._report
        if report is None:
            self.report_error(
                self.tr("The FreeCAD document is still being read, or cannot be: see the log.")
                if self._report_key is not None
                else self.tr(
                    "The geometry is not a FreeCAD document "
                    "(Edit > Geometry > Import geometry file...)."
                )
            )
            return False
        solids, faces = freecad.choices(self._document, report)
        if not solids and not faces:
            self.report_error(self.tr("The model uses all that the document has."))
            return False
        regions, boundaries = self.ask_from_document(solids, faces)
        if not regions and not boundaries:
            return False
        before = self._document.text
        try:
            freecad.choose(self._document, regions, boundaries)
        except DocumentError as error:
            self._document.set_text(before)
            self.report_error(str(error))
            return False
        for name, label in (*regions, *boundaries):
            self.log.write(self.tr("{0}: {1} of the document").format(name, label))
        self._document_changed()
        return True

    def ask_from_document(
        self, solids: Sequence[Choice], faces: Sequence[Choice]
    ) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
        """Ask what to take from a FreeCAD document (a dialog; tests replace it)."""
        dialog = DocumentDialog(solids, faces, self)
        return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else ([], [])

    def add_shape(self, primitive: str) -> bool:
        """Add a shape to the geometry, with a starting size to edit (ADR 0066)."""
        return self._build(
            lambda: (*builder.SHAPES, builder.add_shape(self._document, primitive)),
            self.tr("New shape: {0}").format(primitive),
        )

    def create_shape(self, primitive: str) -> bool:
        """Add a shape and go to its first size, ready to be typed over."""
        if not self.add_shape(primitive):
            return False
        path = self._selected or ()
        self._fill_first((*path, geometry_tools.first_field(self._document.value(path))))
        return True

    def draw_outline(self, primitive: str) -> None:
        """Show the sheet to draw the outline of a new shape with the mouse (ADR 0066)."""
        document = self._document
        turned = is_turned(primitive, document.value(("geometry", "space")))
        self.view.start_drawing(Drawing(primitive, unit_of(document), turned=turned))
        self._show_tools()

    def _outline_drawn(self, outline: Drawing) -> None:
        """Add the shape drawn to the model, one step to undo, and show it at once."""
        done = self._build(
            lambda: write_drawing(self._document, outline),
            self.tr("New shape: {0}").format(outline.primitive),
        )
        if not (done and self.auto_preview):
            self.view.stop_drawing()
            self._show_tools()
        if not done:
            return
        if self.auto_preview:
            self.update_preview()
        key = "height" if outline.primitive == "extrude" else OUTLINE
        self._fill_first((*(self._selected or ()), key))

    def transform_shape(self, key: str, shape: KeyPath) -> bool:
        """Turn a transformation of a shape on, if it is off, and go to its first value."""
        field: list[KeyPath] = []

        def edit() -> KeyPath:
            field.append(geometry_tools.start(self._document, shape, key))
            return shape

        if not self._build(edit, f"{shape[-1]}: {key}"):
            return False
        self._fill_first(field[0])
        return True

    def _fill_first(self, path: KeyPath) -> None:
        """Give a field of the form the keyboard, its first number selected."""
        self.tabs.setCurrentWidget(self.settings)

        def go() -> None:
            widget = self.form.widget_of(path) if self.form is not None else None
            if widget is None:
                return
            self.settings.keep_in_sight(widget)
            if isinstance(widget, QLineEdit):
                widget.setSelection(0, len(re.split(r"[ ,]", widget.text())[0]))

        QTimer.singleShot(0, self.settings, go)  # the new form has its size by then

    def combine_shapes(self, operation: str, selection: Sequence[KeyPath]) -> bool:
        """Combine shapes and regions into a region, asking the name of a new one.

        The result of combining a region keeps its name.
        """
        index = self._index
        if index is None:
            self.report_error(self.tr("The modules are still being read: try again soon."))
            return False
        default = builder.default_region(self._document, operation, selection)
        there = default in builder.names(self._document, builder.REGIONS)
        name = default if there else self.ask_region_name(default, operation)
        if not name:
            return False

        def combine() -> KeyPath:
            builder.combine(self._document, index, operation, selection, name)
            return (*builder.REGIONS, name)

        return self._build(combine, self.tr("Region {0}: {1}").format(name, operation))

    def rename_in_geometry(self, path: KeyPath) -> bool:
        """Rename a shape, a region or a boundary, with its references, asking the new name."""
        index = self._index
        if index is None:
            self.report_error(self.tr("The modules are still being read: try again soon."))
            return False
        name = self.ask_new_name(str(path[-1]))
        if not name:
            return False

        def rename() -> KeyPath:
            builder.rename(self._document, index, path, name)
            hidden = self.builder.hidden
            if path[:-1] == builder.SHAPES and path[-1] in hidden:  # it stays hidden
                self.builder.hide_shapes([name if n == path[-1] else n for n in hidden])
            if path[:-1] == builder.REGIONS:
                self.view.rename_region(str(path[-1]), name)
            return (*path[:-1], name)

        return self._build(rename, self.tr("Renamed {0} to {1}").format(path[-1], name))

    def remove_from_geometry(self, paths: Sequence[KeyPath]) -> bool:
        """Remove shapes, regions and boundaries of the geometry."""
        gone: list[str] = []

        def remove() -> KeyPath:
            for path in paths:
                if self._document.value(path) is not None:  # else it went with another
                    gone.extend(builder.remove(self._document, path))
            return paths[0][:-1]

        names = ", ".join(str(path[-1]) for path in paths)
        done = self._build(remove, self.tr("Removed {0}").format(names))
        if gone:
            self.log.write(self.tr("Removed with it: {0}").format(", ".join(gone)))
        return done

    def _build(self, edit: Callable[[], KeyPath], message: str) -> bool:
        """Make an edit of the geometry, one step to undo, and go to what it gives."""
        self._flush_text()
        before = self._document.text
        try:
            path = edit()
        except DocumentError as error:
            self._document.set_text(before)  # no half-made edit
            self.report_error(str(error))
            return False
        self.log.write(message)
        self._document_changed()
        self.select_path(path)
        return True

    # ------------------------------------------------------------------ nodes
    def add_node(self, block: str, offer: Offer | None = None) -> bool:
        """Add to the model what the menus offer, and show its form.

        Parameters
        ----------
        block : str
            Where it goes: ``library`` and ``materials`` (a material, of the library or with its
            own properties), ``physics``, ``boundary_conditions``, ``sources``, ``studies``,
            ``steps``, a section of :data:`~omphys_gui.model.nodes.ENTRIES` or of
            :data:`~omphys_gui.model.nodes.BLOCKS`, or ``parameters``.
        offer : Offer, optional
            Its type, from :class:`~omphys_gui.model.nodes.Catalog`; none for a material or a
            parameter. A study starts with a step of the type.

        Returns
        -------
        bool
            Whether it was added.
        """
        library = ""
        if block == "library":
            library = self.ask_library_material() or ""
            if not library:
                return False
        parameter = ""
        if block == nodes.PARAMETERS:
            parameter = self.ask_parameter() or ""
            if not parameter:
                return False
        self._flush_text()
        document, catalog = self._document, self._catalog
        selected = self._selected or ()

        def add() -> KeyPath:
            if block in ("library", "materials"):
                return nodes.add_material(document, library)
            if block == nodes.PARAMETERS:
                return nodes.add_parameter(document, parameter)
            if catalog is None or offer is None:
                raise DocumentError(self.tr("The modules are still being read: try again soon."))
            if block in nodes.ENTRIES:
                return nodes.add_entry(document, catalog, block, offer)
            if block == "physics":
                return nodes.add_physics(document, offer.name)
            if block == "studies":
                return nodes.add_study(document, catalog, offer.name)
            if block == nodes.STEPS:
                study = nodes.owner(document.data, nodes.STUDIES, selected)
                return nodes.add_step(document, catalog, study, offer.name)
            physics = nodes.owner(document.data, nodes.PHYSICS, selected)
            if block in nodes.BLOCKS:
                return nodes.add_part(document, catalog, block, offer, physics)
            return nodes.add_item(document, catalog, physics, block, offer)

        name = offer.title if offer is not None else library or parameter
        name = name or self.tr("own properties")
        done = self._build(add, self.tr("Added to {0}: {1}").format(in_words(block), name))
        if done:
            self.tabs.setCurrentWidget(self.settings)
            chosen = offer.needs if offer is not None else ()
            QTimer.singleShot(0, self.settings, lambda: self._go_to_missing(chosen))
        return done

    def add_at(self, pick: Pick, block: str, physics: str, offer: Offer) -> bool:
        """Add a condition to a face, or a source to a region, and show its form.

        A face without a name gets one first; both are one step to undo.

        Parameters
        ----------
        pick : Pick
            The place, from the geometry view.
        block : str
            ``boundary_conditions`` or ``sources``.
        physics : str
            The physics of the model that gets it.
        offer : Offer
            Its type, from :class:`~omphys_gui.model.nodes.Catalog`.

        Returns
        -------
        bool
            Whether it was added.
        """
        catalog = self._catalog
        if catalog is None:
            return False
        self._flush_text()
        with self._one_step():
            on_face = block == nodes.CONDITIONS
            name = (pick.interface or pick.boundary) if on_face else pick.region
            name = name or (on_face and self._name_new_boundary(pick)) or ""
            done = bool(name) and self._build(
                lambda: nodes.add_item(self._document, catalog, physics, block, offer, name),
                self.tr("{0} on {1}").format(offer.title, name),
            )
        if done:
            self.tabs.setCurrentWidget(self.settings)
            QTimer.singleShot(0, self.settings, lambda: self._go_to_missing(offer.needs))
        return done

    def edit_item(self, path: KeyPath) -> None:
        """Show the form of a condition or a source of the model."""
        self.select_path(path)
        self.tabs.setCurrentWidget(self.settings)

    def type_title(self, path: KeyPath) -> str:
        """Return the title of the type of what is at a key path of the model."""
        return self._index.type_title(self._document.data, path) if self._index else ""

    def why_unnamed(self, pick: Pick) -> str:
        """Say why a face without a name cannot get one here; empty when it has or can."""
        if pick.boundary or pick.interface:
            return ""
        proposal = self._proposal(pick.entity)
        return proposal.message if proposal is not None and not proposal.ok else ""

    def name_interface_at(self, pick: Pick) -> bool:
        """Offer to name the interface between the two regions that a face is of."""
        preview = self.view.preview
        pairs = preview.touching if preview is not None else ()
        places = [i for i, pair in enumerate(pairs) if {*pair.between} == {*pick.between}]
        return self.name_interfaces(places)

    def search_to_add(self) -> bool:
        """Find by typing what to add to the model, add it and show its form.

        Returns
        -------
        bool
            Whether something was added.
        """
        if self._catalog is None:
            self.log.write(self.tr("The modules are still being read: try again soon."))
            return False
        self._flush_text()
        entry = self.ask_what_to_add(everything(self._catalog, self._document.data))
        if entry is None:
            return False
        selected = self._selected or ()
        if entry.owner and selected[: len(entry.owner)] != entry.owner:
            self.select_path(entry.owner)
        return self.add_node(entry.block, entry.offer)

    def _go_to_missing(self, chosen: Sequence[str] = ()) -> None:
        """Give the keyboard to the first field that must be filled in, or was chosen."""
        form = self.form
        if form is None:
            return
        for spec in form.spec.walk():
            wanted = spec.path[len(form.spec.path) :][:1]
            top = form.spec.find((*form.spec.path, *wanted))
            needed = spec.required and (top is None or top.required or spec.path[-2] in chosen)
            needed = needed or (wanted == spec.path[-1:] and spec.key in chosen)
            if not needed or self._document.value(spec.path):
                continue
            if (widget := form.widget_of(spec.path)) is not None:
                self.settings.keep_in_sight(widget)
                return

    def rename_selected(self) -> bool:
        """Rename the selected node and what names it, asking the new name."""
        path, index = self._selected or (), self._index
        if not nodes.can_rename(path):
            return self.rename_in_geometry(path) if is_part(path) else False
        if index is None:
            self.report_error(self.tr("The modules are still being read: try again soon."))
            return False
        name = self.ask_new_name(str(path[-1]))
        if not name:
            return False
        done = self._build(
            lambda: nodes.rename(self._document, index, path, name),
            self.tr("Renamed {0} to {1}").format(path[-1], name),
        )
        study, old = self.study_panel.study, str(path[-1])
        if (
            done
            and name != old
            and study is not None
            and names_it(study, self._document, str(path[0]), old)
        ):  # a file of its own, that Undo does not reach
            self.log.write(
                self.tr("The study {0} still names {1}: change it there").format(study.title, old)
            )
        return done

    def move_selected(self, offset: int) -> bool:
        """Move the selected condition, source, step or view up or down among the others."""
        path = self._selected or ()
        if not nodes.can_move(self._document.data, path, offset):
            return False
        way = self.tr("down") if offset > 0 else self.tr("up")
        said = (
            self.tr("Moved {0} of {1} {2}").format(path[2], path[1], way)
            if len(path) > 2
            else self.tr("Moved the view {0} {1}").format(path[1], way)
        )
        return self._build(lambda: nodes.move(self._document, path, offset), said)

    def duplicate_selected(self) -> bool:
        """Add another node like the one selected, and select it."""
        path = self._selected or ()
        if not nodes.can_duplicate(path):
            return False
        node = find(self._nodes, path)
        label = node.label if node is not None else str(path[-1])
        return self._build(
            lambda: nodes.duplicate(self._document, path), self.tr("Duplicated {0}").format(label)
        )

    def remove_selected(self) -> bool:
        """Remove the selected node; what names it stays, and the check marks it."""
        path = self._selected or ()
        if not nodes.can_remove(path):
            return (
                self.remove_from_geometry(self.builder.selection or [path])
                if is_part(path)
                else False
            )
        node = find(self._nodes, path)
        label = node.label if node is not None else str(path[-1])
        return self._build(
            lambda: nodes.remove(self._document, path), self.tr("Removed {0}").format(label)
        )

    def ask_what_to_add(self, entries: Sequence[Entry]) -> Entry | None:
        """Ask what to add (a dialog; tests replace it)."""
        dialog = SearchDialog(entries, self)
        return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def _ask_materials(self) -> bool:
        """Ask the material of each region that has none; whether every one was chosen."""
        asked = without_material(self._findings, self._document.data)
        library = library_materials(self._document.base_folder)
        for place, (region, needs) in enumerate(asked.items(), start=1):
            question = self.tr('What is the region "{0}" made of?').format(region)
            if len(asked) > 1:
                question += self.tr(" ({0} of {1})").format(place, len(asked))
            among, refusal = self._suitable(library, region, needs), ""
            while True:
                chosen = self.ask_library_material(
                    "\n".join(filter(None, (question, refusal))), among
                )
                if not chosen:
                    return False
                if not (refusal := self._refused(chosen, region)):
                    break
            self._build(
                partial(nodes.give_material, self._document, chosen, region),
                self.tr("Material of {0}: {1}").format(region, chosen),
            )
        return bool(asked)

    def _suitable(
        self, materials: Sequence[LibraryMaterial], region: str, needs: Collection[str]
    ) -> tuple[LibraryMaterial, ...]:
        """Return the materials that a region can be of, by what the model reads.

        A property that varies, with the temperature nearly always, serves only a model that
        solves what it varies with: the check says it of one material, which stands for the others.
        """
        found = that_have(materials, needs)
        varies = [material for material in found if material.varying & {*needs}]
        if varies and self._refused(varies[0].id, region):
            return tuple(material for material in found if material not in varies) or found
        return found

    def _refused(self, library: str, region: str) -> str:
        """Return why the model cannot have a material in a region; empty when it can."""
        from omphys_gui.model.validation import validate

        trial = ModelDocument(self._document.text, self._document.path)
        path = nodes.give_material(trial, library, region)
        found = validate(trial.text, trial.base_folder).findings
        wrong = (f for f in found if f.severity is Severity.ERROR and f.path[:2] == path)
        return next((in_language(f.message) for f in wrong), "")

    def ask_library_material(
        self, question: str = "", among: Sequence[LibraryMaterial] = ()
    ) -> str | None:
        """Ask for a material of the library (a dialog; tests replace it).

        Parameters
        ----------
        question : str, optional
            What it is for, said on top.
        among : sequence of LibraryMaterial, optional
            Those to choose from; by default, all that there are.
        """
        materials = among or library_materials(self._document.base_folder)
        if not materials:
            folders = "\n".join(map(str, library_folders(self._document.base_folder)))
            self.report_error(
                self.tr("No material library here. These folders were searched:\n{0}").format(
                    folders
                )
            )
            return None
        dialog = MaterialDialog(materials, self, question)
        return dialog.chosen() if dialog.exec() == QDialog.DialogCode.Accepted else None

    def ask_region_name(self, default: str, operation: str) -> str | None:
        """Ask the name of the region an operation gives (a dialog; tests replace it)."""
        name, ok = QInputDialog.getText(
            self, operation.capitalize(), self.tr("Name of the region:"), text=default
        )
        return name.strip() or None if ok else None

    def ask_parameter(self) -> str | None:
        """Ask for a new parameter (a dialog; tests replace it)."""
        return ask_parameter(self)

    def ask_new_name(self, old: str) -> str | None:
        """Ask another name (a dialog; tests replace it)."""
        name, ok = QInputDialog.getText(
            self, self.tr("Rename"), self.tr("New name of {0}:").format(old), text=old
        )
        return name.strip() or None if ok else None

    def ask_geometry_path(self) -> Path | None:
        """Ask for a geometry file (a dialog; tests replace it)."""
        name, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import geometry file"),
            str(self._document.base_folder),
            self.tr(IMPORT_FILTER),
        )
        return Path(name) if name else None

    def ask_boundary_name(self, default: str, proposal: Proposal) -> str | None:
        """Ask the name of a new boundary for an unnamed face (a dialog; tests replace it).

        In a geometry built from shapes, the boundaries there are can be chosen too.
        """
        existing = declared(self._document, "boundaries")
        if existing and source_kind(self._document.value(("geometry", "source"))) == "shapes":
            name, ok = QInputDialog.getItem(
                self,
                self.tr("Name the face"),
                self.tr(
                    "{0}.\nA new boundary (letters without accents, digits, _, - and .), or one "
                    "to add the face to:"
                ).format(proposal.message),
                [default, *existing],
                0,
                True,
            )
            return name.strip() or None if ok else None
        name, ok = QInputDialog.getText(
            self,
            self.tr("New boundary"),
            self.tr(
                "The face has no boundary name. Selector: {0}.\nName of the new boundary "
                "(letters without accents, digits, _, - and .):"
            ).format(proposal.message),
            text=default,
        )
        return name.strip() or None if ok else None

    def name_interfaces(self, chosen: Sequence[int] | None = None) -> bool:
        """Offer an interface for each pair of regions that touch and has none.

        Parameters
        ----------
        chosen : sequence of int, optional
            The pairs marked at first (places in ``last_preview.preview.touching``); all when
            omitted.

        Returns
        -------
        bool
            Whether any was added.
        """
        outcome = self._last_preview
        preview = outcome.preview if outcome is not None else None
        if preview is None:
            self.report_error(self.tr("The interfaces are found in the geometry preview (F6)."))
            return False
        pairs = self._without_interface(preview)
        if not pairs:
            self.report_error(self.tr("No regions touch without an interface between them."))
            return False
        marked = range(len(preview.touching)) if chosen is None else chosen
        taken = (*declared(self._document, "boundaries"), *declared(self._document, "interfaces"))
        wanted = self.ask_interfaces(pairs, taken, [preview.touching[i].between for i in marked])
        if not wanted:
            return False
        try:
            add_interfaces(self._document, wanted)
        except DocumentError as error:
            self.report_error(str(error))
            return False
        for name, (first, second) in wanted:
            self.log.write(
                self.tr("New interface {0}: from {1} to {2}").format(name, first, second)
            )
        self._document_changed()
        return True

    def _without_interface(self, preview: Preview) -> list[tuple[str, str]]:
        """Return the pairs of the preview the model has not named since."""
        named = []
        for name in declared(self._document, "interfaces"):
            between = self._document.value(("geometry", "interfaces", name, "between"))
            named.append(frozenset(names_of(between)))
        return [t.between for t in preview.touching if frozenset(t.between) not in named]

    def ask_interfaces(
        self,
        pairs: Sequence[tuple[str, str]],
        taken: Sequence[str],
        marked: Sequence[tuple[str, str]],
    ) -> list[tuple[str, tuple[str, str]]]:
        """Ask which interfaces to add and their names (a dialog; tests replace it)."""
        dialog = InterfacesDialog(pairs, taken, marked, self)
        return dialog.interfaces() if dialog.exec() == QDialog.DialogCode.Accepted else []

    def _document_changed(self) -> None:
        """Show an edit made to the document outside the forms and the YAML tab."""
        self._sync_text()
        self._nodes = self._outline()
        self._fill_tree()
        self._update_title()
        self._schedule_validation()
        self._maybe_preview()
        self._show_selected(force=True)

    def _maybe_preview(self) -> None:
        data = self._document.data
        if data is None:
            return
        self._read_freecad()
        key = json.dumps(
            [self._document.value((section,)) for section in ("geometry", "mesh", "parameters")],
            default=str,
            sort_keys=True,
        )
        if key == self._preview_key:
            return
        self._preview_key = key
        self._preview_problems = None  # of the geometry before; the next preview tells anew
        self.meshing.changed()
        if not self.auto_preview:
            return
        if freecad.sets_cells(self._document.value(("geometry", "source"))):
            # FreeCAD would open the document, which runs its add-ons: only when asked (ADR 0067)
            self._preview_timer.stop()
            self.view.show_state(
                self.tr(
                    "The model sets cells of the FreeCAD document: Update preview (F6) shows it, "
                    "with FreeCAD if a value is not that of the file. Do it only with a document "
                    "you trust."
                )
            )
            return
        self._preview_timer.start()

    def _previewed(self, generation: int, outcome: PreviewOutcome) -> None:
        if generation != self._preview_generation:
            return
        if self.view.dragging:  # the picture does not change under the mouse
            self.view.show_ground(outcome.preview)
            QTimer.singleShot(100, self, lambda: self._previewed(generation, outcome))
            return
        self.view.stop_drawing()  # the shape drawn is in the picture now, or cannot be
        self._last_preview = outcome
        if self._requested_key == self._preview_key:  # else the geometry changed meanwhile
            self._preview_problems = outcome
            self._show_findings(self._checked)
        preview = outcome.preview
        if preview is None:
            texts = [
                ".".join(str(k) for k in p.location) + ": " + in_language(p.message)
                if p.location
                else in_language(p.message)
                for p in outcome.problems
            ]
            self.view.show_state(
                self.tr("No preview (the geometry must validate): {0}").format(
                    texts[0] if texts else ""
                )
                if outcome.geometry_only
                else self.tr("No preview: {0}").format(texts[0] if texts else "")
            )
            for text in texts:
                self.log.write(self.tr("Preview: {0}").format(text))
            return
        self.view.show_preview(preview)
        self.meshing.previewed(outcome)
        self._drawn_shapes = self._requested_shapes
        if self.view.graphics is not None and not self._graphics_logged:
            self._graphics_logged = True  # the OpenGL found, once (for problem reports)
            self.log.write(self.view.graphics.message())
        self.view.show_message(
            self.tr(
                "Regions: {0}, boundaries: {1}, interfaces: {2}, cells: {3} ({4:.1f} s)"
            ).format(
                len(preview.region_tags),
                len(preview.boundary_tags),
                len(preview.interface_tags),
                counted(len(preview.cells)),
                outcome.seconds,
            )
            + (
                self.tr("; geometry only (the model does not validate yet)")
                if outcome.geometry_only
                else ""
            )
            + (
                self.tr("; hidden: {0}").format(", ".join(self.view.hidden_shapes))
                if self.view.hidden_shapes
                else ""
            )
        )
        for problem in outcome.problems:
            self.log.write(self.tr("Preview: {0}").format(in_language(problem.message)))
        self._highlight_form_names()
        self._show_tools()

    def _pick_editors(self) -> list[NamesEditor]:
        form = self.form
        if form is None:
            return []
        return [
            editor
            for editor in form.editors.values()
            if isinstance(editor, NamesEditor) and editor.spec.picks in (*PICK_KINDS, "sides")
        ]

    def _pick_target(self, pick: Pick) -> NamesEditor | None:
        editors = self._pick_editors()
        focus = QApplication.focusWidget()
        for editor in editors:
            if focus is not None and (editor is focus or editor.isAncestorOf(focus)):
                return editor
        order = ("sides", "boundaries", "interfaces", "regions") if pick.facet else ("regions",)
        if pick.facet and pick.interface and not pick.boundary:
            order = ("sides", "interfaces", "boundaries", "regions")
        for kind in order:
            for editor in editors:
                if kind in editor.spec.kinds:
                    return editor
        return None

    def _picks_regions(self) -> bool:
        """Whether a click on a side would still give the form a region."""
        editor = self._pick_target(Pick(0, 0, 1, facet=True))
        return editor is not None and editor.spec.picks == "regions"

    def _picked(self, pick: Pick) -> None:
        """Put a picked name into the form's field (or declare a boundary for an unnamed face)."""
        with self._one_step():
            self._take_pick(pick)

    def _take_pick(self, pick: Pick) -> None:
        self.statusBar().showMessage(pick.text)
        editor = self._pick_target(pick)
        if editor is None:
            self.log.write(self.tr("Picked {0}").format(pick.text))
            if self._building and pick.facet and not pick.boundary:
                self._name_new_boundary(pick)
            return
        kind = editor.spec.picks
        if kind == "sides":
            self._pick_sides(editor, pick)
            return
        name = _name_in(editor, pick)
        if not name and kind == "boundaries" and pick.facet and not pick.interface:
            name = self._name_new_boundary(pick) or ""
            editor = self._pick_target(pick) if name else None  # the form was drawn again
            if editor is None:
                return
            editor.add([name])  # there already when the face went to a boundary of the field
            return
        if not name:
            self.log.write(
                self.tr("The picked {0} has no name among the {1}.").format(
                    pick.text, tr(NAMED[kind])
                )
            )
            return
        editor.toggle(name, name not in names_of(editor.value))

    def _pick_sides(self, editor: NamesEditor, pick: Pick) -> None:
        """Add the sides that hold a face to the boundary of the form, or take them out."""
        if pick.shape:
            self._say(self.tr("{0}: use it in a region first").format(pick.text))
            return
        boundary = str(editor.spec.path[-1])
        current = names_of(editor.value)
        if any(side in pick.sides or side in map(every_copy, pick.sides) for side in current):
            preview = self._last_preview.preview if self._last_preview is not None else None
            known = preview.sides() if preview is not None else ()
            left = builder.take_out(current, pick.sides, known)
            if left:
                editor.replace(left)
                return
            self._say(
                self.tr("{0} has no other side: remove the boundary instead").format(boundary)
            )
            return
        if pick.boundary and pick.boundary != boundary:
            self._say(
                self.tr("The face is in boundary {0}: take it out there first").format(
                    pick.boundary
                )
            )
            return
        proposal = self._proposal(pick.entity)
        if proposal is None or not proposal.ok:
            self._say(proposal.message if proposal is not None else pick.text)
            return
        editor.add(builder.side_names(proposal.selector))
        self._say(self.tr("{0}: {1}").format(boundary, proposal.message))

    def _proposal(self, entity: int) -> Proposal | None:
        """Return how a boundary would take a face of the latest preview."""
        preview = self._last_preview.preview if self._last_preview is not None else None
        return propose(preview, (entity,)) if preview is not None else None

    def _say(self, message: str) -> None:
        """Write a message in the log and in the status bar."""
        self.log.write(message)
        self.statusBar().showMessage(message)

    def _area_picked(self, picks: tuple[Pick, ...]) -> None:
        """Add the names of the faces in a rectangle to the form's field."""
        editor = self._pick_target(picks[0])
        if editor is None:
            self.log.write(self.tr("Picked {0}").format("; ".join(pick.text for pick in picks)))
            return
        kind = editor.spec.picks
        if kind == "sides":
            self._add_area(editor, picks)
            return
        editor.add([name for pick in picks if (name := _name_in(editor, pick))])
        without = [f"#{pick.entity}" for pick in picks if not _name_in(editor, pick)]
        if without:
            text = self.tr("{0} of {1} faces have no name among the {2}: {3}").format(
                len(without), len(picks), tr(NAMED[kind]), ", ".join(without)
            )
            if kind == "boundaries":
                text += self.tr(". Name faces... names them; a click names one.")
            self.log.write(text)
            self.statusBar().showMessage(text)

    def _add_area(self, editor: NamesEditor, picks: Sequence[Pick]) -> None:
        """Add the sides of the unnamed faces of a rectangle to the boundary of the form."""
        preview = self._last_preview.preview if self._last_preview is not None else None
        entities = [p.entity for p in picks if p.facet and not p.boundary and not p.between]
        if preview is None or not entities:
            self._say(self.tr("No face without a boundary in the rectangle."))
            return
        proposal = propose(preview, entities)
        if proposal.ok:
            editor.add(builder.side_names(proposal.selector))
        self._say(proposal.message)

    def name_faces(self, entities: Sequence[int]) -> bool:
        """Name several faces of the preview at once, and add the names to the form's field.

        It is one edit: a single undo takes it all back.

        Parameters
        ----------
        entities : sequence of int
            The faces' tags in the preview.

        Returns
        -------
        bool
            Whether any boundary was added.
        """
        outcome = self._last_preview
        preview = outcome.preview if outcome is not None else None
        if preview is None or not entities:
            return False
        each = [(entity, propose(preview, (entity,))) for entity in entities]
        together = propose(preview, entities)
        if not together.ok and not any(proposal.ok for _, proposal in each):
            self.report_error(each[0][1].message)
            return False
        taken = (*declared(self._document, "boundaries"), *declared(self._document, "interfaces"))
        wanted = self.ask_face_names(each, together, taken)
        if not wanted:
            return False
        with self._one_step():
            try:
                add_boundaries(self._document, wanted)
            except DocumentError as error:
                self.report_error(str(error))
                return False
            for name, proposal in wanted:
                self.log.write(self.tr("New boundary {0}: {1}").format(name, proposal.message))
            self._document_changed()
            editor = next((e for e in self._pick_editors() if e.spec.picks == "boundaries"), None)
            if editor is not None:
                editor.add([name for name, _ in wanted])
        return True

    def ask_face_names(
        self, faces: Sequence[tuple[int, Proposal]], together: Proposal, taken: Sequence[str]
    ) -> list[tuple[str, Proposal]]:
        """Ask for the names of several faces (a dialog; tests replace it)."""
        dialog = FacesDialog(faces, together, taken, self)
        return dialog.boundaries() if dialog.exec() == QDialog.DialogCode.Accepted else []

    def _name_new_boundary(self, pick: Pick) -> str | None:
        proposal = self._proposal(pick.entity)
        if proposal is None:
            return None
        if not proposal.ok:
            self._say(proposal.message)
            return None
        shapes = bool(pick.sides)
        base = proposal.selector if proposal.key == "sides" else f"face_{pick.entity}"
        if shapes:
            side = builder.side_names(proposal.selector)[0]
            base = re.sub(r"[^\w-]+", "_", side)  # hole[2].outer: hole_2_outer
        last = self._last_preview.preview if self._last_preview is not None else None
        base = (side_word(last, pick.entity) if last is not None else "") or base
        default = unused_name(declared(self._document, "boundaries"), str(base))
        name = self.ask_boundary_name(default, proposal)
        if not name:
            return None
        if not is_name(name):
            self.report_error(tr(NAME_RULE).format(name))
            return None
        new = name not in declared(self._document, "boundaries")
        before = self._document.text
        try:
            if shapes:
                builder.add_sides(self._document, name, builder.side_names(proposal.selector))
            else:
                add_boundary(self._document, name, proposal)
        except DocumentError as error:
            self._document.set_text(before)
            self.report_error(str(error))
            return None
        text = self.tr("New boundary {0}: {1}") if new else self.tr("Boundary {0}: {1}")
        self.log.write(text.format(name, proposal.message))
        self._document_changed()
        return name

    def _highlight_form_names(self) -> None:
        editors = self._pick_editors()
        preview = self.view.preview
        if editors:
            editor, names = editors[0], names_of(editors[0].value)
            if preview is not None:
                places = ((kind, name) for kind in editor.spec.kinds for name in names)
                self.view.highlight([c for place in places for c in preview.cells_named(*place)])
            return
        path = self._selected or ()
        if preview is None or path[:-1] not in (builder.SHAPES, builder.REGIONS):
            return
        if path[:-1] == builder.REGIONS:
            self.view.highlight_names("regions", (str(path[-1]),))
        elif path[-1] in preview.unused:
            self.view.highlight_names("shapes", (str(path[-1]),))
        else:
            sides = [s for s in preview.sides() if shape_of(s) == path[-1]]
            self.view.highlight(preview.cells_on(sides))

    # ------------------------------------------------------------------ runs
    @property
    def running(self) -> bool:
        """Whether a run is going on (from its start to its outcome, in the GUI thread)."""
        return self._run_active or self.mesh_check.busy

    def run_model(self) -> bool:
        """Run the model in the engine (``omphys run`` or ``sweep``), after saving it.

        The model must be free of errors (live validation); a model never saved is saved
        first, a changed one is saved to its file.

        Returns
        -------
        bool
            Whether the run started.
        """
        result = self._ready_to_run()
        if result is None or not self.engine_setup.require() or not self.meshing.may_run():
            return False
        sweep = self._document.value(("sweep",)) is not None
        if not sweep and self.write_vtk:
            self._request_vtk()
        if (self._document.path is None or self._document.modified) and not self.save():
            return False
        path = self._document.path
        assert path is not None
        jobs, processes = 1, self.engine_settings.processes
        if sweep:
            jobs, processes = sweep_plan(self.engine_settings, result.points)
        output = None if sweep else self._folder_for_the_run(path)
        arguments = model_arguments(path, sweep=sweep, jobs=jobs, output=output)
        panel = self.sweep_panel if sweep else None
        if not self._start(arguments, path.parent, jobs, processes, panel):
            self._runs.end(well=False)
            return False
        if sweep:
            self._show_sweep_tab(on=True)
            self._to_the_results(self.sweep_panel)
        return True

    def _folder_for_the_run(self, path: Path) -> str | None:
        """Return a folder of its own for a run, so that it spoils no results if it fails."""
        model = str(self._document.value(("name",)))
        folder = self._runs.begin(path.parent, model, self._document.text)
        if self._runs.not_kept is NotKept.NO_ROOM:
            self.log.write(self.tr("There is no disk space to keep the previous run."))
        elif self._runs.not_kept is not None:
            self.log.write(
                self.tr("The previous run cannot be kept: this one is written over its results.")
            )
        return folder

    def _ready_to_run(self) -> ValidationResult | None:
        """Return the check of a model that can run now; ``None`` (the user is told) if not."""
        if self.running:
            return None
        self._flush_text()
        result = self._check_now()
        if without_material(self._findings, self._document.data):
            if not self._ask_materials():
                return None  # given up: the user knows why it does not run
            result = self._check_now()
        if not result.ok:
            self._bring(self.problems_dock)
            self.report_error(self._refusal(result))
            return None
        return result

    def _check_now(self) -> ValidationResult:
        """Return the check of the model as it is, made here if the last edits had none."""
        result = self._result
        if result is None or self._result_generation != self._generation:
            from omphys_gui.model.validation import validate

            result = validate(self._document.text, self._document.base_folder)
            self._validated(self._generation, result)
        return result

    def _refusal(self, result: ValidationResult | None) -> str:
        """Say why the model that a check was of cannot run, or nothing."""
        if result is None or result.ok:
            return ""
        wrong = any(item.severity is Severity.ERROR for item in self._findings)
        return (
            self.tr("The model has errors: fix them before running it.")
            if wrong or result.failure
            else self.tr("The model is not complete: Problems lists what is still missing.")
        )

    def _show_run_state(self) -> None:
        """Say in the empty view of the results whether the model runs, or why it cannot."""
        ours = self._run_document is self._document
        refusal, first = self._refusal(self._result), ""
        if refusal and without_material(self._findings, self._document.data):
            refusal, first = "", self.tr("Omphys asks first what each part is made of.")
        if self.running and not ours:
            refusal = self.tr("Another model is running: wait for it to end, or stop it.")
        self.results_view.nothing.show_state(
            running=self.running and ours,
            progress=self.run_label.text(),
            refusal=refusal,
            failed=self._run_broke,
            first=first,
        )

    def _start(
        self,
        arguments: list[str],
        folder: Path,
        jobs: int,
        processes: int,
        panel: SweepPanel | StudyPanel | None = None,
    ) -> bool:
        """Start the engine in a folder; ``panel`` follows the points."""
        self.run_progress = RunProgress()
        self.last_outcome = None
        try:
            engine = engine_file.read()
        except engine_file.EngineFileError as error:
            self.log.write(self.tr("Engine file ignored: {0}").format(error))
            engine = None
        config = runner_config(self.engine_settings, engine)
        try:
            command = self._runner.start(
                config,
                arguments,
                str(folder),
                processes=processes,
                popen=self.run_popen,
            )
        except (OSError, ValueError) as error:
            self.report_error(self.tr("Cannot start the engine: {0}").format(error))
            return False
        self._run_active = True
        self._at_run = self._texts(), self._cursor()
        self._run_document = self._document
        self.results_view.prepare_graphics()  # the OpenGL check runs beside the engine
        self._run_panel = panel
        self._last_lines.clear()
        if panel is not None:
            panel.begin(lambda name: Path(host_path(config, name, str(folder))), jobs)
        self.study_panel.set_busy(True)
        self.log.write("$ " + " ".join(command))
        if self._log_opened:  # by the failure of the run before
            self._log_opened = False
            self.log_dock.hide()
        self.run_action.setEnabled(False)
        self.abort_action.setEnabled(True)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.run_label.setText(self.tr("starting the engine..."))
        self._run_broke = False
        self._say_ready("")
        self._show_run_state()
        return True

    # ------------------------------------------------------------------ sensitivity studies
    def new_study(self) -> bool:
        """Write a new sensitivity study beside the model and show it (``omphys uq``)."""
        self._flush_text()
        if self._document.path is None and not self.save():
            return False
        if not self.confirm_discard_study():
            return False
        try:
            study = create_study(self._document)
        except (OSError, DocumentError) as error:
            self.report_error(self.tr("No new study: {0}").format(error))
            return False
        self.log.write(self.tr("New sensitivity study: {0}").format(study.path))
        self.show_study(study)
        return True

    def open_study(self, path: str | Path | None = None) -> bool:
        """Open a sensitivity study of this model, asking for it when ``path`` is ``None``."""
        if not self.confirm_discard_study():
            return False
        if path is None:
            path = self.ask_study_path()
            if path is None:
                return False
        try:
            study = open_study(path, self._document.path)
        except (OSError, DocumentError) as error:
            self.report_error(self.tr("Cannot open the study: {0}").format(error))
            return False
        self.show_study(study)
        return True

    def ask_study_path(self) -> Path | None:
        """Ask for a study file (a dialog; tests replace it)."""
        name, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Open sensitivity study"),
            str(self._document.base_folder),
            self.tr("Sensitivity study (*.yaml *.yml);;All files (*)"),
        )
        return Path(name) if name else None

    def save_study(self) -> bool:
        """Save the study to its file."""
        study = self.study_panel.study
        if study is None:
            return False
        try:
            written = study.save()
        except (OSError, DocumentError) as error:
            self.report_error(self.tr("Cannot save {0}: {1}").format(study.path, error))
            return False
        self.log.write(self.tr("Saved {0}").format(written))
        self.study_panel.saved()
        self._update_title()
        return True

    def run_study(self) -> bool:
        """Run the study in the engine (``omphys uq``), after saving it and the model.

        Returns
        -------
        bool
            Whether the run started.
        """
        study = self.study_panel.study
        if study is None or study.path is None or self._ready_to_run() is None:
            return False
        if not self.study_panel.check_now():
            self.report_error(self.tr("The study has errors: fix them before running it."))
            return False
        if not self.engine_setup.require():
            return False
        if self._document.modified and not self.save():
            return False
        if study.modified and not self.save_study():
            return False
        jobs, processes = sweep_plan(self.engine_settings, self.study_panel.runs)
        extra = ["--jobs", str(jobs)] if jobs > 1 else []
        arguments = progress_arguments("uq", study.path.name, extra=extra)
        return self._start(arguments, study.path.parent, jobs, processes, self.study_panel)

    def show_study(self, study: ModelDocument) -> None:
        """Show a study of the open model, in the results."""
        self.study_panel.clear()
        self.study_panel.show_study(study)
        self._show_study_tab(on=True)
        self._to_the_results(self.study_panel)
        self._update_title()

    def _show_study_tab(self, *, on: bool) -> None:
        self._show_results_tab(self.study_panel, on=on)

    def _request_vtk(self) -> None:
        """Make the run write the files the results view reads (ADR 0036 §7)."""
        try:
            changed = request_vtk(self._document)
        except DocumentError as error:
            self.log.write(str(error))
            return
        if changed:
            self.log.write(
                self.tr("Added vtk to the model's output.formats, for the results view.")
            )
            self._document_changed()

    def abort_run(self) -> None:
        """Stop the run and the whole process tree."""
        if self.running:
            self.log.write(self.tr("Aborting the run..."))
            self._runner.cancel()
            self.mesh_check.cancel()

    def run_allowed(self, *, allowed: bool) -> None:
        """Let the model run, or not while its mesh is checked: one run at a time."""
        self.study_panel.set_busy(not allowed)
        self.run_action.setEnabled(allowed)
        self.abort_action.setEnabled(not allowed)
        self._show_run_state()

    def engine_in_use(self) -> RunnerConfig:
        """Return how the engine is reached: what the engine file says, or the settings."""
        try:
            engine = engine_file.read()
        except engine_file.EngineFileError:
            engine = None
        return runner_config(self.engine_settings, engine)

    def use_engine_file(self) -> None:
        """Use the engine that was installed now, also if its box in the settings is off."""
        if not self.engine_settings.use_engine_file:
            self.engine_settings = replace(self.engine_settings, use_engine_file=True)
            if self._save_settings:
                _store_engine_settings(self.engine_settings)

    def edit_engine_settings(self) -> None:
        """Show the preferences open at the engine, where it can be checked too."""
        self.edit_preferences(at_engine=True)

    def edit_preferences(self, *, at_engine: bool = False) -> None:
        """Show the preferences, and use them if the user says so."""
        dialog = self.preferences()
        dialog.show_engine(at_engine)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.use_preferences(dialog)

    def preferences(self) -> PreferencesDialog:
        """Make the dialog of the preferences, with those in use."""
        try:
            engine = engine_file.read()
        except engine_file.EngineFileError:
            engine = None
        return PreferencesDialog(
            EnginePanel(self.engine_settings, engine, str(self._document.base_folder)),
            vtk=self.write_vtk,
            daily=self.updates.daily,
            no_updates=self.updates.refusal(),
            parent=self,
        )

    def use_preferences(self, dialog: PreferencesDialog) -> None:
        """Keep and use what changed in the preferences."""
        if (code := dialog.language_box.currentData()) != language.stored():
            language.store(code)
        if (appearance := dialog.appearance_box.currentData()) != stored_appearance():
            choose_appearance(appearance)
        if (vtk := dialog.vtk_box.isChecked()) != self.write_vtk:
            self.write_vtk = vtk
            QSettings().setValue(VTK_KEY, vtk)
        if (settings := dialog.engine.settings()) != self.engine_settings:
            self.engine_settings = settings
            if self._save_settings:
                _store_engine_settings(settings)
        if choose_system(System(dialog.units_box.currentData())):
            self._other_units()
        daily = dialog.daily_box
        if daily.isEnabled() and daily.isChecked() != self.updates.daily:
            self.updates.choose(daily.isChecked())

    def _run_item(self, item: object) -> None:
        if isinstance(item, OutputLine):
            if item.text.strip():
                self._last_lines.append(item.text)
            text = log_line(item.text)
            self.log.write(text if item.stream == "stdout" else f"! {text}")
            return
        if not isinstance(item, ProgressEvent):
            return
        self.run_progress.update(item)
        if self._run_document is self._document and self._run_panel is not None:
            self._run_panel.update_run(item)
        if isinstance(item, RunWarning | RunError):
            self.log.write(f"{tr(item.name)}: {of_run(item.message)}")
        self.progress_bar.setValue(round(self.run_progress.fraction * 1000))
        self.run_label.setText(progress_text(self.run_progress))
        self._show_run_state()

    def _run_finished(self, outcome: RunOutcome) -> None:
        cancelled = self._runner.cancelled or outcome.process.cancelled
        if self._runs.end(well=outcome.ok and not cancelled):
            self._ended = outcome  # its results are taking their place
        else:
            self._run_in_place(outcome)

    def _run_placed(self, folder: Path) -> None:
        """Go on with a run that ended well, now that its results are in their place."""
        outcome, self._ended = self._ended, None
        if outcome is None:
            return
        if not self._runs.in_its_place(folder):
            self.log.write(
                self.tr(
                    "Another program is using the results of the run before: the new ones are in "
                    "{0} until it lets them go."
                ).format(folder)
            )
        manifest = str(folder / MANIFEST_FILE)
        self._run_in_place(replace(outcome, manifest=manifest, output_dir=str(folder)))

    def _runs_recovered(self) -> None:
        """Say that the latest results took their place, and show them there if they were seen."""
        self.log.write(self.tr("The results of the last run are in their place now."))
        results = self.results_view.results
        if results is not None and not results.folder.exists():
            latest = self._document.base_folder / "results" / results.model
            self._show_results(latest / MANIFEST_FILE)

    def _run_in_place(self, outcome: RunOutcome) -> None:
        self.last_outcome = outcome
        cancelled = self._runner.cancelled or outcome.process.cancelled
        self._run_broke = self._run_document is self._document and not outcome.ok and not cancelled
        busy = self._edited_since_the_run()  # before the results are shown: that moves the cursor
        self._run_ended()
        ours = self._run_document is self._document
        failed_points, problem = 0, ""
        study = self._run_panel is self.study_panel
        if ours and self._run_panel is not None:
            self._run_panel.end()
        if ours and study:
            problem = self._study_finished(outcome)
        elif ours and outcome.manifest and Path(outcome.manifest).name == SWEEP_FILE:
            self._show_results(Path(outcome.manifest))  # also when some points failed
            failed_points = sum(p.status == FAILED for p in self.sweep_panel.points)
        if outcome.ok:
            self.progress_bar.setValue(1000)
            where = outcome.manifest or outcome.output_dir or ""
            self.log.write(self.tr("Finished: {0}").format(where))
            self.run_label.setText(self.tr("finished"))
            shown = (SWEEP_FILE, UQ_FILE)
            if outcome.manifest and ours and Path(outcome.manifest).name not in shown:
                problem = self._show_results(Path(outcome.manifest), new=True)
            if ours and not problem and outcome.manifest and not self.at_start:
                if busy and self._step is not Step.RESULTS:
                    self.statusBar().showMessage(
                        self.tr("The results are ready, in the step Results (Ctrl+6)")
                    )
                else:
                    self._to_the_results(self.results_pages.currentWidget())
        elif cancelled:
            self.log.write(self.tr("Run aborted."))
            self._say_older(
                self.tr("The run was stopped. These results are from before the last change.")
            )
            self.run_label.setText(self.tr("aborted"))
        else:
            for error in outcome.errors:
                self.log.write(f"{tr('error')}: {of_run(error.message)}")
            if failed_points:
                self.log.write(
                    self.tr("Sweep finished with {0} failed points.").format(failed_points)
                )
                self.run_label.setText(self.tr("finished, with failed points"))
                return
            self._say_older(
                self.tr("The run failed. These results are from before the last change.")
            )
            code = outcome.process.code
            self.log.write(self.tr("Run failed (exit code {0}).").format(code))
            self.run_label.setText(self.tr("failed"))
            self._open_log()

    def _say_older(self, text: str) -> None:
        """Say over the results that they are not of the run that has just ended."""
        results = self.results_view.results
        kept = self._run_panel is None and self._runs.not_kept is None  # else it wrote over them
        if results is None or not kept or self._run_document is not self._document:
            return
        if results.model == str(self._document.value(("name",))):
            self.run_band.say_instead(text)

    def _open_log(self) -> None:
        """Show the log of a run that failed, behind the start page if that is what is seen."""
        if not self.log_dock.isHidden():
            self.log_dock.raise_()
            return
        self._log_opened = True
        if self.at_start:
            if self.log_dock not in self._hidden_at_start:
                self._hidden_at_start.append(self.log_dock)
            return
        self._bring(self.log_dock)

    def _to_the_results(self, page: QWidget) -> None:
        """Pass to the last step, with this page of the results."""
        self.go_to_step(Step.RESULTS)
        self.results_pages.setCurrentWidget(page)  # after it: a saved view brings its own
        if QApplication.focusWidget() is None:  # it was in the form that this closed
            self.tree.setFocus()

    def _texts(self) -> tuple[str, str]:
        return self._document.text, self.yaml_editor.toPlainText()

    def _cursor(self) -> tuple[QWidget | None, str]:
        """Return the field of the form or the YAML editor that has the cursor, and its text."""
        field = QApplication.focusWidget()
        if field is not None and self.settings.isAncestorOf(field):
            if isinstance(field, QLineEdit):
                return field, field.text()
            if isinstance(field, QComboBox) and field.isEditable():  # a unit
                return field, field.currentText()
            if isinstance(field, QPlainTextEdit) and not field.isReadOnly():
                return field, field.toPlainText()
        return None, ""

    def _edited_since_the_run(self) -> bool:
        """Whether the user changed the model since the run began, or is about to.

        About to: the cursor is in a field where it was not, or that has another text. The
        field of then may be gone, its form built again; it is only compared, never read.
        """
        texts, (field, text) = self._at_run
        now, written = self._cursor()
        return self._texts() != texts or (
            now is not None and (now is not field or written != text)
        )

    def _study_finished(self, outcome: RunOutcome) -> str:
        """Show the indices of a study that ended, or why there are none; return why."""
        problem = ""
        if outcome.manifest and Path(outcome.manifest).name == UQ_FILE:
            problem = self._show_results(Path(outcome.manifest))
            if problem:
                self.study_panel.show_problem(problem)
        elif outcome.errors:
            self.study_panel.show_problem("\n".join(of_run(e.message) for e in outcome.errors))
        elif self._runner.cancelled or outcome.process.cancelled:
            self.study_panel.show_problem(self.tr("Stopped. Run the study again to go on."))
        else:  # it ended without its events: a crash, no engine, or one without this command
            text = self.tr("The engine ended without a result (exit code {0}).")
            lines = [text.format(outcome.process.code), *self._last_lines]
            self.study_panel.show_problem("\n".join(lines))
        return problem

    # ------------------------------------------------------------------ results
    def open_results(self, path: str | Path | None = None) -> bool:
        """Show the results of a run, asking for its manifest when ``path`` is ``None``."""
        if path is None:
            path = self.ask_results_path()
            if path is None:
                return False
        problem = self._show_results(Path(path))
        if problem:
            self.report_error(problem)
        else:
            self._to_the_results(self.results_pages.currentWidget())
            self._offer_its_model()
        return not problem

    @property
    def _only_results(self) -> bool:
        """Whether results are shown and no model was opened or begun."""
        shown = (
            self.study_panel.indices.results,
            self.results_view.results,
            self.sweep_panel.results,
        )
        begun = not self._document.untouched or any(
            self._document.value((section,)) for section in ("physics", "materials")
        )  # an example is untouched too
        return not begun and any(results is not None for results in shown)

    def _offer_its_model(self) -> None:
        """Offer the model of the results shown, if there is none in the window."""
        self._its_model = None
        if not self._only_results:
            return
        results = self.results_view.results
        if results is not None and self.page is self.results_view:
            self._its_model = model_of(results)
        self._show_findings(self._checked)
        self._say_check(self.tr("Results without their model"))

    def open_model_of_results(self) -> bool:
        """Open the model that gave the results shown, and keep them."""
        document, results = self._its_model, self.results_view.results
        if document is None or results is None or not self.confirm_discard():
            return False
        manifest = results.folder / MANIFEST_FILE
        self.set_document(document)
        if document.path is not None:
            self.log.write(self.tr("Opened {0}").format(document.path))
            _remember(document.path)
        else:
            self.log.write(
                self.tr(
                    "The file of the model was not found: this is the copy that the run keeps, "
                    "without its comments and parameters."
                )
            )
        return self.open_results(manifest)

    def keep_probe(self) -> bool:
        """Add the place read in the results to the probes of the model, and go to it."""
        results, point = self.results_view.results, self.results_view.probe_place()
        if results is None or not point:
            return False
        there: list[bool] = []

        def edit() -> KeyPath:
            space = self._document.value(("geometry", "space"))
            other = results.space and space != results.space
            if self._document.data is not None and (
                other or self._document.value(("name",)) != results.model
            ):
                raise DocumentError(
                    self.tr(
                        "These results are of the model {0}: open it to keep the probe."
                    ).format(results.model)
                )
            before = self._document.text
            path = nodes.add_probe(self._document, point)
            there.append(self._document.text == before)
            return path

        if not self._build(edit, self.tr("Probe at {0}").format(", ".join(point))):
            return False
        text = (
            self.tr("The model has a probe there already.")
            if there[0]
            else self.tr("Probe added. Run the model to have its values.")
        )
        self.statusBar().showMessage(text)
        return True

    def ask_results_path(self) -> Path | None:
        """Ask for the manifest of a run (a dialog; tests replace it)."""
        base = self._document.base_folder
        folders = (base / "results" / self._document.title, base / "results", base)
        start = next((f for f in folders if f.is_dir()), base)
        name, _ = QFileDialog.getOpenFileName(
            self, self.tr("Open results"), str(start), self.tr(RESULTS_FILTER)
        )
        return Path(name) if name else None

    def _show_results(self, path: Path, *, new: bool = False) -> str:
        """Show the results in ``path``; return why they cannot be shown, or ``""``.

        ``new``: they are of the run that has just ended.
        """
        if path.name == UQ_FILE or (path / UQ_FILE).is_file():
            return self._show_indices(path)
        sweep = path.is_dir() and not (path / MANIFEST_FILE).is_file()
        if path.name == SWEEP_FILE or (sweep and (path / SWEEP_FILE).is_file()):
            return self._show_sweep(path)
        both = new and self.results_view.comparison.on
        try:
            results = self.results_view.open(path)
            self.results_pages.setCurrentWidget(self.results_view)
        except ResultsError as error:
            self.log.write(self.tr("Results: {0}").format(error))
            return str(error)
        self.log.write(self.tr("Results of {0}: {1}").format(results.model, results.folder))
        for note in results.notes:
            self.log.write(self.tr("Results: {0}").format(note))
        self.saved_views.results_opened()
        full = new and self._runs.not_kept is NotKept.NO_ROOM
        without = self.tr("There is no disk space to keep the previous run.") if full else ""
        self.run_band.follow(self._index, again=both, instead=without)
        self._show_states()
        return ""

    def _show_indices(self, path: Path) -> str:
        """Show a study's indices; return why they cannot be shown, or ``""``."""
        try:
            study = self.study_panel.open(path)
        except ResultsError as error:
            self.log.write(self.tr("Results: {0}").format(error))
            return str(error)
        self._show_study_tab(on=True)
        self.results_pages.setCurrentWidget(self.study_panel)
        self.log.write(self.tr("Study {0}: {1}").format(study.study, study.folder))
        for note in study.notes:
            self.log.write(self.tr("Study: {0}").format(note))
        return ""

    def _show_sweep(self, path: Path) -> str:
        """Show a sweep's table and plot; return why they cannot be shown, or ``""``."""
        try:
            sweep = self.sweep_panel.open(path)
        except ResultsError as error:
            self.log.write(self.tr("Results: {0}").format(error))
            return str(error)
        self._show_sweep_tab(on=True)
        self.results_pages.setCurrentWidget(self.sweep_panel)
        self.log.write(self.tr("Sweep of {0}: {1}").format(sweep.model, sweep.folder))
        for note in sweep.notes:
            self.log.write(self.tr("Sweep: {0}").format(note))
        self._show_states()
        return ""

    def _show_sweep_tab(self, *, on: bool) -> None:
        self._show_results_tab(self.sweep_panel, on=on)

    def _show_results_tab(self, page: QWidget, *, on: bool) -> None:
        """Offer a page of the results; the tabs are seen only when there are two of them."""
        pages = self.results_pages
        if not on and pages.currentWidget() is page:
            pages.setCurrentWidget(self.results_view)
        pages.setTabVisible(pages.indexOf(page), on)
        others = (pages.indexOf(each) for each in (self.sweep_panel, self.study_panel))
        several = any(pages.isTabVisible(place) for place in others)
        pages.tabBar().setVisible(several)
        # Else the Tab key would stop at tabs that are not there.
        pages.setFocusPolicy(Qt.FocusPolicy.TabFocus if several else Qt.FocusPolicy.NoFocus)

    def _run_failed(self, message: str) -> None:
        self._runs.end(well=False)
        self._run_broke = self._run_document is self._document
        self._run_ended()
        self.run_label.setText(self.tr("failed"))
        self._open_log()
        self.report_error(self.tr("The run could not be followed: {0}").format(message))

    def _run_ended(self) -> None:
        self._run_active = False
        self.study_panel.set_busy(False)
        self.run_action.setEnabled(True)
        self.abort_action.setEnabled(False)
        self._show_run_state()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt's name)
        """Write the problems of the tree in the colours of a new palette (light or dark)."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.PaletteChange and getattr(self, "problems_dock", None):
            self._apply_marks()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt's name)
        """Ask to save a changed model before closing (and stop a run going on)."""
        if self.running:
            if not self.confirm_abort():
                event.ignore()
                return
            self._runner.cancel()
        if self._leaving or self.confirm_discard():
            self._validation_timer.stop()
            self._preview_timer.stop()
            if self._validator is not None:
                self._validator.shutdown()
            self._previewer.shutdown()
            self.meshing.shutdown()
            self.mesh_check.shutdown()
            if self._run_active:
                self._runner.wait(ENDING_S)
            self._runs.shutdown()
            self.run_band.shutdown()
            self._reader.shutdown()
            self.study_panel.shutdown()
            self.view.close_view()
            self.results_view.close_view()
            event.accept()
        else:
            event.ignore()


def _name_in(editor: NamesEditor, pick: Pick) -> str:
    """Return the name that a pick gives to a field, of any kind that the field takes."""
    return next(filter(None, map(pick.name_for, editor.spec.kinds)), "")


def _titles(form: FormWidget | None) -> tuple[str, ...]:
    return tuple(e.spec.title for e in form.editors.values()) if form is not None else ()


def _shape_text(name: str, spaces: Sequence[str]) -> str:
    """Return a shape for a menu, with the spaces it fits."""
    return f"{shape_title(name)} ({', '.join(tr(choice_text(space)) for space in spaces)})"


def _units(text: str) -> int:
    """Return the length of a text as Qt counts it (some characters take two places)."""
    return len(text.encode("utf-16-le")) // 2


def _item(node: OutlineNode, icon_of: Callable[[KeyPath], str]) -> QStandardItem:
    item = QStandardItem(icon(icon_of(node.path)), node.label)
    item.setEditable(False)
    item.setData(json.dumps(list(node.path)), PATH_ROLE)
    item.setData(node.label, LABEL_ROLE)
    item.setData(node.detail, DETAIL_ROLE)
    help_text = with_file_name(node.detail or node.label, node.in_file)
    if is_part(node.path) and node.detail != node.label:  # a narrow tree cuts the name
        help_text = f"{node.label}: {node.detail}"
    item.setData(help_text, HELP_ROLE)
    item.setData(node.type_beside, BESIDE_ROLE)
    item.setToolTip(help_text)
    item.setAccessibleText(f"{node.label} {node.detail}".strip())
    for child in node.children:
        item.appendRow(_item(child, icon_of))
    return item


VERSION: KeyPath = ("schema_version",)
"""Where a model has the version of its format."""

SETTINGS_KEY = "engine"
"""Key of the engine settings in the GUI's settings store (QSettings)."""


RECENT_KEY = "recent/models"
"""Key of the model files opened last."""

WHOLE_TREE_KEY = "view/whole_tree"
"""Key of the choice to see the whole model tree, not the sections of one step."""


VTK_KEY = "results/write_vtk"
"""Key of the choice to add ``vtk`` to a model's output formats before a run (on by default)."""


def _setting_on(key: str, *, default: bool = True) -> bool:
    return str(QSettings().value(key, default)).lower() == "true"


def _recent_files() -> tuple[recent.Recent, ...]:
    return recent.from_text(str(QSettings().value(RECENT_KEY, "")))


def _remember(file: Path) -> None:
    QSettings().setValue(RECENT_KEY, recent.to_text(recent.with_file(_recent_files(), file)))


def _load_engine_settings() -> EngineSettings:
    raw = QSettings().value(SETTINGS_KEY, "")
    try:
        values = json.loads(str(raw)) if raw else {}
    except ValueError:
        values = {}
    return EngineSettings.from_dict(values if isinstance(values, dict) else {})


def _store_engine_settings(settings: EngineSettings) -> None:
    QSettings().setValue(SETTINGS_KEY, json.dumps(settings.to_dict()))


def application() -> QApplication:
    """Return the running Qt application, making one when there is none."""
    app = QApplication.instance()
    if isinstance(app, QApplication):
        return app
    identify_to_windows()
    app = QApplication([])
    app.setApplicationName("Omphys")
    app.setOrganizationName("Omphys")
    app.setWindowIcon(app_icon())
    install_language(app)
    use_appearance(stored_appearance())
    return app

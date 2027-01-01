"""*Edit > Preferences*: what the user wants of the window, on one page.

Each choice is a setting of this computer, never of the model file. Nothing changes before *OK*.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.units import system
from omphys_gui.qt import language
from omphys_gui.qt.focus import follow_reading_order
from omphys_gui.qt.run import EnginePanel
from omphys_gui.qt.unit_settings import system_texts

APPEARANCE_KEY = "view/appearance"
"""Key of the choice between light and dark; not there, or unknown, it is that of the system."""

_SCHEMES = {"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}


def stored_appearance() -> str:
    """Return ``light``, ``dark`` or ``system``."""
    kept = str(QSettings().value(APPEARANCE_KEY, "system"))
    return kept if kept in _SCHEMES else "system"


def choose_appearance(appearance: str) -> None:
    """Use ``light``, ``dark`` or ``system`` from now on."""
    QSettings().setValue(APPEARANCE_KEY, appearance)
    use_appearance(appearance)


def use_appearance(appearance: str) -> None:
    """Show every window in light or dark colours, or as the system has them."""
    hints = QGuiApplication.styleHints()
    if appearance in _SCHEMES:
        hints.setColorScheme(_SCHEMES[appearance])
    else:
        hints.unsetColorScheme()


class PreferencesDialog(QDialog):
    """Language, units, appearance, updates, files for the results and the engine.

    Parameters
    ----------
    engine : EnginePanel
        The settings of the engine, folded until they are asked for.
    vtk : bool
        Whether a run writes the files that the results view reads.
    daily : bool
        Whether a new version is looked for every day.
    no_updates : str, optional
        Why no version can be looked for here; the choice is then off.
    """

    def __init__(
        self,
        engine: EnginePanel,
        *,
        vtk: bool,
        daily: bool,
        no_updates: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Preferences"))
        self.language_box = _box(language.names(self), language.stored())
        self.language_note = QLabel(
            self.tr("The language changes the next time Omphys is opened."), self
        )
        self.language_note.setWordWrap(True)
        self.language_note.setVisible(False)
        self.language_box.currentIndexChanged.connect(
            lambda: self.language_note.setVisible(
                self.language_box.currentData() != language.stored()
            )
        )
        self.units_box = _box(
            [(each.value, text) for each, text in system_texts(self).items()], system().value
        )
        self.units_box.setToolTip(
            self.tr("What is offered first and shown; a unit chosen beside a value stays")
        )
        self.appearance_box = _box(
            (
                ("system", self.tr("As the system")),
                ("light", self.tr("Light")),
                ("dark", self.tr("Dark")),
            ),
            stored_appearance(),
        )
        self.daily_box = QCheckBox(self.tr("Check for new versions once a &day"), self)
        self.daily_box.setChecked(daily and not no_updates)
        self.daily_box.setEnabled(not no_updates)
        self.daily_box.setToolTip(no_updates)
        self.vtk_box = QCheckBox(self.tr("Write &VTK files for the results view"), self)
        self.vtk_box.setChecked(vtk)
        self.vtk_box.setToolTip(
            self.tr("Before a run, add vtk to the model's output.formats if it is not there")
        )

        form = QFormLayout()
        for label, box in (
            (self.tr("&Language"), self.language_box),
            (self.tr("&Units"), self.units_box),
            (self.tr("&Appearance"), self.appearance_box),
        ):
            form.addRow(label, box)
            box.setAccessibleName(label.replace("&", ""))
            if box is self.language_box:
                form.addRow("", self.language_note)
        form.addRow(self.tr("Updates"), self.daily_box)
        form.addRow(self.tr("Results"), self.vtk_box)

        self.engine = engine
        self.engine_button = QToolButton(self)
        self.engine_button.setText(self.tr("&Engine"))
        self.engine_button.setToolTip(self.tr("Where the models are solved, and with how much"))
        self.engine_button.setCheckable(True)
        self.engine_button.setAutoRaise(True)
        self.engine_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.engine_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.engine_button.toggled.connect(self.show_engine)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        self._inside = QWidget(self)
        inside = QVBoxLayout(self._inside)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.addLayout(form)
        inside.addWidget(self.engine_button)
        inside.addWidget(engine)
        inside.addStretch(1)
        self._page = QScrollArea(self)  # with the engine open, it may not fit a low screen
        self._page.setFrameShape(QScrollArea.Shape.NoFrame)
        self._page.setWidgetResizable(True)
        self._page.setAccessibleName(self.windowTitle())
        self._page.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # the boxes in it scroll to themselves
        self._page.setWidget(self._inside)
        layout = QVBoxLayout(self)
        layout.addWidget(self._page, 1)
        layout.addWidget(buttons)
        follow_reading_order(self)
        self.show_engine(False)

    def show_engine(self, on: bool = True) -> None:
        """Open or fold the settings of the engine, and make the window as high as it needs."""
        self.engine_button.setChecked(on)
        self.engine_button.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
        self.engine.setVisible(on)
        layout = self._inside.layout()
        assert layout is not None
        layout.activate()
        size = self._inside.sizeHint()
        outside = self.sizeHint() - self._page.sizeHint()
        width = max(self.width() if self.isVisible() else 0, 460, size.width() + 40)
        height = size.height() + outside.height() + 8
        self.resize(width, min(height, self.screen().availableGeometry().height() - 60))


def _box(items: Sequence[tuple[str, str]], now: str) -> QComboBox:
    box = QComboBox()
    for value, text in items:
        box.addItem(text, value)
    box.setCurrentIndex(max(box.findData(now), 0))
    return box

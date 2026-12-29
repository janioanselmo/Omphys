"""The views of the results that the model keeps: saved, drawn again, changed (ADR 0076).

They are entries of the model tree, in the step *Results*, so the tree renames, removes and moves
them as any other, and *Undo* takes a change back. Here is what is their own:
:class:`SavedViews` draws the one selected, again after each run, and :class:`ViewPanel` says
what it shows and offers what can be done with it.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QInputDialog, QLabel, QPushButton, QVBoxLayout, QWidget

from omphys_gui.model import views
from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.qt.plot import Note
from omphys_gui.view3d.results_views import captured, show
from omphys_gui.view3d.results_widget import ResultsView

Edit = Callable[[Callable[[], KeyPath], str], bool]
"""Makes an edit of the model, one step to undo, and goes to what it gives."""


class ViewPanel(QWidget):
    """What a view shows, whether the picture is still the same, and what to do with it.

    Signals
    -------
    keep_requested()
        Make the view show what is on the screen now.
    back_requested()
        Draw the view as it was saved.
    copy_requested()
        Make another view like this one.
    """

    keep_requested = Signal()
    back_requested = Signal()
    copy_requested = Signal()

    def __init__(self, view: object, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Saved view"))
        self.about = QLabel(_about(view), self)
        self.about.setWordWrap(True)
        self.about.setAccessibleName(self.tr("What the view shows"))
        self.state = Note(self)
        self.state.setAccessibleName(self.tr("Whether the view is as it was saved"))
        self.keep_button = QPushButton(self.tr("Update the view"), self)
        self.keep_button.setToolTip(self.tr("Save in this view what is shown now"))
        self.keep_button.clicked.connect(lambda _on=False: self.keep_requested.emit())
        self.back_button = QPushButton(self.tr("Back to the saved view"), self)
        self.back_button.setToolTip(self.tr("Draw the view again as it was saved"))
        self.back_button.clicked.connect(lambda _on=False: self.back_requested.emit())
        self.copy_button = QPushButton(self.tr("Duplicate"), self)
        self.copy_button.setToolTip(self.tr("Make another view like this one, to change it"))
        self.copy_button.clicked.connect(lambda _on=False: self.copy_requested.emit())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.about)
        layout.addWidget(self.state)
        for button in (self.keep_button, self.back_button, self.copy_button):
            layout.addWidget(button)
        layout.addStretch(1)

    def say(self, text: str, *, keep: bool, back: bool) -> None:
        """Say how the view is, and which of its buttons do something now."""
        if self.state.text() != text:
            self.state.setText(text)
        self.state.setVisible(bool(text))
        self.keep_button.setEnabled(keep)
        self.back_button.setEnabled(back)


def _about(view: object) -> str:
    try:
        return "\n".join(views.described(view))  # type: ignore[arg-type]
    except (AttributeError, TypeError, ValueError):  # written by hand, and not right
        return ""


class SavedViews(QObject):
    """Keep the views of the model and the results view together.

    Parameters
    ----------
    results : ResultsView
        Where the views are drawn.
    document : callable
        Gives the model.
    edit : callable
        Makes an edit of it.
    raise_results : callable
        Brings the results to the front.
    parent : QWidget
        The window.
    """

    def __init__(
        self,
        results: ResultsView,
        document: Callable[[], ModelDocument],
        edit: Edit,
        raise_results: Callable[[], None],
        parent: QWidget,
    ) -> None:
        super().__init__(parent)
        self._window = parent
        self._results = results
        self._document = document
        self._edit = edit
        self._raise = raise_results
        self._path: KeyPath | None = None
        self._drawn: Any = None
        """What the view drawn says; ``None`` when none is."""
        self._panel: ViewPanel | None = None
        self._timer = QTimer(self)  # one look at the controls after many changes
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._compare)
        results.save_requested.connect(self.save)
        results.changed.connect(self._timer.start)

    # ------------------------------------------------------------------ the one selected
    def panel(self, path: KeyPath | None) -> ViewPanel | None:
        """Take the node selected in the tree: draw it and return its panel, if it is a view."""
        self._panel = None
        if path is None or not views.is_view(path):
            self._path = self._drawn = None
            return None
        self._path = path
        view = self._saved(path)
        panel = self._panel = ViewPanel(view)
        panel.keep_requested.connect(self.update_selected)
        panel.back_requested.connect(self.draw)
        panel.copy_requested.connect(self.duplicate)
        if self._drawn is None or self._drawn != view:  # not after an edit of something else
            self.draw()
        self._compare()
        return panel

    def draw(self) -> None:
        """Draw the view selected as it was saved, if there are results."""
        if self._path is None or self._results.results is None:
            return
        self._drawn = self._saved(self._path)
        self._raise()
        show(self._results, self._drawn)

    def _saved(self, path: KeyPath) -> Any:
        return views.plain(self._document().value(path))

    def results_opened(self) -> None:
        """Draw the view selected on the results of a run that has just been opened."""
        self._drawn = None
        self.draw()

    def _compare(self) -> None:
        """Say whether what is shown is still the view selected."""
        now = captured(self._results)
        self._results.save_view_button.setEnabled(now is not None)
        if self._panel is None or self._path is None:
            return
        view = self._saved(self._path)
        if self._results.results is None:
            text = self.tr("It is drawn here when there are results: run the model.")
            self._panel.say(text, keep=False, back=False)
        elif now is None:
            text = self.tr("It cannot be drawn with these results.")
            self._panel.say("" if self._results.busy else text, keep=False, back=False)
        elif isinstance(view, Mapping) and views.same(now, view, self._results.results):
            self._panel.say(self.tr("Drawn as it was saved."), keep=False, back=False)
        else:
            text = self.tr("What is shown is no longer the saved view.")
            self._panel.say(text, keep=True, back=True)

    # ------------------------------------------------------------------ edits
    def save(self) -> bool:
        """Save what is shown as a new view, asking for its name."""
        now = captured(self._results)
        if now is None:
            return False
        document = self._document()
        base = views.suggested_name(now)
        name = self.ask_name(views.free_name(views.names(document.data), base))
        if name is None:
            return False

        def edit() -> KeyPath:
            path = views.add(document, name, now)
            self._drawn = self._saved(path)  # it is on the screen already
            return path

        return self._edit(edit, self.tr("Saved the view {0}").format(name))

    def update_selected(self) -> bool:
        """Save in the view selected what is shown now."""
        now, path = captured(self._results), self._path
        if now is None or path is None:
            return False

        def edit() -> KeyPath:
            views.replace(self._document(), path, now)
            self._drawn = self._saved(path)
            return path

        return self._edit(edit, self.tr("Updated the view {0}").format(path[-1]))

    def duplicate(self) -> bool:
        """Make another view like the one selected, and select it."""
        path = self._path
        if path is None:
            return False
        return self._edit(
            lambda: views.duplicate(self._document(), path),
            self.tr("Duplicated the view {0}").format(path[-1]),
        )

    def ask_name(self, proposed: str) -> str | None:
        """Ask for the name of a new view (a dialog; tests replace it)."""
        name, ok = QInputDialog.getText(
            self._window, self.tr("Save view"), self.tr("Name of the view:"), text=proposed
        )
        return name if ok else None

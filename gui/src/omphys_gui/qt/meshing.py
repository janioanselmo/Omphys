"""What the bar of the mesh step does: writes the level, makes the mesh apart, shows it."""

from __future__ import annotations

import subprocess
from functools import partial
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QMessageBox

from omphys_gui.model.geometry import PreviewOutcome, run_preview
from omphys_gui.model.meshing import BY_HAND, MeshFacts, choice, choose, first_size
from omphys_gui.model.messages import in_language
from omphys_gui.model.steps import Step
from omphys_gui.model.validation import Severity
from omphys_gui.qt.mesh_bar import MeshBar
from omphys_gui.qt.numbers import counted
from omphys_gui.qt.workers import LatestTask

if TYPE_CHECKING:
    from omphys_gui.qt.main_window import MainWindow

MESH_TIMEOUT_S = 1800.0
"""Give up a mesh after this long."""


class _Process:
    """Runs a command as ``subprocess.run`` does, and can be stopped."""

    def __init__(self) -> None:
        self._child: subprocess.Popen[str] | None = None
        self._stopped = False

    def run(
        self, command: list[str], *, timeout: float, check: bool, **options: Any
    ) -> subprocess.CompletedProcess[str]:
        del options["capture_output"], check
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options
        ) as child:
            self._child = child
            if self._stopped:
                child.kill()
            try:
                out, wrong = child.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
        return subprocess.CompletedProcess(command, child.returncode, out, wrong)

    def stop(self) -> None:
        self._stopped = True
        if self._child is not None and self._child.poll() is None:
            self._child.kill()


class Meshing(QObject):
    """The mesh of the model of a window.

    Parameters
    ----------
    window : MainWindow
        The window, whose view gets the bar above it.
    """

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        self.bar = MeshBar(window)
        self.bar.chosen.connect(self.choose)
        self.bar.see_requested.connect(self.see)
        self.bar.stop_requested.connect(self.stop)
        window.view.add_tools(self.bar)
        self.facts = MeshFacts()
        self.seen = False
        """Whether the view shows the mesh, not the shape alone."""
        self._task = LatestTask("omphys-mesh", self)
        self._task.finished.connect(self._made)
        self._process: _Process | None = None

    def show(self, step: Step) -> None:
        """Show the bar in its step. In that of the geometry the view goes back to the shape."""
        self.bar.setVisible(step is Step.MESH)
        self._refresh()
        if step is Step.GEOMETRY:
            self.stop()
            if self.seen:
                self._window.update_preview()

    def _refresh(self) -> None:
        self.bar.show_state(
            choice(self._window.document),
            self.facts,
            busy=self._process is not None,
            seen=self.seen,
            wrong=any(
                item.path[:1] == ("mesh",) and item.severity in (Severity.ERROR, Severity.MISSING)
                for item in self._window.findings
            ),
        )

    def changed(self) -> None:
        """Forget the mesh: the model is another now."""
        self.stop()
        self.facts, self.seen = MeshFacts(), False
        self._refresh()

    def previewed(self, outcome: PreviewOutcome) -> None:
        """Take what a preview tells of the cells; of the shape alone, or with the mesh."""
        self.facts = MeshFacts.read(outcome.report)
        self.seen = outcome.preview is not None and outcome.preview.is_mesh
        self._refresh()

    def choose(self, chosen: str) -> None:
        """Write a level, or sizes by hand, in the model; a mesh that is seen is made again."""
        window = self._window
        if chosen == choice(window.document).chosen:
            self._refresh()
            return
        seen, size = self.seen or self._process is not None, None
        if chosen == BY_HAND:
            shown = window.view.preview
            size = first_size(shown.points if shown is not None else (), self.facts.largest)
        if not window.edit_mesh(lambda: choose(window.document, chosen, size)):
            self._refresh()
            return
        if seen:
            self.see()

    def see(self, *, many: bool = False) -> None:
        """Make the mesh that a run would have and show it; or the shape, if the mesh is seen."""
        window = self._window
        if self.seen:
            window.update_preview()
            return
        request = window.model_to_preview()
        if request is None:
            return
        self.stop()
        self._process = _Process()
        options = ("--mesh", "--many") if many else ("--mesh",)
        self._task.request(
            partial(
                run_preview,
                **request,
                timeout=MESH_TIMEOUT_S,
                runner=self._process.run,
                options=options,
            )
        )
        window.view.prepare_graphics()
        window.view.show_message(self.tr("Making the mesh..."))
        self._refresh()

    def stop(self) -> None:
        """Give up the mesh being made."""
        if self._process is None:
            return
        self._task.drop()
        self._process.stop()
        self._process = None
        self._window.view.show_message(self.tr("The mesh was given up."))
        self._refresh()

    def shutdown(self) -> None:
        """End with the window."""
        if self._process is not None:
            self._process.stop()
        self._task.shutdown()

    def _made(self, number: int, answer: object) -> None:
        if number != self._task.number:
            return
        self._process = None
        window = self._window
        outcome = answer if isinstance(answer, PreviewOutcome) else None
        facts = MeshFacts.read(outcome.report) if outcome is not None else MeshFacts()
        if outcome is not None and outcome.preview is not None:
            window.show_mesh(outcome)
            window.view.show_message(self.tr("The mesh, in {0:.1f} s").format(outcome.seconds))
        elif facts.many:
            self.facts = facts
            if self.confirm_many(facts.estimated or 0):
                self.see(many=True)
                return
            window.view.show_message(self.tr("The mesh was given up."))
        else:
            texts = (
                [in_language(p.message) for p in outcome.problems] if outcome else [str(answer)]
            )
            said = self.tr("No mesh: {0}").format(texts[0] if texts else "")
            window.view.show_message(said)
            window.log.write(said)
        self._refresh()

    def may_run(self) -> bool:
        """Whether to run the model: with very many cells the user is asked."""
        return not self.facts.many or self.confirm_many(self.facts.estimated or 0)

    def confirm_many(self, cells: int) -> bool:
        """Whether to go on with very many cells (a dialog; tests replace it)."""
        answer = QMessageBox.question(
            self._window,
            self.tr("Very many cells"),
            self.tr(
                "The sizes of the mesh ask for about {0} cells. This may take very long, or more "
                "memory than the computer has.\n\nGo on?"
            ).format(counted(cells)),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

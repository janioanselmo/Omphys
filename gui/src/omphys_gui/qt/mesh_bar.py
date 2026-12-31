"""The bar of the mesh step, above the view: how fine the mesh is, and a button to see it."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from omphys_gui.model.meshing import BY_HAND, GOOD, LEVELS, POOR, MeshChoice, MeshFacts
from omphys_gui.qt.icon import icon
from omphys_gui.qt.numbers import counted


class MeshBar(QWidget):
    """One button per level, one for sizes by hand, one to see the mesh, and a line that tells.

    Signals
    -------
    chosen(str)
        A level, or :data:`~omphys_gui.model.meshing.BY_HAND`.
    see_requested()
        Make the mesh and show it; or show the shape again, if the mesh is what is seen.
    stop_requested()
        Give up the mesh being made.
    """

    chosen = Signal(str)
    see_requested = Signal()
    stop_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAccessibleName(self.tr("Cells of the mesh"))
        self.busy = False
        words: Mapping[str, tuple[str, str]] = {
            "coarse": (self.tr("Coarse"), self.tr("Few cells: to try the model out, in seconds")),
            "normal": (self.tr("Normal"), self.tr("To begin with")),
            "fine": (self.tr("Fine"), self.tr("Smaller cells: to compare with Normal")),
            "very_fine": (
                self.tr("Very fine"),
                self.tr("Many cells: the run takes longer and needs more memory"),
            ),
            BY_HAND: (self.tr("By hand"), self.tr("Write the size of the cells in the settings")),
        }
        self._group = QButtonGroup(self)
        self.buttons: dict[str, QToolButton] = {}
        row = QHBoxLayout()
        row.setSpacing(1)
        label = QLabel(self.tr("Mesh"), self)
        row.addWidget(label)
        row.addSpacing(6)
        for name in (*LEVELS, BY_HAND):
            text, tip = words[name]
            button = self._button(text, tip)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, n=name: self.chosen.emit(n))
            self._group.addButton(button)
            self.buttons[name] = button
            row.addWidget(button)
        line = QFrame(self)
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        row.addWidget(line)
        self.see = self._button("", "")
        self.see.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.see.setIconSize(QSize(20, 20))
        self.see.clicked.connect(self._see)
        row.addWidget(self.see)
        row.addStretch(1)
        self.facts = QLabel(self)
        self.facts.setWordWrap(True)
        self.facts.setAccessibleName(self.tr("About the mesh"))
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        column.addLayout(row)
        column.addWidget(self.facts)
        self.show_state(MeshChoice(), MeshFacts())

    def _button(self, text: str, tip: str) -> QToolButton:
        button = QToolButton(self)
        button.setText(text)
        button.setToolTip(tip)
        button.setAccessibleDescription(tip)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return button

    def show_state(
        self,
        choice: MeshChoice,
        facts: MeshFacts,
        *,
        busy: bool = False,
        seen: bool = False,
        wrong: bool = False,
    ) -> None:
        """Show the choice of the model and what is known of its mesh.

        Parameters
        ----------
        choice : MeshChoice
            What the model says.
        facts : MeshFacts
            What is known of the cells.
        busy : bool, optional
            Whether the mesh is being made.
        seen : bool, optional
            Whether the view shows the mesh.
        wrong : bool, optional
            Whether the settings of the mesh have something to correct.
        """
        self.busy = busy
        self._group.setExclusive(False)
        for name, button in self.buttons.items():
            button.setChecked(name == choice.chosen)
            button.setEnabled(not choice.from_file)
        self._group.setExclusive(True)
        if busy:
            what, tip, drawing = self.tr("Stop"), self.tr("Give up this mesh"), "stop"
        elif seen:
            what = self.tr("See the shape")
            tip, drawing = self.tr("Show the geometry again"), "geometry"
        else:
            what = self.tr("See the mesh")
            tip = self.tr("Make the mesh that a run would have, and show it")
            drawing = "mesh"
        self.see.setText(what)
        self.see.setIcon(icon(drawing))
        self.see.setToolTip(tip)
        self.see.setAccessibleDescription(tip)
        said = self._said(choice, facts, busy=busy)
        if not (busy or wrong or choice.from_file or facts.many or facts.cells is not None):
            said = f"{self._by_itself(choice)} {said}"
        if choice.stiff_solid and not busy:
            said += " " + self.tr(
                "The solid has elements of degree 1, too stiff where it bends: in Physics, "
                "Discretization, set the degree to 2."
            )
        self.facts.setText(said)

    def _by_itself(self, choice: MeshChoice) -> str:
        """Say that no mesh has to be made before the run; the first thing a beginner asks."""
        if choice.stiff_solid:  # there is something to do: the text ends with it
            return self.tr("The mesh is made by itself when you run.")
        return self.tr("Nothing to do here: the mesh is made by itself when you run.")

    def _said(self, choice: MeshChoice, facts: MeshFacts, *, busy: bool) -> str:
        if busy:
            return self.tr("Making the mesh...")
        if facts.cells is not None:
            parts = [self.tr("{0} cells").format(counted(facts.cells)) + self._quality(facts)]
            if facts.limited:
                parts.append(
                    self.tr(
                        "The smallest details would need more cells than this level allows: "
                        "they may be poorly resolved."
                    )
                )
            parts.append(self.tr("Compare a result with that of a finer mesh to trust it."))
            return " ".join(parts)
        if facts.many:
            return self.tr(
                "\N{WARNING SIGN} These sizes ask for about {0} cells. The computer may not take "
                "them: check the size and its unit."
            ).format(counted(facts.estimated or 0))
        if choice.from_file:
            return self.tr("Nothing to do here: the mesh comes ready from the file.")
        if choice.chosen == BY_HAND:
            about = facts.estimated
            return (
                self.tr("About {0} cells, with the sizes of the settings.").format(counted(about))
                if about is not None
                else self.tr("The cells have the sizes of the settings.")
            )
        return self.tr(
            "Omphys chooses the sizes from the shape. It does not know what happens inside: "
            "compare with a finer level."
        )

    def _quality(self, facts: MeshFacts) -> str:
        if facts.worst is None:
            return "."
        worst = f"{facts.worst:.2f}"
        if facts.worst < POOR:
            return self.tr(
                ". \N{WARNING SIGN} Poor quality: {0} nearly flat (worst {1}, ideal 1)."
            ).format(counted(facts.poor_cells), worst)
        word = self.tr("Good") if facts.worst >= GOOD else self.tr("Fair")
        return self.tr(". {0} quality (worst cell {1}, ideal 1).").format(word, worst)

    def _see(self) -> None:
        (self.stop_requested if self.busy else self.see_requested).emit()

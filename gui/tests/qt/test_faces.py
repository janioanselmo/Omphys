"""Naming several faces at once, and undoing edits as single steps."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialogButtonBox
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import Pick, Preview, PreviewOutcome, Proposal
from omphys_gui.qt.faces import FacesDialog
from omphys_gui.qt.main_window import MainWindow

MODEL = """\
schema_version: 1
name: square   # two places each: 𝄞
geometry:
  space: 2d
  regions: [plate]
  boundaries: [bottom]   # the rest is outside
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {bottom: ymin}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: bottom, temperature: 20 degC}
"""


def _square() -> Preview:
    return Preview.from_json(
        {
            "dimension": 2,
            "points": [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]],
            "cells": [[0, 1, 2], [0, 2, 3], [0, 1], [1, 2], [2, 3], [3, 0]],
            "cell_dimension": [2, 2, 1, 1, 1, 1],
            "entity": [1, 1, 1, 2, 3, 4],
            "region": [1, 1, 1, 1, 1, 1],
            "boundary": [0, 0, 1, 0, 0, 0],
            "interface": [0, 0, 0, 0, 0, 0],
            "region_tags": {"plate": 1},
            "boundary_tags": {"bottom": 1},
            "source_kind": "primitive",
            "primitive": "rectangle",
            "space": "2d",
        }
    )


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(
        ModelDocument(MODEL), schema=complete_schema, live_validation=False, render_3d=False
    )
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main._previewed(main._preview_generation, PreviewOutcome(_square(), (), 0.1))
    main.select_path(("physics", "heat", "boundary_conditions", 0))
    return main


CONDITION = ("physics", "heat", "boundary_conditions", 0, "boundaries")


def test_a_numbered_series_is_one_step_to_undo(window: MainWindow) -> None:
    asked: list[Any] = []

    def ask(faces: Any, together: Proposal, taken: Sequence[str]) -> Any:
        asked.append((together.selector, tuple(taken)))
        return [(f"side_{n}", proposal) for n, (_, proposal) in enumerate(faces, start=1)]

    window.ask_face_names = ask  # type: ignore[method-assign]
    assert not window.undo_action.isEnabled() and not window.view.name_button.isEnabled()
    unnamed = window.view.names.topLevelItem(3)
    window.view.names.setCurrentItem(unnamed.child(0))
    unnamed.child(1).setSelected(True)
    unnamed.child(2).setSelected(True)
    assert window.view.unnamed == (2, 3, 4) and window.view.highlighted == (3, 4, 5)
    window.view.name_button.click()
    assert asked == [(["xmax", "ymax", "xmin"], ("bottom",))]
    document = window.document
    names = ["side_1", "side_2", "side_3"]
    assert document.value(("geometry", "boundaries")) == ["bottom", *names]
    assert document.value(("geometry", "source", "sides", "side_2")) == "ymax"
    assert document.value(CONDITION) == ["bottom", *names]
    named = document.text
    assert window.yaml_editor.toPlainText() == named
    window.undo_action.trigger()
    assert window.document.text == MODEL == window.yaml_editor.toPlainText()
    assert not window.undo_action.isEnabled()
    assert window.form is not None
    window.redo_action.trigger()
    assert window.document.text == named


def test_each_edit_of_a_form_is_a_step(window: MainWindow) -> None:
    assert window.form is not None
    path = (*CONDITION[:-1], "temperature")
    for value in ("30 degC", "31 degC"):
        window._form_edited(path, value)
    window.undo()
    assert window.document.value(path) == "30 degC"
    window.undo()
    assert window.document.text == MODEL
    window.set_document(ModelDocument(MODEL.replace("square", "other")))
    assert not window.undo_action.isEnabled()  # another model: nothing of it to undo


def test_a_click_that_names_a_face_is_one_step(window: MainWindow) -> None:
    window.ask_boundary_name = lambda _default, _proposal: "top"  # type: ignore[method-assign]
    window.view.pick_cell(4)
    assert window.document.value(CONDITION) == ["bottom", "top"]
    window.undo()
    assert window.document.text == MODEL


def test_an_area_offers_its_unnamed_faces(window: MainWindow) -> None:
    picks = (Pick(2, 1, 1, True, "plate", "bottom"), Pick(3, 2, 1, True, "plate"))
    window._area_picked(picks)
    assert "Name faces..." in window.log.toPlainText()


def test_the_dialog_offers_one_name_or_a_series(qtbot: QtBot) -> None:
    good = [(n, Proposal(f"s{n}", (n,), f"side s{n}", "sides")) for n in (4, 5)]
    bad = (6, Proposal(None, message="nothing takes only face #6"))
    together = Proposal(["s4", "s5"], (4, 5), "sides s4, s5", "sides")
    dialog = FacesDialog(good, together, ["faces", "wall_2"])
    qtbot.addWidget(dialog)
    accept = dialog.buttons.button(QDialogButtonBox.StandardButton.Ok)
    assert dialog.boundaries() == [("faces_2", together)] and not dialog.table.isEnabled()
    dialog.name.setText("faces")
    assert not accept.isEnabled() and "used twice" in dialog.problem.text()
    dialog.each_button.setChecked(True)
    dialog.name.setText("wall")
    assert [name for name, _ in dialog.boundaries()] == ["wall_1", "wall_3"]
    assert accept.isEnabled()
    dialog.table.item(1, 0).setText("wall_1")
    assert not accept.isEnabled()
    dialog.table.item(1, 0).setCheckState(Qt.CheckState.Unchecked)
    assert accept.isEnabled() and [name for name, _ in dialog.boundaries()] == ["wall_1"]

    apart = FacesDialog([*good, bad], Proposal(None, message="no box"), [])
    qtbot.addWidget(apart)
    assert not apart.one_button.isEnabled() and apart.each_button.isChecked()
    assert "no box" in apart.reason.text()
    assert [name for name, _ in apart.boundaries()] == ["face_1", "face_2"]

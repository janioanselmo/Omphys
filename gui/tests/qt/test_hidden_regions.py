"""Regions of a solid hidden or see-through in the view, and the way back."""

from __future__ import annotations

from itertools import product
from typing import Any

import pytest
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu
from pytestqt.qtbot import QtBot

from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import Preview, PreviewOutcome
from omphys_gui.model.graphics import check_graphics
from omphys_gui.qt.main_window import MainWindow

MODEL = """\
schema_version: 1
name: nested
geometry:
  space: 3d
  regions: [core, shell]
  boundaries: [outside]
  interfaces:
    joint: {between: [core, shell]}
  source:
    shapes:
      inner: {primitive: box, size: [1 m, 1 m, 1 m], origin: [1 m, 1 m, 1 m]}
      outer: {primitive: box, size: [3 m, 3 m, 3 m]}
    regions: {core: inner, shell: {difference: [outer, inner]}}
    boundaries: {outside: [outer.xmin, outer.xmax]}
mesh: {level: normal}
"""


def nested(*, interface: bool = True) -> Preview:
    """Return a cube inside another: the faces between them have the tag of the core."""
    points: list[list[float]] = []
    cells: list[list[int]] = []
    entity: list[int] = []
    for low, high in ((1, 2), (0, 3)):
        first = len(points)
        points += [[high if bit else low for bit in bits] for bits in product((0, 1), repeat=3)]
        for axis in range(3):
            for side in (0, 1):
                a, b, c, d = (
                    first + sum(v << (2 - k) for k, v in enumerate(corner))
                    for corner in product((0, 1), repeat=3)
                    if corner[axis] == side
                )
                entity += [len(entity) // 2 + 1] * 2
                cells += [[a, b, d], [a, d, c]]
    joint = 9 if interface else 0
    data: dict[str, Any] = {
        "dimension": 3,
        "points": points,
        "cells": cells,
        "cell_dimension": [2] * 24,
        "entity": entity,
        "region": [1] * 12 + [2] * 12,
        "boundary": [0] * 12 + [5] * 12,
        "interface": [joint] * 12 + [0] * 12,
        "region_tags": {"core": 1, "shell": 2},
        "boundary_tags": {"outside": 5},
        "interface_tags": {"joint": 9} if interface else {},
        "space": "3d",
    }
    if not interface:
        data["touching"] = [[["core", "shell"], list(range(12))]]
    return Preview.from_json(data)


JOINT = {"joint": ("core", "shell")}


@pytest.mark.parametrize("interface", [True, False])
def test_what_is_seen_without_a_region(interface: bool) -> None:
    preview = nested(interface=interface)
    inside, outside = tuple(range(12)), tuple(range(12, 24))
    whole = preview.seen(between=JOINT)
    assert (whole.hidden, whole.faint, whole.inner) == ((), (), inside)
    shell = preview.seen(hidden=["shell"], between=JOINT)
    assert (shell.hidden, shell.faint, shell.inner) == (outside, (), ())
    core = preview.seen(hidden=["core"], between=JOINT)
    assert core.hidden == (), "its faces are also those of the shell"
    assert set(core.region) == {2}, "and have the colour of the shell"
    pale = preview.seen(faint=["shell"], between=JOINT)
    assert (pale.hidden, pale.faint) == ((), outside)
    both = preview.seen(hidden=["core"], faint=["shell"], between=JOINT)
    assert (both.hidden, both.faint) == ((), inside + outside)
    assert preview.seen(hidden=["core", "shell"], between=JOINT).hidden == inside + outside


def test_what_is_seen_by_the_sides_of_shapes() -> None:
    """For shapes each face says its two regions, without an interface in the model."""
    faces = [{"entity": e, "sides": [], "regions": ["core", "shell"]} for e in range(1, 7)]
    preview = Preview.from_json({**_data(), "faces": faces})
    assert preview.seen(hidden=["shell"]).hidden == tuple(range(12, 24))
    assert preview.around()[0] == ("core", "shell") and preview.around()[20] == ("shell",)


def _data() -> dict[str, Any]:
    preview = nested(interface=False)
    return {
        "dimension": 3,
        "points": preview.points,
        "cells": preview.cells,
        "cell_dimension": preview.cell_dimension,
        "entity": preview.entity,
        "region": preview.region,
        "boundary": preview.boundary,
        "interface": preview.interface,
        "region_tags": preview.region_tags,
        "boundary_tags": preview.boundary_tags,
    }


@pytest.fixture
def window(qtbot: QtBot, complete_schema: dict[str, Any]) -> MainWindow:
    main = MainWindow(schema=complete_schema, live_validation=False, render_3d=False)
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    main.report_error = pytest.fail  # type: ignore[method-assign,assignment]
    main.set_document(ModelDocument(MODEL))
    main._previewed(main._preview_generation, PreviewOutcome(nested()))
    return main


def _actions(menu: QMenu) -> dict[str, QAction]:
    return {a.text().replace("&", ""): a for a in menu.actions() if not a.isSeparator()}


def _menu(window: MainWindow, cell: int) -> dict[str, QAction]:
    menu = QMenu(window)
    assert window.view.preview is not None
    window.conditions.fill(menu, window.view.preview.pick(cell))
    return _actions(menu)


def _inside(action: QAction) -> dict[str, QAction]:
    menu = action.menu()
    assert isinstance(menu, QMenu)
    return _actions(menu)


def test_hide_from_the_view_and_bring_all_back(window: MainWindow) -> None:
    view, text = window.view, window.document.text
    assert view.unseen_row.isHidden() and "Show all" not in _menu(window, 12)
    _inside(_menu(window, 12)['In the region "shell"'])["Hide"].trigger()
    assert view.hidden_regions == ("shell",)
    assert not view.unseen_row.isHidden() and view.unseen_label.text() == "Hidden: shell"
    menu = _menu(window, 0)
    assert [name for name in menu if name.startswith("In the region")] == [
        'In the region "core"',
        'In the region "shell"',
    ]
    assert _inside(menu['In the region "shell"'])["Hide"].isChecked()
    _inside(menu['In the region "shell"'])["See-through"].trigger()
    assert (view.hidden_regions, view.faint_regions) == ((), ("shell",))
    assert view.unseen_label.text() == "See-through: shell"
    _menu(window, 0)["Show all"].trigger()
    assert view.sees_all and view.unseen_row.isHidden()
    assert window.document.text == text, "the model does not say what is seen"


def test_hide_from_the_tree(window: MainWindow) -> None:
    window.select_path(("geometry", "source", "regions", "core"))

    def menu() -> dict[str, QAction]:
        filled = QMenu(window)
        window.model_panel.fill_context(filled)
        return _actions(filled)

    menu()["See-through"].trigger()
    assert window.view.faint_regions == ("core",)
    menu()["See-through"].trigger()
    assert window.view.sees_all
    window.view.clear()
    assert "Hide" not in menu(), "nothing is shown"


def test_one_button_brings_back_shapes_too(window: MainWindow) -> None:
    window.builder.hide_shapes(["inner"])
    window.view.hide_region("shell")
    assert window.view.unseen_label.text() == "Hidden: shell, inner"
    window.view.all_button.click()
    assert window.view.sees_all and window.builder.hidden == ()


def test_it_stays_while_the_region_is_there(window: MainWindow) -> None:
    view = window.view
    view.hide_region("shell")
    view.show_preview(nested())
    assert view.hidden_regions == ("shell",)
    window.ask_new_name = lambda _old: "jacket"  # type: ignore[method-assign,assignment]
    window.rename_in_geometry(("geometry", "source", "regions", "shell"))
    assert view.hidden_regions == ("jacket",)
    view.show_preview(nested())
    assert view.sees_all, "no region has that name there"
    view.hide_region("core")
    window.set_document(ModelDocument(MODEL))
    assert view.sees_all, "another model"


def test_a_click_goes_through_what_is_not_seen() -> None:
    if not check_graphics().ok:
        pytest.skip("VTK cannot draw here (no OpenGL)")
    import pyvista as pv

    from omphys_gui.view3d.scene import FAINT_ACTOR, Scene

    plotter = pv.Plotter(off_screen=True, window_size=(400, 400))
    scene, preview = Scene(plotter), nested()
    scene.show(preview)
    plotter.show(auto_close=False, interactive=False)
    x, y = scene.display_point((1.5, 1.5, 1.5))
    found = scene.pick_at(x, y)
    assert found is not None and found >= 12
    for seen in (
        preview.seen(hidden=["shell"], between=JOINT),
        preview.seen(faint=["shell"], between=JOINT),
    ):
        scene.show_seen(seen)
        found = scene.pick_at(x, y)
        assert found is not None and found < 12, "the core"
        assert (FAINT_ACTOR in plotter.actors) == bool(seen.faint)
        assert set(scene.facets_in(0, 0, 399, 399)) & set(range(1, 7)), "nor for a rectangle"
    scene.show_seen(preview.seen(hidden=["core", "shell"], between=JOINT))
    assert scene.pick_at(x, y) is None
    scene.show_seen(preview.seen(between=JOINT))
    assert (scene.pick_at(x, y) or 0) >= 12
    plotter.close()

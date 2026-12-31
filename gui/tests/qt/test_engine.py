"""The GUI against the real engine: a model is opened, run and its results shown (ADR 0036)."""

from __future__ import annotations

import shutil
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import pytest
from pytestqt.qtbot import QtBot

from omphys_gui.model.run import EngineSettings
from omphys_gui.qt.main_window import MainWindow

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        find_spec("dolfinx") is None or shutil.which("omphys") is None,
        reason="no FEM engine in this environment",
    ),
]

RUN_TIMEOUT_MS = 600_000


def _wall(k: float, length: float) -> float:
    """Return the temperature (K) of the cooled face of a plane wall.

    One face at 200 degC, the other cooled by air at 20 degC with h = 50 W/(m^2 K).
    """
    h, hot, air = 50.0, 473.15, 293.15
    return air + (hot - air) / (length / k + 1 / h) / h


def _window(
    qtbot: QtBot, schema: dict[str, Any], model: Path, settings: EngineSettings
) -> MainWindow:
    main = MainWindow(schema=schema, engine_settings=settings, render_3d=False)
    main.auto_preview = False
    qtbot.addWidget(main)
    main.confirm_discard = lambda: True  # type: ignore[method-assign]
    errors: list[str] = []
    main.report_error = errors.append  # type: ignore[method-assign]
    main.errors = errors  # type: ignore[attr-defined]
    main.vtk_action.blockSignals(True)  # do not touch the user's settings
    main.vtk_action.setChecked(True)
    assert main.open_file(model)
    qtbot.waitUntil(lambda: main.last_result is not None, timeout=60_000)
    return main


def _run(qtbot: QtBot, window: MainWindow) -> None:
    assert window.run_model(), window.errors  # type: ignore[attr-defined]
    qtbot.waitUntil(lambda: window.last_outcome is not None, timeout=RUN_TIMEOUT_MS)
    outcome = window.last_outcome
    assert outcome is not None and outcome.ok, window.log.toPlainText()


def test_a_run_from_the_window_to_its_results(
    qtbot: QtBot, complete_schema: dict[str, Any], examples: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "steel_wall"
    shutil.copytree(
        examples / "thermal" / "steel_wall", folder, ignore=shutil.ignore_patterns("results")
    )
    settings = EngineSettings(use_engine_file=False, mode="native")
    window = _window(qtbot, complete_schema, folder / "model.yaml", settings)
    _run(qtbot, window)
    view = window.results_view
    assert window.view_tabs.currentWidget() is view
    qtbot.waitUntil(lambda: not view.busy, timeout=60_000)
    # The field's range, read from the files the engine wrote: the solution is linear.
    assert f"{_wall(14.9, 0.1) - 273.15:.6g} to 200 \N{DEGREE SIGN}C" in view.status.toolTip()


def test_a_sweep_from_the_window_with_two_points_at_once(
    qtbot: QtBot,
    complete_schema: dict[str, Any],
    examples: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("omphys_gui.model.run.os.cpu_count", lambda: 4)  # allows two points
    text = (examples / "thermal" / "wall_sweep" / "model.yaml").read_text(encoding="utf-8")
    text = text.replace("50 W/(m*K), 237 W/(m*K)]", "50 W/(m*K)]")
    text = text.replace("{start: 5 cm, stop: 20 cm, num: 4}", "[10 cm]")
    model = tmp_path / "model.yaml"
    model.write_text(text, encoding="utf-8")
    settings = EngineSettings(use_engine_file=False, mode="native", jobs=2)
    window = _window(qtbot, complete_schema, model, settings)
    _run(qtbot, window)
    assert "--jobs 2" in window.log.toPlainText()
    results = window.sweep_panel.results
    assert results is not None and results.model == "wall_sweep"
    assert [point.status for point in results.points] == ["done", "done"]
    for point, k in zip(results.points, (14.9, 50.0), strict=True):
        assert point.parameters["k"] == pytest.approx(k)
        temperature = point.results["probe.cooled.heat.temperature"]
        assert temperature == pytest.approx(_wall(k, 0.1), rel=1e-9)


HEATED = """\
schema_version: 1
name: heated_wall
geometry:
  space: 1d
  regions: [wall]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 100 mm}
materials:
  m: {regions: wall, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    sources:
      - {type: heat_source, regions: wall, power_density: 120 W/m^3}
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 300 K}
studies:
  steady: {steps: [{type: stationary}]}
output:
  region_integrals:
    rise: {expression: "temperature - 300[K]"}
"""
"""T - 300 = 60 x (1 - x), whose integral is 10 K m. Elements of degree 1 are exact at the nodes,
and their integral lacks 10 h^2: 0.1 with cells of 0.1 m."""

CORNER = """\
schema_version: 1
name: corner
geometry:
  space: 2d
  regions: [plate]
  boundaries: [notch_faces, outer]
  source:
    shapes:
      square: {primitive: rectangle, size: [2 m, 2 m], origin: [-1 m, -1 m]}
      notch: {primitive: rectangle, size: [1 m, 1 m], origin: [-1 m, -1 m]}
    regions:
      plate: {difference: [square, notch]}
    boundaries:
      notch_faces: [notch.xmax, notch.ymax]
      outer: [square.xmin, square.xmax, square.ymin, square.ymax]
mesh: {max_size: 0.1 m}
materials:
  m: {regions: plate, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: notch_faces, temperature: 300 K}
      - type: temperature
        boundaries: outer
        temperature:
          expression: "300[K] + 100[K]*(sqrt(x^2 + y^2)/1[m])^(2/3)*cos(2/3*atan2(y - x, x + y))"
studies:
  steady: {steps: [{type: stationary}]}
probes:
  away: {point: [0.5 m, 0.5 m]}
output:
  region_integrals:
    steepest: {expression: "norm(grad(temperature))", operation: max, points_degree: 0}
"""
"""The gradient goes as r^(-1/3) at the corner: with cells of half the size it is 2^(1/3) = 1.26
times as large."""


def _checked(qtbot: QtBot, window: MainWindow) -> Any:
    check = window.mesh_check
    check.start()
    qtbot.waitUntil(lambda: not check.busy, timeout=RUN_TIMEOUT_MS)
    assert check.comparison is not None, check.dialog.text.text()
    return check.comparison


def _checked_twice(qtbot: QtBot, schema: dict[str, Any], folder: Path, text: str) -> Any:
    """Run a model, check its mesh, and check that of the check."""
    folder.mkdir()
    model = folder / "model.yaml"
    model.write_text(text, encoding="utf-8")
    window = _window(qtbot, schema, model, EngineSettings(use_engine_file=False, mode="native"))
    _run(qtbot, window)
    window.mesh_check.ask()
    first = _checked(qtbot, window)
    window.mesh_check.dialog.again_button.click()
    second = _checked(qtbot, window)
    assert [p.name for p in folder.glob("*.yaml")] == ["model.yaml"]
    return window, first, second


def _row(comparison: Any, what: str) -> Any:
    return next(row for row in comparison.rows if row.what.startswith(what))


def test_a_known_solution_changes_at_the_rate_of_its_elements(
    qtbot: QtBot, complete_schema: dict[str, Any], tmp_path: Path
) -> None:
    window, first, second = _checked_twice(qtbot, complete_schema, tmp_path / "wall", HEATED)
    assert (first.before, first.after, second.after) == (10, 20, 40)
    a, b = _row(first, "Rise"), _row(second, "Rise")
    assert (a.before, a.after, b.after) == pytest.approx((9.9, 9.975, 9.99375), rel=1e-6)
    assert a.change / b.change == pytest.approx(4, rel=0.02)  # degree 1: the second order
    assert window.mesh_check.dialog.title.text().startswith("The numbers hardly changed")
    assert _row(first, "Largest temperature").change < 1e-9


def test_the_peak_at_a_sharp_corner_does_not_settle(
    qtbot: QtBot, complete_schema: dict[str, Any], tmp_path: Path
) -> None:
    window, first, second = _checked_twice(qtbot, complete_schema, tmp_path / "corner", CORNER)
    for comparison in (first, second):
        assert comparison.meshes_differ
        peak = _row(comparison, "Steepest")
        assert peak.grows and peak.growth == pytest.approx(2 ** (1 / 3) - 1, abs=0.08)
        assert _row(comparison, "Temperature at away").change < 0.01
    assert _row(first, "Steepest").settles and not _row(second, "Steepest").settles
    assert "does not settle" in window.mesh_check.dialog.text.text()

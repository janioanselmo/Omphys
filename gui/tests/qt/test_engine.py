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
    assert f"{_wall(14.9, 0.1) - 273.15:.6g} to 200 \N{DEGREE SIGN}C" in view.status.text()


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

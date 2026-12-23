from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys_gui.model import run as run_module
from omphys_gui.model.run import EngineSettings, RunProgress, check_engine, runner_config
from omphys_runner import RunnerConfig, parse_line
from omphys_runner.engine_file import EngineFile

RECORDED = Path(__file__).resolve().parents[2] / "runner" / "tests" / "data"


def events(name: str) -> list[Any]:
    lines = (RECORDED / name).read_text(encoding="utf-8").splitlines()
    return [event for event in map(parse_line, lines) if event is not None]


def test_settings_round_trip_and_bad_values() -> None:
    settings = EngineSettings(use_engine_file=False, mode="docker", processes=4)
    assert EngineSettings.from_dict(settings.to_dict()) == settings
    read = EngineSettings.from_dict({"processes": "x", "mode": "native", "other": 1})
    assert read.processes == 1 and read.mode == "native"
    assert EngineSettings.from_dict({"mode": "cloud"}) == EngineSettings()
    assert EngineSettings.from_dict({"use_engine_file": "false"}).use_engine_file is False
    with pytest.raises(ValueError, match="processes"):
        EngineSettings(processes=0)


def test_runner_config_prefers_the_engine_file() -> None:
    engine = EngineFile(
        mode="wsl", version="1", omphys="omphys", gmsh="gmsh", wsl_distribution="Omphys"
    )
    settings = EngineSettings(use_engine_file=True, mode="docker")
    assert runner_config(settings, engine).mode == "wsl"
    assert runner_config(settings, None).mode == "docker"
    manual = EngineSettings(use_engine_file=False, mode="native", executable="/opt/omphys")
    config = runner_config(manual, engine)
    assert (config.mode, config.executable) == ("native", "/opt/omphys")


def fake_run(stdout: str = "", stderr: str = "", code: int = 0) -> Any:
    def run(command: list[str], **_kwargs: Any) -> Any:
        return SimpleNamespace(returncode=code, stdout=stdout, stderr=stderr)

    return run


def test_check_engine() -> None:
    config = RunnerConfig(mode="native")
    ok = check_engine(config, ".", "0.1.0", run=fake_run("omphys 0.1.0\n"))
    assert ok.ok and ok.version == "0.1.0" and "differ" not in ok.message
    assert ok.command == ("omphys", "--version")
    skew = check_engine(config, ".", "0.2.0", run=fake_run("omphys 0.1.0\n"))
    assert skew.ok and "the GUI has 0.2.0" in skew.message
    failed = check_engine(config, ".", "0.1.0", run=fake_run(stderr="boom\n", code=2))
    assert not failed.ok and "boom" in failed.message

    def missing(*_args: Any, **_kwargs: Any) -> Any:
        raise FileNotFoundError("omphys")

    assert not check_engine(config, ".", "0.1.0", run=missing).ok

    def slow(*_args: Any, **_kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired("omphys", 1)

    assert "cannot start" in check_engine(config, ".", "0.1.0", run=slow).message


def test_check_engine_runs_the_real_command() -> None:
    from omphys import __version__

    result = check_engine(RunnerConfig(mode="native"), ".", __version__)
    assert result.ok, result.message
    assert result.version == __version__


def test_progress_of_a_transient_run() -> None:
    progress = RunProgress()
    fractions = []
    for event in events("ramped_wall.jsonl"):
        progress.update(event)
        fractions.append(progress.fraction)
    assert fractions == sorted(fractions)
    assert progress.fraction == 1.0
    assert progress.done is not None and progress.done.ok
    assert progress.phase == "finished"
    assert progress.files


def test_how_many_points_of_a_sweep_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(run_module.os, "cpu_count", lambda: 8)  # 4 cores of 2 threads
    assert (run_module.most_jobs(), run_module.default_jobs()) == (4, 2)
    plan = run_module.sweep_plan
    assert plan(EngineSettings(), 12) == (2, 1)
    assert plan(EngineSettings(jobs=16), 12) == (4, 1)  # saved on a larger machine
    assert plan(EngineSettings(jobs=3), 2) == (2, 1)
    assert plan(EngineSettings(processes=4), 12) == (1, 4)
    assert plan(EngineSettings(jobs=3, processes=4), 12) == (3, 1)  # not both
    monkeypatch.setattr(run_module.os, "cpu_count", lambda: None)
    assert plan(EngineSettings(), 12) == (1, 1)
    with pytest.raises(ValueError, match="jobs"):
        EngineSettings(jobs=-1)


def test_progress_of_a_sweep() -> None:
    progress = RunProgress()
    seen = []
    recorded = events("wall_sweep.jsonl")
    for event in recorded:
        progress.update(event)
        seen.append(progress.fraction)
        if event.name == "point_end":
            assert progress.phase.startswith(f"point {event.point} (0 to 11)")
    assert progress.points == 12
    assert progress.points_done == sum(event.name == "point_end" for event in recorded)
    assert seen == sorted(seen) and seen[-1] == 1.0


def test_progress_text_shows_the_residual() -> None:
    progress = RunProgress()
    newton = parse_line(
        '{"progress":1,"event":"newton_iteration","elapsed_s":1.0,"iteration":2,"residual":1e-7}'
    )
    assert newton is not None
    progress.update(newton)
    assert progress.text.endswith("iteration 2, residual 1e-07")

from __future__ import annotations

import subprocess
from types import SimpleNamespace
from typing import Any

import pytest

from omphys_gui.model import language
from omphys_gui.model import run as run_module
from omphys_gui.model.run import (
    _PHASES,
    EngineSettings,
    check_engine,
    progress_text,
    runner_config,
)
from omphys_runner import RunnerConfig, RunProgress
from omphys_runner.engine_file import EngineFile
from omphys_runner.progress import (
    Done,
    MeshEnd,
    MeshStart,
    PointEnd,
    PointStart,
    StepStart,
    SweepStart,
    TimeStep,
    Validated,
)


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


def test_the_line_of_a_run_is_in_the_language_in_use() -> None:
    def said(phase: str, **more: Any) -> str:
        return progress_text(RunProgress(phase=phase, **more))

    assert said("steady: step 1 of 2 (stationary)") == "steady: step 1 of 2 (stationary)"
    language.use("pt_BR")
    try:
        assert said("steady: step 1 of 2 (stationary)") == "steady: passo 1 de 2 (estacionário)"
        assert said("heat: t = 0.5 of 2 s") == "heat: t = 0.5 de 2 s"
        assert said("mesh: 12 cells, 30 vertices") == "malha: 12 células, 30 vértices"
        assert said("point 3 (0 to 5): failed") == "ponto 3 (de 0 a 5): falhou"
        assert said("meshing", residual=1.5e-3, iteration=2) == (
            "gerando a malha; iteração 2, resíduo 0.0015"
        )
        assert said("something new") == "something new"
    finally:
        language.use(language.ENGLISH)


def test_every_line_of_the_runner_is_known() -> None:
    """Each phase that the runner gives has its sentence; a new one is to be added here."""
    progress = RunProgress()
    events = (
        Validated(elapsed_s=0.0, model="plate", physics=[], studies=[], output_dir="r"),
        MeshStart(elapsed_s=0.0),
        MeshEnd(elapsed_s=0.0, cells=12, vertices=30),
        SweepStart(elapsed_s=0.0, points=6, pending=6, output_dir="r"),
        PointStart(elapsed_s=0.0, point=3, points=6, folder="p", parameters={}),
        PointEnd(elapsed_s=0.0, point=3, points=6, folder="p", parameters={}, status="done"),
        StepStart(elapsed_s=0.0, study="a b", step=1, steps=2, kind="stationary", physics=[]),
        TimeStep(elapsed_s=0.0, study="a", step=1, index=1, count=4, t=1e-7, dt=1e-7, t_end=2.0),
        Done(elapsed_s=0.0, ok=True, output_dir="r"),
    )
    seen = [progress.phase]
    for event in events:
        progress.update(event)
        seen.append(progress.phase)
    assert len(set(seen)) == len(events) + 1
    for phase in (*seen, "failed"):
        assert any(pattern.fullmatch(phase) for pattern, _ in _PHASES), phase
        assert progress_text(RunProgress(phase=phase))

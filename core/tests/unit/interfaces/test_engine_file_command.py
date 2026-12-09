"""``omphys engine-file``: what the installers run to tell FreeCAD where the engine is."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys import __version__
from omphys.infrastructure.io import engine_file
from omphys.interfaces.cli.main import app

runner = CliRunner()


def test_native_defaults_to_this_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine_file, "find_program", lambda name: f"/env/bin/{name}")
    path = tmp_path / "engine.json"
    result = runner.invoke(app, ["engine-file", "write", "--mode", "native", "-o", str(path)])
    assert result.exit_code == 0, result.output
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "schema_version": 1,
        "mode": "native",
        "version": __version__,
        "omphys": "/env/bin/omphys",
        "gmsh": "/env/bin/gmsh",
    }


def test_docker_uses_the_names_inside_the_image(tmp_path: Path) -> None:
    path = tmp_path / "engine.json"
    arguments = ["engine-file", "write", "--mode", "docker", "-o", str(path)]
    result = runner.invoke(app, [*arguments, "--docker-image", "img:1", "--version", "1.0.0"])
    assert result.exit_code == 0, result.output
    data = json.loads(path.read_text(encoding="utf-8"))
    assert (data["omphys"], data["docker_image"], data["version"]) == ("omphys", "img:1", "1.0.0")


def test_wsl_needs_the_windows_place(tmp_path: Path) -> None:
    path = tmp_path / "engine.json"
    wsl = ["engine-file", "write", "--mode", "wsl", "--omphys", "omphys", "--gmsh", "gmsh"]
    result = runner.invoke(app, [*wsl, "--wsl-distribution", "Omphys"])
    assert result.exit_code == 1
    assert "wsl mode needs --output" in result.output
    result = runner.invoke(app, [*wsl, "--wsl-distribution", "Omphys", "-o", str(path)])
    assert result.exit_code == 0, result.output
    assert json.loads(path.read_text(encoding="utf-8"))["wsl_distribution"] == "Omphys"


def test_a_relative_native_path_is_refused(tmp_path: Path) -> None:
    arguments = ["engine-file", "write", "--mode", "native", "--omphys", "omphys"]
    result = runner.invoke(app, [*arguments, "--gmsh", "/g", "-o", str(tmp_path / "e.json")])
    assert result.exit_code == 1
    assert "must be an absolute path" in result.output
    assert not (tmp_path / "e.json").exists()


def test_path_prints_this_systems_place() -> None:
    result = runner.invoke(app, ["engine-file", "path"])
    assert result.exit_code == 0
    assert result.output.strip() == str(engine_file.default_path())

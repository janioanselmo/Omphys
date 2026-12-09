"""The engine file the installers write for the FreeCAD add-on (ADR 0030, §3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omphys.infrastructure.io.engine_file import (
    EngineFile,
    EngineFileError,
    default_path,
    find_program,
    is_absolute,
    write,
)


def test_write_creates_the_folder_and_keeps_only_the_mode_keys(tmp_path: Path) -> None:
    path = tmp_path / "Omphys" / "engine.json"
    record = EngineFile(mode="wsl", version="0.1.0", wsl_distribution="Omphys")
    assert write(record, path) == path
    assert json.loads(path.read_text(encoding="utf-8")) == {
        "schema_version": 1,
        "mode": "wsl",
        "version": "0.1.0",
        "omphys": "omphys",
        "gmsh": "gmsh",
        "wsl_distribution": "Omphys",
    }
    assert not path.with_name("engine.json.partial").exists()


def test_write_replaces_an_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "engine.json"
    path.write_text("old", encoding="utf-8")
    write(EngineFile(mode="docker", version="0.1.0", docker_image="img:0.1.0"), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["docker_image"] == "img:0.1.0"
    assert "wsl_distribution" not in data


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"mode": "ssh"}, "engine mode 'ssh'"),
        ({"mode": "native", "version": " "}, "needs the Omphys version"),
        ({"mode": "native"}, "in native mode 'omphys' must be an absolute path"),
        ({"mode": "native", "omphys": "/o"}, "in native mode 'gmsh' must be an absolute path"),
        ({"mode": "native", "omphys": "", "gmsh": "/g"}, "needs 'omphys'"),
        ({"mode": "wsl"}, "needs 'wsl_distribution'"),
        ({"mode": "docker"}, "needs 'docker_image'"),
    ],
)
def test_values_are_checked(values: dict[str, str], message: str) -> None:
    with pytest.raises(EngineFileError, match=message):
        EngineFile(**{"version": "0.1.0", **values})


def test_absolute_paths_of_either_system() -> None:
    assert is_absolute("/opt/omphys/bin/omphys")
    assert is_absolute(r"C:\Omphys\omphys.exe")
    assert not is_absolute("omphys")
    assert not is_absolute("bin/omphys")


def test_default_path_per_system(tmp_path: Path) -> None:
    home = tmp_path
    assert default_path("win32", {"APPDATA": "R"}, home) == Path("R") / "Omphys/engine.json"
    assert default_path("win32", {}, home) == home / "AppData/Roaming/Omphys/engine.json"
    assert default_path("linux", {}, home) == home / ".config/omphys/engine.json"
    assert default_path("linux", {"XDG_CONFIG_HOME": "X"}, home) == Path("X/omphys/engine.json")
    assert default_path("darwin", {}, home) == (
        home / "Library/Application Support/Omphys/engine.json"
    )


def test_find_program_next_to_python_then_on_the_path(tmp_path: Path) -> None:
    (tmp_path / "gmsh").write_text("", encoding="utf-8")
    assert find_program("gmsh", tmp_path) == str((tmp_path / "gmsh").absolute())
    assert find_program("omphys", tmp_path, lambda name: "/usr/bin/omphys") == str(
        Path("/usr/bin/omphys").absolute()
    )
    with pytest.raises(EngineFileError, match="cannot find 'omphys'"):
        find_program("omphys", tmp_path, lambda name: None)

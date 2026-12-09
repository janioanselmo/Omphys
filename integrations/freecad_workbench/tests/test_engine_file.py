"""The engine file: reading it, its place per system, and how it meets the preferences."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys_freecad.engine_file import (
    EngineFile,
    EngineFileError,
    default_path,
    parse,
    read,
)
from omphys_freecad.runner import (
    RunnerConfig,
    config_from_engine_file,
    config_from_parameters,
    omphys_command,
    run_arguments,
)

WSL = {
    "schema_version": 1,
    "mode": "wsl",
    "version": "0.1.0",
    "omphys": "/opt/omphys/bin/omphys",
    "gmsh": "/opt/omphys/bin/gmsh",
    "wsl_distribution": "Omphys",
}

NATIVE = {
    "schema_version": 1,
    "mode": "native",
    "version": "0.1.0",
    "omphys": "/home/me/omphys/bin/omphys",
    "gmsh": "/home/me/omphys/bin/gmsh",
}


class _Parameters:
    def __init__(self, values: dict[str, str] | None = None) -> None:
        self.values = values or {}

    def GetString(self, key: str, default: str) -> str:  # noqa: N802 - FreeCAD's name
        return self.values.get(key, default)


def test_default_path_per_system(tmp_path: Path) -> None:
    home = tmp_path / "home"
    appdata = str(tmp_path / "Roaming")
    assert default_path("win32", {"APPDATA": appdata}, home) == (
        Path(appdata) / "Omphys" / "engine.json"
    )
    assert default_path("win32", {}, home) == home / "AppData/Roaming/Omphys/engine.json"
    assert default_path("linux", {}, home) == home / ".config/omphys/engine.json"
    xdg = str(tmp_path / "xdg")
    assert default_path("linux", {"XDG_CONFIG_HOME": xdg}, home) == (
        Path(xdg) / "omphys" / "engine.json"
    )
    assert default_path("darwin", {}, home) == (
        home / "Library/Application Support/Omphys/engine.json"
    )


def test_a_missing_file_means_no_installer_ran(tmp_path: Path) -> None:
    assert read(tmp_path / "engine.json") is None


def test_read_a_wsl_engine_file(tmp_path: Path) -> None:
    path = tmp_path / "engine.json"
    path.write_text(json.dumps(WSL), encoding="utf-8")
    engine = read(path)
    assert engine == EngineFile(
        mode="wsl",
        version="0.1.0",
        omphys="/opt/omphys/bin/omphys",
        gmsh="/opt/omphys/bin/gmsh",
        wsl_distribution="Omphys",
        path=str(path),
    )


def test_windows_absolute_paths_count_as_absolute_in_native_mode() -> None:
    data = {**NATIVE, "omphys": r"C:\Omphys\omphys.exe", "gmsh": r"C:\Omphys\gmsh.exe"}
    assert parse(data).omphys == r"C:\Omphys\omphys.exe"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"schema_version": 2}, "schema_version 2 is not 1"),
        ({"schema_version": True}, "schema_version True"),
        ({"mode": "ssh"}, "mode 'ssh' is not one of native, wsl, docker"),
        ({"version": ""}, "'version' must be a non-empty string"),
        ({"omphys": 3}, "'omphys' must be a non-empty string"),
        ({"omphys": "omphys"}, "in native mode 'omphys' must be an absolute path"),
        ({"gmsh": "bin/gmsh"}, "in native mode 'gmsh' must be an absolute path"),
        ({"wsl_distribution": "Omphys"}, "unknown key(s) for mode native: wsl_distribution"),
        ({"colour": "blue"}, "unknown key(s) for mode native: colour"),
    ],
)
def test_schema_errors_say_what_and_where(change: dict[str, Any], message: str) -> None:
    with pytest.raises(EngineFileError) as caught:
        parse({**NATIVE, **change}, "C:/x/engine.json")
    assert str(caught.value).startswith("C:/x/engine.json: ")
    assert message in str(caught.value)


def test_mode_specific_keys_are_required() -> None:
    wsl = {key: value for key, value in WSL.items() if key != "wsl_distribution"}
    with pytest.raises(EngineFileError, match="'wsl_distribution' must be"):
        parse(wsl)
    docker = {**WSL, "mode": "docker"}
    with pytest.raises(EngineFileError, match="unknown key"):
        parse(docker)
    del docker["wsl_distribution"]
    with pytest.raises(EngineFileError, match="'docker_image' must be"):
        parse(docker)
    docker["docker_image"] = "ghcr.io/janioanselmo/omphys:0.1.0"
    assert parse(docker).docker_image == "ghcr.io/janioanselmo/omphys:0.1.0"


def test_not_an_object_or_not_json(tmp_path: Path) -> None:
    with pytest.raises(EngineFileError, match="expected a JSON object"):
        parse([1, 2])
    path = tmp_path / "engine.json"
    path.write_text("{mode: wsl", encoding="utf-8")
    with pytest.raises(EngineFileError, match=r"engine.json: not valid JSON \(line 1"):
        read(path)


def test_the_engine_file_is_used_when_the_mode_preference_is_empty() -> None:
    engine = parse(WSL, "engine.json")
    config = config_from_parameters(_Parameters({"Timeout": "60"}), engine)
    assert config.mode == "wsl"
    assert config.wsl_distribution == "Omphys"
    assert config.executable == "/opt/omphys/bin/omphys"
    assert config.gmsh == "/opt/omphys/bin/gmsh"
    assert config.micromamba == ""  # the Omphys distribution: no micromamba
    assert config.timeout == 60.0  # a preference set alongside still counts


def test_each_preference_set_still_wins_over_the_engine_file() -> None:
    engine = parse(WSL)
    config = config_from_parameters(_Parameters({"WslDistribution": "Other"}), engine)
    assert (config.mode, config.wsl_distribution) == ("wsl", "Other")


def test_a_mode_preference_ignores_the_engine_file() -> None:
    engine = parse(NATIVE)
    config = config_from_parameters(_Parameters({"Mode": "wsl"}), engine)
    assert config == RunnerConfig(mode="wsl")  # the developer setup, with micromamba


def test_native_engine_file_runs_absolute_paths() -> None:
    config = config_from_engine_file(parse(NATIVE))
    command, cwd = omphys_command(config, run_arguments(), "/home/me/run")
    assert command[0] == "/home/me/omphys/bin/omphys"
    assert cwd == "/home/me/run"


def test_docker_engine_file_names_the_image() -> None:
    data = {**NATIVE, "mode": "docker", "omphys": "omphys", "gmsh": "gmsh"}
    data["docker_image"] = "ghcr.io/janioanselmo/omphys:0.1.0"
    config = config_from_engine_file(parse(data))
    command, _ = omphys_command(config, ["--version"], "/w")
    assert command[-3:] == ["ghcr.io/janioanselmo/omphys:0.1.0", "omphys", "--version"]


def test_what_the_core_writes_the_add_on_reads(tmp_path: Path) -> None:
    """The contract: the core's writer (installers) and the add-on's reader agree."""
    core = pytest.importorskip("omphys.infrastructure.io.engine_file")
    path = tmp_path / "Omphys" / "engine.json"
    core.write(
        core.EngineFile(
            mode="wsl",
            version="0.1.0",
            omphys="omphys",
            gmsh="gmsh",
            wsl_distribution="Omphys",
        ),
        path,
    )
    engine = read(path)
    assert engine is not None
    assert (engine.mode, engine.version, engine.wsl_distribution) == ("wsl", "0.1.0", "Omphys")
    for kind in ("native", "docker"):
        extra = {"docker_image": "img"} if kind == "docker" else {}
        record = core.EngineFile(mode=kind, version="1.2.3", omphys="/o", gmsh="/g", **extra)
        core.write(record, path)
        assert read(path) is not None
    home = tmp_path / "home"
    for platform in ("win32", "linux", "darwin"):
        environ = {"APPDATA": str(tmp_path / "Roaming")}
        assert core.default_path(platform, environ, home) == default_path(platform, environ, home)
    assert core.SCHEMA_VERSION == 1
    assert core.MODES == ("native", "wsl", "docker")

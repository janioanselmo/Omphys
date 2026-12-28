"""The command that runs Omphys outside FreeCAD."""

from __future__ import annotations

import os
import re
import subprocess
from types import SimpleNamespace
from typing import Any

import pytest

from omphys_freecad.runner import (
    RunnerConfig,
    config_from_parameters,
    container_name,
    default_mode,
    describe,
    docker_user,
    engine_command,
    gmsh_command,
    mesh_arguments,
    omphys_command,
    run_arguments,
    stop_container,
    validate_arguments,
    windows_to_wsl,
)


def test_default_mode_is_wsl_on_windows_only() -> None:
    assert default_mode("win32") == "wsl"
    assert default_mode("linux") == "native"
    assert default_mode("darwin") == "native"


def test_native_runs_omphys_in_the_working_folder() -> None:
    command, cwd = omphys_command(RunnerConfig(mode="native"), run_arguments(), "/tmp/run")
    assert command == ["omphys", "run", "model.yaml", "-o", "results"]
    assert cwd == "/tmp/run"


def test_native_with_a_custom_executable() -> None:
    config = RunnerConfig(mode="native", executable="/opt/conda/envs/omphys/bin/omphys")
    command, _ = omphys_command(config, validate_arguments(), "/tmp/run")
    assert command == ["/opt/conda/envs/omphys/bin/omphys", "validate", "model.yaml"]


def test_docker_mounts_the_working_folder() -> None:
    config = RunnerConfig(mode="docker", docker_image="omphys:0.1")
    command, cwd = engine_command(
        config, "omphys", run_arguments(), r"C:\Users\me\run", platform="win32"
    )
    name = container_name(command)
    assert name is not None
    assert re.fullmatch(r"omphys-[0-9a-f]{12}", name)
    assert command == [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "-e",
        "PYTHONUNBUFFERED=1",
        "-v",
        r"C:\Users\me\run:/work",
        "-w",
        "/work",
        "omphys:0.1",
        "omphys",
        "run",
        "model.yaml",
        "-o",
        "results",
    ]
    assert cwd == r"C:\Users\me\run"


@pytest.mark.parametrize(
    ("folder", "source"),
    [("/w/run 12:30", "/w/run 12:30"), ('/w/a:b, "c"', '/w/a:b, ""c""')],
)
def test_docker_mounts_a_folder_with_a_colon(folder: str, source: str) -> None:
    command, cwd = engine_command(
        RunnerConfig(mode="docker"), "omphys", ["modules"], folder, platform="linux", user_ids=_ids
    )
    assert "-v" not in command
    assert command[command.index("--mount") + 1] == f'type=bind,"source={source}",target=/work'
    assert cwd == folder


def _ids() -> tuple[int, int]:
    return (1001, 1002)


@pytest.mark.parametrize("platform", ["linux", "darwin"])
def test_docker_runs_as_the_current_user_on_linux_and_macos(platform: str) -> None:
    config = RunnerConfig(mode="docker", docker_image="omphys:0.1")
    command, cwd = engine_command(
        config, "omphys", run_arguments(), "/home/me/run", platform=platform, user_ids=_ids
    )
    name = container_name(command)
    assert command == [
        "docker",
        "run",
        "--rm",
        "--name",
        name,
        "--user",
        "1001:1002",
        "-e",
        "PYTHONUNBUFFERED=1",
        "-v",
        "/home/me/run:/work",
        "-w",
        "/work",
        "omphys:0.1",
        "omphys",
        "run",
        "model.yaml",
        "-o",
        "results",
    ]
    assert cwd == "/home/me/run"


def test_docker_passes_no_user_on_windows() -> None:
    config = RunnerConfig(mode="docker")
    command, _ = engine_command(
        config, "gmsh", mesh_arguments("a.geo"), r"C:\run", platform="win32", user_ids=_ids
    )
    assert "--user" not in command


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_docker_user_none_keeps_the_image_user(platform: str) -> None:
    config = RunnerConfig(mode="docker", docker_user="None")
    command, _ = engine_command(
        config, "omphys", validate_arguments(), "/w", platform=platform, user_ids=_ids
    )
    assert "--user" not in command


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_docker_user_given_is_passed_as_is(platform: str) -> None:
    config = RunnerConfig(mode="docker", docker_user="1000:1000")
    command, _ = engine_command(
        config, "omphys", validate_arguments(), "/w", platform=platform, user_ids=_ids
    )
    at = command.index("--user")
    assert command[at + 1] == "1000:1000"
    assert command.count("--user") == 1
    assert command.index("--name") < at < command.index("-v")


def test_docker_user_resolution() -> None:
    assert docker_user("", "linux", _ids) == "1001:1002"
    assert docker_user("  ", "darwin", _ids) == "1001:1002"
    assert docker_user("", "win32", _ids) is None
    assert docker_user("none", "linux", _ids) is None
    assert docker_user(" NONE ", "win32", _ids) is None
    assert docker_user("omphys", "linux", _ids) == "omphys"
    assert docker_user("0:0", "win32", _ids) == "0:0"


@pytest.mark.skipif(not hasattr(os, "getuid"), reason="os.getuid exists on POSIX only")
def test_docker_user_reads_the_real_ids_on_posix() -> None:
    ids = (os.getuid(), os.getgid())  # type: ignore[attr-defined,unused-ignore]
    assert docker_user("", "linux") == f"{ids[0]}:{ids[1]}"


def test_docker_user_preference_is_read() -> None:
    config = config_from_parameters(_Parameters({"Mode": "docker", "DockerUser": "none"}))
    assert config.docker_user == "none"
    assert config_from_parameters(_Parameters({"Mode": "docker"})).docker_user == ""


def test_wsl_runs_micromamba_in_the_translated_folder() -> None:
    config = RunnerConfig(mode="wsl", wsl_distribution="Ubuntu-26.04")
    command, cwd = omphys_command(config, run_arguments(), r"F:\Projects\My plate\run")
    assert command == [
        "wsl.exe",
        "-d",
        "Ubuntu-26.04",
        "--cd",
        "/mnt/f/Projects/My plate/run",
        "--",
        "bash",
        "-lc",
        'PYTHONUNBUFFERED=1 "$HOME"/.local/bin/micromamba run -r "$HOME"/micromamba '
        "-n omphys omphys run model.yaml -o results",
    ]
    assert cwd is None


def test_wsl_without_distribution_uses_the_default_one_and_quotes_words() -> None:
    config = RunnerConfig(
        mode="wsl", micromamba="/opt/micromamba", micromamba_root="/opt/mm", environment="my env"
    )
    command, _ = omphys_command(config, ["run", "my model.yaml"], r"C:\run")
    assert command[:4] == ["wsl.exe", "--cd", "/mnt/c/run", "--"]
    assert command[-1] == (
        "PYTHONUNBUFFERED=1 /opt/micromamba run -r /opt/mm -n 'my env' omphys run 'my model.yaml'"
    )


@pytest.mark.parametrize(
    ("windows", "linux"),
    [
        (r"C:\Users\me\run", "/mnt/c/Users/me/run"),
        ("D:/data/x", "/mnt/d/data/x"),
        (r"\\wsl$\Ubuntu-26.04\home\me\run", "/home/me/run"),
        (r"\\wsl.localhost\Ubuntu\tmp", "/tmp"),
        ("/home/me", "/home/me"),
    ],
)
def test_windows_paths_seen_from_wsl(windows: str, linux: str) -> None:
    assert windows_to_wsl(windows) == linux


@pytest.mark.parametrize("path", [r"\\server\share\run", r"relative\run"])
def test_paths_wsl_cannot_reach(path: str) -> None:
    with pytest.raises(ValueError, match="path"):
        windows_to_wsl(path)


def test_unknown_mode_is_refused() -> None:
    with pytest.raises(ValueError, match="runner mode"):
        RunnerConfig(mode="ssh")


class _Parameters:
    def __init__(self, values: dict[str, str]) -> None:
        self.values = values

    def GetString(self, key: str, default: str) -> str:  # noqa: N802 - FreeCAD's name
        return self.values.get(key, default)


def test_config_from_freecad_preferences() -> None:
    config = config_from_parameters(
        _Parameters({"Mode": "docker", "DockerImage": "ghcr.io/x/omphys", "Environment": " "})
    )
    assert config.mode == "docker"
    assert config.docker_image == "ghcr.io/x/omphys"
    assert config.environment == "omphys"  # blank keeps the default
    assert config.micromamba == "~/.local/bin/micromamba"


def test_describe_lists_every_setting() -> None:
    assert describe(RunnerConfig(mode="native"))["mode"] == "native"
    assert set(describe(RunnerConfig())) >= {"mode", "wsl_distribution", "docker_image"}


def test_gmsh_runs_in_the_same_environment_as_omphys() -> None:
    wsl = RunnerConfig(mode="wsl", wsl_distribution="Ubuntu-26.04")
    command, _ = gmsh_command(wsl, mesh_arguments(), r"C:\run")
    assert command[-1] == (
        'PYTHONUNBUFFERED=1 "$HOME"/.local/bin/micromamba run -r "$HOME"/micromamba '
        "-n omphys gmsh mesh.geo -parse_and_exit"
    )
    docker, _ = gmsh_command(RunnerConfig(mode="docker"), mesh_arguments("a.geo"), "/w")
    assert docker[-3:] == ["gmsh", "a.geo", "-parse_and_exit"]
    native, cwd = engine_command(RunnerConfig(mode="native"), "/opt/bin/gmsh", ["x.geo"], "/w")
    assert (native, cwd) == (["/opt/bin/gmsh", "x.geo"], "/w")


def test_timeout_from_the_preferences() -> None:
    assert config_from_parameters(_Parameters({"Timeout": "3600"})).timeout == 3600.0
    assert config_from_parameters(_Parameters({"Timeout": ""})).timeout == 0.0
    assert config_from_parameters(_Parameters({"Gmsh": "/opt/gmsh"})).gmsh == "/opt/gmsh"
    with pytest.raises(ValueError, match="could not convert"):
        config_from_parameters(_Parameters({"Timeout": "one hour"}))
    with pytest.raises(ValueError, match="timeout"):
        RunnerConfig(timeout=-1.0)


def test_every_docker_run_gets_its_own_container_name() -> None:
    config = RunnerConfig(mode="docker")
    first, _ = omphys_command(config, run_arguments(), "/w")
    second, _ = omphys_command(config, run_arguments(), "/w")
    assert container_name(first) != container_name(second)
    assert container_name(["wsl.exe", "--name", "x"]) is None
    assert container_name(["docker", "run", "image"]) is None


def _docker(codes: dict[str, int]) -> tuple[list[list[str]], Any]:
    seen: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> SimpleNamespace:
        seen.append(command)
        assert kwargs["timeout"] > 0
        return SimpleNamespace(returncode=codes.get(command[1], 0))

    return seen, run


def test_a_stopped_container_that_is_gone_is_not_removed_again() -> None:
    seen, run = _docker({"inspect": 1})  # --rm removed it
    done = stop_container("omphys-abc", run)
    assert done == seen
    assert [command[:2] for command in done] == [["docker", "stop"], ["docker", "inspect"]]
    assert done[0][-1] == "omphys-abc"


def test_a_container_still_there_after_stop_is_removed_by_force() -> None:
    seen, run = _docker({"stop": 1, "inspect": 0})
    stop_container("omphys-abc", run)
    assert seen[-1] == ["docker", "rm", "-f", "omphys-abc"]


def test_a_hanging_docker_command_does_not_block_the_stop() -> None:
    seen: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> SimpleNamespace:
        seen.append(command)
        if command[1] == "stop":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return SimpleNamespace(returncode=0)

    stop_container("omphys-abc", run)
    assert [command[1] for command in seen] == ["stop", "inspect", "rm"]


def test_wsl_without_micromamba_runs_the_program_directly() -> None:
    """The Omphys WSL distribution (ADR 0030): ``omphys`` on its PATH, no shell."""
    config = RunnerConfig(mode="wsl", wsl_distribution="Omphys", micromamba="")
    command, cwd = omphys_command(config, ["run", "my model.yaml"], r"F:\My plate\run")
    assert command == [
        "wsl.exe",
        "-d",
        "Omphys",
        "--cd",
        "/mnt/f/My plate/run",
        "--",
        "env",
        "PYTHONUNBUFFERED=1",
        "omphys",
        "run",
        "my model.yaml",
    ]
    assert cwd is None
    gmsh, _ = gmsh_command(config, mesh_arguments(), r"C:\run")
    assert gmsh[-4:] == ["PYTHONUNBUFFERED=1", "gmsh", "mesh.geo", "-parse_and_exit"]


def test_micromamba_none_in_the_preferences_runs_without_micromamba() -> None:
    config = config_from_parameters(_Parameters({"Mode": "wsl", "Micromamba": "None"}))
    assert config.micromamba == ""
    command, _ = omphys_command(config, ["--version"], r"C:\run")
    assert command[-3:] == ["PYTHONUNBUFFERED=1", "omphys", "--version"]

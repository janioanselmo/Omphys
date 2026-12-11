"""The engine file meets FreeCAD's preferences (its reader is tested in ``runner/tests``)."""

from __future__ import annotations

from omphys_freecad._runner.engine_file import parse
from omphys_freecad.runner import RunnerConfig, config_from_parameters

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

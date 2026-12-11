"""*Check engine*: ``omphys --version`` and ``omphys modules``, and the version match."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from omphys_freecad._runner.engine_file import parse
from omphys_freecad.check import check_engine, release, version_warning
from omphys_freecad.commands import check_summary
from omphys_freecad.runner import RunnerConfig


class _Done:
    """A process that printed ``lines`` and ended with ``code``."""

    def __init__(self, lines: list[str], code: int) -> None:
        self.stdout: Iterator[str] = iter(lines)
        self.code = code

    def wait(self, timeout: float | None = None) -> int:
        return self.code


def _engine(answers: dict[str, tuple[list[str], int]]) -> tuple[list[list[str]], Any]:
    """A fake ``Popen``: answers by the last argument of the command."""
    seen: list[list[str]] = []

    def popen(command: list[str], **kwargs: Any) -> _Done:
        seen.append(command)
        lines, code = answers[command[-1]]
        return _Done(lines, code)

    return seen, popen


def _answers(version: str = "0.0.1", modules: int = 0) -> dict[str, tuple[list[str], int]]:
    return {
        "--version": ([f"omphys {version}\n"], 0),
        "modules": (["heat       0.1.0  physics  ok\n"], modules),
    }


def test_release() -> None:
    assert release("0.1.2") == (0, 1)
    assert release("1.10.0rc1") == (1, 10)
    assert release("dev") is None


@pytest.mark.parametrize(
    ("addon", "engine", "warns"),
    [("0.1.0", "0.1.7", False), ("0.1.0", "0.2.0", True), ("1.1.0", "0.1.0", True)],
)
def test_versions_must_share_major_and_minor(addon: str, engine: str, warns: bool) -> None:
    assert (version_warning(addon, engine) is not None) == warns


def test_unparsable_versions_are_reported() -> None:
    assert "cannot compare" in str(version_warning("0.1.0", "dev"))


def test_a_matching_engine_passes() -> None:
    seen, popen = _engine(_answers("0.0.3"))
    check = check_engine(RunnerConfig(mode="native"), addon_version="0.0.1", popen=popen)
    assert check.ok
    assert check.engine_version == "0.0.3"
    assert check.warnings == []
    assert [command[1:] for command in seen] == [["--version"], ["modules"]]
    assert "omphys 0.0.3" in check.lines
    assert "$ omphys modules" in check.lines


def test_a_minor_mismatch_warns() -> None:
    _, popen = _engine(_answers("0.2.0"))
    check = check_engine(RunnerConfig(mode="native"), addon_version="0.1.0", popen=popen)
    assert check.ok
    assert len(check.warnings) == 1
    assert "add-on is 0.1.0 and the engine is 0.2.0" in check.warnings[0]


def test_an_engine_that_does_not_start_is_an_error() -> None:
    def popen(command: list[str], **kwargs: Any) -> Any:
        raise FileNotFoundError(command[0])

    check = check_engine(RunnerConfig(mode="native"), popen=popen)
    assert not check.ok
    assert "did not answer `omphys --version` (exit code 127)" in check.errors[0]
    assert check.engine_version == ""


def test_problems_in_modules_and_a_stale_engine_file_warn() -> None:
    engine = parse(
        {
            "schema_version": 1,
            "mode": "wsl",
            "version": "0.1.0",
            "omphys": "omphys",
            "gmsh": "gmsh",
            "wsl_distribution": "Omphys",
        },
        "engine.json",
    )
    seen, popen = _engine(_answers("0.1.2", modules=1))
    config = RunnerConfig(mode="wsl", wsl_distribution="Omphys", micromamba="")
    check = check_engine(
        config, engine=engine, addon_version="0.1.0", working_dir=r"C:\Temp", popen=popen
    )
    assert check.ok
    assert seen[0] == [
        "wsl.exe",
        "-d",
        "Omphys",
        "--cd",
        "/mnt/c/Temp",
        "--",
        "env",
        "PYTHONUNBUFFERED=1",
        "omphys",
        "--version",
    ]
    assert check.lines[0] == "Engine file: engine.json (wsl, Omphys 0.1.0)"
    assert any(
        "engine file says Omphys 0.1.0 but the engine is 0.1.2" in w for w in check.warnings
    )
    assert any("`omphys modules` reported problems" in w for w in check.warnings)


def test_a_folder_wsl_cannot_reach_is_an_error() -> None:
    _, popen = _engine(_answers())
    check = check_engine(RunnerConfig(mode="wsl"), working_dir=r"\\server\share", popen=popen)
    assert not check.ok
    assert any("cannot reach the network path" in line for line in check.lines)


def test_the_dialog_text() -> None:
    assert check_summary("0.1.0", [], []) == (
        "Omphys 0.1.0 answered.\n\nDetails in the Report view."
    )
    text = check_summary("", ["w"], ["e"])
    assert text.startswith("The Omphys engine did not answer.")
    assert "Error: e" in text
    assert "Warning: w" in text

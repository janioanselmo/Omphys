"""The OpenGL check of the 3D view: the probe's output read, too old or crashed, the override."""

from __future__ import annotations

import json
import subprocess
from typing import Any

from omphys_gui.model.graphics import (
    MINIMUM_OPENGL,
    GraphicsCheck,
    check_graphics,
    judge,
    parse_capabilities,
    probe_command,
)

INTEL = (
    "OpenGL vendor string:  Intel\n"
    "OpenGL renderer string:  Intel(R) UHD Graphics 620\n"
    "OpenGL version string:  4.5.0 - Build 27.20.100.9664"
)
GDI = (
    "OpenGL vendor string:  Microsoft Corporation\n"
    "OpenGL renderer string:  GDI Generic\n"
    "OpenGL version string:  1.1.0"
)


def _out(capabilities: str, *, supports: bool = True) -> str:
    return "some VTK chatter\n" + json.dumps({"supports": supports, "capabilities": capabilities})


def test_capabilities_are_read() -> None:
    assert parse_capabilities(INTEL) == ((4, 5), "Intel(R) UHD Graphics 620", "Intel")
    assert parse_capabilities("OpenGL version string:  OpenGL ES 3.2 Mesa")[0] == (3, 2)
    assert parse_capabilities("nothing") == (None, "", "")


def test_a_recent_opengl_passes() -> None:
    check = judge(0, _out(INTEL), "")
    assert check.ok
    assert check.version == (4, 5)
    assert check.summary == "OpenGL 4.5, Intel(R) UHD Graphics 620"
    assert check.message() == "3D view: OpenGL 4.5, Intel(R) UHD Graphics 620."


def test_an_old_opengl_keeps_the_view_off_and_says_why() -> None:
    check = judge(0, _out(GDI), "")
    assert not check.ok
    assert check.version is not None and check.version < MINIMUM_OPENGL
    assert "OpenGL 1.1, GDI Generic" in check.reason
    message = check.message()
    assert message.startswith("No 3D view: the driver offers OpenGL 1.1, GDI Generic.")
    assert "needs OpenGL 3.2" in message
    assert "list of names below still picks" in message
    assert "OMPHYS_GUI_3D=on" in message


def test_vtk_without_opengl_or_without_a_version_fails() -> None:
    assert "no usable OpenGL" in judge(0, _out(INTEL, supports=False), "").reason
    assert judge(0, _out("OpenGL vendor string: X"), "").reason == (
        "the driver reported no OpenGL version"
    )


def test_a_crashed_probe_is_a_no_with_its_exit_code() -> None:
    check = judge(-1073741819, "", "warning\nwglMakeCurrent failed\n")
    assert not check.ok
    assert check.reason == (
        "the OpenGL test process failed (exit code -1073741819): wglMakeCurrent failed"
    )
    assert judge(3, "not json", "").reason == "the OpenGL test process failed (exit code 3)"


def test_the_probe_runs_in_its_own_process() -> None:
    seen: dict[str, Any] = {}

    def fake(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen["command"], seen["kwargs"] = command, kwargs
        return subprocess.CompletedProcess(command, 0, _out(INTEL), "")

    check = check_graphics(runner=fake, environ={})
    assert check.ok
    assert seen["command"] == probe_command()
    assert seen["command"][1:] == ["-P", "-m", "omphys_gui.view3d.glprobe"]
    assert seen["kwargs"]["timeout"] > 0


def test_a_probe_that_hangs_or_cannot_start_is_a_no() -> None:
    def hangs(command: list[str], **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    def missing(command: list[str], **kwargs: Any) -> Any:
        raise OSError("no python")

    assert "longer than 5 s" in check_graphics(runner=hangs, timeout=5, environ={}).reason
    assert "cannot start" in check_graphics(runner=missing, environ={}).reason


def test_the_environment_variable_overrides_the_check() -> None:
    def never(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the probe must not run")

    off = check_graphics(runner=never, environ={"OMPHYS_GUI_3D": "off"})
    assert off == GraphicsCheck(ok=False, reason="turned off by OMPHYS_GUI_3D=off")
    on = check_graphics(runner=never, environ={"OMPHYS_GUI_3D": "ON"})
    assert on.ok


def test_the_command_line_answers_without_a_window(capsys: Any, monkeypatch: Any) -> None:
    from omphys_gui import __version__
    from omphys_gui.qt.app import main

    assert main(["--version"]) == 0
    assert capsys.readouterr().out == f"omphys-gui {__version__} (preview)\n"
    monkeypatch.setenv("OMPHYS_GUI_3D", "off")
    assert main(["--check-graphics"]) == 1
    assert "No 3D view: turned off by OMPHYS_GUI_3D=off" in capsys.readouterr().out

"""Whether this machine's OpenGL can draw the 3D view, checked in a separate process.

VTK (under PyVista) needs OpenGL 3.2 or later. Where the driver offers less (a remote desktop,
a virtual machine, *Microsoft Basic Display Adapter*, a very old driver) VTK may print an
error, draw nothing or end the whole process. So the GUI never tries it in its own process
first: ``python -m omphys_gui.view3d.glprobe`` opens a hidden VTK window, reports the OpenGL
vendor, renderer and version as JSON, and :func:`check_graphics` reads it. A crash of the
probe is a "no" with its exit code; the GUI then keeps the 3D view off and the list of names
still picks.

The environment variable ``OMPHYS_GUI_3D`` overrides the check: ``off`` keeps the view off
without probing, ``on`` draws without probing (at one's own risk).

No toolkit here: the probe is started by name, never imported.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any

from omphys_gui.model.language import tr

MINIMUM_OPENGL: tuple[int, int] = (3, 2)
"""The oldest OpenGL VTK's rendering backend accepts."""

PROBE_TIMEOUT_S = 120.0
"""Seconds after which the probe is given up (importing VTK the first time takes seconds)."""

ENVIRONMENT_VARIABLE = "OMPHYS_GUI_3D"
"""``off`` (or ``0``, ``no``) turns the 3D view off; ``on`` (or ``1``, ``yes``) skips the check."""

_RE_VERSION = re.compile(r"OpenGL version string:\s*(?:OpenGL ES\s*)?(\d+)\.(\d+)")
_RE_FIELD = re.compile(r"OpenGL (vendor|renderer) string:\s*(.*)")


@dataclass(frozen=True, slots=True)
class GraphicsCheck:
    """The answer of the OpenGL check.

    Attributes
    ----------
    ok : bool
        Whether the 3D view may draw.
    reason : str
        Why not (empty when ``ok``), or how the check was skipped.
    version : tuple of int or None
        OpenGL ``(major, minor)`` the driver gave, if the probe got that far.
    renderer, vendor : str
        The driver's renderer and vendor strings (``Intel(R) UHD Graphics 620``, ``Intel``).
    seconds : float
        How long the check took.
    """

    ok: bool
    reason: str = ""
    version: tuple[int, int] | None = None
    renderer: str = ""
    vendor: str = ""
    seconds: float = 0.0

    @property
    def summary(self) -> str:
        """One line on what was found (``OpenGL 4.5, Intel(R) UHD Graphics 620``)."""
        parts = []
        if self.version is not None:
            parts.append(f"OpenGL {self.version[0]}.{self.version[1]}")
        if self.renderer:
            parts.append(self.renderer)
        return ", ".join(parts) or tr("OpenGL not reported")

    def message(self, without: str = "") -> str:
        """Return the text shown in place of the 3D view (or, when ok, the OpenGL found).

        Parameters
        ----------
        without : str, optional
            What the user can still do without the view.
        """
        if self.ok:
            return tr("3D view: {0}.").format(self.summary)
        need = f"{MINIMUM_OPENGL[0]}.{MINIMUM_OPENGL[1]}"
        return tr(
            "No 3D view: {0}. The 3D view needs OpenGL {1} or later "
            "(update the graphics driver; a remote desktop or a virtual "
            "machine may offer less). {2} To skip this check, set {3}=on."
        ).format(
            self.reason,
            need,
            without or tr("The list of names below still picks."),
            ENVIRONMENT_VARIABLE,
        )


def parse_capabilities(text: str) -> tuple[tuple[int, int] | None, str, str]:
    """Read ``(version, renderer, vendor)`` from VTK's ``ReportCapabilities()`` text."""
    match = _RE_VERSION.search(text)
    version = (int(match.group(1)), int(match.group(2))) if match else None
    fields = {name: value.strip() for name, value in _RE_FIELD.findall(text)}
    return version, fields.get("renderer", ""), fields.get("vendor", "")


def judge(returncode: int, stdout: str, stderr: str, seconds: float = 0.0) -> GraphicsCheck:
    """Turn the probe's exit code and output into a :class:`GraphicsCheck`."""
    report: dict[str, Any] = {}
    for line in reversed(stdout.strip().splitlines()):
        try:
            loaded = json.loads(line)
        except ValueError:
            continue
        if isinstance(loaded, dict):
            report = loaded
            break
    version, renderer, vendor = parse_capabilities(str(report.get("capabilities", "")))

    def answer(reason: str = "") -> GraphicsCheck:
        return GraphicsCheck(not reason, reason, version, renderer, vendor, seconds)

    if returncode != 0 or not report:
        detail = [line.strip() for line in stderr.splitlines() if line.strip()]
        reason = tr("the OpenGL test process failed (exit code {0})").format(returncode)
        return answer(f"{reason}: {detail[-1]}" if detail else reason)
    if not report.get("supports", False):
        return answer(tr("VTK found no usable OpenGL ({0})").format(_short(version, renderer)))
    if version is None:
        return answer(tr("the driver reported no OpenGL version"))
    if version < MINIMUM_OPENGL:
        return answer(tr("the driver offers {0}").format(_short(version, renderer)))
    return answer()


def _short(version: tuple[int, int] | None, renderer: str) -> str:
    text = f"OpenGL {version[0]}.{version[1]}" if version is not None else tr("no OpenGL version")
    return f"{text}, {renderer}" if renderer else text


def probe_command() -> list[str]:
    """Return the command that runs the OpenGL probe."""
    return [sys.executable, "-P", "-m", "omphys_gui.view3d.glprobe"]


Runner = Callable[..., Any]
"""Runs a command (``subprocess.run``'s signature); tests replace it."""


def check_graphics(
    *,
    timeout: float = PROBE_TIMEOUT_S,
    runner: Runner | None = None,
    environ: Mapping[str, str] | None = None,
) -> GraphicsCheck:
    """Check, in a separate process, whether OpenGL can draw the 3D view.

    Parameters
    ----------
    timeout : float, optional
        Seconds after which the probe is given up (the view then stays off).
    runner : callable, optional
        ``subprocess.run`` by default.
    environ : mapping, optional
        The environment read for ``OMPHYS_GUI_3D``; ``os.environ`` by default.
    """
    env = os.environ if environ is None else environ
    choice = env.get(ENVIRONMENT_VARIABLE, "").strip().lower()
    if choice in {"off", "0", "no", "false"}:
        return GraphicsCheck(
            ok=False, reason=tr("turned off by {0}={1}").format(ENVIRONMENT_VARIABLE, choice)
        )
    if choice in {"on", "1", "yes", "true"}:
        return GraphicsCheck(
            ok=True, reason=tr("not checked ({0}={1})").format(ENVIRONMENT_VARIABLE, choice)
        )
    run = subprocess.run if runner is None else runner
    start = time.monotonic()
    try:
        done = run(
            probe_command(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0)),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return GraphicsCheck(
            ok=False, reason=tr("the OpenGL test took longer than {0:g} s").format(timeout)
        )
    except OSError as error:
        return GraphicsCheck(
            ok=False, reason=tr("cannot start the OpenGL test: {0}").format(error)
        )
    seconds = time.monotonic() - start
    return judge(done.returncode, done.stdout or "", done.stderr or "", seconds)


_LOCK = threading.Lock()
_STARTED: Future[GraphicsCheck] | None = None


def start_graphics_check() -> Future[GraphicsCheck]:
    """Start :func:`check_graphics` in a thread, once per process; later calls share it."""
    global _STARTED
    with _LOCK:
        if _STARTED is None:
            future: Future[GraphicsCheck] = Future()

            def work() -> None:
                try:
                    future.set_result(check_graphics())
                except Exception as error:  # noqa: BLE001 (the view stays off, with the reason)
                    future.set_result(GraphicsCheck(ok=False, reason=str(error)))

            threading.Thread(target=work, name="omphys-graphics", daemon=True).start()
            _STARTED = future
        return _STARTED

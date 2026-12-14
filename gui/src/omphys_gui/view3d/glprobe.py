"""Report this machine's OpenGL as VTK sees it, in a process of its own.

``python -m omphys_gui.view3d.glprobe`` opens a hidden 64 x 64 VTK window, draws it once and
prints one JSON line: ``{"supports": bool, "capabilities": "OpenGL vendor string: ..."}``.
:func:`omphys_gui.model.graphics.check_graphics` runs it before the GUI draws: where OpenGL is
too old VTK may end the process, and then only this one ends. Run by hand, it says what the
GUI would find (``--text``: the vendor, renderer and version lines only).
"""

from __future__ import annotations

import json
import sys


def report() -> dict[str, object]:
    """Open a hidden VTK window and return what it says about OpenGL."""
    from vtkmodules.vtkCommonCore import vtkOutputWindow

    output = vtkOutputWindow.GetInstance()
    if hasattr(output, "SetDisplayModeToAlwaysStdErr"):  # no message box on Windows
        output.SetDisplayModeToAlwaysStdErr()
    import vtkmodules.vtkRenderingOpenGL2  # noqa: F401 (registers the OpenGL window)
    from vtkmodules.vtkRenderingCore import vtkRenderer, vtkRenderWindow

    window = vtkRenderWindow()
    window.SetOffScreenRendering(True)
    window.SetSize(64, 64)
    window.AddRenderer(vtkRenderer())
    supports = bool(window.SupportsOpenGL())
    window.Render()
    lines = [
        line
        for line in str(window.ReportCapabilities()).splitlines()
        if line.startswith("OpenGL ") and "extensions" not in line
    ]
    window.Finalize()
    return {"supports": supports, "capabilities": "\n".join(lines)}


def main(argv: list[str] | None = None) -> int:
    """Print the report (JSON, or text with ``--text``)."""
    arguments = sys.argv[1:] if argv is None else argv
    found = report()
    if "--text" in arguments:
        print(found["capabilities"] or "OpenGL not reported")
        print(f"VTK supports OpenGL here: {found['supports']}")
    else:
        print(json.dumps(found))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Write what is made from the Omphys icon: the ``.ico`` and the FreeCAD add-on's copy.

The drawing is ``gui/src/omphys_gui/icons/omphys.svg``; at 16 pixels its lines are too thin, so
``omphys-16.svg`` beside it has the same drawing with thicker ones. From them:

- ``gui/src/omphys_gui/icons/omphys.ico``: 16, 24, 32, 48, 64, 128 and 256 pixels, for the
  windows of the GUI, the shortcut and the installer of Windows, and the documentation;
- ``integrations/freecad_workbench/omphys_freecad/icons/omphys.svg``: the same file, because
  the add-on is installed without the GUI.

Usage (from the repository root), after a change in the drawing::

    uv run python scripts/make_icons.py

``scripts/tests/test_make_icons.py`` fails when the files do not match the drawing. Qt (a
dependency of the GUI) draws; nothing else is needed.
"""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT / "gui" / "src" / "omphys_gui" / "icons"
DRAWING = ICONS / "omphys.svg"
SMALL_DRAWING = ICONS / "omphys-16.svg"
ICO = ICONS / "omphys.ico"
ADDON_COPY = ROOT / "integrations/freecad_workbench/omphys_freecad/icons/omphys.svg"

SIZES = (16, 24, 32, 48, 64, 128, 256)
"""Pixels of the images in the ``.ico``."""


def render(size: int) -> QImage:
    """Return the icon drawn at ``size`` pixels, on a transparent background."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    QSvgRenderer(str(SMALL_DRAWING if size == 16 else DRAWING)).render(painter)
    painter.end()
    return image


def png(image: QImage) -> bytes:
    """Return ``image`` as a PNG file."""
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    # Qt for Python takes text here at run time and refuses the bytes its type stubs ask for.
    image.save(buffer, "PNG")  # type: ignore[call-overload]
    return bytes(buffer.data().data())


def ico(images: dict[int, bytes]) -> bytes:
    """Return an ``.ico`` with the PNG ``images``, by size in pixels (at most 256)."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries, data = b"", b""
    for size, content in sorted(images.items()):
        side = size % 256  # 0 stands for 256
        entries += struct.pack(
            "<BBBBHHII", side, side, 0, 0, 1, 32, len(content), offset + len(data)
        )
        data += content
    return header + entries + data


def main() -> None:
    """Write the ``.ico`` and the add-on's copy of the drawing."""
    ICO.write_bytes(ico({size: png(render(size)) for size in SIZES}))
    ADDON_COPY.parent.mkdir(exist_ok=True)
    ADDON_COPY.write_bytes(DRAWING.read_bytes())
    for path in (ICO, ADDON_COPY):
        print(f"{path.relative_to(ROOT)}: {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()

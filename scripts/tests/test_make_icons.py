"""The files made from the Omphys icon match its drawing (scripts/make_icons.py)."""

import struct
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
ICONS = ROOT / "gui/src/omphys_gui/icons"
ADDON = ROOT / "integrations/freecad_workbench"


def test_the_ico_has_every_size_as_png() -> None:
    data = (ICONS / "omphys.ico").read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind) == (0, 1)
    sizes = []
    end = 6 + 16 * count
    for index in range(count):
        width, height, *_, length, offset = struct.unpack_from("<BBBBHHII", data, 6 + 16 * index)
        assert offset == end
        end += length
        image = data[offset:end]
        assert image.startswith(b"\x89PNG\r\n\x1a\n")
        side = struct.unpack_from(">II", image, 16)
        assert side == (width or 256, height or 256)
        sizes.append(side[0])
    assert end == len(data)
    assert sizes == [16, 24, 32, 48, 64, 128, 256]


def test_the_add_on_has_the_same_drawing_and_shows_it() -> None:
    copy = ADDON / "omphys_freecad/icons/omphys.svg"
    assert copy.read_bytes() == (ICONS / "omphys.svg").read_bytes(), (
        "run: uv run python scripts/make_icons.py"
    )
    tag = "{https://wiki.freecad.org/Package_Metadata}"
    package = ET.parse(ROOT / "package.xml").getroot()
    # The icon of the package is relative to the repository, that of the workbench to its folder.
    assert (ROOT / (package.findtext(f"{tag}icon") or "?")).samefile(copy)
    workbench = package.find(f"{tag}content/{tag}workbench")
    assert workbench is not None
    folder = ROOT / (workbench.findtext(f"{tag}subdirectory") or "?")
    assert (folder / (workbench.findtext(f"{tag}icon") or "?")).samefile(copy)


def test_the_package_of_the_gui_leaves_no_icon_out() -> None:
    """Hatchling takes every file of the package folder that Git does not ignore.

    So there is no ``exclude``, ``only-include`` or the like, and the one hook only adds files:
    ``test_gui_package.py`` looks for every icon in the wheel and the sdist.
    """
    build = tomllib.loads((ROOT / "gui/pyproject.toml").read_text(encoding="utf-8"))
    assert build["tool"]["hatch"]["build"] == {
        "targets": {"wheel": {"packages": ["src/omphys_gui"]}},
        "hooks": {"custom": {"path": "hatch_build.py"}},
    }


@pytest.mark.parametrize("name", ["omphys.svg", "omphys-16.svg"])
def test_the_drawings_are_svg_without_anything_from_outside(name: str) -> None:
    text = (ICONS / name).read_text(encoding="utf-8")
    assert ET.fromstring(text).tag == "{http://www.w3.org/2000/svg}svg"
    assert "href" not in text

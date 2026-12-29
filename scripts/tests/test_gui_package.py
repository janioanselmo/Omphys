"""The packages of the GUI carry its icons, the examples and their pictures (needs uv)."""

import re
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent.parent
INSIDE = "omphys_gui/examples/"


def _folders(file: Path) -> list[str]:
    text = file.read_text(encoding="utf-8")
    return re.findall(r'"([a-z]+/[a-z_]+)",', text[text.index("\nEXAMPLES = ") :])


OFFERED = _folders(_ROOT / "gui" / "src" / "omphys_gui" / "model" / "examples.py")
EXAMPLES = {
    f"{folder.partition('/')[2]}.yaml": (_ROOT / "examples" / folder / "model.yaml").read_bytes()
    for folder in OFFERED
}
PACKAGE = _ROOT / "gui" / "src" / "omphys_gui"
DRAWINGS = {
    f"omphys_gui/{file.relative_to(PACKAGE).as_posix()}": file.read_bytes()
    for folder in ("icons", "gallery")
    for file in (PACKAGE / folder).rglob("*")
    if file.is_file()
}
"""The icons and the pictures of the examples."""


def test_the_build_takes_the_examples_that_the_page_offers() -> None:
    assert OFFERED and _folders(_ROOT / "gui" / "hatch_build.py") == OFFERED


def test_the_sdist_and_the_wheels_have_the_icons_and_the_examples(tmp_path: Path) -> None:
    assert DRAWINGS
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on the PATH")
    for name, options in (("wheel", ["--wheel"]), ("sdist", [])):  # the second: wheel from sdist
        out = tmp_path / name
        command = [uv, "build", str(_ROOT / "gui"), "--no-sources", "--out-dir", str(out)]
        done = subprocess.run(
            [*command, *options], cwd=_ROOT, capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stderr
        [wheel] = out.glob("*.whl")
        with zipfile.ZipFile(wheel) as archive:
            names = [n for n in archive.namelist() if n.startswith(INSIDE)]
            assert {n.removeprefix(INSIDE): archive.read(n) for n in names} == EXAMPLES
            assert len(names) == len(EXAMPLES)
            assert {n: archive.read(n) for n in DRAWINGS} == DRAWINGS  # KeyError: one is missing
    [sdist] = (tmp_path / "sdist").glob("*.tar.gz")
    with tarfile.open(sdist) as archive:
        names = archive.getnames()
    assert set(DRAWINGS) <= {n.partition("/src/")[2] for n in names}
    inside = [n.partition(f"/src/{INSIDE}")[2] for n in names]
    assert set(filter(None, inside)) == set(EXAMPLES)

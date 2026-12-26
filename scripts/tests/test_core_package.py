"""The packages of the core carry the material library, however they are built (needs uv)."""

import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent.parent
LIBRARY = _ROOT / "data" / "materials"
MATERIALS = {
    path.relative_to(LIBRARY).as_posix(): path.read_bytes()
    for path in LIBRARY.rglob("*.yaml")
    if not path.name.startswith("_")
}
INSIDE = "omphys/data/materials/"


def _build(source: Path, out: Path, *options: str) -> None:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv is not on the PATH")
    command = [uv, "build", str(source), "--no-sources", "--out-dir", str(out), *options]
    done = subprocess.run(command, cwd=_ROOT, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr


def _in_wheel(folder: Path) -> dict[str, bytes]:
    [wheel] = folder.glob("*.whl")
    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names))
        return {
            name.removeprefix(INSIDE): archive.read(name)
            for name in names
            if name.startswith(INSIDE)
        }


def test_the_wheel_built_from_the_repository_has_the_library(tmp_path: Path) -> None:
    _build(_ROOT / "core", tmp_path, "--wheel")
    assert _in_wheel(tmp_path) == MATERIALS


def test_the_sdist_and_its_wheel_have_the_library(tmp_path: Path) -> None:
    """``uv build`` makes the wheel from the source distribution, as conda-forge does."""
    _build(_ROOT / "core", tmp_path)
    [sdist] = tmp_path.glob("*.tar.gz")
    with tarfile.open(sdist) as archive:
        names = [name.partition("/")[2] for name in archive.getnames()]
    assert "hatch_build.py" in names
    prefix = f"src/{INSIDE}"
    assert {n.removeprefix(prefix) for n in names if n.startswith(prefix)} == set(MATERIALS)
    assert _in_wheel(tmp_path) == MATERIALS

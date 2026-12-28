"""The script that looks for the files of the user inside an engine, run by a real shell.

A folder stands for the root of the distribution. The script is for Linux: elsewhere only the
copy that ``Install-Omphys.ps1`` has of it is compared.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "gui/src/omphys_gui/update/engine_files.sh"
linux = pytest.mark.skipif(sys.platform != "linux", reason="runs the script")

BUILT = 1_600_000_000
"""When the engine was made; what is newer was made by the user."""


def test_the_installer_of_the_engine_has_the_same_script() -> None:
    text = (ROOT / "installer/windows/Install-Omphys.ps1").read_text(encoding="utf-8")
    found = re.search(r"^\$script:LookInside = @'\n(.*?)^'@$", text, re.DOTALL | re.MULTILINE)
    assert found is not None
    assert found[1] == SCRIPT.read_text(encoding="utf-8"), (
        "copy gui/src/omphys_gui/update/engine_files.sh to $script:LookInside"
    )


def _write(path: Path, text: str = "x", when: int = BUILT + 1000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (when, when))


@pytest.fixture
def engine(tmp_path: Path) -> Path:
    """An engine as it is installed, with nothing of the user."""
    root = tmp_path / "root"
    before = BUILT - 1000
    _write(root / "etc/wsl-distribution.conf", "[oobe]\ndefaultName = Omphys\n", before)
    _write(root / "etc/skel/.bashrc", "skel", before)
    _write(root / "home/omphys/.bashrc", "skel")
    _write(root / "root/.bashrc", "of Debian", before)
    _write(root / "opt/omphys/bin/omphys", "", before)
    (root / "opt/omphys/bin/omphys").chmod(0o755)
    _write(root / "usr/share/omphys/version", "1.4.0\n", BUILT)
    _write(root / "usr/share/omphys/licences.md", "", BUILT)
    _write(root / "usr/local/bin/omphys", "", before)
    # What it makes while it works, and the system.
    for name in ("home/omphys/.cache/fenics/a.c", "opt/omphys/lib/__pycache__/a.pyc"):
        _write(root / name)
    for name in ("etc/hosts", "tmp/x", "var/log/x", "init", ".dockerenv"):
        _write(root / name)
    (root / "proc").mkdir()
    return root


def _run(root: Path, action: str, target: Path | str = "") -> dict[str, list[str]]:
    text = f"root='{root}'\naction={action}\ntarget='{target}'\n{SCRIPT.read_text()}"
    done = subprocess.run(["sh", "-s"], input=text, capture_output=True, text=True, check=False)
    said: dict[str, list[str]] = {}
    for line in done.stdout.splitlines():
        key, _, value = line.partition("=")
        said.setdefault(key, []).append(value.replace(str(root), ""))
    return said


@linux
def test_it_knows_our_engine(engine: Path) -> None:
    assert _run(engine, "about") == {"ours": ["1"], "version": ["1.4.0"], "done": ["1"]}
    (engine / "opt/omphys/bin/omphys").unlink()
    assert "ours" not in _run(engine, "about")


@linux
def test_an_engine_as_installed_has_nothing_of_the_user(engine: Path) -> None:
    assert _run(engine, "files") == {
        "files": ["0"],
        "bytes": ["0"],
        "errors": ["0"],
        "done": ["1"],
    }


@linux
def test_it_finds_and_copies_the_files_of_the_user(engine: Path, tmp_path: Path) -> None:
    old = BUILT - 5000  # copied there with its date
    mine = {
        "home/ana/Meus casos/ação 'um' $x.yaml": old,
        "home/ana/.config/app.ini": old,
        "home/omphys/.profile": old,
        "root/.bashrc": BUILT + 1,
        "root/results/a.csv": old,
        "dados/b": old,
        "opt/mine/c": old,
        "opt/omphys/share/changed.yaml": BUILT + 1,
        "usr/local/bin/tool": BUILT + 1,
        "work/d": old,
    }
    for name, when in mine.items():
        _write(engine / name, name, when)
    (engine / "home/ana/link").symlink_to("/etc/passwd")
    found = _run(engine, "files")
    assert (found["files"], found["errors"]) == ([str(len(mine))], ["0"])
    assert sorted(found["file"]) == sorted(f"/{name}" for name in mine)

    target = tmp_path / "Documentos" / "from-1.4.0"
    target.mkdir(parents=True)
    copied = _run(engine, "copy", target)
    assert (copied["files"], copied["errors"], copied["done"]) == (found["files"], ["0"], ["1"])
    assert copied["bytes"] == [str(sum(len(name.encode()) for name in mine))]
    files = {str(p.relative_to(target)) for p in target.rglob("*") if p.is_file()}
    assert files == set(mine)
    for name, when in mine.items():
        assert (target / name).read_text(encoding="utf-8") == name
        assert (target / name).stat().st_mtime == when


@linux
def test_a_name_already_there_is_not_written_over(engine: Path, tmp_path: Path) -> None:
    """``A.txt`` and ``a.txt`` are one file on Windows: the second gets another name."""
    _write(engine / "work/a.txt", "small")
    _write(tmp_path / "copies/work/a.txt", "capital")
    assert _run(engine, "copy", tmp_path / "copies")["errors"] == ["0"]
    assert (tmp_path / "copies/work/a.txt").read_text() == "capital"
    assert (tmp_path / "copies/work/a.txt~2").read_text() == "small"


@linux
def test_a_copy_that_fails_is_told(engine: Path, tmp_path: Path) -> None:
    _write(engine / "work/a.txt")
    _write(tmp_path / "copies/work", "a file where the folder should be")
    said = _run(engine, "copy", tmp_path / "copies")
    assert (said["errors"], said["error"]) == (["1"], ["/work/a.txt"])
    # The drive of Windows is not mounted: nothing is written inside the distribution instead.
    said = _run(engine, "copy", tmp_path / "none")
    assert "done" not in said
    assert not (tmp_path / "none").exists()


@linux
def test_without_the_mark_of_the_engine_it_does_not_say_that_all_is_well(engine: Path) -> None:
    (engine / "usr/share/omphys/licences.md").unlink()
    assert _run(engine, "files")["errors"] != ["0"]


@linux
def test_it_tells_what_is_running(engine: Path) -> None:
    for number, program, line in ((9000001, "/init", "init"), (9000002, "/bin/python", "run\0x")):
        folder = engine / "proc" / str(number)
        _write(folder / "status", "Name:\tx\nPPid:\t1\n")
        _write(folder / "cmdline", line)
        (folder / "exe").symlink_to(program)
    assert _run(engine, "busy") == {"busy": ["run x"], "done": ["1"]}

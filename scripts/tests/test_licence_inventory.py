"""Tests of the licence inventory of the engine image and the installers (ADR 0030, ADR 0050)."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

_ROOT = Path(__file__).resolve().parent.parent.parent
_SPEC = importlib.util.spec_from_file_location(
    "omphys_licence_inventory", _ROOT / "docker/licence_inventory.py"
)
assert _SPEC is not None and _SPEC.loader is not None
inventory = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = inventory
_SPEC.loader.exec_module(inventory)


def _conda(prefix: Path, name: str, version: str, licence: str) -> None:
    folder = prefix / "conda-meta"
    folder.mkdir(parents=True, exist_ok=True)
    record = {"name": name, "version": version, "build": "0", "license": licence, "url": "u"}
    (folder / f"{name}-{version}-0.json").write_text(json.dumps(record), encoding="utf-8")


def _wheel(folder: Path, name: str, version: str, licence: str) -> None:
    folder.mkdir(exist_ok=True)
    with zipfile.ZipFile(folder / f"{name}-{version}-py3-none-any.whl", "w") as wheel:
        wheel.writestr(
            f"{name}-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n{licence}\n\nName: no\n",
        )


def _run(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
    monkeypatch.setattr(sys, "argv", ["licence_inventory.py", "--version", "1.1.0", *arguments])
    inventory.main()


def test_installer_names_every_gmsh_and_every_wheel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A wheel conda also provides is not installed by pip, but the installer carries it."""
    _conda(tmp_path / "env", "gmsh", "4.15.2", "GPL-2.0-or-later")
    _conda(tmp_path / "env", "python-gmsh", "4.15.2", "GPL-2.0-or-later")
    wheels = tmp_path / "wheels"
    _wheel(wheels, "gmsh", "4.15.1", "Classifier: License :: OSI Approved :: GPLv2+")
    _wheel(wheels, "coolprop", "8.1.0", "License: MIT")
    _run(monkeypatch, "--prefix", str(tmp_path / "env"), "--installer", "linux-64",
         "--wheels", str(wheels))  # fmt: skip
    text = capsys.readouterr().out
    source = "https://gmsh.info/src/gmsh-{}-source.tgz"
    assert f"| gmsh | 4.15.2 | conda | GPL-2.0-or-later | {source.format('4.15.2')} |" in text
    assert f"| python-gmsh | 4.15.2 | conda | GPL-2.0-or-later | {source.format('4.15.2')}" in text
    assert f"| gmsh | 4.15.1 | PyPI | GPLv2+ | {source.format('4.15.1')} |" in text
    assert "## Python packages bundled as wheels (2," in text
    assert "| coolprop | 8.1.0 | MIT |" in text


def test_an_inventory_without_gmsh_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _conda(tmp_path, "python", "3.12.0", "PSF-2.0")
    with pytest.raises(SystemExit):
        _run(monkeypatch, "--prefix", str(tmp_path), "--installer", "linux-64")
    assert "no Gmsh" in capsys.readouterr().err


def test_the_lock_and_the_export_hold_the_optional_tools() -> None:
    """SALib and Gmsh come from the conda lock, CoolProp from ``uv.lock`` (see environment.yml)."""
    lock = yaml.safe_load((_ROOT / "conda-lock.yml").read_text(encoding="utf-8"))
    names = {package["name"] for package in lock["package"]}
    assert {"salib", "scipy", "gmsh", "python-gmsh", "numpy"} <= names
    export = (_ROOT / "docker/export-requirements.sh").read_text(encoding="utf-8")
    assert "--extra fluids" in export
    left_out = set(re.findall(r"--no-emit-package ([\w-]+)", export))
    assert left_out == {"numpy", "gmsh", "vtk"}


def _exported(folder: Path, *options: str) -> set[str]:
    """The packages that ``docker/export-requirements.sh`` writes, by name."""
    sh, uv = shutil.which("sh"), shutil.which("uv")
    if sh is None or uv is None:
        pytest.skip("needs sh and uv")
    script = "docker/export-requirements.sh"
    out = folder / "requirements.txt"
    # The folders of both first: sh once did not find uv in a full run on Windows (24/12/2026).
    first = [str(Path(tool).parent) for tool in (uv, sh)]
    env = {**os.environ, "PATH": os.pathsep.join([*first, os.environ["PATH"]])}
    subprocess.run([sh, script, *options, out.as_posix()], cwd=_ROOT, env=env, check=True)
    return set(re.findall(r"^([\w.-]+)==", out.read_text(encoding="utf-8"), re.MULTILINE))


def test_the_installer_holds_the_gui_and_the_engine_image_does_not(tmp_path: Path) -> None:
    """Decided on 24/12/2026: the image (and the WSL distribution made from it) has no desktop."""
    installer, image = _exported(tmp_path), _exported(tmp_path, "--no-gui")
    qt = {"pyside6-essentials", "shiboken6", "pyvistaqt", "qtpy"}
    assert qt <= installer
    assert not qt & image
    assert {"coolprop", "pint", "pydantic", "pyyaml", "ruamel-yaml", "typer"} <= image < installer
    # The Windows installer has no engine: all but Python comes from uv.lock (ADR 0036).
    assert _exported(tmp_path, "--all-from-pypi") == installer | {"numpy", "gmsh", "vtk"}
    # What only the GUI asks PyPI for, but the engine uses, comes from the conda lock.
    lock = yaml.safe_load((_ROOT / "conda-lock.yml").read_text(encoding="utf-8"))
    assert {"pyvista", "vtk-base", "matplotlib-base"} <= {p["name"] for p in lock["package"]}

    dockerfile = (_ROOT / "docker/Dockerfile").read_text(encoding="utf-8")
    image_workflow = (_ROOT / ".github/workflows/image.yml").read_text(encoding="utf-8")
    installer_workflow = (_ROOT / ".github/workflows/installer.yml").read_text(encoding="utf-8")
    call = r"(?m)^[^#\n]*sh docker/export-requirements\.sh (\S+)"
    assert re.findall(call, dockerfile) == re.findall(call, image_workflow) == ["--no-gui"]
    assert re.findall(call, installer_workflow) == ["dist/requirements.txt"]
    assert "rm -f /tmp/wheels/omphys_gui-*.whl" in dockerfile

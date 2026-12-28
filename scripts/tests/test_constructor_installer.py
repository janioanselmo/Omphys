"""Tests of the constructor input of the installers (installer/constructor, ADR 0030, ADR 0036)."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

_ROOT = Path(__file__).resolve().parent.parent.parent
_SPEC = importlib.util.spec_from_file_location(
    "omphys_make_construct", _ROOT / "installer/constructor/make_construct.py"
)
assert _SPEC is not None and _SPEC.loader is not None
make_construct = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = make_construct
_SPEC.loader.exec_module(make_construct)


def _package(name: str, platform: str = "linux-64", **extra: Any) -> dict[str, Any]:
    return {
        "name": name,
        "version": "1.0",
        "manager": "conda",
        "platform": platform,
        "url": f"https://conda.anaconda.org/conda-forge/{platform}/{name}-1.0-0.conda",
        "hash": {"md5": "0" * 32, "sha256": "1" * 64},
        "category": "main",
        "optional": False,
        **extra,
    }


def _lock(*packages: dict[str, Any], platforms: tuple[str, ...] = ("linux-64",)) -> Any:
    return {"version": 1, "metadata": {"platforms": list(platforms)}, "package": list(packages)}


def test_explicit_list_of_the_platform() -> None:
    lock = _lock(_package("gmsh"), _package("python"), _package("other", platform="osx-arm64"))
    lines = make_construct.explicit_lines(lock, "linux-64")
    assert lines[0] == "@EXPLICIT"
    assert lines[1:] == [
        f"https://conda.anaconda.org/conda-forge/linux-64/{name}-1.0-0.conda#{'0' * 32}"
        for name in ("gmsh", "python")
    ]


@pytest.mark.parametrize(
    ("lock", "message"),
    [
        ({"version": 2}, "version"),
        (_lock(_package("gmsh"), platforms=("osx-arm64",)), "covers"),
        (_lock(_package("pint", manager="pip")), "conda only"),
        (_lock(_package("gmsh", hash={})), "MD5"),
        (_lock(), "no conda package"),
    ],
)
def test_explicit_list_refuses_what_it_cannot_install(lock: Any, message: str) -> None:
    with pytest.raises(make_construct.InstallerError, match=message):
        make_construct.explicit_lines(lock, "linux-64")


@pytest.mark.parametrize("platform", sorted(make_construct.PLATFORMS))
def test_the_repository_lock_gives_an_explicit_list(platform: str) -> None:
    lock = yaml.safe_load(make_construct.lock_file(platform).read_text(encoding="utf-8"))
    lines = make_construct.explicit_lines(lock, platform)
    assert all(f"/{platform}/" in line or "/noarch/" in line for line in lines[1:])
    if platform == make_construct.WINDOWS:  # Python alone: no engine, and the rest are wheels
        assert any("/python-3.12." in line for line in lines)
        assert not any("dolfinx" in line or "/gmsh-" in line for line in lines)
        return
    assert len(lines) > 100
    assert any("/fenics-dolfinx-" in line for line in lines)
    assert any("/gmsh-" in line for line in lines)


def test_construct_yaml() -> None:
    data = make_construct.construct("1.2.3", ["b.whl", "a.whl"])
    assert data["name"] == "Omphys"
    assert data["installer_type"] == "sh"
    assert data["environment_file"] == make_construct.EXPLICIT_FILE
    assert data["license_file"] == make_construct.LICENCE_FILE
    assert data["default_prefix"] == "$HOME/omphys-1.2.3"
    assert data["post_install"] == "post_install.sh"
    assert data["extra_files"][:2] == [
        {"wheels/a.whl": "share/omphys/wheels/a.whl"},
        {"wheels/b.whl": "share/omphys/wheels/b.whl"},
    ]
    assert {"licences.md": "share/omphys/licences.md"} in data["extra_files"]
    assert make_construct.installer_file("1.2.3") == "Omphys-1.2.3-Linux-x86_64.sh"
    assert make_construct.installer_file("1.2.3", "osx-arm64") == "Omphys-1.2.3-MacOSX-arm64.sh"


def test_the_engine_is_the_same_version_on_every_platform() -> None:
    lock = yaml.safe_load((_ROOT / "conda-lock.yml").read_text(encoding="utf-8"))
    engine = {"fenics-dolfinx", "petsc", "petsc4py", "slepc", "mpich", "hdf5", "h5py", "gmsh"}
    versions: dict[str, set[str]] = {name: set() for name in engine | {"dolfinx_mpc", "python"}}
    for package in lock["package"]:
        if package["name"] in versions:
            versions[package["name"]].add(package["version"])
    assert all(len(found) == 1 for found in versions.values()), versions


def test_prepare_writes_the_build_folder(tmp_path: Path) -> None:
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    for name in ("omphys-1.2.3-py3-none-any.whl", "pint-0.25-py3-none-any.whl"):
        (wheels / name).write_bytes(b"wheel")
    inventory = tmp_path / "licences.md"
    inventory.write_text("# Licence inventory\n\n| gmsh | GPL-2.0-or-later |\n", encoding="utf-8")
    lock = tmp_path / "conda-lock.yml"
    lock.write_text(yaml.safe_dump(_lock(_package("gmsh"))), encoding="utf-8")
    output = tmp_path / "build"

    target = make_construct.prepare(
        "1.2.3", sorted(wheels.glob("*.whl")), inventory, output, lock=lock
    )

    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    for entry in data["extra_files"]:
        (source,) = entry
        assert (output / source).is_file()
    for key in ("environment_file", "license_file", "post_install"):
        assert (output / data[key]).is_file()
    licence = (output / data["license_file"]).read_text(encoding="utf-8")
    assert licence.startswith("BSD 3-Clause License")
    assert "| gmsh | GPL-2.0-or-later |" in licence
    explicit = (output / data["environment_file"]).read_text(encoding="utf-8")
    assert explicit.splitlines()[0] == "@EXPLICIT"


def test_the_windows_installer_is_the_gui_for_one_user(tmp_path: Path) -> None:
    """ADR 0036 PR 14: an .exe with a Start menu entry, and no change to other Pythons."""
    wheel = tmp_path / "omphys_gui-1.2.3-py3-none-any.whl"
    core = tmp_path / "omphys-1.2.3-py3-none-any.whl"
    for path in (wheel, core):
        path.write_bytes(b"wheel")
    inventory = tmp_path / "licences.md"
    inventory.write_text("| gmsh | GPL-2.0-or-later |\n", encoding="utf-8")
    output = tmp_path / "build"
    target = make_construct.prepare("1.2.3", [core, wheel], inventory, output, platform="win-64")

    data = yaml.safe_load(target.read_text(encoding="utf-8"))
    assert data["installer_type"] == "exe"
    assert data["default_prefix"] == r"%LOCALAPPDATA%\Programs\omphys-gui-1.2.3"
    for key in ("check_path_spaces", "register_python", "register_envs", "initialize_conda"):
        assert data[key] is False
    placed = {}
    for entry in data["extra_files"]:
        ((source, place),) = entry.items()
        assert (output / source).is_file()
        placed[place] = output / source
    assert {"share/licenses/qt/LGPL-3.0.txt", "share/omphys/post_install.py"} <= placed.keys()
    engine_script = placed["share/omphys/Install-Omphys.ps1"].read_bytes()
    assert engine_script == (_ROOT / "installer/windows/Install-Omphys.ps1").read_bytes()
    shortcut = json.loads(placed["Menu/omphys-gui.json"].read_text(encoding="utf-8"))
    # The same for every version (ADR 0074), and not in the folder that 1.3.0 to 1.4.0 share.
    assert shortcut["menu_name"] == "Omphys GUI"
    (item,) = shortcut["menu_items"]
    assert item["name"] == "Omphys"
    # The icon, of the shortcut and of the .exe files, and the identity the program gives itself.
    assert item["icon"] == "{{ MENU_DIR }}/omphys.ico"
    icon = (_ROOT / "gui/src/omphys_gui/icons/omphys.ico").read_bytes()
    assert placed["Menu/omphys.ico"].read_bytes() == icon
    assert (output / data["icon_image"]).read_bytes() == icon
    program = (_ROOT / "gui/src/omphys_gui/qt/icon.py").read_text(encoding="utf-8")
    identity = item["platforms"]["win"]["app_user_model_id"]
    assert f'APP_USER_MODEL_ID = "{identity}"' in program
    assert item["platforms"]["win"]["desktop"] is True
    assert item["command"][-2:] == ["-m", "omphys_gui"]
    keeper = placed["share/omphys/shortcuts_windows.py"].read_text(encoding="utf-8")
    assert f'NAME = "{item["name"]}"\nFOLDER = "{shortcut["menu_name"]}"\n' in keeper
    for name in (
        data["post_install"],
        data["pre_uninstall"],
        data["license_file"],
    ):  # Windows line ends
        text = (output / name).read_bytes()
        assert text.count(b"\n") == text.count(b"\r\n") > 0
    assert (
        make_construct.installer_file("1.2.3", "win-64") == "Omphys-GUI-1.2.3-Windows-x86_64.exe"
    )


def test_prepare_needs_an_omphys_wheel(tmp_path: Path) -> None:
    wheel = tmp_path / "pint-0.25-py3-none-any.whl"
    wheel.write_bytes(b"wheel")
    with pytest.raises(make_construct.InstallerError, match="omphys"):
        make_construct.prepare("1.2.3", [wheel], tmp_path / "x.md", tmp_path / "build")


def test_the_licence_page_is_ascii() -> None:
    text = make_construct.licence_text("Café ≥ 3 — ok", "| \u03b1 | GPL |\n")
    text.encode("ascii")
    assert "Cafe >= 3 -- ok" in text
    assert "| ? | GPL |" in text

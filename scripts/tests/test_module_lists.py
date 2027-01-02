"""The hand-written lists of modules in the workflows and scripts follow ``modules/``.

A new module that one of them misses fails far from its cause: an import error while the
whole tree is collected in an environment that does not hold it.
"""

import re
import tomllib
from collections import Counter
from pathlib import Path

import pytest
import yaml

from omphys.domain.physics import PhysicsInterface
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog

ROOT = Path(__file__).resolve().parents[2]
PRIVATE = "Private :: Do Not Upload"

MODULES = {p.parent.name: tomllib.loads(p.read_text(encoding="utf-8"))["project"]
           for p in sorted((ROOT / "modules").glob("*/pyproject.toml"))}  # fmt: skip


@pytest.mark.parametrize(
    "file",
    [
        ".github/workflows/ci.yml",
        ".github/workflows/docs-commands.yml",
        ".github/workflows/freecad.yml",
        ".github/workflows/lock-refresh.yml",
        "scripts/setup-wsl.sh",
    ],
)
def test_editable_installs_hold_every_module(file: str) -> None:
    text = (ROOT / file).read_text(encoding="utf-8")
    installed = set(re.findall(r'-e "?(?:\.|\$ROOT)/modules/(\w+)', text))
    assert installed == set(MODULES)


def test_the_physics_with_a_default_degree_other_than_1() -> None:
    """No other physics leaves degree 1 by the rule of the lowest degree, or a preferred one."""
    catalog = EntryPointPhysicsCatalog()
    interfaces = {name: catalog.get(name) for name in catalog.names()}
    degrees = {
        n: p.default_degree for n, p in interfaces.items() if isinstance(p, PhysicsInterface)
    }
    assert len(degrees) >= 8
    assert {n: d for n, d in degrees.items() if d != 1} == {
        "laminar_flow": 2,
        "cavity_modes": 2,
        "electromagnetic_waves": 2,
        "solid_mechanics": 2,
        "solid_mechanics_plane_stress": 2,
    }


def test_image_leaves_out_exactly_the_unreleased_modules() -> None:
    text = (ROOT / ".github/workflows/image.yml").read_text(encoding="utf-8")
    found = re.search(r"^ +NOT_IN_IMAGE: (.*)$", text, re.MULTILINE)
    assert found is not None
    unreleased = {
        f"modules/{name}" for name, p in MODULES.items() if PRIVATE in p.get("classifiers", [])
    }
    assert set(found.group(1).strip('"').split()) == unreleased


def _files(paths: str) -> set[Path]:
    """Test files that pytest collects from the folders and patterns of a part."""
    found: set[Path] = set()
    for path in paths.split():
        matches = list(ROOT.glob(path))
        assert matches, f"{path} matches nothing"
        for match in matches:
            found.update(match.rglob("test_*.py") if match.is_dir() else [match])
    return found


@pytest.mark.parametrize(("file", "job"), [("ci.yml", "integration"), ("image.yml", "tests")])
def test_every_integration_test_runs_in_one_part(file: str, job: str) -> None:
    text = (ROOT / ".github/workflows" / file).read_text(encoding="utf-8")
    settings = yaml.safe_load(text)["jobs"][job]
    parts = {p["part"]: p for p in settings["strategy"]["matrix"]["include"]}
    elsewhere = settings["env"]["ELSEWHERE"]
    everything = "core/tests modules/*/tests integrations/freecad_workbench/tests"
    assert [name for name, p in parts.items() if not p["folders"]] == ["rest"]

    left_out = f"{elsewhere} {parts['rest'].get('without', '')}"
    runs = {"rest": _files(everything) - _files(left_out)}
    for name, part in parts.items():
        if part["folders"]:
            runs[name] = _files(part["folders"]) - _files(part.get("without", ""))
    times = Counter(path for files in runs.values() for path in files)
    assert {str(path.relative_to(ROOT)): n for path, n in times.items() if n != 1} == {}
    assert set(times) == _files(everything)
    assert all(runs.values())


def test_the_image_runs_the_same_parts() -> None:
    parts = [
        yaml.safe_load((ROOT / ".github/workflows" / file).read_text(encoding="utf-8"))["jobs"][
            job
        ]["strategy"]["matrix"]
        for file, job in (("ci.yml", "integration"), ("image.yml", "tests"))
    ]
    assert parts[0] == parts[1]

"""The hand-written lists of modules in the workflows and scripts follow ``modules/``.

A new module that one of them misses fails far from its cause: an import error while the
whole tree is collected in an environment that does not hold it.
"""

import re
import tomllib
from pathlib import Path

import pytest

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
        ".github/workflows/freecad.yml",
        ".github/workflows/lock-refresh.yml",
        "scripts/setup-wsl.sh",
    ],
)
def test_editable_installs_hold_every_module(file: str) -> None:
    text = (ROOT / file).read_text(encoding="utf-8")
    installed = set(re.findall(r'-e "?(?:\.|\$ROOT)/modules/(\w+)', text))
    assert installed == set(MODULES)


def test_only_the_flow_has_a_default_degree_other_than_1() -> None:
    """The rule of the lowest degree offered must not move any other physics off P1."""
    catalog = EntryPointPhysicsCatalog()
    interfaces = {name: catalog.get(name) for name in catalog.names()}
    degrees = {
        n: p.default_degree for n, p in interfaces.items() if isinstance(p, PhysicsInterface)
    }
    assert len(degrees) >= 8
    assert {n: d for n, d in degrees.items() if d != 1} == {"laminar_flow": 2}


def test_image_leaves_out_exactly_the_unreleased_modules() -> None:
    text = (ROOT / ".github/workflows/image.yml").read_text(encoding="utf-8")
    found = re.search(r"^ +NOT_IN_IMAGE: (.*)$", text, re.MULTILINE)
    assert found is not None
    unreleased = {
        f"modules/{name}" for name, p in MODULES.items() if PRIVATE in p.get("classifiers", [])
    }
    assert set(found.group(1).split()) == unreleased

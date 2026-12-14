"""Tests of the conda-forge recipes: one per released package, in step with its pyproject.toml."""

import importlib.util
import re
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

_ROOT = Path(__file__).resolve().parent.parent.parent
_SPEC = importlib.util.spec_from_file_location(
    "omphys_conda_forge_tool", _ROOT / "packaging/conda-forge/update_sha.py"
)
assert _SPEC is not None and _SPEC.loader is not None
update_sha = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = update_sha
_SPEC.loader.exec_module(update_sha)

release = update_sha._release_tool()
PACKAGES = release.packages()


def _recipe(name: str) -> dict[str, Any]:
    data = yaml.safe_load(update_sha.recipe_path(name).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


CONDA_NAMES = {"pyside6-essentials": "pyside6", "gmsh": "python-gmsh"}
"""PyPI names whose conda-forge package has another name (the GUI's Qt and Gmsh)."""


def _conda_spec(requirement: str) -> str:
    """``pyyaml>=6`` (PEP 508) as conda writes it: ``pyyaml >=6``."""
    match = re.fullmatch(r"([A-Za-z0-9_.-]+)\s*(.*)", requirement)
    assert match is not None
    name = match[1].lower()
    return f"{CONDA_NAMES.get(name, name)} {match[2]}".strip()


def test_one_recipe_per_released_package() -> None:
    folders = {p.name for p in update_sha.HERE.iterdir() if (p / "recipe.yaml").is_file()}
    assert folders == {package.name for package in PACKAGES}


@pytest.mark.parametrize("package", PACKAGES, ids=lambda p: p.name)
def test_recipe_matches_the_package(package: Any) -> None:
    recipe = _recipe(package.name)
    context = recipe["context"]
    assert recipe["schema_version"] == 1
    assert context["name"] == package.name
    assert context["version"] == package.version
    assert package.project["requires-python"] == f">={context['python_min']}"
    assert recipe["build"]["noarch"] == "python"
    assert recipe["about"]["license"] == package.project["license"]
    assert recipe["about"]["summary"] == package.project["description"]
    sdist, _ = release.expected_files(package)
    assert recipe["source"]["url"].endswith(sdist.replace(package.version, "${{ version }}"))
    run = recipe["requirements"]["run"]
    for requirement in package.project["dependencies"]:
        assert _conda_spec(requirement.split(";")[0].strip()) in run
    assert "janioanselmo" in recipe["extra"]["recipe-maintainers"]


def test_core_recipe_brings_the_fem_stack_and_the_cli() -> None:
    recipe = _recipe("omphys")
    names = {spec.split()[0] for spec in recipe["requirements"]["run"] if isinstance(spec, str)}
    assert {"fenics-dolfinx", "petsc4py", "mpi4py", "python-gmsh"} <= names
    scripts = PACKAGES[0].project["scripts"]
    entry_points = [f"{name} = {target}" for name, target in scripts.items()]
    assert recipe["build"]["python"]["entry_points"] == entry_points


def test_recipes_are_in_step() -> None:
    assert update_sha.main(["--no-fetch", "--check"]) == 0


def test_sync_rewrites_version_and_internal_pins() -> None:
    text = (
        'context:\n  version: "0.1.0"\n'
        "  run:\n    - omphys >=0.1,<0.2\n    - omphys-heat >=0.1,<0.2\n    - numpy >=2.1\n"
    )
    new = update_sha.sync(text, "0.2.0", ["omphys", "omphys-heat"], ">=0.2,<0.3")
    assert '  version: "0.2.0"' in new
    assert "    - omphys >=0.2,<0.3\n" in new
    assert "    - omphys-heat >=0.2,<0.3\n" in new
    assert "    - numpy >=2.1\n" in new


def test_set_sha256() -> None:
    text = f"source:\n  url: x\n  sha256: {update_sha.PLACEHOLDER}\n"
    digest = "ab" * 32
    assert f"  sha256: {digest}\n" in update_sha.set_sha256(text, digest)
    with pytest.raises(ValueError, match="not a sha256"):
        update_sha.set_sha256(text, "xyz")


def test_core_recipe_brings_dolfinx_mpc_only_on_unix() -> None:
    """dolfinx_mpc has no win-64 build: a __unix variant with it and a __win one without.

    conda-forge, "noarch packages with OS-specific dependencies": the virtual packages pick
    the variant, and ``noarch_platforms`` builds one per OS family.
    """
    recipe = _recipe("omphys")
    selectors = [spec for spec in recipe["requirements"]["run"] if isinstance(spec, dict)]
    assert selectors == [
        {"if": "unix", "then": ["__unix", "dolfinx_mpc >=0.11,<0.12"], "else": ["__win"]}
    ]
    dolfinx = next(
        spec for spec in recipe["requirements"]["run"] if str(spec).startswith("fenics-dolfinx ")
    )
    assert dolfinx.split(" ", 1)[1] == ">=0.11,<0.12"  # the same minor release
    forge = yaml.safe_load(
        (update_sha.recipe_path("omphys").parent / "conda-forge.yml").read_text(encoding="utf-8")
    )
    assert forge["noarch_platforms"] == ["linux_64", "win_64"]
    script = recipe["tests"][1]["script"]
    assert {"if": "unix", "then": 'python -c "import dolfinx_mpc"'} in script

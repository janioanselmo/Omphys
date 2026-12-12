"""Petri dish benchmark: the model builder and the mesh script's parameter reading.

The benchmark's scripts (``benchmarks/validation/petri_electrodes_reference``) are not a
package: they are loaded from their files under private names. Only the committed
``parameters.example.yaml`` is read, whose values are fictitious (the author's values are
private and never in the repository); nothing is meshed or solved.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from omphys.interfaces.api import validate_text

CASE = Path(__file__).parents[3] / "benchmarks" / "validation" / "petri_electrodes_reference"
EXAMPLE = CASE / "parameters.example.yaml"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"petri_{name}", CASE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


build = _load("build_model")
mesh = _load("make_mesh")


def test_template_has_no_numbers_of_the_model() -> None:
    """Every material value, the load, the study and the probes are parameters."""
    template = yaml.safe_load((CASE / "model.template.yaml").read_text(encoding="utf-8"))
    for material in template["materials"].values():
        assert all(str(v).startswith("$") for v in material["properties"].values())
    assert "parameters" not in template
    assert template["physics"]["heat"]["initial"]["temperature"].startswith("$")
    assert all(
        str(v).startswith("$") for v in template["studies"]["dc"]["steps"][0]["span"].values()
    )


def test_example_defines_every_parameter_of_the_template() -> None:
    """The names used in the template are exactly the example's ``parameters``."""
    text = (CASE / "model.template.yaml").read_text(encoding="utf-8")
    body = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    used = set(re.findall(r"\$(\w+)", body))
    example = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
    assert used == set(example["parameters"])


def test_built_model_validates(tmp_path: Path) -> None:
    """The template with the example's values is a complete model (the mesh not needed)."""
    data = build.read_parameters(EXAMPLE)
    text = build.model_text(data["parameters"])
    report = validate_text(text, base_folder=tmp_path)
    assert report.ok, report.problems
    assert report.model is not None
    assert [p.name.value for p in report.model.probes] == ["gap", "above_gap", "far"]


def test_main_writes_the_model(tmp_path: Path) -> None:
    out = tmp_path / "model.local.yaml"
    build.main(["--parameters", str(EXAMPLE), "--output", str(out)])
    assert yaml.safe_load(out.read_text(encoding="utf-8"))["parameters"]["V_dc"] == "5 V"


def test_missing_parameter_file_stops_with_a_hint(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match=r"parameters\.example\.yaml"):
        build.read_parameters(tmp_path / "parameters.local.yaml")
    with pytest.raises(SystemExit, match=r"parameters\.example\.yaml"):
        mesh.read_dimensions(tmp_path / "parameters.local.yaml")


def test_dimensions_in_mm() -> None:
    dims = mesh.read_dimensions(EXAMPLE)
    assert dims.slide == (60.0, 20.0, 1.0)
    assert (dims.r_dish, dims.w_e, dims.t_film, dims.h_liq) == (40.0, 10.0, 0.1, 4.0)
    assert mesh.to_mm("0.05 m") == pytest.approx(50.0)
    assert mesh.to_mm("250 um") == pytest.approx(0.25)
    with pytest.raises(ValueError, match="length"):
        mesh.to_mm("5")

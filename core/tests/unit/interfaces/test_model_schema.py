"""``api.model_schema`` and ``omphys schema``: every example validates against them (ADR 0036)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from omphys.interfaces.api import model_schema
from omphys.interfaces.cli.main import app

EXAMPLES = sorted((Path(__file__).parents[4] / "examples").rglob("model.yaml"))

runner = CliRunner()

# The engine environment (conda, integration jobs) has no jsonschema; the unit job has.
jsonschema = pytest.importorskip("jsonschema")


class _Yaml12Loader(yaml.SafeLoader):
    """PyYAML reads ``1e-8`` as text (YAML 1.1); editors read YAML 1.2, where it is a number."""


_Yaml12Loader.add_implicit_resolver(
    "tag:yaml.org,2002:float",
    re.compile(r"^[-+]?(?:\d+\.?\d*|\.\d+)[eE][-+]?\d+$"),
    list("-+0123456789."),
)


def _load(path: Path) -> Any:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_Yaml12Loader)


@pytest.fixture(scope="module", params=[False, True], ids=["plain", "modules"])
def validator(request: pytest.FixtureRequest) -> jsonschema.Draft202012Validator:
    schema = model_schema(modules=request.param)
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema)


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.parent.name)
def test_every_example_validates_against_the_schema(
    validator: jsonschema.Draft202012Validator, path: Path
) -> None:
    errors = [f"{list(e.absolute_path)}: {e.message}" for e in validator.iter_errors(_load(path))]
    assert errors == []


def test_a_lone_name_is_a_list_of_names_in_the_plain_schema() -> None:
    regions = model_schema()["$defs"]["GeometryDoc"]["properties"]["regions"]
    assert {"type": "string"} in regions["anyOf"]


def test_complete_schema_knows_the_installed_physics() -> None:
    schema = model_schema(modules=True)
    defs: dict[str, Any] = schema["$defs"]  # type: ignore[assignment]
    assert "heat_transfer" in defs["PhysicsDoc"]["properties"]["type"]["enum"]
    assert "BoundaryCondition.heat_transfer.convection" in defs
    source = defs["GeometryDoc"]["properties"]["source"]["anyOf"]
    assert {"$ref": "#/$defs/CadSource"} in source
    assert {"$ref": "#/$defs/PrimitiveSource"} in source


def test_schema_command_with_modules(tmp_path: Path) -> None:
    out = tmp_path / "schema.json"
    result = runner.invoke(app, ["schema", "--modules", "-o", str(out)])
    assert result.exit_code == 0, result.output
    schema = json.loads(out.read_text(encoding="utf-8"))
    assert "BoundaryCondition.heat_transfer.convection" in schema["$defs"]
    plain = json.loads(runner.invoke(app, ["schema"]).stdout)
    assert "BoundaryCondition.heat_transfer.convection" not in plain["$defs"]

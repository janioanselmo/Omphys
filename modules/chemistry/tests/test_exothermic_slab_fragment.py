"""The reactions in ``examples/multiphysics/exothermic_slab`` are what the command writes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from omphys_chemistry.interfaces.cli import app

EXAMPLE = Path(__file__).parents[3] / "examples" / "multiphysics" / "exothermic_slab"


def _written(*more: str) -> Any:
    pytest.importorskip("cantera")
    mechanism = str(EXAMPLE / "mechanism.yml")
    result = CliRunner().invoke(app, [mechanism, "--species", "E", "--species", "P", *more])
    assert result.exit_code == 0, result.output
    return yaml.safe_load(result.stdout)


def test_the_example_has_the_reaction_file_of_its_mechanism() -> None:
    written = _written("--reactions")
    used = yaml.safe_load((EXAMPLE / "reactions.yml").read_text(encoding="utf-8"))
    for data in (written, used):
        del data["mechanism"]["read_with"]  # Cantera's version
    assert written == used


def test_the_example_has_the_sources_of_its_mechanism() -> None:
    written = _written("--heat")["physics"]
    used = yaml.safe_load((EXAMPLE / "model.yaml").read_text(encoding="utf-8"))["physics"]
    assert set(written) == set(used)
    for label, physics in written.items():
        assert used[label]["sources"][0] == physics["sources"][0]

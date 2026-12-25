"""The sources in ``examples/multiphysics/exothermic_slab`` are what the command writes."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from omphys_chemistry.interfaces.cli import app

EXAMPLE = Path(__file__).parents[3] / "examples" / "multiphysics" / "exothermic_slab"


def test_the_example_has_the_sources_of_its_mechanism() -> None:
    pytest.importorskip("cantera")
    result = CliRunner().invoke(
        app, [str(EXAMPLE / "mechanism.yml"), "--species", "E", "--species", "P", "--heat"]
    )
    assert result.exit_code == 0, result.output
    written = yaml.safe_load(result.stdout)["physics"]
    used = yaml.safe_load((EXAMPLE / "model.yaml").read_text(encoding="utf-8"))["physics"]
    assert set(written) == set(used)
    for label, physics in written.items():
        assert used[label]["sources"][0] == physics["sources"][0]

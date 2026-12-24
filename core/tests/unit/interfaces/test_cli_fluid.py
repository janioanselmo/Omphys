"""``omphys fluid`` (ADR 0059)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.interfaces.api import validate
from omphys.interfaces.cli.main import app

runner = CliRunner()

MODEL = """\
schema_version: 1
name: wall
geometry:
  space: 1d
  regions: [gap]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 cm], sides: {left: xmin, right: xmax}}
mesh: {max_size: 1 mm}
materials:
  air: {library: fluids/air, regions: gap}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 300 K}
      - {type: temperature, boundaries: right, temperature: 350 K}
studies:
  steady: {steps: [{type: stationary}]}
"""


def test_a_model_next_to_the_library_folder_uses_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("CoolProp")
    monkeypatch.chdir(tmp_path)
    done = runner.invoke(
        app, ["fluid", "air", "--pressure", "1 atm", "--temperature", "-10 degC", "100 degC"]
    )
    assert done.exit_code == 0, done.output
    assert "library: fluids/air" in done.output
    assert "interpolation error" in done.output
    (tmp_path / "model.yaml").write_text(MODEL, encoding="utf-8")
    report = validate(tmp_path / "model.yaml")
    assert report.ok, [str(p) for p in report.problems]


def test_a_refusal_ends_with_its_message_and_no_file(tmp_path: Path) -> None:
    pytest.importorskip("CoolProp")
    done = runner.invoke(
        app, ["fluid", "Water", "-p", "1 atm", "-t", "300 K", "400 K", "-l", str(tmp_path)]
    )
    assert done.exit_code == 1
    assert "changes phase at 373.124 K" in " ".join(done.output.split())
    assert not list(tmp_path.iterdir())


def test_without_coolprop_the_command_says_what_to_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "CoolProp", None)
    done = runner.invoke(app, ["fluid", "Water", "-p", "1 atm", "-t", "300 K", "310 K"])
    assert done.exit_code == 1
    assert "omphys[fluids]" in done.output
    assert "conda" not in done.output  # it finds no solution next to dolfinx 0.11


def test_the_command_line_does_not_load_coolprop() -> None:
    code = "import sys, omphys.interfaces.cli.main; sys.exit('CoolProp' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0

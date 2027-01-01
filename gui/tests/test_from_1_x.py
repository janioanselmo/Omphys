"""What an installed 1.x does to a later version, in the words of 1.x (ADR 0074, addendum).

In an update the **old** version runs the new one: its script installs the new engine and has it
write the engine file and solve a model, and its record is read by the new interface. What is
here was published and cannot be corrected any more, so do not bring these texts up to date: a
version that fails here cannot be reached with the button from 1.5 to 1.7.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.interfaces.api import validate_text
from omphys.interfaces.cli.main import app
from omphys_gui.update import install_record
from omphys_gui.update.install_record import Phase
from omphys_runner import engine_file

TRIAL = """\
schema_version: 1
name: trial
geometry:
  space: 3d
  regions: [wall]
  boundaries: [hot, cold]
  source: {primitive: box, size: [1 cm, 1 cm, 1 cm], sides: {hot: xmin, cold: xmax}}
mesh: {max_size: 5 mm}
materials:
  steel:
    regions: wall
    properties:
      thermal_conductivity: {value: 15 W/(m*K), reference: made_up}
    references: {made_up: {citation: A round number for a trial of the program}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 100 degC}
      - {type: temperature, boundaries: cold, temperature: 20 degC}
studies:
  steady: {steps: [{type: stationary}]}
"""
"""The model that ``Install-Omphys.ps1`` of 1.5.0 to 1.6.3 gives to the new engine."""

RECORD = """{
  "format": 1,
  "version": "2.0.0",
  "phase": "open",
  "old_version": "1.6.3",
  "old_interface": "C:\\\\Users\\\\ana\\\\AppData\\\\Local\\\\Programs\\\\omphys-gui-1.6.3",
  "old_engine": "Omphys-1.6.3",
  "old_engine_version": "1.6.3",
  "distributions": ["Ubuntu-24.04", "Omphys-1.6.3"],
  "interface": "FOLDER",
  "made_interface": true,
  "installed": true,
  "engine": "Omphys-2.0.0",
  "engine_file": "{}",
  "uninstalling": [],
  "tries": 0,
  "token": "0123456789abcdef"
}
"""


def test_the_new_engine_takes_the_model_of_the_trial() -> None:
    report = validate_text(TRIAL)
    assert report.ok, report.problems


def test_the_new_engine_writes_an_engine_file_as_it_is_asked_to(tmp_path: Path) -> None:
    path = tmp_path / "engine-new.json"
    options = ["--mode", "wsl", "--wsl-distribution", "Omphys-2.0.0"]
    options += ["--omphys", "omphys", "--gmsh", "gmsh", "--output", str(path)]
    done = CliRunner().invoke(app, ["engine-file", "write", *options])
    assert done.exit_code == 0, done.output
    content = json.loads(path.read_text(encoding="utf-8"))
    # What the script, the interface and the FreeCAD add-on of 1.x look at.
    assert set(content) == {
        "schema_version", "mode", "version", "omphys", "gmsh", "wsl_distribution"
    }  # fmt: skip
    assert content["schema_version"] == 1
    assert (content["mode"], content["wsl_distribution"]) == ("wsl", "Omphys-2.0.0")


def test_the_new_interface_reads_the_engine_file_of_an_old_engine(tmp_path: Path) -> None:
    """The one in use when only the interface is new."""
    text = (
        '{"schema_version": 1, "mode": "wsl", "version": "1.6.3", "omphys": "omphys", '
        '"gmsh": "gmsh", "wsl_distribution": "Omphys-1.6.3"}'
    )
    path = tmp_path / "engine.json"
    path.write_text(text, encoding="utf-8")
    engine = engine_file.read(path)
    assert engine is not None and engine.wsl_distribution == "Omphys-1.6.3"


def test_the_new_interface_reads_the_record_and_answers(tmp_path: Path) -> None:
    updates, folder = tmp_path / "updates", tmp_path / "omphys-gui-2.0.0"
    updates.mkdir()
    text = RECORD.replace("FOLDER", folder.as_posix())
    (updates / "update-1.json").write_text(text, encoding="utf-8")
    record = install_record.read(updates)
    assert record is not None
    assert (record.phase, record.old_engine) == (Phase.OPEN, "Omphys-1.6.3")
    assert install_record.say_it_works(updates, folder)
    answer = json.loads((updates / "opened.json").read_text(encoding="utf-8"))
    assert answer == {"token": "0123456789abcdef"}


@pytest.mark.parametrize(
    "phase", ["download", "engine", "interface", "try", "switch", "clean", "undo"]
)
def test_every_phase_of_1_x_is_still_known(tmp_path: Path, phase: str) -> None:
    (tmp_path / "update-1.json").write_text(
        RECORD.replace('"open"', f'"{phase}"'), encoding="utf-8"
    )
    record = install_record.read(tmp_path)
    assert record is not None and record.phase.value == phase

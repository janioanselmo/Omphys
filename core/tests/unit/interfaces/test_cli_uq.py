"""``omphys uq`` up to the engine (ADR 0058)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.application.ports.sensitivity import SensitivityUnavailableError
from omphys.infrastructure.uq.salib_engine import SalibSensitivityEngine
from omphys.interfaces.cli.main import app
from omphys.interfaces.uq import check_study, check_study_text

runner = CliRunner()
ROOT = Path(__file__).parents[4]
GUIDE = ROOT / "docs" / "how-to" / "run-a-sensitivity-study.md"
MODEL = ROOT / "examples" / "thermal" / "wall_sweep" / "model.yaml"


def documented_study() -> str:
    """The study file of the how-to guide."""
    (text,) = re.findall(r"```yaml\n(uq_version:.*?)```", GUIDE.read_text("utf-8"), re.DOTALL)
    return str(text)


def test_the_documented_study_is_valid() -> None:
    check = check_study_text(documented_study(), MODEL.parent)
    assert not check.problems
    assert check.ok
    assert check.model == MODEL
    assert check.runs == 256


def test_a_study_is_checked_against_the_text_of_a_model_being_edited(tmp_path: Path) -> None:
    text = documented_study()
    model = MODEL.read_text("utf-8")
    assert "  h: 50 W/(m^2*K)\n" in model
    edited = model.replace("  h: 50 W/(m^2*K)\n", "  h: 50 K\n")
    check = check_study_text(text, tmp_path, origin="uq.yaml", model_text=edited)
    assert not check.ok
    assert check.runs == 0
    (problem,) = check.problems
    assert (problem.origin, problem.location) == ("uq.yaml", ("parameters", "h"))
    broken = check_study_text(text, tmp_path, origin="uq.yaml", model_text="parameters: [")
    assert broken.problems[0].origin == str(tmp_path / "model.yaml")
    missing = check_study_text(text, tmp_path)
    assert "cannot read file" in missing.problems[0].message


def test_the_check_and_the_command_say_the_same(tmp_path: Path) -> None:
    study = tmp_path / "uq.yaml"
    study.write_text(documented_study().replace("samples: 64", "samples: 60"), encoding="utf-8")
    (tmp_path / "model.yaml").write_bytes(MODEL.read_bytes())
    check = check_study(study)
    assert not check.ok
    result = runner.invoke(app, ["uq", str(study)])
    assert all(str(problem) in result.output for problem in check.problems)
    assert check_study(tmp_path / "none.yaml").problems


def test_a_wrong_study_is_refused(tmp_path: Path) -> None:
    study = tmp_path / "uq.yaml"
    text = documented_study().replace("model: model.yaml", f"model: '{MODEL}'")
    study.write_text(text.replace("samples: 64", "samples: 60"), encoding="utf-8")
    result = runner.invoke(app, ["uq", str(study)])
    assert result.exit_code == 1
    assert "samples must be a power of 2 for sobol, got 60" in result.output
    assert not (tmp_path / "results").exists()


def test_missing_salib_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "SALib.util", None)
    with pytest.raises(SensitivityUnavailableError, match=r'pip install "omphys\[uq\]"'):
        SalibSensitivityEngine().version()


def test_the_command_line_starts_without_salib() -> None:
    code = (
        "import sys, omphys.interfaces.cli.main, omphys.interfaces.api, omphys.interfaces.uq; "
        "print({'SALib', 'scipy.stats', 'pandas'} & set(sys.modules))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert done.stdout.strip() == "set()"

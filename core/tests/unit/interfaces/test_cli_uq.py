"""``omphys uq`` up to the engine (ADR 0058)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.application.ports.sensitivity import SensitivityUnavailableError
from omphys.infrastructure.uq.salib_engine import SalibSensitivityEngine
from omphys.interfaces.cli.main import app

runner = CliRunner()
EXAMPLE = Path(__file__).parents[4] / "examples" / "thermal" / "wall_sweep" / "uq.yaml"


def test_a_wrong_study_is_refused(tmp_path: Path) -> None:
    study = tmp_path / "uq.yaml"
    text = EXAMPLE.read_text(encoding="utf-8").replace(
        "model: model.yaml", f"model: '{EXAMPLE.parent / 'model.yaml'}'"
    )
    study.write_text(text.replace("samples: 64", "samples: 60"), encoding="utf-8")
    result = runner.invoke(app, ["uq", str(study)])
    assert result.exit_code == 1
    assert "samples must be a power of 2 for sobol, got 60" in result.output
    assert not (tmp_path / "results").exists()


def test_missing_salib_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "SALib.util", None)
    with pytest.raises(SensitivityUnavailableError, match=r'pip install "omphys\[uq\]"'):
        SalibSensitivityEngine().version()

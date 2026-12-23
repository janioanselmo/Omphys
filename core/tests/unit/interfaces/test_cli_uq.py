"""``omphys uq`` up to the engine (ADR 0058)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from omphys.application.dto.parameters import resolve_parameters
from omphys.application.dto.uq import read_study_file, to_study
from omphys.application.ports.sensitivity import SensitivityUnavailableError
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.uq.salib_engine import SalibSensitivityEngine
from omphys.interfaces.cli.main import app

runner = CliRunner()
ROOT = Path(__file__).parents[4]
GUIDE = ROOT / "docs" / "how-to" / "run-a-sensitivity-study.md"
MODEL = ROOT / "examples" / "thermal" / "wall_sweep" / "model.yaml"


def documented_study() -> str:
    """The study file of the how-to guide."""
    (text,) = re.findall(r"```yaml\n(uq_version:.*?)```", GUIDE.read_text("utf-8"), re.DOTALL)
    return str(text)


def test_the_documented_study_is_valid() -> None:
    file, problems = read_study_file(YamlDocumentReader().parse(documented_study(), "").data, ROOT)
    assert not problems
    assert file is not None
    model = resolve_parameters(YamlDocumentReader().read(MODEL).data)
    study, problems = to_study(file.document, {p.name: p.value for p in model.declared})
    assert not problems
    assert study is not None
    assert study.size == 256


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

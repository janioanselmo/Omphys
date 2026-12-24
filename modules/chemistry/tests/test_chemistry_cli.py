"""The command without Cantera."""

import sys

import pytest
from typer.testing import CliRunner

from omphys_chemistry.interfaces.cli import app


def test_the_command_says_how_to_install_cantera(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "cantera", None)
    result = CliRunner().invoke(app, ["h2o2.yaml", "-s", "H2"])
    assert result.exit_code == 1
    assert 'pip install "omphys-chemistry[cantera]"' in result.output


def test_bad_fields_are_refused_before_reading() -> None:
    result = CliRunner().invoke(app, ["any.yaml", "-s", "A=t"])
    assert result.exit_code == 1
    assert "'t' cannot be the name of a field" in result.output

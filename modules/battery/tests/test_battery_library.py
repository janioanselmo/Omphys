"""How PyBaMM is loaded, with a package of that name written here: the real one is not needed."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys_battery.domain import CellSettings, Current
from omphys_battery.infrastructure import electrochemistry

SETTINGS = CellSettings("cell", "SPMe", "Chen2020", Current.constant(5.0))

STAND_IN = """\
import os

__version__ = "0"
seen = os.environ.get("PYBAMM_DISABLE_TELEMETRY")
parameter_sets = ["Marquis2019", "Ai2020"]


class telemetry:
    disabled = False

    @classmethod
    def disable(cls):
        cls.disabled = True
"""


@pytest.fixture
def stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "pybamm.py").write_text(STAND_IN)
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in [n for n in sys.modules if n.split(".")[0] == "pybamm"]:
        monkeypatch.delitem(sys.modules, name)
    # so that the module and the variable are put back at the end
    monkeypatch.setitem(sys.modules, "pybamm", None)  # type: ignore[arg-type]
    del sys.modules["pybamm"]


@pytest.mark.parametrize("before", [None, "false", "0"])
def test_usage_data_are_off_before_the_import(
    before: str | None, stand_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(electrochemistry.TELEMETRY, "")
    if before is None:
        monkeypatch.delenv(electrochemistry.TELEMETRY)
    else:
        monkeypatch.setenv(electrochemistry.TELEMETRY, before)
    library = electrochemistry.load_pybamm()
    assert library.seen == "true"
    assert library.telemetry.disabled
    assert os.environ[electrochemistry.TELEMETRY] == "true"


def test_importing_the_module_does_not_load_the_library() -> None:
    import subprocess

    code = (
        "import sys, omphys_battery.domain, omphys_battery.infrastructure.fenicsx\n"
        "sys.exit('pybamm' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_a_missing_library_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(electrochemistry.TELEMETRY, "true")
    monkeypatch.setitem(sys.modules, "pybamm", None)  # type: ignore[arg-type]
    with pytest.raises(SimulationError, match=r'pip install "omphys-battery\[pybamm\]"'):
        electrochemistry.ElectrochemicalCell(SETTINGS)


def test_an_unknown_parameter_set_lists_those_there_are(
    stand_in: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(electrochemistry.TELEMETRY, "true")
    with pytest.raises(SimulationError, match="'Chen2020'; sets: Ai2020, Marquis2019"):
        electrochemistry.ElectrochemicalCell(SETTINGS)

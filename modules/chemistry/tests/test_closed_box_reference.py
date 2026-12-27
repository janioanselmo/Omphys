"""The files behind the closed-box simulation, written again with Cantera (ADR 0064).

``integration/test_closed_box.py`` runs where the FEM engine is, which need not have Cantera.
It reads ``data/liquid_fragment.yaml`` and ``data/liquid_reactions.yml``, what the command
writes for ``data/liquid.yaml``, and ``data/liquid_reactor.json``, the concentrations of
Cantera's reactor. The files ``gas_*`` are the same for ``data/gas.yaml``, whose rates depend on
the pressure and on the bath: there the reactor is at constant pressure. This test makes them again
and compares. To write them after a change, run this file: ``python <this file>``.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from omphys_chemistry.interfaces.cli import app

DATA = Path(__file__).parent / "data"
MECHANISM = DATA / "liquid.yaml"
FRAGMENT = DATA / "liquid_fragment.yaml"
REACTIONS = DATA / "liquid_reactions.yml"
REACTOR = DATA / "liquid_reactor.json"

SPECIES = ("E", "P", "Q")
START = {"E": 40.0, "P": 5.0, "Q": 0.0}  # mol/m^3
TEMPERATURE, END = 350.0, 10.0  # K, s

GAS = DATA / "gas.yaml"
GAS_REACTIONS = DATA / "gas_reactions.yml"
GAS_REACTOR = DATA / "gas_reactor.json"
GAS_OPTIONS = (
    *("--reactions", "--pressure", "1 atm", "--bath", "G=0.9", "--bath", "W=0.1"),
    *("--table-range", "900 K", "1100 K", "--tolerance", "1e-5"),
)
GAS_START = {"A": 1e-6, "B": 2e-7, "D": 0.0}  # mole fractions in the bath
GAS_TEMPERATURE, GAS_END = 1000.0, 0.01  # K, s


def _written(*more: str, mechanism: Path = MECHANISM, species: Iterable[str] = SPECIES) -> str:
    options = [part for name in species for part in ("--species", name)]
    result = CliRunner().invoke(app, [str(mechanism), *options, *more])
    assert result.exit_code == 0, result.output
    return result.stdout


def _fragment() -> str:
    return _written("--temperature", f"{TEMPERATURE:g} K")


def _reactor() -> dict[str, Any]:
    """Concentrations in a closed reactor of constant volume and temperature."""
    import cantera as ct

    gas = ct.Solution(str(MECHANISM))
    total = sum(START.values())
    gas.TDX = TEMPERATURE, total * gas_mean_weight(gas) / 1e3, START
    reactor = ct.IdealGasReactor(gas, energy="off", clone=False)
    network = ct.ReactorNet([reactor])
    network.rtol, network.atol = 1e-13, 1e-22
    network.max_steps = 1_000_000
    network.advance(END)
    found = [1e3 * float(c) for c in gas.concentrations]
    return {
        "source": f"Cantera {ct.__version__}, IdealGasReactor(energy='off'), rtol 1e-13",
        "temperature_K": TEMPERATURE,
        "time_s": END,
        "initial_mol_m3": START,
        "final_mol_m3": dict(zip(gas.species_names, found, strict=True)),
    }


def _gas_file() -> str:
    return _written(*GAS_OPTIONS, mechanism=GAS, species=GAS_START)


def _gas_reactor() -> dict[str, Any]:
    """Concentrations in a closed reactor of constant pressure and temperature."""
    import cantera as ct

    gas = ct.Solution(str(GAS))
    gas.TPX = GAS_TEMPERATURE, ct.one_atm, {"G": 0.9, "W": 0.1, **GAS_START}

    def concentrations() -> dict[str, float]:
        found = dict(zip(gas.species_names, gas.concentrations, strict=True))
        return {name: 1e3 * float(found[name]) for name in GAS_START}

    initial = concentrations()
    reactor = ct.IdealGasConstPressureReactor(gas, energy="off", clone=False)
    network = ct.ReactorNet([reactor])
    network.rtol, network.atol = 1e-12, 1e-24
    network.max_steps = 1_000_000
    network.advance(GAS_END)
    return {
        "source": (
            f"Cantera {ct.__version__}, IdealGasConstPressureReactor(energy='off'), rtol 1e-12"
        ),
        "temperature_K": GAS_TEMPERATURE,
        "pressure_Pa": ct.one_atm,
        "time_s": GAS_END,
        "initial_mol_m3": initial,
        "final_mol_m3": concentrations(),
    }


def gas_mean_weight(gas: Any) -> float:
    """Molar mass of the starting mixture, kg/kmol."""
    gas.X = START
    return float(gas.mean_molecular_weight)


def test_the_fragment_is_the_one_the_command_writes() -> None:
    pytest.importorskip("cantera")
    # The expressions, not the comments: those carry Cantera's version.
    assert yaml.safe_load(_fragment()) == yaml.safe_load(FRAGMENT.read_text(encoding="utf-8"))


def test_the_reaction_file_is_the_one_the_command_writes() -> None:
    pytest.importorskip("cantera")
    written = yaml.safe_load(_written("--reactions"))
    stored = yaml.safe_load(REACTIONS.read_text(encoding="utf-8"))
    for data in (written, stored):
        del data["mechanism"]["read_with"]  # Cantera's version
    assert written == stored


def test_the_reference_is_that_of_the_reactor() -> None:
    pytest.importorskip("cantera")
    stored = json.loads(REACTOR.read_text(encoding="utf-8"))
    again = _reactor()
    assert stored["final_mol_m3"] == pytest.approx(again["final_mol_m3"], rel=1e-9)
    for key in ("temperature_K", "time_s", "initial_mol_m3"):
        assert stored[key] == again[key]


def test_the_files_of_the_gas_are_written_again() -> None:
    pytest.importorskip("cantera")
    written = yaml.safe_load(_gas_file())
    stored = yaml.safe_load(GAS_REACTIONS.read_text(encoding="utf-8"))
    for one, other in zip(written["reactions"], stored["reactions"], strict=True):
        for key in ("temperatures_K", "ln_k"):
            if key in one["rate"]:
                assert one["rate"].pop(key) == pytest.approx(other["rate"].pop(key), abs=2e-8)
        one["rate"].pop("error", None), other["rate"].pop("error", None)
    for data in (written, stored):
        del data["mechanism"]["read_with"]
    assert written == stored

    reactor, again = json.loads(GAS_REACTOR.read_text(encoding="utf-8")), _gas_reactor()
    for key in ("initial_mol_m3", "final_mol_m3"):
        assert reactor[key] == pytest.approx(again[key], rel=1e-8)


if __name__ == "__main__":
    GAS_REACTIONS.write_text(_gas_file(), encoding="utf-8", newline="\n")
    GAS_REACTOR.write_text(
        json.dumps(_gas_reactor(), indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    FRAGMENT.write_text(_fragment(), encoding="utf-8", newline="\n")
    REACTIONS.write_text(_written("--reactions"), encoding="utf-8", newline="\n")
    REACTOR.write_text(json.dumps(_reactor(), indent=2) + "\n", encoding="utf-8", newline="\n")

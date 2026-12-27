"""The reaction file: what is written is what is read, and what is wrong is said where."""

from __future__ import annotations

import copy
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from omphys.domain.physics import SettingsError
from omphys_chemistry.domain import (
    Arrhenius,
    Mechanism,
    MechanismFile,
    NasaPolynomial,
    Reaction,
    Species,
    Variables,
    production_rates,
    reaction_data,
    read_reactions,
)
from omphys_chemistry.infrastructure.cantera_reader import read_mechanism
from omphys_chemistry.infrastructure.fragment import reaction_file
from omphys_chemistry.interfaces.cli import app

DATA = Path(__file__).parent / "data"
LIQUID = (DATA / "liquid_reactions.yml").read_text(encoding="utf-8")

LOW = (3.5, -1.25e-3, 2.5e-6, 0.0, 1e-13, -1020.5, 4.75)
HIGH = (2.75, 1.5e-3, -5e-7, 1e-10, -7e-15, -950.25, 6.5)
TWO_RANGES = NasaPolynomial(LOW, HIGH, 200.0, 1000.0, 3500.0, 1e5)
NITROGEN = MechanismFile(
    Mechanism(
        (
            Species("NO", (("N", 1.0), ("O", 1.0)), TWO_RANGES),  # false, for YAML 1.1
            Species("N2", (("N", 2.0),), TWO_RANGES),
            Species("O2", (("O", 2.0),)),
            Species("AR", (("Ar", 1.0),)),
        ),
        (
            Reaction(
                "2 NO => N2 + O2",
                (("NO", 2.0),),
                (("N2", 1.0), ("O2", 1.0)),
                Arrhenius(1.5e8, -0.5, 1.25e5),
            ),
        ),
    ),
    "made.yaml",
    "gas",
    "ab" * 32,
    "no program",
    ("H + AR => H + AR",),
    ("nasa_gas.yaml",),
)


def test_what_is_written_is_what_is_read() -> None:
    text = reaction_file(NITROGEN, command="the command")
    assert "Written by: the command" in text
    assert "No reaction names AR" in text
    found = read_reactions(yaml.safe_load(text))
    kept = NITROGEN.mechanism.species[:3]
    assert found.mechanism == Mechanism(kept, NITROGEN.mechanism.reactions)
    assert (found.name, found.sha256, found.dropped) == ("made.yaml", "ab" * 32, NITROGEN.dropped)
    assert found.other_files == NITROGEN.other_files
    assert found.record()["reactions"] == ["2 NO => N2 + O2"]


def test_the_rates_are_those_of_the_mechanism(evaluate: Callable[..., complex]) -> None:
    pytest.importorskip("cantera")
    source = read_mechanism(DATA / "liquid.yaml", ["E", "P", "Q"])
    found = read_reactions(yaml.safe_load(reaction_file(source)))
    assert reaction_data(found) == reaction_data(source)
    variables = Variables((("E", "c_e"), ("P", "c_p"), ("Q", "c_q")))
    state = {"c_e": 40.0, "c_p": 15.0, "c_q": 3.0, "temperature": 352.0}
    direct = production_rates(source.mechanism, variables)
    for species, rate in production_rates(found.mechanism, variables).items():
        assert evaluate(rate, state) == pytest.approx(evaluate(direct[species], state), rel=1e-12)


def test_other_units_are_converted() -> None:
    data = yaml.safe_load(LIQUID)
    data["reactions"][0]["rate"]["E"] = "60 kJ/mol"
    data["reactions"][2]["rate"]["A"] = "0.3 L/(mol*s)"
    first, _, third = read_reactions(data).mechanism.reactions
    assert first.rate.activation_energy == pytest.approx(6e4)
    assert third.rate.factor == pytest.approx(3e-4)


def test_unknown_limits_of_the_data_stay_unknown() -> None:
    thermo = read_reactions(yaml.safe_load(LIQUID)).mechanism.species[0].thermo
    assert thermo is not None
    assert (thermo.minimum, thermo.maximum) == (0.0, math.inf)


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        (("schema_version",), 2, "reads the format 1, got 2"),
        (("species", "E", "termo"), {}, "did you mean thermo"),
        (("species", "E", "thermo", "low", 3), "x", "expected a number, got 'x'"),
        (("species", "E", "thermo", "pressure"), "1 K", "a value in Pa is needed"),
        (("species", "E", "thermo", "pressure"), 101325, "expected a value in Pa"),
        (("reactions", 1, "rate", "A"), "1e8 1/s", r"a value in m\^3/\(mol\*s\) is needed"),
        (("reactions", 0, "reversible"), "yes", "expected true or false"),
        (("reactions", 0, "reversible"), False, "'reversible: false' disagree"),
        (("reactions", 2, "reversible"), True, "'reversible: true' disagree"),
        (("reactions",), [], "there is no reaction"),
        (("reactions", 0, "products", "P"), 0, "must be positive"),
    ],
)
def test_what_is_wrong_is_said_where(path: tuple[Any, ...], value: Any, message: str) -> None:
    data = yaml.safe_load(LIQUID)
    place = data
    for key in path[:-1]:
        place = place[key]
    place[path[-1]] = value
    with pytest.raises(SettingsError, match=message) as caught:
        read_reactions(data)
    assert path[: len(caught.value.path)] == caught.value.path
    assert caught.value.path


def test_the_whole_must_make_sense() -> None:
    good = yaml.safe_load(LIQUID)
    unbalanced = copy.deepcopy(good)
    unbalanced["species"]["Q"]["composition"]["C"] = 1
    with pytest.raises(SettingsError, match="does not conserve C"):
        read_reactions(unbalanced)
    idle = copy.deepcopy(good)
    idle["species"]["X"] = {"composition": {"C": 1}}
    with pytest.raises(SettingsError, match="no reaction names X"):
        read_reactions(idle)
    unquoted = copy.deepcopy(good)
    unquoted["species"][False] = {"composition": {"N": 1, "O": 1}}
    with pytest.raises(SettingsError, match=r"write it in quotes, e\.g\. 'NO'"):
        read_reactions(unquoted)
    del good["mechanism"]["sha256"]
    with pytest.raises(SettingsError, match="missing sha256"):
        read_reactions(good)


@pytest.mark.parametrize("more", [["--heat"], ["-t", "350 K"], ["-s", "B=c_other"]])
def test_the_command_leaves_to_the_model_what_is_the_models(more: list[str]) -> None:
    result = CliRunner().invoke(app, ["any.yaml", "-s", "A", "--reactions", *more])
    assert result.exit_code == 1
    assert "--reactions writes only the reactions" in result.output

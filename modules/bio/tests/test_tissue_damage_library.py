"""The Arrhenius pairs of the tissue library against the critical temperatures of their sources.

A pair (A, E_a) has the critical temperature T_crit = E_a / (R ln A), where the
damage rate is 1/s. Pearce's survey (2015, Table 2) prints T_crit next to each
pair, so recomputing it guards the transcription of both numbers: a slip in an
exponent moves T_crit by tens of kelvin. The liver pair is not in that table;
its T_crit is the one the file's comment states.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from omphys.domain.shared import Quantity
from omphys_bio.domain.damage import ArrheniusDamage

LIBRARY = Path(__file__).parents[3] / "data" / "materials" / "bio"


@pytest.mark.parametrize(
    ("tissue", "t_crit"),
    [
        ("skin", 59.4),  # Henriques via Ye and De; Pearce: 59.4 degC with E_a = 6.27e5 J/mol
        ("liver", 64.5),  # Kim et al. 1996 via Chang and Nguyen 2004 (file comment)
        ("muscle", 61.5),  # Gaylor 1989, membrane rupture (Pearce 2015)
        ("blood", 80.0),  # Moussa et al. 1979, erythrocytes (Pearce 2015)
    ],
)
def test_critical_temperature_of_the_library_pairs(tissue: str, t_crit: float) -> None:
    doc = yaml.safe_load((LIBRARY / f"{tissue}.yaml").read_text(encoding="utf-8"))
    props = doc["properties"]
    damage = ArrheniusDamage(
        Quantity.parse(props["damage_frequency_factor"]["value"]),
        Quantity.parse(props["damage_activation_energy"]["value"]),
    )
    critical = damage.activation_temperature / damage.log_frequency_factor  # K
    assert damage.rate(critical) == pytest.approx(1.0)
    assert critical - 273.15 == pytest.approx(t_crit, abs=0.05)
    reference = props["damage_frequency_factor"]["reference"]
    assert props["damage_activation_energy"]["reference"] == reference
    assert reference in doc["references"]


def test_fat_has_no_pair() -> None:
    """No pair measured on adipose tissue was found: none is made up."""
    doc = yaml.safe_load((LIBRARY / "fat.yaml").read_text(encoding="utf-8"))
    assert "damage_frequency_factor" not in doc["properties"]
    assert "damage_activation_energy" not in doc["properties"]

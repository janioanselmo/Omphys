"""The tables that the coupling ``reactions`` declares to the backend (no dolfinx needed)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml

from omphys.infrastructure.fenicsx.coupling import CoupledGroup, CouplingTable
from omphys_chemistry.domain import read_reactions
from omphys_chemistry.infrastructure.fenicsx import REACTIONS_FENICSX

DATA = Path(__file__).parent / "data"


def _tables(file: str, *roles: str) -> list[CouplingTable]:
    content = read_reactions(yaml.safe_load((DATA / file).read_text(encoding="utf-8")))
    setup: Any = SimpleNamespace(data=SimpleNamespace(content=content))
    part: Any = object()
    return REACTIONS_FENICSX.tables(CoupledGroup(dict.fromkeys(roles, part)), setup)


@pytest.mark.parametrize("role", ["heat", "temperature"])
def test_the_tables_are_in_the_field_of_the_bound_temperature(role: str) -> None:
    assert _tables("gas_reactions.yml", "species.A", role) == [
        CouplingTable("rate_constants", role, (900.0, 1100.0))
    ]


def test_no_table_to_follow() -> None:
    assert _tables("gas_reactions.yml", "species.A") == [], "the model gives the temperature"
    assert _tables("liquid_reactions.yml", "species.E", "heat") == [], "Arrhenius only"

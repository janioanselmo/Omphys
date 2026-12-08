"""The heat formulation is importable and published without the FEM engine."""

from __future__ import annotations

from importlib.metadata import entry_points

import pytest

from omphys_heat.infrastructure.fenicsx import HEAT_FENICSX, HeatFenicsxFormulation


def test_published_formulation_is_p1() -> None:
    assert isinstance(HEAT_FENICSX, HeatFenicsxFormulation)
    assert HEAT_FENICSX.degree == 1


def test_degree_must_be_positive() -> None:
    assert HeatFenicsxFormulation(2).degree == 2
    with pytest.raises(ValueError, match="degree must be at least 1"):
        HeatFenicsxFormulation(0)


def test_entry_point_points_to_the_formulation() -> None:
    [ep] = [ep for ep in entry_points(group="omphys.fenicsx") if ep.name == "heat_transfer"]
    assert ep.load() is HEAT_FENICSX

"""Boundary reactions by component and derived fields: the parts that need no FEM engine."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx import BoundaryReaction, DerivedField
from omphys.infrastructure.fenicsx.reaction import component_of


def _space(block: int, shape: tuple[int, ...]) -> SimpleNamespace:
    return SimpleNamespace(dofmap=SimpleNamespace(index_map_bs=block), value_shape=shape)


def test_a_reaction_is_scalar_and_outward_by_default() -> None:
    item = BoundaryReaction("heat_flow", "W")
    assert item.component is None and not item.inward
    force = BoundaryReaction("reaction_force_y", "N", component=1, inward=True)
    assert (force.component, force.inward) == (1, True)
    assert DerivedField("von_mises_stress", "Pa", None).unit == "Pa"


def test_component_of_scalar_and_vector_fields() -> None:
    assert component_of(_space(1, ()), None) == (1, 0)
    assert component_of(_space(3, (3,)), 2) == (3, 2)
    with pytest.raises(SimulationError, match="reported by component"):
        component_of(_space(2, (2,)), None)
    with pytest.raises(SimulationError, match="for a scalar field"):
        component_of(_space(1, ()), 0)
    with pytest.raises(SimulationError, match="does not exist"):
        component_of(_space(2, (2,)), 2)

"""The near-null space is asked for only with multigrid (no dolfinx needed)."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.domain.study import LinearSolver, SolverSettings
from omphys.infrastructure.fenicsx.backend import petsc_options
from omphys.infrastructure.fenicsx.near_nullspace import NearNullspace, near_nullspace


class _WithModes:
    def __init__(self, modes: list[Any] | None) -> None:
        self.modes = modes

    def near_nullspace(self, context: Any, setup: Any, space: Any) -> list[Any] | None:
        return self.modes


def _asked(formulation: Any, solver: LinearSolver) -> NearNullspace | None:
    options = petsc_options(SolverSettings(linear_solver=solver))
    return near_nullspace(formulation, None, None, "space", options)  # type: ignore[arg-type]


def test_multigrid_gets_the_modes_of_the_formulation() -> None:
    found = _asked(_WithModes([abs]), LinearSolver.ITERATIVE)
    assert found is not None
    assert found.space == "space" and found.modes == [abs]


@pytest.mark.parametrize("formulation", [object(), _WithModes(None), _WithModes([])])
def test_nothing_without_modes(formulation: Any) -> None:
    assert _asked(formulation, LinearSolver.ITERATIVE) is None


def test_the_direct_solver_is_left_alone() -> None:
    assert _asked(_WithModes([abs]), LinearSolver.DIRECT) is None

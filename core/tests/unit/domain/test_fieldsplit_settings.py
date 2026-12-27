"""Field-split settings of a monolithic block system and their model checks (ADR 0018)."""

from __future__ import annotations

import pytest

from omphys.domain.model import SolvePlan, _check_fieldsplit
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.domain.study import (
    BlockSolver,
    CouplingSettings,
    CouplingStrategy,
    FieldSplitSettings,
    FieldSplitType,
    LinearSolver,
    SolverSettings,
)


def i(name: str) -> Identifier:
    return Identifier(name)


def test_defaults_are_multiplicative_with_amg_blocks() -> None:
    split = FieldSplitSettings()
    assert split.type is FieldSplitType.MULTIPLICATIVE
    assert split.solver_of("heat") is BlockSolver.AMG
    given = FieldSplitSettings(FieldSplitType.SCHUR, ((i("solid"), BlockSolver.LU),))
    assert given.solver_of("solid") is BlockSolver.LU
    assert given.solver_of(i("heat")) is BlockSolver.AMG
    assert SolverSettings(linear_solver=LinearSolver.FIELDSPLIT).split == FieldSplitSettings()
    assert SolverSettings(LinearSolver.FIELDSPLIT, fieldsplit=given).split is given


def test_a_physics_given_twice_is_refused() -> None:
    blocks = ((i("heat"), BlockSolver.LU), (i("heat"), BlockSolver.GAMG))
    with pytest.raises(InvariantViolationError, match="give physics heat more than once"):
        FieldSplitSettings(blocks=blocks)


@pytest.mark.parametrize("solver", [LinearSolver.DIRECT, LinearSolver.ITERATIVE])
def test_fieldsplit_settings_need_the_fieldsplit_solver(solver: LinearSolver) -> None:
    with pytest.raises(InvariantViolationError, match=f"fieldsplit, not {solver.value}"):
        SolverSettings(solver, fieldsplit=FieldSplitSettings())


def _plan(*groups: tuple[str, ...], strategy: CouplingStrategy) -> SolvePlan:
    return SolvePlan(
        tuple(tuple(i(n) for n in g) for g in groups), (), (), strategy, CouplingSettings()
    )


def test_schur_needs_groups_of_two() -> None:
    plan = _plan(("a", "b", "c"), ("d", "e"), strategy=CouplingStrategy.MONOLITHIC)
    path = ("studies", "s", "steps", 0)
    problems = _check_fieldsplit("step", path, plan, FieldSplitSettings(FieldSplitType.SCHUR))
    assert problems == [
        (
            "step: fieldsplit type schur splits a group of two physics, and a + b + c has 3; "
            "use multiplicative or additive",
            (*path, "solver", "fieldsplit", "type"),
        )
    ]
    assert _check_fieldsplit("step", path, plan, FieldSplitSettings()) == []


def test_the_advice_is_not_a_solver_that_several_fields_refuse() -> None:
    split = FieldSplitSettings()
    plan = _plan(("a", "b"), strategy=CouplingStrategy.SEGREGATED)
    [(message, _)] = _check_fieldsplit("step", (), plan, split)
    assert message.endswith("or use linear_solver: iterative")
    [(message, _)] = _check_fieldsplit("step", (), plan, split, several_fields=True)
    assert message.endswith("or use linear_solver: direct")
    alone = _plan(("a",), strategy=CouplingStrategy.SEGREGATED)
    assert _check_fieldsplit("step", (), alone, split, several_fields=True) == []


def test_only_coupled_physics_get_blocks() -> None:
    plan = _plan(("a", "b"), ("c",), strategy=CouplingStrategy.MONOLITHIC)
    split = FieldSplitSettings(blocks=((i("c"), BlockSolver.LU),))
    ((message, where),) = _check_fieldsplit("step", (), plan, split)
    assert message == (
        "step: fieldsplit block c is not a physics of a coupled group of the step; coupled: a, b"
    )
    assert where == ("solver", "fieldsplit", "blocks", "c")

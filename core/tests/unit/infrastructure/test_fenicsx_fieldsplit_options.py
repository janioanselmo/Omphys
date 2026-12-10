"""PETSc options of the field-split preconditioner (ADR 0018, 2026-12-09), without PETSc."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import BlockSolver, FieldSplitSettings, FieldSplitType
from omphys.infrastructure.fenicsx.fieldsplit import GMRES_RESTART, FieldSplit, block_solver


def _space(bs: int) -> Any:
    return SimpleNamespace(dofmap=SimpleNamespace(index_map_bs=bs))


BASE = {
    "snes_type": "newtonls",
    "snes_rtol": 1e-10,
    "ksp_type": "gmres",
    "pc_type": "gamg",
    "ksp_rtol": 1e-10,
    "ksp_atol": 1e-12,
}


@pytest.mark.parametrize(
    ("chosen", "vector", "expected"),
    [
        (BlockSolver.AMG, False, "hypre"),
        (BlockSolver.AMG, True, "gamg"),
        (BlockSolver.HYPRE, True, "hypre"),
        (BlockSolver.GAMG, False, "gamg"),
        (BlockSolver.LU, True, "lu"),
    ],
)
def test_block_solver_follows_the_field(chosen: BlockSolver, vector: bool, expected: str) -> None:
    assert block_solver(chosen, vector) == expected


def test_multiplicative_options_keep_the_tolerances() -> None:
    split = FieldSplit(FieldSplitSettings(), ["heat", "solid"], [_space(1), _space(3)])
    assert split.solvers == ["hypre", "gamg"]
    assert split.options(BASE) == {
        "snes_type": "newtonls",
        "snes_rtol": 1e-10,
        "ksp_rtol": 1e-10,
        "ksp_atol": 1e-12,
        "ksp_type": "fgmres",
        "ksp_gmres_restart": GMRES_RESTART,
        "pc_type": "fieldsplit",
        "pc_fieldsplit_type": "multiplicative",
    }
    assert split.sub_options() == {
        "fieldsplit_heat_ksp_type": "preonly",
        "fieldsplit_heat_pc_type": "hypre",
        "fieldsplit_heat_pc_hypre_type": "boomeramg",
        "fieldsplit_solid_ksp_type": "preonly",
        "fieldsplit_solid_pc_type": "gamg",
    }
    assert split.describe() == {
        "fieldsplit_type": "multiplicative",
        "blocks": {"heat": "hypre", "solid": "gamg"},
    }


def test_schur_factorises_fully_with_selfp_and_an_inner_solver() -> None:
    settings = FieldSplitSettings(
        FieldSplitType.SCHUR, ((Identifier("electric"), BlockSolver.LU),)
    )
    split = FieldSplit(settings, ["electric", "heat"], [_space(1), _space(1)])
    options = split.options(BASE)
    assert options["pc_fieldsplit_type"] == "schur"
    assert options["pc_fieldsplit_schur_fact_type"] == "full"
    assert options["pc_fieldsplit_schur_precondition"] == "selfp"
    sub = split.sub_options()
    assert sub["fieldsplit_electric_pc_type"] == "lu"
    assert sub["fieldsplit_electric_pc_factor_mat_solver_type"] == "mumps"
    assert sub["fieldsplit_heat_pc_type"] == "hypre"
    assert sub["fieldsplit_electric_inner_ksp_type"] == "preonly"
    assert sub["fieldsplit_electric_inner_pc_type"] == "lu"

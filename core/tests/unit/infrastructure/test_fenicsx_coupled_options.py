"""Linear solver options of a monolithic block system (ADR 0018, item 3)."""

from __future__ import annotations

from omphys.infrastructure.fenicsx.coupled import block_options


def test_cg_becomes_gmres_for_the_non_symmetric_block_jacobian() -> None:
    iterative = {"snes_rtol": 1e-8, "ksp_type": "cg", "pc_type": "gamg", "ksp_rtol": 1e-8}
    assert block_options(iterative) == {**iterative, "ksp_type": "gmres"}
    assert iterative["ksp_type"] == "cg"  # not changed in place


def test_the_direct_solver_is_kept() -> None:
    direct = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    assert block_options(direct) == direct

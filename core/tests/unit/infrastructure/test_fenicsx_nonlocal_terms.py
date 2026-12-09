"""The exact Jacobian of non-local terms without PETSc: options and the low-rank operator."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.infrastructure.fenicsx.nonlocal_terms import (
    DIRECT_KSP_RTOL,
    _LowRankOperator,
    exact_jacobian_options,
)

np = pytest.importorskip("numpy")


def test_the_direct_solver_becomes_gmres_preconditioned_by_lu() -> None:
    linear = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    options = exact_jacobian_options({"snes_rtol": 1e-8, **linear})
    assert options == {
        "snes_rtol": 1e-8,
        "ksp_type": "gmres",
        "pc_type": "lu",
        "pc_factor_mat_solver_type": "mumps",
        "ksp_rtol": DIRECT_KSP_RTOL,
    }
    assert linear["ksp_type"] == "preonly"  # not changed in place


def test_cg_becomes_gmres_with_the_same_tolerances_and_others_stay() -> None:
    iterative = {"ksp_type": "cg", "pc_type": "gamg", "ksp_rtol": 1e-9}
    assert exact_jacobian_options(iterative) == {**iterative, "ksp_type": "gmres"}
    other = {"ksp_type": "bcgs", "pc_type": "ilu"}
    assert exact_jacobian_options(other) == other


class _Vec:
    """The few PETSc ``Vec`` methods the operator uses, on a numpy array."""

    def __init__(self, values: Any) -> None:
        self.a = np.array(values, dtype=float)
        self.destroyed = False

    def dot(self, other: _Vec) -> float:
        return float(self.a @ other.a)

    def maxpy(self, alphas: Any, vecs: list[_Vec]) -> None:
        for alpha, v in zip(alphas, vecs, strict=True):
            self.a += alpha * v.a

    def destroy(self) -> None:
        self.destroyed = True


class _Mat:
    def __init__(self, a: Any) -> None:
        self.a = a

    def mult(self, x: _Vec, y: _Vec) -> None:
        y.a = self.a @ x.a

    def multTranspose(self, x: _Vec, y: _Vec) -> None:  # noqa: N802 - PETSc's name
        y.a = self.a.T @ x.a


def test_the_operator_applies_the_local_matrix_plus_the_low_rank_correction() -> None:
    rng = np.random.default_rng(1)
    n, p = 7, 3
    local = rng.normal(size=(n, n))
    left = rng.normal(size=(p, n))
    right = rng.normal(size=(p, n))
    coupling = rng.normal(size=(p, p))
    operator = _LowRankOperator(_Mat(local))
    vectors = ([_Vec(v) for v in left], coupling, [_Vec(v) for v in right])
    operator.blocks = [vectors]
    full = local + left.T @ coupling @ right
    x = _Vec(rng.normal(size=n))
    y = _Vec(np.zeros(n))
    operator.mult(None, x, y)
    assert np.allclose(y.a, full @ x.a, rtol=1e-13, atol=1e-13)
    operator.multTranspose(None, x, y)
    assert np.allclose(y.a, full.T @ x.a, rtol=1e-13, atol=1e-13)
    operator.destroy(None)
    assert operator.blocks == []
    assert all(v.destroyed for v in (*vectors[0], *vectors[2]))


class _ArrayVec:
    """The PETSc ``Vec`` methods of the factored correction, on a numpy array."""

    def __init__(self, values: Any) -> None:
        self.a = np.array(values, dtype=float)

    def copy(self) -> _ArrayVec:
        return _ArrayVec(self.a)

    def getArray(self, readonly: bool = False) -> Any:  # noqa: N802 - PETSc's name
        del readonly
        return self.a

    def axpy(self, alpha: float, other: _ArrayVec) -> None:
        self.a += alpha * other.a

    def destroy(self) -> None:
        pass


class _RectMat(_Mat):
    def mult(self, x: Any, y: Any) -> None:
        y.a[:] = self.a @ x.a

    def multTranspose(self, x: Any, y: Any) -> None:  # noqa: N802 - PETSc's name
        y.a[:] = self.a.T @ x.a

    def createVecRight(self) -> _ArrayVec:  # noqa: N802 - PETSc's name
        return _ArrayVec(np.zeros(self.a.shape[1]))

    def createVecLeft(self) -> _ArrayVec:  # noqa: N802 - PETSc's name
        return _ArrayVec(np.zeros(self.a.shape[0]))

    def destroy(self) -> None:
        pass


def test_the_factored_correction_leaves_out_the_fixed_rows_and_columns() -> None:
    from omphys.infrastructure.fenicsx.nonlocal_terms import _Factored

    rng = np.random.default_rng(2)
    n, m = 9, 4
    local = rng.normal(size=(n, n))
    left = rng.normal(size=(n, m))
    right = rng.normal(size=(n, m))
    c = rng.normal(size=(m, m))
    free = np.ones(n)
    free[[0, 5]] = 0.0  # two fixed degrees of freedom

    def coupling(values: Any, transpose: bool) -> Any:
        return (c.T if transpose else c) @ values

    operator = _LowRankOperator(_RectMat(local))
    operator.free_mask = free
    operator.factored = [_Factored(_RectMat(left), coupling, _RectMat(right))]
    mask = np.diag(free)
    full = local + mask @ left @ c @ right.T @ mask
    x = _ArrayVec(rng.normal(size=n))
    y = _ArrayVec(np.zeros(n))
    operator.mult(None, x, y)
    assert np.allclose(y.a, full @ x.a, rtol=1e-13, atol=1e-13)
    operator.multTranspose(None, x, y)
    assert np.allclose(y.a, full.T @ x.a, rtol=1e-13, atol=1e-13)
    operator.destroy(None)
    assert operator.factored == []

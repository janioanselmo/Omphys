r"""The scale of a row without a zero-field residual (``coupled.linearised_zero_norms``).

Two fields in one block system, on the unit square with Dirichlet values. With rows affine
in their own fields the norm is that of the residual at the zero of the own field, the other
field as it is. With ``u exp(1 / u)``, which has no value at zero, the residual there is not
finite and the norm is. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")


def _solver(finite: bool) -> tuple[Any, list[Any]]:
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver

    domain = mesh.create_unit_square(MPI.COMM_WORLD, 6, 6)
    space, other = (fem.functionspace(domain, ("Lagrange", 1)) for _ in range(2))
    u, w = fem.Function(space, name="u"), fem.Function(other, name="w")
    u.interpolate(lambda x: 2 + x[0])
    w.interpolate(lambda x: 1 + x[0] * x[1])
    p, q = ufl.TestFunction(space), ufl.TestFunction(other)
    rate = 3 * u * w if finite else u * ufl.exp(1 / u)
    rows = [
        ufl.inner(ufl.grad(u), ufl.grad(p)) * ufl.dx + (rate - 5) * p * ufl.dx,
        ufl.inner(ufl.grad(w), ufl.grad(q)) * ufl.dx - u * q * ufl.dx,
    ]
    left = mesh.locate_entities_boundary(domain, 1, lambda x: x[0] < 1e-12)
    dofs = fem.locate_dofs_topological(space, 1, left)
    bcs = [fem.dirichletbc(fem.Constant(domain, 2.0), dofs, space)]
    solver = NewtonSolver(rows, [u, w], bcs, {"ksp_type": "preonly"}, f"scale_{finite}_")
    return solver, [u, w]


def _norms(solver: Any, unknowns: list[Any], zero: int | None = None) -> list[float]:
    """Norms of the rows with the field ``zero`` at zero; without it, the linearised ones."""
    from dolfinx.fem.petsc import assign

    from omphys.infrastructure.fenicsx.blocks import block_norms
    from omphys.infrastructure.fenicsx.coupled import linearised_zero_norms

    spaces = [u.function_space for u in unknowns]
    sizes = [s.dofmap.index_map.size_local for s in spaces]
    x = solver.problem.x
    saved = [u.x.array.copy() for u in unknowns]
    if zero is not None:
        unknowns[zero].x.array[:] = 0.0
    assign(unknowns, x)
    if zero is None:
        return linearised_zero_norms(solver.problem, x, sizes)
    residual = x.duplicate()
    solver.problem.solver.computeFunction(x, residual)
    norms = block_norms(residual, spaces)
    residual.destroy()
    for u, values in zip(unknowns, saved, strict=True):
        u.x.array[:] = values
    return norms


def test_affine_rows_have_their_residual_at_the_zero_of_their_own_field() -> None:
    solver, unknowns = _solver(finite=True)
    linearised = _norms(solver, unknowns)
    assert linearised[0] == pytest.approx(_norms(solver, unknowns, zero=0)[0], rel=1e-12)
    assert linearised[1] == pytest.approx(_norms(solver, unknowns, zero=1)[1], rel=1e-12)


def test_a_rate_without_a_value_at_zero_has_a_finite_scale() -> None:
    solver, unknowns = _solver(finite=False)
    linearised = _norms(solver, unknowns)
    assert not math.isfinite(_norms(solver, unknowns, zero=0)[0])
    assert all(math.isfinite(value) and value > 0 for value in linearised)

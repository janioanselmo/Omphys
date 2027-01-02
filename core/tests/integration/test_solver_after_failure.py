"""Newton's method works again after a solve that MUMPS broke off (ADR 0029).

PETSc raises some failures of MUMPS as an error in the middle of a solve, which leaves its solver
unusable: the vector it was solving for stays locked, and the preconditioner believes that it is
still at work. What :mod:`~omphys.infrastructure.fenicsx.direct` does avoids the one that was met,
a solve after a singular matrix; here it is taken out, to have such an error for real.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import BlockSolver, FieldSplitSettings, SolverSettings
from omphys.infrastructure.engine import single_threaded
from omphys.infrastructure.fenicsx import direct, nonlinear
from omphys.infrastructure.fenicsx.affine import keep_affine
from omphys.infrastructure.fenicsx.fieldsplit import FieldSplit
from omphys.infrastructure.fenicsx.nonlinear import NewtonFailedError, NewtonSolver

pytest.importorskip("dolfinx")

pytestmark = pytest.mark.integration

DIRECT = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}


def _solver(kind: str) -> tuple[NewtonSolver, Any, list[Any]]:
    """Return ``k (u - lap u) = 1``, one field or two alike, with ``k`` and the unknowns."""
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    domain = mesh.create_unit_square(MPI.COMM_WORLD, 6, 6)
    space = fem.functionspace(domain, ("P", 1))
    k = fem.Function(fem.functionspace(domain, ("DG", 0)))
    unknowns = [fem.Function(space, name=name) for name in ("one", "other")]
    dx = ufl.dx(domain=domain)
    rows = []
    for u in unknowns:
        v = ufl.TestFunction(space)
        rows.append((k * u * v + k * ufl.inner(ufl.grad(u), ufl.grad(v)) - v) * dx)
    options = nonlinear.newton_options(SolverSettings(), DIRECT)
    prefix = f"omphys_test_after_failure_{kind}_"
    if kind != "block":
        newton = NewtonSolver(rows[0], unknowns[0], [], options, prefix)
        if kind == "affine":
            assert keep_affine(newton) is not None
        return newton, k, unknowns[:1]
    split = None
    if kind == "split":  # the new solver needs its blocks, and their options
        labels = [Identifier(u.name) for u in unknowns]
        blocks = tuple((label, BlockSolver.LU) for label in labels)
        split = FieldSplit(FieldSplitSettings(blocks=blocks), labels, [space, space])
        options = split.options(options)
    return NewtonSolver(rows, unknowns, [], options, prefix, preconditioner=split), k, unknowns


def _outcome(newton: NewtonSolver) -> str:
    """Solve from zero; return the error, without the frames it holds, or nothing."""
    for u in nonlinear.parts(newton.u):
        u.x.array[:] = 0.0
    try:
        newton.solve()
    except NewtonFailedError as error:
        return str(error)
    return ""


@pytest.mark.parametrize("continuation", [False, True], ids=["refused", "continued"])
@pytest.mark.parametrize("kind", ["one", "affine", "block", "split"])
def test_it_solves_again(kind: str, continuation: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    from dolfinx.mesh import locate_entities

    before = direct._Retry.__call__

    def forgetful(self: Any, *given: Any) -> None:
        before(self, *given)
        self._failed = False  # so that the next matrix gets the factor that failed

    monkeypatch.setattr(direct._Retry, "__call__", forgetful)
    renew, renewed = nonlinear._renew, []
    monkeypatch.setattr(
        nonlinear, "_renew", lambda problem, *rest: (renewed.append(1), renew(problem, *rest))
    )
    newton, k, unknowns = _solver(kind)
    newton.continuation = continuation
    snes = newton.problem.solver
    domain = k.function_space.mesh
    singular = locate_entities(domain, 2, lambda x: x[0] < 0.51)  # rows of zeros in the matrix
    solvers, vectors = [], []
    with single_threaded():
        k.x.array[:] = 1.0
        assert _outcome(newton) == ""
        for turn in range(3):
            solvers.append(snes.getKSP())
            vectors.append(snes.getFunction()[0])
            k.x.array[:] = 1.0
            k.interpolate(lambda x: 0.0 * x[0], singular)
            assert "Newton's method did not converge (PETSc reason" in _outcome(newton)
            k.x.array[:] = 1.0  # a sound matrix, but MUMPS is as the singular one left it
            said = _outcome(newton)
            assert continuation or "did not converge (PETSc error 76, " in said
            assert len(renewed) > turn
            k.x.array[:] = 2.0 + turn
            assert _outcome(newton) == ""
            for u in unknowns:
                np.testing.assert_allclose(u.x.array, 1 / (2.0 + turn), rtol=1e-10)
    kept = {snes.getKSP().handle, snes.getFunction()[0].handle, newton.problem.b.handle}
    for items in (solvers, vectors):  # a solver holds the vector it solved for
        replaced = [item for item in items if item.handle not in kept]
        for item in replaced:  # nothing but these lists holds them
            assert item.getRefCount() == sum(item.handle == i.handle for i in items)
        for item in replaced:
            item.destroy()

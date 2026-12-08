"""The Newton solver frees its PETSc objects by reference counting, the same way on every process.

dolfinx destroys a problem's SNES, matrices and vectors in ``__del__``, and
those destructions are collective under MPI. Left in a reference cycle, they
would wait for Python's cycle collector, which runs at different moments on
different processes, and the suite hung with ``mpirun -n 2`` (08/12/2026).
"""

from __future__ import annotations

import gc
import weakref

import pytest

pytestmark = pytest.mark.integration

dolfinx = pytest.importorskip("dolfinx")


def test_solver_with_continuation_is_freed_without_the_cycle_collector() -> None:
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.domain.study import SolverSettings
    from omphys.infrastructure.fenicsx.nonlinear import (
        NewtonSolver,
        _PseudoTransient,
        newton_options,
    )

    domain = mesh.create_unit_square(MPI.COMM_WORLD, 4, 4)
    space = fem.functionspace(domain, ("Lagrange", 1))
    u, v = fem.Function(space), ufl.TestFunction(space)
    residual = (1 + u**2) * ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx - v * ufl.dx
    boundary = mesh.locate_entities_boundary(domain, 1, lambda x: x[0] < 1e-12)
    dofs = fem.locate_dofs_topological(space, 1, boundary)
    bc = fem.dirichletbc(fem.Constant(domain, 0.0), dofs, space)
    linear = {"ksp_type": "preonly", "pc_type": "lu"}
    options = newton_options(SolverSettings(), linear)

    collecting = gc.isenabled()
    gc.disable()
    try:
        solver = NewtonSolver(residual, u, [bc], options, "freed_")
        solver._pseudo = _PseudoTransient(solver)  # as after a fallback
        solver.solve()
        problem = weakref.ref(solver.problem)
        pseudo = weakref.ref(solver._pseudo.problem)
        del solver
        assert problem() is None, "the Newton problem is in a reference cycle"
        assert pseudo() is None, "the continuation problem is in a reference cycle"
    finally:
        if collecting:
            gc.enable()

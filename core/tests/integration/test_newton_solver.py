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


def test_exact_jacobian_operator_is_destroyed_by_close() -> None:
    """The ``python`` matrix of the exact Jacobian (ADR 0022 option C) goes at ``close``.

    Measured (09/12/2026, ``mpirun -n 2``): without ``close`` the matrix's
    context (and its vectors) of every solve stayed alive to the end of the
    program, even after ``gc.collect()``.
    """
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.context import LowRankJacobian
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver

    domain = mesh.create_unit_square(MPI.COMM_WORLD, 6, 6)
    space = fem.functionspace(domain, ("Lagrange", 1))
    u, v = fem.Function(space), ufl.TestFunction(space)
    residual = ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx + u**3 * v * ufl.dx - v * ufl.dx
    boundary = mesh.locate_entities_boundary(domain, 1, lambda x: x[0] < 1e-12)
    dofs = fem.locate_dofs_topological(space, 1, boundary)
    bc = fem.dirichletbc(fem.Constant(domain, 0.0), dofs, space)
    mean = fem.form(v * ufl.dx)

    def jacobian() -> LowRankJacobian:  # a zero low-rank part: J is the local Jacobian
        return LowRankJacobian(left=(mean,), coupling=np.zeros((1, 1)), right=(mean,))

    options = {
        "snes_type": "newtonls",
        "snes_linesearch_type": "bt",
        "snes_rtol": 1e-10,
        "snes_atol": 1e-12,
        "snes_max_it": 20,
        "ksp_type": "preonly",
        "pc_type": "lu",
    }
    operators = []
    collecting = gc.isenabled()
    gc.disable()
    try:
        for k in range(6):
            u.x.array[:] = 0.0
            solver = NewtonSolver(residual, u, [bc], options, f"closed_{k}_", jacobians=[jacobian])
            assert solver.solve() >= 1
            operators.append(weakref.ref(solver.problem.exact_jacobian[1]))
            solver.close()
            solver.close()  # twice is harmless
            del solver
            alive = sum(ref() is not None for ref in operators)
            assert MPI.COMM_WORLD.allreduce(alive, op=MPI.MAX) == 0
    finally:
        if collecting:
            gc.enable()


def test_a_failed_backtracking_line_search_suggests_the_full_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``g(u) = u^3 - 3 u + 3 = 0`` from 1.05: ``|g|`` has a local minimum at 1.

    Backtracking stops there, the full steps reach the only real root.
    """
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.application.ports.simulation import SimulationError
    from omphys.domain.study import LineSearch, SolverSettings
    from omphys.infrastructure.fenicsx import nonlinear

    monkeypatch.setattr(nonlinear, "MAX_PSEUDO_STEPS", 1)  # the continuation gives up at once
    domain = mesh.create_unit_interval(MPI.COMM_WORLD, 4)
    space = fem.functionspace(domain, ("Lagrange", 1))
    u, v = fem.Function(space), ufl.TestFunction(space)
    diffusion = 100 * ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx
    residual = diffusion - (u**3 - 3 * u + 3) * v * ufl.dx
    linear = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}

    def solve(settings: SolverSettings, name: str, *, continuation: bool = True) -> int:
        u.x.array[:] = 1.05
        options = nonlinear.newton_options(settings, linear)
        solver = nonlinear.NewtonSolver(residual, u, [], options, f"search_{name}_")
        solver.continuation = continuation
        return solver.solve()

    def failure(settings: SolverSettings, name: str, *, continuation: bool) -> str:
        """Return the message only: ``pytest.raises(...) as caught`` puts the solver in a cycle.

        The exception's traceback holds the solver and the test's frame, whose local
        ``caught`` holds the exception. The cyclic collector then destroys the PETSc objects
        at a different moment on each process, and the suite hung with ``mpirun -n 2``.
        """
        try:
            solve(settings, name, continuation=continuation)
        except SimulationError as error:
            return str(error)
        pytest.fail(f"{name}: the solve did not fail")

    for continuation in (True, False):
        text = failure(SolverSettings(), f"stuck{continuation}", continuation=continuation)
        assert "found no step that lowers" in text
        assert "solver.line_search: basic" in text
    text = failure(SolverSettings(max_iterations=2), "short", continuation=False)
    assert "reason -5" in text
    assert "try solver.line_search: basic" in text
    basic = SolverSettings(max_iterations=2, line_search=LineSearch.BASIC)
    text = failure(basic, "basic_short", continuation=False)
    assert "line_search" not in text  # already used
    assert solve(SolverSettings(line_search=LineSearch.BASIC), "basic") <= 10
    assert np.allclose(u.x.array, -2.10380340273554, rtol=0, atol=1e-8)

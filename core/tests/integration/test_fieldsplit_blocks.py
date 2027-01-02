"""The field-split preconditioner on a block system with a vector field (ADR 0018, 2026-12-09).

A two-way coupled thermoelastic-like system on the unit cube, one block per
field: a displacement ``u`` (P1, three components) loaded by the gradient of a
scalar ``T`` (P1), and ``T`` with a conductivity that grows with ``T`` and a
source in ``div u``. Newton's method with the field split (every type) gives
the solution of the direct solver to the solver tolerance; the displacement's
GAMG gets the six rigid-body modes as near-null space; the linear iterations
per Newton iteration stay bounded when the mesh is refined. Holds under
``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

pytestmark = pytest.mark.integration

dolfinx = pytest.importorskip("dolfinx")


def _system(cells: int) -> tuple[list[Any], list[Any], list[Any], list[Any]]:
    """Residuals, unknowns, conditions and spaces of the coupled system."""
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    domain = mesh.create_unit_cube(MPI.COMM_WORLD, cells, cells, cells)
    vectors = fem.functionspace(domain, ("Lagrange", 1, (3,)))
    scalars = fem.functionspace(domain, ("Lagrange", 1))
    u, t = fem.Function(vectors, name="u"), fem.Function(scalars, name="T")
    v, w = ufl.TestFunction(vectors), ufl.TestFunction(scalars)
    lam, mu = 1.5, 1.0

    def eps(a: Any) -> Any:
        return ufl.sym(ufl.grad(a))

    def sigma(a: Any) -> Any:
        return 2 * mu * eps(a) + lam * ufl.tr(eps(a)) * ufl.Identity(3)

    x = ufl.SpatialCoordinate(domain)
    load = ufl.as_vector((0.0, 0.0, -1.0))
    residual_u = (
        ufl.inner(sigma(u), eps(v)) * ufl.dx
        - 0.5 * t * ufl.div(v) * ufl.dx
        - ufl.inner(load, v) * ufl.dx
    )
    residual_t = (
        (1 + t**2) * ufl.inner(ufl.grad(t), ufl.grad(w)) * ufl.dx
        + 0.3 * ufl.div(u) * w * ufl.dx
        - 10 * ufl.sin(ufl.pi * x[0]) * w * ufl.dx
    )
    clamped = mesh.locate_entities_boundary(domain, 2, lambda p: p[0] < 1e-12)
    ends = mesh.locate_entities_boundary(domain, 2, lambda p: (p[0] < 1e-12) | (p[0] > 1 - 1e-12))
    zero = fem.Constant(domain, (0.0, 0.0, 0.0))
    held = fem.Constant(domain, 0.0)
    bcs = [
        fem.dirichletbc(zero, fem.locate_dofs_topological(vectors, 2, clamped), vectors),
        fem.dirichletbc(held, fem.locate_dofs_topological(scalars, 2, ends), scalars),
    ]
    return [residual_u, residual_t], [u, t], bcs, [vectors, scalars]


def _solve(cells: int, split_type: str | None, blocks: str = "") -> tuple[list[Any], Any, Any]:
    """Solve with the direct solver (``None``) or a field split; return values, solver, split."""
    from omphys.domain.shared import Identifier
    from omphys.domain.study import BlockSolver, FieldSplitSettings, FieldSplitType, SolverSettings
    from omphys.infrastructure.engine import single_threaded
    from omphys.infrastructure.fenicsx.coupled import block_options
    from omphys.infrastructure.fenicsx.fieldsplit import FieldSplit
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    residuals, unknowns, bcs, spaces = _system(cells)
    settings = SolverSettings(relative_tolerance=1e-10)
    direct = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    iterative = {"ksp_type": "cg", "pc_type": "gamg", "ksp_rtol": 1e-10, "ksp_atol": 1e-14}
    split = None
    if split_type is None:
        options = block_options(newton_options(settings, direct))
    else:
        solvers = tuple((Identifier(n), BlockSolver(blocks)) for n in ("u", "T") if blocks)
        chosen = FieldSplitSettings(FieldSplitType(split_type), solvers)
        split = FieldSplit(chosen, ["u", "T"], spaces)
        options = split.options(block_options(newton_options(settings, iterative)))
    prefix = f"fieldsplit_test_{cells}_{split_type}_"
    solver = NewtonSolver(residuals, unknowns, bcs, options, prefix, preconditioner=split)
    with single_threaded():
        solver.solve()
    return unknowns, solver, split


def _difference(a: list[Any], b: list[Any]) -> float:
    """Largest relative difference of the fields, over every process."""
    from mpi4py import MPI

    worst = 0.0
    for p, q in zip(a, b, strict=True):
        local = float(abs(p.x.array - q.x.array).max(initial=0.0))
        scale = float(abs(q.x.array).max(initial=0.0))
        comm = q.function_space.mesh.comm
        worst = max(worst, comm.allreduce(local, MPI.MAX) / comm.allreduce(scale, MPI.MAX))
    return worst


@pytest.mark.parametrize("split_type", ["multiplicative", "additive", "schur"])
def test_fieldsplit_gives_the_direct_solution(split_type: str) -> None:
    direct, _, _ = _solve(6, None)
    split, solver, preconditioner = _solve(6, split_type)
    difference = _difference(split, direct)
    statistics = solver.statistics
    print(
        f"{split_type}: {statistics.iterations} Newton, {statistics.linear_iterations} linear "
        f"iterations; largest relative difference from the direct solve {difference:.2e}"
    )
    assert difference < 1e-7
    assert statistics.linear_iterations > statistics.iterations  # really iterative
    assert preconditioner.describe()["blocks"] == {"u": "gamg", "T": "hypre"}


SMALL = -70  # %, a margin too small for the factors of these blocks


@pytest.fixture
def small_estimate() -> Iterator[Any]:
    """Return what makes MUMPS' estimate too small for the blocks named, of a type of split."""
    from petsc4py import PETSc

    database, given = PETSc.Options(), []

    def small(split_type: str, *names: str) -> None:
        for name in names:
            for step in ("", "ptc_"):  # Newton's method, and the continuation after it
                prefix = f"fieldsplit_test_6_{split_type}_{step}fieldsplit_{name}_"
                database.setValue(f"{prefix}mat_mumps_icntl_14", SMALL)
                given.append(f"{prefix}mat_mumps_icntl_14")

    yield small
    for option in given:
        database.delValue(option)


def _recorded(solve: Any) -> Any:
    """Run ``solve`` as a run of the backend does; return its notes and what it gave."""
    from omphys.application.ports.simulation import SolveResult
    from omphys.infrastructure.fenicsx.direct import direct_solves

    found = []

    def run() -> SolveResult:
        found.append(solve())
        return SolveResult((), (), {})

    return direct_solves(run).info.get("notes", []), found[0]


@pytest.mark.parametrize("split_type", ["multiplicative", "additive", "schur"])
def test_a_block_that_runs_out_of_the_memory_estimated(
    split_type: str, small_estimate: Any
) -> None:
    """Its factorisation is repeated, whichever block it is; the solve takes the same steps."""
    notes, (expected, plain, _) = _recorded(lambda: _solve(6, split_type, "lu"))
    assert not notes
    small_estimate(split_type, "u", "T")
    [note], (found, solver, _) = _recorded(lambda: _solve(6, split_type, "lu"))
    print(f"{split_type}: {note}; difference {_difference(found, expected):.1e}")
    assert "2 factorisation(s)" in note  # the margin found serves the next ones
    assert _difference(found, expected) < 1e-9
    assert solver.statistics.iterations == plain.statistics.iterations
    assert solver.statistics.linear_iterations == plain.statistics.linear_iterations


def test_a_block_that_still_runs_out(small_estimate: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """The error says why, although the block after it would have worked."""
    from omphys.application.ports.simulation import SimulationError
    from omphys.infrastructure.fenicsx import direct

    monkeypatch.setattr(direct, "RETRIES", 0)
    small_estimate("multiplicative", "u")
    message = ""
    try:  # not pytest.raises: it would keep the traceback, and with it PETSc's objects
        _recorded(lambda: _solve(6, "multiplicative", "lu"))
    except SimulationError as error:
        message = str(error)
    assert "times the memory it estimated" in message


def test_the_displacement_block_gets_the_rigid_body_modes() -> None:
    _, solver, _ = _solve(4, "multiplicative")
    pc = solver.problem.solver.getKSP().getPythonContext().preconditioner
    assert pc.getType() == "fieldsplit"
    displacement, temperature = pc.getFieldSplitSubKSP()
    assert displacement.getPC().getType() == "gamg"
    assert temperature.getPC().getType() == "hypre"
    nearnull = displacement.getOperators()[1].getNearNullSpace()
    assert nearnull is not None
    assert len(nearnull.getVecs()) == 6
    assert displacement.getOperators()[1].getBlockSize() == 3


@pytest.mark.parametrize("dim", [2, 3])
def test_the_modes_do_not_depend_on_the_size_of_the_body(dim: int) -> None:
    """A body of 1e-10 m: its rotations are as good as those of one of 1 m."""
    import numpy as np
    from dolfinx import fem, mesh
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.fieldsplit import rigid_body_modes

    square = dim == 2
    domain = (
        mesh.create_unit_square(MPI.COMM_WORLD, 4, 4)
        if square
        else mesh.create_unit_cube(MPI.COMM_WORLD, 3, 3, 3)
    )
    domain.geometry.x[:] *= 1e-10
    space = fem.functionspace(domain, ("Lagrange", 1, (dim,)))
    _, vectors = rigid_body_modes(space)
    assert len(vectors) == (3 if square else 6)
    gram = np.array([[a.dot(b) for b in vectors] for a in vectors])
    assert np.allclose(gram, np.eye(len(vectors)), atol=1e-12)


def test_linear_iterations_stay_bounded_under_refinement() -> None:
    per_newton = []
    for cells in (4, 8, 12):
        _, solver, _ = _solve(cells, "multiplicative")
        statistics = solver.statistics
        per_newton.append(statistics.linear_iterations / statistics.iterations)
    print(f"linear iterations per Newton iteration, 4/8/12 cells a side: {per_newton}")
    assert max(per_newton) <= 2.5 * per_newton[0] + 5

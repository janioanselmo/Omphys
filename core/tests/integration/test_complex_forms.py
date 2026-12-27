r"""Complex problems solved as two real fields (``complex_forms`` and ``symmetric``).

The problem is :math:`-\nabla\cdot(c\,\nabla u) - k u = f` with complex :math:`c` and :math:`k`,
which makes the matrix indefinite. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.complex_forms import ComplexPair, complex_blocks
from omphys.infrastructure.fenicsx.symmetric import SymmetricFactor, without_zeros

pytest.importorskip("dolfinx")

pytestmark = pytest.mark.integration

C, K = ComplexPair(1.5, -0.4), ComplexPair(30.0, -6.0)
LU = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}


def _square(n: int) -> Any:
    from dolfinx import mesh
    from mpi4py import MPI

    return mesh.create_unit_square(MPI.COMM_WORLD, n, n)


def _exact(x: Any, sin: Any, cos: Any, exp: Any) -> tuple[Any, Any]:
    """A solution that is zero nowhere on the boundary in either part."""
    return cos(2 * x[0]) * exp(x[1]), 1 + sin(3 * x[1] + x[0])


def _bilinear(c: Any, k: Any) -> Any:
    import ufl

    def a(u: Any, v: Any) -> Any:
        return c * (ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx) - k * (u * v * ufl.dx)

    return a


def _manufactured(domain: Any, degree: int) -> tuple[Any, list[Any]]:
    """The blocks and the conditions of the manufactured problem."""
    import numpy as np
    import ufl
    from dolfinx import fem, mesh

    space = fem.functionspace(domain, ("Lagrange", degree))
    u = ComplexPair(*_exact(ufl.SpatialCoordinate(domain), ufl.sin, ufl.cos, ufl.exp))
    source = -(C * u.map(lambda part: ufl.div(ufl.grad(part)))) - K * u
    blocks = complex_blocks(space, _bilinear(C, K), lambda v: source * v * ufl.dx)
    fdim = domain.topology.dim - 1
    everywhere = mesh.locate_entities_boundary(domain, fdim, lambda x: np.full(x.shape[1], True))
    bcs = []
    for part, own in enumerate(blocks.spaces):
        value = fem.Function(own)
        value.interpolate(lambda x, i=part: _exact(x, np.sin, np.cos, np.exp)[i])
        dofs = fem.locate_dofs_topological(own, fdim, everywhere)
        bcs.append(fem.dirichletbc(value, dofs))
    return blocks, bcs


def _solve(blocks: Any, bcs: list[Any], *, symmetric: bool = True) -> tuple[list[Any], Any]:
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem, assemble_matrix

    u = [fem.Function(s) for s in blocks.spaces]
    problem = LinearProblem(
        blocks.a,
        blocks.L,
        bcs=bcs,
        u=u,
        petsc_options=LU,
        petsc_options_prefix=f"complex_{symmetric}_",
        kind="mpi",
    )
    if symmetric:
        assemble_matrix(problem.A, problem.a, bcs=bcs)
        problem.A.assemble()
        SymmetricFactor(problem.solver).update(problem.A)
    problem.solve()
    return u, problem


def _norm(form: Any, comm: Any) -> float:
    from dolfinx import fem

    return math.sqrt(comm.allreduce(fem.assemble_scalar(fem.form(form))))


@pytest.mark.parametrize("degree", [1, 2])
def test_the_manufactured_solution(degree: int) -> None:
    """Rates of the L2 error of both parts, with values other than zero on the boundary."""
    import ufl

    errors = []
    for n in (32, 64):
        domain = _square(n)
        u, _ = _solve(*_manufactured(domain, degree))
        exact = _exact(ufl.SpatialCoordinate(domain), ufl.sin, ufl.cos, ufl.exp)
        errors.append(
            [_norm((f - e) ** 2 * ufl.dx, domain.comm) for f, e in zip(u, exact, strict=True)]
        )
    rates = [math.log2(a / b) for a, b in zip(*errors, strict=True)]
    print(degree, errors, rates)
    assert min(rates) > degree + 0.9


@pytest.mark.parametrize("family", ["Lagrange", "N1curl"])
def test_the_blocks_are_those_of_the_complex_matrix(family: str) -> None:
    """Compared with dolfinx's own assembly of the complex form, times a complex vector."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix

    space = fem.functionspace(_square(4), (family, 2))
    x = ufl.SpatialCoordinate(space.mesh)
    weight = ComplexPair(1 + x[0], x[1])  # and its reciprocal, as in an absorbing layer
    turn = ufl.curl if family == "N1curl" else ufl.grad

    def a(u: Any, v: Any) -> Any:
        stiff = (C * weight.reciprocal() * turn(u)).product(ufl.inner, turn(v))
        return stiff * ufl.dx - K * weight * ufl.inner(u, v) * ufl.dx

    def whole(u: Any, v: Any) -> Any:
        w = 1 + x[0] + 1j * x[1]
        c, k = (complex(z.real, z.imag) for z in (C, K))
        return c / w * ufl.inner(turn(u), turn(v)) * ufl.dx - k * w * ufl.inner(u, v) * ufl.dx

    blocks = complex_blocks(space, a, lambda v: None)
    matrix = assemble_matrix(fem.form(blocks.a), kind="mpi")
    matrix.assemble()
    assert matrix.isSymmetric(1e-12)
    if space.mesh.comm.size > 1:
        return
    form = fem.form(whole(ufl.TrialFunction(space), ufl.TestFunction(space)), dtype=np.complex128)
    expected = fem.assemble_matrix(form).to_dense()
    n = expected.shape[0]
    dense = matrix.getValues(range(2 * n), range(2 * n))
    assert dense[:n, :n] - 1j * dense[:n, n:] == pytest.approx(expected, abs=1e-12)
    assert -dense[n:, n:] - 1j * dense[n:, :n] == pytest.approx(expected, abs=1e-12)


def test_the_factorisation_gives_what_lu_gives() -> None:
    import numpy as np

    data = _manufactured(_square(8), 2)
    (u, problem), (reference, _) = _solve(*data), _solve(*data, symmetric=False)
    assert problem.solver.getPC().getType() == "cholesky"
    for f, g in zip(u, reference, strict=True):
        assert np.abs(f.x.array - g.x.array).max() < 1e-11


def test_only_exact_zeros_off_the_diagonal_are_dropped() -> None:
    from mpi4py import MPI
    from petsc4py import PETSc

    matrix = PETSc.Mat().createAIJ([4, 4], nnz=4, comm=MPI.COMM_SELF)
    for i, j, value in ((0, 0, 0.0), (0, 1, 1e-300), (1, 0, 0.0), (1, 1, 2.0), (3, 0, 5.0)):
        matrix.setValue(i, j, value)
    matrix.assemble()
    starts, columns, values = without_zeros(matrix).getValuesCSR()
    assert starts.tolist() == [0, 2, 3, 3, 4]
    assert columns.tolist() == [0, 1, 1, 0]
    assert values.tolist() == [0.0, 1e-300, 2.0, 5.0]


def test_an_iterative_solver_is_refused() -> None:
    from petsc4py import PETSc

    from omphys.application.ports.simulation import SimulationError

    solver = PETSc.KSP().create()
    solver.getPC().setType("gamg")
    with pytest.raises(SimulationError, match="linear_solver: direct"):
        SymmetricFactor(solver)

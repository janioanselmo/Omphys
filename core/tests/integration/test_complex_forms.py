r"""Complex problems solved as two real fields (``complex_forms`` and ``symmetric``).

The problem is :math:`-\nabla\cdot(c\,\nabla u) - k u = f` with complex :math:`c` and :math:`k`,
which makes the matrix indefinite. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.complex_forms import ComplexPair, complex_blocks
from omphys.infrastructure.fenicsx.constraints import FieldTie, TiedFields
from omphys.infrastructure.fenicsx.elimination import BlockElimination
from omphys.infrastructure.fenicsx.fields import FieldForms
from omphys.infrastructure.fenicsx.fields_transient import _LinearSteps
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


def _steps(blocks: Any, bcs: Sequence[Any] = (), **settings: Any) -> _LinearSteps:
    """The solver of a block system; ``settings`` are those of ``FieldForms``."""
    from dolfinx import fem

    mesh = blocks.spaces[0].mesh
    context: Any = SimpleNamespace(mesh=mesh, entity_maps=[], setup=SimpleNamespace(label="wave"))
    forms = FieldForms(
        ("real", "imag"), blocks.spaces, blocks.a, blocks.L, list(bcs), **settings
    )
    return _LinearSteps(context, forms, [fem.Function(s) for s in blocks.spaces], LU, "complex_")


def _solve(blocks: Any, bcs: Sequence[Any] = (), **settings: Any) -> list[Any]:
    steps = _steps(blocks, bcs, **settings)
    try:
        steps.solve(reassemble=True)
    finally:
        steps.close()
    return steps.u


def _same(blocks: Any, bcs: Sequence[Any] = (), **settings: Any) -> None:
    """The two factorisations give the same fields."""
    import numpy as np

    ours, reference = (
        _solve(blocks, bcs, symmetric=symmetric, **settings) for symmetric in (True, False)
    )
    for f, g in zip(ours, reference, strict=True):
        size = max(1e-300, float(np.abs(g.x.array).max(initial=0.0)))
        assert np.abs(f.x.array - g.x.array).max(initial=0.0) < 1e-10 * size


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
        u = _solve(*_manufactured(domain, degree), symmetric=True)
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


@pytest.mark.parametrize("symmetric", [True, False])
def test_the_solver_of_each_kind_of_matrix(symmetric: bool) -> None:
    """A matrix not declared symmetric is factorised as before, itself and not a copy."""
    steps = _steps(*_manufactured(_square(4), 1), symmetric=symmetric)
    steps.solve(reassemble=True)
    matrix = steps.problem.solver.getOperators()[0]
    kind = steps.problem.solver.getPC().getType()
    steps.close()
    assert kind == ("cholesky" if symmetric else "lu")
    assert (matrix.handle == steps.problem.A.handle) is not symmetric


def test_the_factorisation_gives_what_lu_gives() -> None:
    _same(*_manufactured(_square(8), 2))


def test_a_coefficient_that_vanishes_and_comes_back() -> None:
    """The pattern without zeros changes, so the matrix is analysed again."""
    import numpy as np
    import ufl
    from dolfinx import fem

    domain = _square(6)
    loss = fem.Constant(domain, 2.0)
    space = fem.functionspace(domain, ("Lagrange", 2))
    x = ufl.SpatialCoordinate(domain)
    blocks = complex_blocks(
        space, _bilinear(1.0, ComplexPair(-3.0, loss)), lambda v: x[0] * v * ufl.dx
    )
    steps = _steps(blocks, symmetric=True)
    entries, fields = [], []
    for value in (2.0, 0.0, 2.0):
        loss.value = value
        steps.solve(reassemble=True)
        entries.append(steps.problem.solver.getOperators()[0].getInfo()["nz_used"])
        fields.append([f.x.array.copy() for f in steps.u])
        for f, g in zip(steps.u, _solve(blocks), strict=True):
            assert np.abs(f.x.array - g.x.array).max(initial=0.0) < 1e-11
    steps.close()
    assert entries[1] < 0.6 * entries[0]
    assert entries[2] == entries[0]
    comm = domain.comm
    assert comm.allreduce(float(np.abs(fields[0][1]).max(initial=0.0))) > 1e-3
    assert comm.allreduce(float(np.abs(fields[1][1]).max(initial=0.0))) == 0.0


def test_a_matrix_that_is_not_symmetric_is_refused() -> None:
    """One triangle is read, and the residual is that of the whole matrix as assembled."""
    import ufl
    from dolfinx import fem

    space = fem.functionspace(_square(4), ("Lagrange", 1))

    def a(u: Any, v: Any) -> Any:
        return _bilinear(C, -K)(u, v) + 0.01 * u.dx(0) * v * ufl.dx

    blocks = complex_blocks(space, a, lambda v: v * ufl.dx)
    _solve(blocks)  # it has a solution
    steps = _steps(blocks, symmetric=True)
    with pytest.raises(SimulationError, match="physics wave.*does not satisfy the equations"):
        steps.solve(reassemble=True)
    measured = steps._check._matrix
    assert measured.handle == steps.problem.A.handle
    assert not measured.isSymmetric(1e-12)
    steps.close()


def test_a_field_known_up_to_a_constant() -> None:
    """The row that holds the constant keeps the matrix symmetric."""
    import ufl
    from dolfinx import fem

    space = fem.functionspace(_square(6), ("Lagrange", 2))
    x = ufl.SpatialCoordinate(space.mesh)
    blocks = complex_blocks(space, _bilinear(1.0, 0.0), lambda v: ufl.cos(ufl.pi * x[0]) * v * ufl.dx)
    # the imaginary part gets a term of its own: only the real one has a free constant
    u, v = ufl.TrialFunction(blocks.spaces[1]), ufl.TestFunction(blocks.spaces[1])
    blocks.a[1][1] = blocks.a[1][1] - u * v * ufl.dx
    steps = _steps(blocks, symmetric=True, constant=0)
    steps.solve(reassemble=True)
    assert steps.problem.A.isSymmetric(1e-12)
    pinned = space.mesh.comm.allreduce(len(steps._pins.rows))
    steps.close()
    assert pinned == 1
    _same(blocks, constant=0)


def _periodic(spaces: Sequence[Any]) -> BlockElimination:
    """Tie the values on ``x = 1`` to those on ``x = 0``, the same nodes on both."""
    import numpy as np
    from mpi4py import MPI

    def relation(space: Any) -> FieldTie:
        points = space.tabulate_dof_coordinates()
        index_map = space.dofmap.index_map
        own = np.arange(index_map.size_local)
        numbers = index_map.local_to_global(own.astype(np.int32))
        left, right = (own[np.abs(points[own, 0] - x) < 1e-9] for x in (0.0, 1.0))
        pairs = zip(points[left, 1], numbers[left], strict=True)
        sources = dict(
            pair
            for part in MPI.COMM_WORLD.allgather([(round(float(y), 9), int(n)) for y, n in pairs])
            for pair in part
        )
        masters = np.array([sources[round(float(y), 9)] for y in points[right, 1]], np.int64)
        none = np.empty(0, np.int64)
        return FieldTie(
            (right, np.arange(len(right)), masters, np.ones(len(right))),
            (right, none, none, np.empty(0)),
            None,
        )

    return BlockElimination(spaces, TiedFields([relation(s) for s in spaces], {}, []))


def test_periodic_sides() -> None:
    """The reduced matrix ``P^T A P`` is symmetric too."""
    import ufl
    from dolfinx import fem

    space = fem.functionspace(_square(6), ("Lagrange", 2))
    x = ufl.SpatialCoordinate(space.mesh)
    blocks = complex_blocks(
        space, _bilinear(C, K), lambda v: ComplexPair(x[0], x[1]) * v * ufl.dx
    )
    steps = _steps(blocks, symmetric=True, constraint=_periodic(blocks.spaces))
    steps.solve(reassemble=True)
    assert steps._reduced.matrix.isSymmetric(1e-12)
    slaves = space.mesh.comm.allreduce(sum(map(len, steps.forms.constraint.slaves)))
    steps.close()
    assert slaves == 2 * 13
    _same(blocks, constraint=_periodic(blocks.spaces))


@pytest.mark.parametrize("name", ["nonlinear", "mass"])
def test_what_a_symmetric_system_does_not_take(name: str) -> None:
    space: Any = None
    with pytest.raises(SimulationError, match="symmetric block system"):
        FieldForms(("a",), [space], [[None]], [None], symmetric=True, **{name: [None]})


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

    solver = PETSc.KSP().create()
    solver.getPC().setType("gamg")
    with pytest.raises(SimulationError, match="linear_solver: direct"):
        SymmetricFactor(solver)

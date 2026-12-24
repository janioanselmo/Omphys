"""The undetermined pressure constant of an enclosed incompressible body (ADR 0051, PR 6).

A small Taylor-Hood stiffness on the unit square, assembled here: with the normal
displacement prescribed on every side and no compressibility, a constant pressure is a null
vector of ``K``; the mass does not act on the pressure either, so ``K - s M`` is singular
for every shift ``s``. ``fix_free_constant`` must find it, there only, and choose the
constant without a change to the displacement or to the symmetry.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("dolfinx")
pytestmark = pytest.mark.integration


def _stiffness(sides: int, compliance: float) -> tuple[Any, Any]:
    """``K`` with ``u . n = 0`` on the first ``sides`` sides, and the view of ``u``."""
    import basix.ufl
    import numpy as np
    import ufl
    from dolfinx import fem, mesh
    from dolfinx.fem.petsc import assemble_matrix
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.mixed import FieldView

    square = mesh.create_unit_square(MPI.COMM_WORLD, 6, 6)
    cell = square.basix_cell()
    space = fem.functionspace(
        square,
        basix.ufl.mixed_element(
            [
                basix.ufl.element("Lagrange", cell, 2, shape=(2,)),
                basix.ufl.element("Lagrange", cell, 1),
            ]
        ),
    )
    (u, p), (v, q) = ufl.TrialFunctions(space), ufl.TestFunctions(space)
    form = 2 * ufl.inner(ufl.sym(ufl.grad(u)), ufl.sym(ufl.grad(v))) * ufl.dx
    form += (-p * ufl.div(v) - q * ufl.div(u)) * ufl.dx
    form += -fem.Constant(square, compliance) * p * q * ufl.dx
    bcs = []
    zero = fem.Function(space)
    for axis, value in ((0, 0.0), (0, 1.0), (1, 0.0), (1, 1.0))[:sides]:
        facets = mesh.locate_entities_boundary(
            square, 1, lambda x, axis=axis, value=value: np.isclose(x[axis], value)
        )
        part = space.sub(0).sub(axis)
        bcs.append(fem.dirichletbc(zero, fem.locate_dofs_topological(part, 1, facets)))
    matrix = assemble_matrix(fem.form(form), bcs=bcs, diag=1.0)
    matrix.assemble()
    return matrix, FieldView(space, 0, "displacement")


@pytest.mark.parametrize(
    ("sides", "compliance", "undetermined"),
    [(4, 0.0, True), (4, 1e-4, False), (4, 1e-12, False), (3, 0.0, False)],
    ids=["enclosed", "nu-0.4999", "almost", "open"],
)
def test_the_constant_is_fixed_only_where_it_is_undetermined(
    sides: int, compliance: float, undetermined: bool
) -> None:
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx.eigen import fix_free_constant, free_constant

    matrix, view = _stiffness(sides, compliance)
    before = matrix.copy()
    measure = free_constant(matrix, view)
    print(f"{sides} sides, compliance {compliance}: K z against K w {measure}")
    assert (measure < 1e-13) is undetermined
    assert undetermined or measure > 1e-2
    assert fix_free_constant(matrix, view) is undetermined
    assert free_constant(matrix, view) > 1e-2  # nothing is left to fix
    transposed = matrix.transpose(PETSc.Mat())
    transposed.axpy(-1.0, matrix, PETSc.Mat.Structure.DIFFERENT_NONZERO_PATTERN)
    assert transposed.norm() < 1e-12 * matrix.norm()

    # The solution for a force on the displacement still solves the original equations.
    load, solution = matrix.createVecs()
    primary = view.owned(matrix.getLocalSize()[0])
    load.setRandom()
    values = load.getArray()
    values[~primary] = 0.0
    load.setArray(values)
    solver = PETSc.KSP().create(matrix.getComm())
    solver.setOperators(matrix)
    solver.setType(PETSc.KSP.Type.PREONLY)
    solver.getPC().setType(PETSc.PC.Type.LU)
    solver.getPC().setFactorSolverType("mumps")
    solver.solve(load, solution)
    left = load.duplicate()
    before.mult(solution, left)
    left.axpy(-1.0, load)
    assert left.norm() < 1e-9 * load.norm()
    for item in (solver, load, solution, left, transposed, before, matrix):
        item.destroy()

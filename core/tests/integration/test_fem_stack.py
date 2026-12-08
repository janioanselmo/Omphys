"""Smoke tests of the FEM stack (dolfinx, PETSc, Gmsh); skipped where it is not installed.

Run inside the conda environment: ``pytest -m integration`` (see scripts/setup-wsl.sh).
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

dolfinx = pytest.importorskip("dolfinx")
np = pytest.importorskip("numpy")


def test_1d_conduction_with_source_matches_analytic() -> None:
    """-k T'' = Q on (0, L) with fixed ends; P1 is nodally exact in 1D."""
    import ufl
    from dolfinx import fem, mesh
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    k, q, length, t0, t1 = 401.0, 1.0e6, 0.1, 373.15, 293.15
    domain = mesh.create_interval(MPI.COMM_WORLD, 32, [0.0, length])
    space = fem.functionspace(domain, ("Lagrange", 1))
    ends = mesh.locate_entities_boundary(
        domain, 0, lambda x: np.isclose(x[0], 0.0) | np.isclose(x[0], length)
    )
    values = fem.Function(space)
    values.interpolate(lambda x: t0 + (t1 - t0) * x[0] / length)
    bc = fem.dirichletbc(values, fem.locate_dofs_topological(space, 0, ends))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    a = fem.Constant(domain, k) * ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx
    rhs = fem.Constant(domain, q) * v * ufl.dx
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    problem = LinearProblem(a, rhs, bcs=[bc], petsc_options=options, petsc_options_prefix="t_")
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    x = space.tabulate_dof_coordinates()[:, 0]
    exact = t0 + (t1 - t0) * x / length + q / (2 * k) * x * (length - x)
    assert np.max(np.abs(uh.x.array - exact)) < 1e-8


def test_gmsh_box_becomes_a_tagged_dolfinx_mesh() -> None:
    gmsh = pytest.importorskip("gmsh")
    from dolfinx.io import gmsh as gmshio
    from mpi4py import MPI

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("box")
        box = gmsh.model.occ.addBox(0, 0, 0, 0.1, 0.1, 0.01)
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(3, [box], 1, name="slab")
        faces = gmsh.model.getBoundary([(3, box)], oriented=False)
        gmsh.model.addPhysicalGroup(2, [f[1] for f in faces], 1, name="skin")
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.01)
        gmsh.model.mesh.generate(3)
        data = gmshio.model_to_mesh(gmsh.model, MPI.COMM_WORLD, 0, gdim=3)
    finally:
        gmsh.finalize()

    assert data.mesh.topology.index_map(3).size_global > 0
    assert data.cell_tags is not None
    assert set(np.unique(data.cell_tags.values)) == {1}
    assert data.physical_groups["slab"] == (3, 1)

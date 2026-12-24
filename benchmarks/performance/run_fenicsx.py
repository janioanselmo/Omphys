"""Run one case of the performance series in plain FEniCSx and write its record (ADR 0055).

The script a FEniCSx user would write for the same problem as ``cases.model_yaml``:
the same Gmsh geometry and mesh settings, the same weak form, the same PETSc options
and an XDMF file of the field (interpolated to the mesh nodes for P2, as Omphys does).
With the iterative solver, elasticity gives GAMG the rigid-body motions as near-null
space, as Omphys does. The difference in time between the two runs is what Omphys costs
on top of FEniCSx (YAML, validation, units, modules, manifest, derived fields, lossless
output).

Transient heat is written the way a FEniCSx user would: the matrix assembled and
factorized once, the right-hand side assembled at each step. The Joule case has no
plain equivalent (``Case.has_plain_equivalent``).

Run under MPI by ``run_series.py``, for example::

    mpirun -n 2 python run_fenicsx.py heat-2d-p1-h0.05-direct --workdir work --record r.json
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
HOT_TAG, COOLED_TAG = 1, 2


def petsc_options(solver: str) -> dict[str, Any]:
    """Return the PETSc options Omphys uses for a ``direct`` or ``iterative`` linear solver."""
    if solver == "direct":
        return {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    return {"ksp_type": "cg", "pc_type": "gamg", "ksp_rtol": 1.0e-8, "ksp_atol": 1.0e-10}


def build_mesh(case: Any, comm: Any) -> Any:
    """Mesh the unit square or cube with Gmsh as Omphys does (OCC, sides tagged, max size)."""
    import gmsh
    from dolfinx import graph
    from dolfinx.io import gmsh as gmshio
    from dolfinx.mesh import GhostMode, create_cell_partitioner

    dim = case.dimension
    if comm.rank == 0:
        gmsh.initialize()
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("perf")
        if dim == 2:
            entity = gmsh.model.occ.addRectangle(0, 0, 0, 1, 1)
        else:
            entity = gmsh.model.occ.addBox(0, 0, 0, 1, 1, 1)
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(dim, [entity], 1, name="body")
        for tag, x in ((HOT_TAG, 0.0), (COOLED_TAG, 1.0)):
            eps = 1e-6  # Gmsh pads OCC bounding boxes by about 1e-7
            box = (x - eps, -eps, -eps, x + eps, 1 + eps, 1 + eps)
            found = [e for _, e in gmsh.model.getEntitiesInBoundingBox(*box, dim - 1)]
            gmsh.model.addPhysicalGroup(dim - 1, found, tag)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", case.size)
        gmsh.model.mesh.generate(dim)
    # The partition Omphys uses: SCOTCH with one thread per process, where dolfinx has it.
    os.environ.setdefault("SCOTCH_PTHREAD_NUMBER", "1")
    scotch = getattr(graph, "partitioner_scotch", None)
    ghosts = GhostMode.shared_facet
    partitioner = None
    if comm.size > 1:
        partitioner = (
            create_cell_partitioner(scotch(), ghosts, 2)
            if scotch
            else create_cell_partitioner(ghosts, 2)
        )
    data = gmshio.model_to_mesh(gmsh.model, comm, 0, gdim=dim, partitioner=partitioner)
    if comm.rank == 0:
        gmsh.finalize()
    data.mesh.topology.create_entities(0)
    return data


def attach_rigid_body_modes(matrix: Any, space: Any) -> None:
    """Give GAMG the near-null space of elasticity: the translations and the rotations.

    The way the dolfinx elasticity demo does it, with the modes Omphys attaches
    (``rigid_body_motions`` of ``omphys-solid``).
    """
    import numpy as np
    from dolfinx import fem, la
    from petsc4py import PETSc

    dim = space.mesh.geometry.dim
    planes = [(i, j) for i in range(dim) for j in range(i + 1, dim)]
    bs = space.dofmap.index_map_bs
    owned = space.dofmap.index_map.size_local
    x = space.tabulate_dof_coordinates()[:owned]
    basis = [fem.Function(space) for _ in range(dim + len(planes))]
    for axis in range(dim):
        basis[axis].x.array[axis : owned * bs : bs] = 1.0
    for mode, (i, j) in zip(basis[dim:], planes, strict=True):
        mode.x.array[i : owned * bs : bs] = -x[:, j]
        mode.x.array[j : owned * bs : bs] = x[:, i]
    la.orthonormalize([mode.x for mode in basis])
    vectors = []
    for mode in basis:
        vector = matrix.createVecLeft()
        vector.array[:] = np.asarray(mode.x.array[: owned * bs])
        vectors.append(vector)
    matrix.setNearNullSpace(PETSc.NullSpace().create(vectors=vectors, comm=matrix.comm))


def solve(case: Any, data: Any, folder: Path, profiler: Any) -> dict[str, Any]:
    """Assemble, solve and write the case; return its unknowns and field extremes."""
    import cases as c
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from petsc4py import PETSc

    mesh, facets = data.mesh, data.facet_tags
    dim = case.dimension
    vector = case.physics == "solid"
    shape = (dim,) if vector else ()
    space = fem.functionspace(mesh, ("Lagrange", case.degree, shape))
    fdim = dim - 1
    hot = fem.locate_dofs_topological(space, fdim, facets.find(HOT_TAG))
    ds = ufl.Measure("ds", domain=mesh, subdomain_data=facets)
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    options = petsc_options(case.solver)
    scalar = PETSc.ScalarType

    if case.physics == "solid":
        e, nu = c.YOUNG, c.POISSON
        mu = e / (2 * (1 + nu))
        lam = e * nu / ((1 + nu) * (1 - 2 * nu))
        if dim == 2:
            lam = 2 * mu * lam / (lam + 2 * mu)  # plane stress

        def eps(w: Any) -> Any:
            return ufl.sym(ufl.grad(w))

        def sigma(w: Any) -> Any:
            return lam * ufl.tr(eps(w)) * ufl.Identity(dim) + 2 * mu * eps(w)

        traction = fem.Constant(mesh, np.array([0.0, c.TRACTION, 0.0][:dim], dtype=scalar))
        a = ufl.inner(sigma(u), eps(v)) * ufl.dx
        rhs = ufl.inner(traction, v) * ds(COOLED_TAG)
        bcs = [fem.dirichletbc(np.zeros(dim, dtype=scalar), hot, space)]
    elif case.physics == "electric":
        cooled = fem.locate_dofs_topological(space, fdim, facets.find(COOLED_TAG))
        a = c.SIGMA * ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx
        rhs = fem.Constant(mesh, scalar(0.0)) * v * ufl.dx
        bcs = [
            fem.dirichletbc(scalar(c.VOLTAGE), hot, space),
            fem.dirichletbc(scalar(0.0), cooled, space),
        ]
    else:  # heat, transient
        k, h = c.CONDUCTIVITY, c.COOLING
        a = k * ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx + h * u * v * ds(COOLED_TAG)
        rhs = h * c.AMBIENT * v * ds(COOLED_TAG)
        bcs = [fem.dirichletbc(scalar(c.HOT), hot, space)]

    name = c.PRIMARY_FIELD[case.physics]
    if case.physics == "transient":
        uh, steps = _transient(case, space, a, rhs, bcs, u, v, options, profiler, folder, name)
    else:
        problem = LinearProblem(
            a, rhs, bcs=bcs, petsc_options=options, petsc_options_prefix="perf_"
        )
        if vector and case.solver == "iterative":
            attach_rigid_body_modes(problem.A, space)
        uh = problem.solve()
        uh.name = name
        _write(uh, folder / f"{name}.xdmf", [0.0], case.degree)
        steps = 0
    index_map = space.dofmap.index_map
    values = uh.x.array[: index_map.size_local * space.dofmap.index_map_bs].real
    comm = mesh.comm
    from mpi4py import MPI

    low = comm.allreduce(float(values.min()) if values.size else np.inf, op=MPI.MIN)
    high = comm.allreduce(float(values.max()) if values.size else -np.inf, op=MPI.MAX)
    return {
        "dofs": index_map.size_global * space.dofmap.index_map_bs,
        "time_steps": steps,
        "fields": {name: [low, high]},
    }


def _transient(
    case: Any,
    space: Any,
    a: Any,
    rhs: Any,
    bcs: Any,
    u: Any,
    v: Any,
    options: dict[str, Any],
    profiler: Any,
    folder: Path,
    name: str,
) -> tuple[Any, int]:
    """Backward Euler: matrix assembled and factorized once, right-hand side every step."""
    import cases as c
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import apply_lifting, assemble_matrix, assemble_vector, create_vector
    from petsc4py import PETSc

    capacity = c.DENSITY * c.HEAT_CAPACITY / c.TIME_STEP
    old = fem.Function(space, name=name)
    old.x.array[:] = c.AMBIENT
    a_form = fem.form(capacity * u * v * ufl.dx + a)
    l_form = fem.form(capacity * old * v * ufl.dx + rhs)
    matrix = assemble_matrix(a_form, bcs=bcs)
    matrix.assemble()
    vector = create_vector(space)
    ksp = PETSc.KSP().create(space.mesh.comm)
    ksp.setOperators(matrix)
    ksp.setOptionsPrefix("perf_")
    opts = PETSc.Options()
    for key, value in options.items():
        opts[f"perf_{key}"] = value
    ksp.setFromOptions()
    uh = fem.Function(space, name=name)
    with profiler.phase("output"):
        xdmf = _open(uh, folder / f"{name}.xdmf", case.degree)
        _write_step(xdmf, old, 0.0, case.degree)
    for _ in range(c.TIME_STEPS):
        with vector.localForm() as local:
            local.set(0.0)
        assemble_vector(vector, l_form)
        apply_lifting(vector, [a_form], [bcs])
        vector.ghostUpdate(addv=PETSc.InsertMode.ADD, mode=PETSc.ScatterMode.REVERSE)
        fem.set_bc(vector, bcs)
        ksp.solve(vector, uh.x.petsc_vec)
        uh.x.scatter_forward()
        old.x.array[:] = uh.x.array
    with profiler.phase("output"):
        _write_step(xdmf, uh, c.TIME_STEP * c.TIME_STEPS, case.degree)
        xdmf.close()
    return uh, c.TIME_STEPS


def _nodal(field: Any, degree: int) -> Any:
    """Return the field itself for P1; for P2, the field interpolated to the mesh nodes (P1)."""
    if degree == 1:
        return field
    from dolfinx import fem

    space = field.function_space
    shape = tuple(space.value_shape)
    nodal = fem.Function(fem.functionspace(space.mesh, ("Lagrange", 1, shape)), name=field.name)
    nodal.interpolate(field)
    return nodal


def _open(field: Any, path: Path, degree: int) -> Any:
    from dolfinx.io import XDMFFile

    xdmf = XDMFFile(field.function_space.mesh.comm, str(path), "w")
    xdmf.write_mesh(field.function_space.mesh)
    return xdmf


def _write_step(xdmf: Any, field: Any, at: float, degree: int) -> None:
    xdmf.write_function(_nodal(field, degree), at)


def _write(field: Any, path: Path, instants: list[float], degree: int) -> None:
    xdmf = _open(field, path, degree)
    for at in instants:
        _write_step(xdmf, field, at, degree)
    xdmf.close()


def main(argv: list[str] | None = None) -> int:
    """Run the case; return 0."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("case", help="case key, e.g. heat-2d-p1-h0.05-direct")
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--record", help="JSON file of the record (default: stdout)")
    parser.add_argument("--log-view", help="write PETSc's -log_view to this file")
    args = parser.parse_args(argv)

    import petsc4py

    petsc4py.init([sys.argv[0], *(["-log_view", f":{args.log_view}"] if args.log_view else [])])
    sys.path.insert(0, str(HERE))
    import dolfinx
    from cases import Case
    from mpi4py import MPI
    from petsc4py import PETSc
    from profiling import LIBRARY, PhaseProfiler, write_record

    case = Case.from_key(args.case)
    if not case.has_plain_equivalent:
        sys.stderr.write(f"{case.key}: no plain FEniCSx equivalent\n")
        return 2
    comm = MPI.COMM_WORLD
    folder = args.workdir / f"fenicsx-{case.key}-n{comm.size}"
    if comm.rank == 0:
        folder.mkdir(parents=True, exist_ok=True)
    comm.barrier()

    profiler = PhaseProfiler()
    profiler.instrument(LIBRARY)
    profiler.start()
    with profiler.phase("mesh"):
        data = build_mesh(case, comm)
    summary = solve(case, data, folder, profiler)
    record = profiler.stop()
    topology = data.mesh.topology
    record.update(
        {
            "tool": "fenicsx",
            "case": case.key,
            "physics": case.physics,
            "dimension": case.dimension,
            "degree": case.degree,
            "size_m": case.size,
            "solver": case.solver,
            "ok": True,
            "cells": topology.index_map(case.dimension).size_global,
            "vertices": topology.index_map(0).size_global,
            "dolfinx": dolfinx.__version__,
            "petsc": ".".join(str(x) for x in PETSc.Sys.getVersion()),
            **summary,
        }
    )
    write_record(record, args.record)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

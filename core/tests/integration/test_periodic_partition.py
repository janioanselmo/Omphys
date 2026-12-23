"""Constraints whose source and target are on different processes (ADR 0052, decision 7).

The mesh is distributed by hand: with ``mpirun -n 2`` every cell of the source
side is on rank 0 and every cell of the target side on rank 1, so each target
node follows nodes of the other process. The solution is compared with the one
each process computes alone on the whole mesh. Poisson and plane elasticity
stand in for a physics module, which the core does not know.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from omphys.domain.physics import PeriodicConstraint, Rotation, Translation
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx.constraints import constrained_linear_problem, periodic_space
from omphys.infrastructure.fenicsx.context import LinearForms

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("dolfinx_mpc")

N = 8
TAGS = {"left": 1, "right": 2, "bottom": 3, "top": 4}
SHIFT = Translation((Quantity.parse("1 m"), Quantity.parse("0 m")))
QUARTER = Rotation(Quantity.parse("90 deg"), (Quantity.parse("0 m"), Quantity.parse("0 m")))


def _square(comm: Any, on_target: Any) -> Any:
    """Unit square; the cells whose centre is ``on_target`` go to the last process."""
    import basix.ufl
    import numpy as np
    from dolfinx import graph
    from dolfinx import mesh as dmesh

    points = np.array([[i / N, j / N] for j in range(N + 1) for i in range(N + 1)])
    cells = []
    for j in range(N):
        for i in range(N):
            a = j * (N + 1) + i
            cells += [(a, a + 1, a + N + 2), (a, a + N + 2, a + N + 1)]
    table = np.array(cells, dtype=np.int64)

    def partitioner(_comm: Any, parts: int, _types: Any, topology: Any) -> Any:
        corners = np.asarray(topology[0], dtype=np.int64).reshape(-1, 3)
        centres = points[corners].mean(axis=1)
        owner = np.where(on_target(centres), parts - 1, 0).astype(np.int32)
        return graph.adjacencylist(owner.reshape(-1, 1))._cpp_object

    mine = comm.rank == 0
    element = basix.ufl.element("Lagrange", "triangle", 1, shape=(2,))
    return dmesh.create_mesh(
        comm,
        table if mine else table[:0],
        element,
        points if mine else points[:0],
        partitioner=partitioner,
    )


def _solve(comm: Any, constraint: PeriodicConstraint, size: int, on_target: Any) -> Any:
    """Solve on ``comm``; return the solution, its record and the two side facets counts."""
    import numpy as np
    import ufl
    from dolfinx import default_scalar_type, fem
    from dolfinx import mesh as dmesh

    domain = _square(comm, on_target)
    x = ufl.SpatialCoordinate(domain)
    planes = {"left": (0, 0.0), "right": (0, 1.0), "bottom": (1, 0.0), "top": (1, 1.0)}
    found, values = [], []
    for name, (axis, place) in planes.items():
        facets = dmesh.locate_entities_boundary(
            domain, 1, lambda p, axis=axis, place=place: np.isclose(p[axis], place)
        )
        found.append(facets)
        values.append(np.full(len(facets), TAGS[name], dtype=np.int32))
    facets, tags = np.concatenate(found), np.concatenate(values)
    order = np.argsort(facets)
    facet_tags = dmesh.meshtags(domain, 1, facets[order], tags[order])
    space = fem.functionspace(domain, ("Lagrange", 2) if size == 1 else ("Lagrange", 2, (size,)))
    u, v = ufl.TrialFunction(space), ufl.TestFunction(space)
    if size == 1:
        a = ufl.inner(ufl.grad(u), ufl.grad(v)) * ufl.dx
        load = ufl.exp(x[0]) * (1 + x[1])
    else:
        strain = ufl.sym(ufl.grad(u))
        stress = 2 * strain + 3 * ufl.tr(strain) * ufl.Identity(2)
        a = ufl.inner(stress, ufl.grad(v)) * ufl.dx
        load = ufl.as_vector([ufl.exp(x[0]), x[0] * x[1] - 1])
    sides = {str(b) for b in constraint.boundaries}
    free = [TAGS[name] for name in TAGS if name not in sides]
    fixed = fem.locate_dofs_topological(space, 1, facets[np.isin(tags, free)])
    zero = np.zeros(size, dtype=default_scalar_type) if size > 1 else default_scalar_type(0)
    forms = LinearForms(
        "u", space, a, ufl.inner(load, v) * ufl.dx, [fem.dirichletbc(zero, fixed, space)]
    )
    model: Any = SimpleNamespace(constraints_of=lambda _label: (constraint,))
    context = SimpleNamespace(
        mesh=domain, facet_tags=facet_tags, boundary_tag=lambda name: TAGS[str(name)]
    )
    periodic = periodic_space(model, context, SimpleNamespace(label="toy"), forms)
    assert periodic is not None
    options = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    problem = constrained_linear_problem(forms, periodic, options, "partition_")
    uh = periodic.restore(problem.solve())
    owned = domain.topology.index_map(1).size_local
    count = {name: int(np.count_nonzero(facets[tags == TAGS[name]] < owned)) for name in planes}
    return uh, periodic, count


@pytest.mark.parametrize("size", [1, 2], ids=["scalar", "vector"])
@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
@pytest.mark.parametrize("turn", [False, True], ids=["translation", "rotation"])
def test_source_and_target_on_different_processes(
    turn: bool, antiperiodic: bool, size: int
) -> None:
    import numpy as np
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    source, target = ("bottom", "left") if turn else ("left", "right")
    constraint = PeriodicConstraint(
        Identifier("tie"),
        (Identifier(source),),
        (Identifier(target),),
        QUARTER if turn else SHIFT,
        antiperiodic=antiperiodic,
    )

    def on_target(x: Any) -> Any:
        return x[:, 1] > x[:, 0] if turn else x[:, 0] > 0.5

    uh, periodic, count = _solve(comm, constraint, size, on_target)
    alone, reference, _ = _solve(MPI.COMM_SELF, constraint, size, on_target)
    if comm.size > 1:  # the partition does what the test is about
        assert (count[source] > 0) == (comm.rank == 0)
        assert (count[target] > 0) == (comm.rank == comm.size - 1)
    assert periodic.entry == reference.entry
    assert not periodic.notes
    slaves = 2 * N - 1 if not turn else 2 * N - (size == 1 and not antiperiodic)
    assert periodic.entry["slave_dofs"] == size * slaves

    def table(u: Any) -> dict[tuple[float, ...], Any]:
        nodes = u.function_space.tabulate_dof_coordinates()
        return {
            tuple(np.round(p, 9) + 0.0): v
            for p, v in zip(nodes, u.x.array.reshape(-1, size), strict=True)
        }

    whole = table(alone)
    scale = max(np.abs(v).max() for v in whole.values())
    gap = max(np.abs(v - whole[p]).max() for p, v in table(uh).items())
    assert scale > 1e-3
    assert gap < 1e-11 * max(scale, 1.0)
    for (px, py, _), value in whole.items():  # the relation itself
        if (px == 1.0 and 0 < py < 1) if not turn else (px == 0.0 and py < 1):
            sign = -1 if antiperiodic else 1
            other = whole[(0.0, py, 0.0)] if not turn else whole[(py, 0.0, 0.0)]
            if turn and size == 2:
                other = np.array([-other[1], other[0]])
            assert value == pytest.approx(sign * other, abs=1e-11)

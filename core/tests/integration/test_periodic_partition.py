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


def _agreed(comm: Any, x: Any) -> Any:
    """Coordinates on which every process takes the same decision.

    Each process computes the coordinates of a shared node from its own cells, and a
    node on the line between the two halves comes out on either side of it by the last
    bit, depending on the machine. One process would then prescribe the node and the
    other not, which is no longer one problem. The last bits are shaken here, one way on
    each process, so that the rounding is needed on every machine.
    """
    import numpy as np

    return np.round(x + (-1) ** comm.rank * np.array([1e-15, 0.0, 0.0]), 9)


def _require_same_flags(space: Any, fixed: Any) -> None:
    """Check that the processes that share a node agree on whether it is prescribed."""
    import numpy as np
    from dolfinx import fem

    flag = fem.Function(space)
    flag.x.array.reshape(-1, space.dofmap.index_map_bs)[fixed] = 1.0
    mine = flag.x.array.copy()
    flag.x.scatter_forward()
    same = np.array_equal(flag.x.array, mine)
    assert all(space.mesh.comm.allgather(same))  # together, or the others would wait


def _solve(
    comm: Any,
    constraint: PeriodicConstraint,
    size: int,
    on_target: Any,
    one_sided: bool = False,
    bend: Any = None,
) -> Any:
    """Solve on ``comm``; return the solution, its record and the two side facets counts.

    With ``one_sided`` the field is 2 on the nodes of the other sides that are
    not in the target's half, so that the target's corners are free and follow
    source corners with prescribed values; otherwise it is zero on those sides.
    With ``bend``, which moves the nodes, the forms are returned instead of the counts.
    """
    import numpy as np
    import ufl
    from dolfinx import default_scalar_type, fem
    from dolfinx import mesh as dmesh

    domain = _square(comm, on_target)
    if bend is not None:
        bend(domain.geometry.x)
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
    if one_sided:
        fixed = fixed[~on_target(_agreed(comm, space.tabulate_dof_coordinates()[fixed]))]
        _require_same_flags(space, fixed)
    level = 2.0 if one_sided else 0.0
    value = np.full(size, level, dtype=default_scalar_type)
    forms = LinearForms(
        "u",
        space,
        a,
        ufl.inner(load, v) * ufl.dx,
        [fem.dirichletbc(value if size > 1 else value[0], fixed, space)],
    )
    model: Any = SimpleNamespace(constraints_of=lambda _label: (constraint,))
    context = SimpleNamespace(
        mesh=domain, facet_tags=facet_tags, boundary_tag=lambda name: TAGS[str(name)]
    )
    periodic = periodic_space(model, context, SimpleNamespace(label="toy"), forms)
    assert periodic is not None
    options = {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    problem = constrained_linear_problem(forms, periodic, options, "partition_")
    wh = problem.solve()
    periodic.complete(wh)
    uh = periodic.restore(wh)
    if bend is not None:
        return uh, periodic, forms
    owned = domain.topology.index_map(1).size_local
    count = {name: int(np.count_nonzero(facets[tags == TAGS[name]] < owned)) for name in planes}
    return uh, periodic, count


@pytest.mark.parametrize("size", [1, 2], ids=["scalar", "vector"])
@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
@pytest.mark.parametrize("turn", [False, True], ids=["translation", "rotation"])
@pytest.mark.parametrize("one_sided", [False, True], ids=["both-sides", "source-only"])
def test_source_and_target_on_different_processes(
    one_sided: bool, turn: bool, antiperiodic: bool, size: int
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

    uh, periodic, count = _solve(comm, constraint, size, on_target, one_sided)
    alone, reference, _ = _solve(MPI.COMM_SELF, constraint, size, on_target, one_sided)
    if comm.size > 1:  # the partition does what the test is about
        assert (count[source] > 0) == (comm.rank == 0)
        assert (count[target] > 0) == (comm.rank == comm.size - 1)
    assert periodic.entry == reference.entry
    assert not periodic.notes
    slaves = 2 * N - 1 if not turn else 2 * N - (size == 1 and not antiperiodic)
    slaves += one_sided * (1 if turn else 2)  # the target's corners are free
    assert (periodic.offset is not None) == one_sided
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


@pytest.mark.parametrize("size", [1, 2], ids=["scalar", "vector"])
@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
@pytest.mark.parametrize("turn", [False, True], ids=["translation", "rotation"])
def test_interpolated_and_prescribed_masters_give_the_reduced_system(
    turn: bool, antiperiodic: bool, size: int
) -> None:
    """Sides that do not match, against ``u = K w + g`` reduced by hand with dense matrices."""
    import numpy as np
    from dolfinx import fem
    from mpi4py import MPI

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

    def bend(x: Any) -> None:  # moves the target's nodes along it, not its ends
        along, across = x[:, 1], 1 - x[:, 0] if turn else x[:, 0]
        x[:, 1] += 0.35 * across * along * (1 - along)

    uh, periodic, forms = _solve(MPI.COMM_SELF, constraint, size, on_target, True, bend)
    assert periodic.entry["masters"] == "interpolated"
    space = forms.space
    matrix = fem.assemble_matrix(fem.form(forms.a)).to_dense()
    load = fem.assemble_vector(fem.form(forms.L)).array.copy()
    x = space.tabulate_dof_coordinates()
    total = len(x) * size
    fixed = forms.bcs[0].dof_indices()[0]
    known = np.zeros(total)
    known[fixed] = 2.0
    side = x[:, 1] if turn else x[:, 0]  # the source is where this is zero
    along = x[:, 0] if turn else x[:, 1]
    turned = np.array([[0.0, -1.0], [1.0, 0.0]]) if turn and size == 2 else np.eye(size)
    factor = (-1 if antiperiodic else 1) * turned
    tie = np.eye(total)
    slaves = []
    for node in np.flatnonzero(np.isclose(x[:, 0], 0.0 if turn else 1.0)):
        place = x[node, 1]
        if node * size in fixed:
            continue
        if turn and np.isclose(place, 0.0):  # the axis: only a periodic scalar is free there
            if size == 2 or antiperiodic:
                slaves += [node * size + c for c in range(size)]
                tie[slaves[-size:]] = 0.0
            continue
        cell = min(int(place * N + 1e-9), N - 1)  # the source's facet, and its P2 functions
        at = place * N - cell
        values = [(1 - at) * (1 - 2 * at), 4 * at * (1 - at), at * (2 * at - 1)]
        for c in range(size):
            slaves.append(node * size + c)
            tie[slaves[-1]] = 0.0
            for step, value in enumerate(values):
                [master] = np.flatnonzero(
                    np.isclose(side, 0.0) & np.isclose(along, (cell + step / 2) / N)
                )
                tie[slaves[-1], master * size : master * size + size] += value * factor[c]
    tie = tie @ tie  # a source node on the axis is itself constrained
    free = np.setdiff1d(np.arange(total), [*fixed, *slaves])
    offset = tie[:, fixed] @ known[fixed]
    assert abs(offset[slaves]).max() > 0.1  # some target nodes follow prescribed values
    reduced = tie[:, free]
    w = np.linalg.solve(reduced.T @ matrix @ reduced, reduced.T @ (load - matrix @ offset))
    assert uh.x.array == pytest.approx(reduced @ w + offset, abs=1e-10)

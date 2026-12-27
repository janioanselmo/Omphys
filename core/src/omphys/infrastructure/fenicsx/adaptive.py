r"""Adaptive mesh refinement of stationary physics with one field each (ADR 0062).

Solve, estimate, mark, refine, until the target is reached or a limit stops it.

**Estimator.** Hierarchical (Bank and Smith 1993; Ainsworth and Oden 2000,
chapter 5): the residual of the discrete solution is tested with functions one
degree higher than the field. For each edge, face and cell :math:`S` of the
mesh, with :math:`W_S` the functions of degree :math:`p + 1` whose nodes are
inside it, the local problem

.. math::

    J(e_S, w) = -R(u_h; w) \quad \forall w \in W_S

gives :math:`\eta_S^2 = J(e_S, e_S)`, shared equally by the cells around
:math:`S`. :math:`R` is the residual the physics gives the backend and
:math:`J` its derivative, so every source, boundary condition and coefficient
of the weak form is in the estimate and no physics has to describe its flux.
It is an estimate, not a bound: the true error may be larger, by about a third
in the 3D cases measured.

A vector field has all its components in each local problem, without those that are
prescribed there (a roller). A physics on part of the regions (ADR 0025) is estimated on
the sub-mesh of its regions; the refined mesh is always the whole one.

**Several physics.** Their energies have different units, so the shares of each physics are
divided by the squared energy norm of its own solution before they are summed to mark the
cells, and each physics has to reach the target. The estimate of a physics takes the fields it
reads as exact: what it inherits from their errors is not in it.

**Tags.** A child cell takes the region of its parent, and a facet that lies on
a facet of the parent takes its boundary or interface. The measures of every
region, boundary and interface are compared with those of the first mesh.

**Curved sides.** The nodes that a refinement puts on the chord of a curved side are moved
onto it (:mod:`~omphys.infrastructure.fenicsx.curved_sides`). The measures then change, so
they are compared across each refinement, before the nodes move.

dolfinx, ufl and numpy are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import MeshedGeometry, SimulationError, SolveResult
from omphys.domain.geometry import AdaptiveRefinement
from omphys.domain.model import SimulationModel
from omphys.domain.physics import BoundaryConditionKind, PhysicsSetup
from omphys.infrastructure.fenicsx import progress as events
from omphys.infrastructure.fenicsx.curved_sides import follow_sides, largest_gap

MEASURE_TOLERANCE = 1e-9
"""Largest relative change of the measure of a region or boundary over the refinements."""

ROUND_OFF = 1e-12
"""Error of a scalar field, over its largest value, that is only round-off: a uniform field."""

TIE_TOLERANCE = 1e-9
"""Cells whose indicators are this close (relative) to the last one marked are marked too."""


@dataclass(frozen=True, slots=True)
class ErrorEstimate:
    r"""The estimated error of a solution, in the energy norm.

    Parameters
    ----------
    energy : float
        Estimated error :math:`(\sum_S \eta_S^2)^{1/2}`, in the square root of
        the unit of the energy of the weak form.
    relative : float
        The same over the energy norm of the solution (minus its mean, for a scalar).
    cells : numpy.ndarray
        Share of the squared error of each cell of the whole mesh this process owns;
        zero outside the regions of the physics.
    unknowns : int
        Unknowns of the solution (all processes).
    label : str
        The physics.
    """

    energy: float
    relative: float
    cells: Any
    unknowns: int
    label: str

    def weighted(self) -> Any:
        """Shares of the cells without their unit, to be summed with those of other physics."""
        if self.relative == 0.0:
            return 0.0 * self.cells
        if self.relative == float("inf"):  # no solution to compare with: all of it is error
            return self.cells / self.energy**2
        return self.cells * (self.relative / self.energy) ** 2


Estimator = Callable[[Any, Any, Any, PhysicsSetup, Any], None]
"""``estimator(context, forms, residual, setup, uh)``, called by the backend after the solve."""


def solve_adaptively(
    solve: Callable[[SimulationModel, MeshedGeometry, Path, Estimator], SolveResult],
    model: SimulationModel,
    mesh: MeshedGeometry,
    output_dir: Path,
    settings: AdaptiveRefinement,
) -> SolveResult:
    """Solve ``model`` on a sequence of refined meshes; return the result on the last one.

    Parameters
    ----------
    solve : callable
        Solves the model on a mesh, writes its files (those of the round before
        are replaced) and calls the estimator it is given.
    model, mesh, output_dir
        As in :meth:`~omphys.application.ports.simulation.SolverBackend.solve`.
    settings : AdaptiveRefinement
        The target, the limits and the fraction to mark.

    Returns
    -------
    SolveResult
        Of the last round, with its mesh in ``mesh`` and the rounds under
        ``info["adaptive"]``.

    Raises
    ------
    SimulationError
        For a mesh of second-order cells, or what :func:`estimate_error` refuses.
    """
    if mesh.handle.mesh.geometry.cmaps[0].degree > 1:
        msg = (
            "mesh.adaptive refines first-order cells only, and this mesh has curved "
            "(second-order) ones"
        )
        raise SimulationError(msg, ("mesh", "adaptive"))
    first = _measures(mesh)
    rounds: list[dict[str, Any]] = []
    found: list[ErrorEstimate] = []
    moved = left = 0
    gap = 0.0

    def estimator(context: Any, forms: Any, residual: Any, setup: PhysicsSetup, uh: Any) -> None:
        found.append(estimate_error(context, forms, residual, setup, uh))

    comm = mesh.handle.mesh.comm
    with nullcontext() if mesh.shape is None else mesh.shape.projector(comm) as projector:
        while True:
            started = time.perf_counter()
            result = solve(model, mesh, output_dir, estimator)
            estimates = found.copy()
            found.clear()
            relative = max(e.relative for e in estimates)
            rounds.append(
                {"cells": mesh.cells, "vertices": mesh.vertices, **_round_entry(estimates)}
            )
            stopped = ""
            if relative <= settings.target_energy_error:
                stopped = "target_energy_error"
            elif len(rounds) > settings.max_rounds:
                stopped = "max_rounds"
            else:
                shares = (
                    estimates[0].cells
                    if len(estimates) == 1
                    else sum(e.weighted() for e in estimates)
                )
                marked = mark_cells(shares, settings.marking, comm)
                finer = refine_mesh(mesh, marked)
                if finer.cells > settings.max_cells:
                    stopped = "max_cells"
                elif finer.shape is not None:
                    _check_measures(_measures(mesh), _measures(finer))
                    count, left = follow_sides(finer, projector)
                    moved += count
            rounds[-1]["elapsed_s"] = round(time.perf_counter() - started, 3)
            if stopped:
                break
            mesh = finer
            events.emit("mesh_end", cells=mesh.cells, vertices=mesh.vertices)
        if mesh.shape is not None:
            gap = largest_gap(mesh, projector)
    if len(rounds) > 1:
        if mesh.shape is None:
            _check_measures(first, _measures(mesh))
        mesh = replace(mesh, quality=refined_quality(mesh))
    info = dict(result.info)
    info["adaptive"] = {
        "estimator": "hierarchical",
        "norm": "energy",
        "target_energy_error": settings.target_energy_error,
        "target_reached": stopped == "target_energy_error",
        "stopped_by": stopped,
        "marking": settings.marking,
        "rounds": rounds,
    }
    if stopped != "target_energy_error":
        limit = getattr(settings, stopped)
        warning = (
            f"mesh.adaptive did not reach its target: it stopped at {stopped} ({limit}) with an "
            "estimated relative error in the energy norm of "
            f"{rounds[-1]['estimated_relative_energy_error']:.3g}"
            f"{_worst(rounds[-1])}, and the target is {settings.target_energy_error:g}"
        )
        if rounds[-1]["estimated_relative_energy_error"] == float("inf"):
            warning += (
                ". The solution has no positive energy to compare with: it is uniform on this "
                "mesh, or its source grows with it, as near a thermal runaway, where the "
                "estimate may be far below the error"
            )
        info["adaptive"]["warning"] = warning
        events.emit("warning", message=warning)
    if several := _reads_coarser(model):
        info["notes"] = [*info.get("notes", []), *several]
    if mesh.shape is not None:
        info["adaptive"]["curved_sides"] = {
            "nodes_moved": moved,
            "nodes_left": left,
            "largest_gap_m": gap,
        }
        note = (
            "mesh.adaptive: the nodes added on the curved sides of the geometry were moved onto "
            f"them, but the cells are straight, and up to {gap:.3g} m away between the nodes; "
            "the estimated error does not include that difference"
        )
        if left:
            note += (
                f". {left} node(s) stay off their side, where moving them would fold or flatten a "
                "cell: a smaller mesh.max_size, or mesh.refinements there, avoids it"
            )
        info["notes"] = [*info.get("notes", []), note]
    return replace(result, info=info, mesh=mesh)


def _round_entry(estimates: list[ErrorEstimate]) -> dict[str, Any]:
    """Unknowns and errors of a round; per physics too when there are several.

    The energies of several physics cannot be summed, so only the largest relative error is
    given for the round.
    """
    each = [
        {
            "unknowns": e.unknowns,
            "estimated_energy_error": e.energy,
            "estimated_relative_energy_error": e.relative,
        }
        for e in estimates
    ]
    if len(each) == 1:
        return each[0]
    return {
        "unknowns": sum(e.unknowns for e in estimates),
        "estimated_relative_energy_error": max(e.relative for e in estimates),
        "physics": {e.label: entry for e, entry in zip(estimates, each, strict=True)},
    }


def _reads_coarser(model: SimulationModel) -> list[str]:
    """Note the physics whose elements are of a higher degree than those of what they read.

    What a physics inherits is of a higher order than the error of the physics it reads, but
    not than its own when its elements are richer.
    """
    [(study, step)] = [(study, step) for study in model.studies for step in study.steps]
    degree = {p.label: p.discretization.degree for p in model.physics}
    return [
        f"mesh.adaptive: the estimated error of physics {label} does not include what it inherits "
        f"from physics {other}, which may be the larger part: its elements are of degree "
        f"{degree[label]}, and those of {other} of degree {degree[other]}"
        for label, needed in model.solve_plan(study, step).needs
        for other in needed
        if degree[label] > degree[other]
    ]


def _worst(entry: dict[str, Any]) -> str:
    """Name the physics with the largest relative error of a round, when there are several."""
    if "physics" not in entry:
        return ""
    key = "estimated_relative_energy_error"
    label = max(entry["physics"], key=lambda name: entry["physics"][name][key])
    return f" (physics {label})"


# ------------------------------------------------------------------------------------ estimate


def estimate_error(
    context: Any, forms: Any, residual: Any, setup: PhysicsSetup, uh: Any
) -> ErrorEstimate:
    """Estimate the error of ``uh`` from the residual of its weak form (see the module).

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built on.
    forms : LinearForms
        The forms and the essential conditions.
    residual : ufl.Form
        The residual, linear in the test function, at the solution ``uh``.
    setup : PhysicsSetup
        The physics, for the boundaries where the field is prescribed.
    uh : dolfinx.fem.Function
        The solution.

    Raises
    ------
    SimulationError
        If the field is not one scalar or vector of Lagrange elements, a value is
        prescribed away from the boundaries of the physics' conditions, or the
        linearised equation is not positive on some edge, face or cell (the
        energy norm does not exist).
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    space = forms.space
    element = space.ufl_element()
    shape = element.reference_value_shape
    if forms.primary is not None or len(shape) > 1:
        msg = "mesh.adaptive needs a physics that solves one scalar or vector field"
        raise SimulationError(msg, ("mesh", "adaptive"))
    if element.family_name != "P" or element.discontinuous:
        msg = "mesh.adaptive needs continuous Lagrange elements"
        raise SimulationError(msg, ("mesh", "adaptive"))
    mesh = context.mesh
    comm = mesh.comm
    richer = fem.functionspace(mesh, ("Lagrange", element.degree + 1, shape))
    test, trial = ufl.TestFunction(richer), ufl.TrialFunction(richer)
    expand = ufl.algorithms.expand_derivatives
    (own_test,) = residual.arguments()
    lifted = _raised(expand(ufl.replace(expand(residual), {own_test: test})))
    tangent = expand(ufl.derivative(lifted, uh, trial))
    loads = _assembled_vector(lifted, richer, context)
    fixed = _prescribed(context, forms, setup, richer)
    shares, energy_squared, trace = _local_problems(richer, tangent, loads, fixed, context)

    deviation = fem.Function(space)
    deviation.x.array[:] = uh.x.array
    if not shape:  # the zero of a scale is arbitrary; u_r of an axisymmetric solid is not
        volume = ufl.Measure("dx", domain=mesh)
        one = fem.Constant(mesh, 1.0)
        integral, size = (
            comm.allreduce(fem.assemble_scalar(fem.form(f * volume)), op=MPI.SUM)
            for f in (uh, one)
        )
        deviation.x.array[:] -= integral / size
    quadratic = ufl.replace(
        expand(ufl.derivative(expand(residual), uh, deviation)), {own_test: deviation}
    )
    norm_squared = comm.allreduce(
        fem.assemble_scalar(fem.form(quadratic, entity_maps=context.entity_maps)), op=MPI.SUM
    )
    energy = float(np.sqrt(energy_squared))
    largest = comm.allreduce(float(np.abs(uh.x.array).max(initial=0.0)), op=MPI.MAX)
    if energy == 0.0 or (not shape and energy_squared <= (ROUND_OFF * largest) ** 2 * trace):
        relative = 0.0
    elif norm_squared > 0.0:
        relative = energy / float(np.sqrt(norm_squared))
    else:
        relative = float("inf")
    unknowns = space.dofmap.index_map.size_global * space.dofmap.index_map_bs
    label = str(setup.label)
    return ErrorEstimate(energy, relative, _on_whole_mesh(shares, context), unknowns, label)


def _on_whole_mesh(shares: Any, context: Any) -> Any:
    """Give the shares of the cells of a sub-mesh (ADR 0025) to their parent cells."""
    import numpy as np

    view = context.view
    if view is None:
        return shares
    topology = view.parent.handle.mesh.topology
    whole = np.zeros(topology.index_map(topology.dim).size_local)
    whole[view.parent_cells[: len(shares)]] = shares  # a cell keeps its owner in the sub-mesh
    return whole


def _raised(form: Any) -> Any:
    """Raise by two the quadrature degree a form asks for: its two arguments gained one each."""
    import ufl

    integrals = []
    for integral in form.integrals():
        metadata = dict(integral.metadata())
        if isinstance(metadata.get("quadrature_degree"), int):
            metadata["quadrature_degree"] += 2
        integrals.append(integral.reconstruct(metadata=metadata))
    return ufl.Form(integrals)


def _assembled_vector(form: Any, space: Any, context: Any) -> Any:
    """Assemble a linear form: the values of the owned degrees of freedom."""
    from dolfinx import fem, la

    vector = fem.assemble_vector(fem.form(form, entity_maps=context.entity_maps))
    vector.scatter_reverse(la.InsertMode.add)
    return vector.array[: space.dofmap.index_map.size_local * space.dofmap.index_map_bs].copy()


def _prescribed(context: Any, forms: Any, setup: PhysicsSetup, richer: Any) -> Any:
    """Flag the owned degrees of freedom of ``richer`` where the field is prescribed.

    They lie on the boundaries of the physics' Dirichlet conditions; for a vector field
    ``forms.held`` says which components. The essential conditions of ``forms`` must be
    there too: one that is elsewhere would leave the reaction that holds it in the
    residual, as if it were an error.
    """
    import numpy as np
    from dolfinx import la
    from mpi4py import MPI

    mesh = context.mesh
    size = forms.space.dofmap.index_map_bs
    held_on = forms.held
    if not forms.space.ufl_element().reference_value_shape:
        held_on = [
            (condition.boundaries, (0,))
            for condition in setup.boundary_conditions
            if setup.interface.boundary_condition_type(condition.type).kind
            is BoundaryConditionKind.DIRICHLET
        ]

    def flags(space: Any) -> Any:
        flagged = np.zeros((space.dofmap.index_map.size_local, size), dtype=bool)
        for boundaries, components in held_on:
            nodes = context.boundary_dofs(space, boundaries)
            nodes = nodes[nodes < len(flagged)]
            flagged[np.ix_(nodes, components)] = True
        return flagged.ravel()

    on_boundaries = flags(forms.space)
    held = la.vector(forms.space.dofmap.index_map, size)
    for condition in forms.bcs:
        dofs, _ = condition.dof_indices()
        held.array[dofs] = 1.0
    held_owned = held.array[: len(on_boundaries)] > 0
    if mesh.comm.allreduce(bool(np.any(held_owned & ~on_boundaries)), op=MPI.LOR):
        msg = (
            f"physics {setup.label}: mesh.adaptive does not support a value prescribed away from "
            "the boundaries of its conditions"
        )
        raise SimulationError(msg, ("mesh", "adaptive"))
    return flags(richer)


def _local_problems(
    space: Any, tangent: Any, loads: Any, fixed: Any, context: Any
) -> tuple[Any, float, float]:
    """Solve the problem of each edge, face and cell.

    Returns the cells' shares, the total and the trace of the matrix.
    """
    import numpy as np
    from dolfinx import fem, la
    from dolfinx.fem import petsc
    from mpi4py import MPI

    index_map = space.dofmap.index_map
    comm = space.mesh.comm
    owned, components = index_map.size_local, space.dofmap.index_map_bs
    layout, cells = space.dofmap.dof_layout, space.dofmap.list
    tdim = space.mesh.topology.dim
    counts = {2: (3, 1), 3: (6, 4, 1)}[tdim]  # edges, faces and cells of a cell
    inside = [
        np.asarray(layout.entity_dofs(d, k), dtype=np.int32)
        for d, number in enumerate(counts, start=1)
        for k in range(number)
    ]
    inside = [dofs for dofs in inside if dofs.size]

    matrix = petsc.assemble_matrix(fem.form(tangent, entity_maps=context.entity_maps))
    matrix.assemble()
    offsets, columns, values = matrix.getValuesCSR()
    matrix.destroy()
    start = index_map.local_range[0] * components
    width = index_map.size_global * components
    rows = np.repeat(np.arange(owned * components, dtype=np.int64), np.diff(offsets))
    trace = comm.allreduce(float(values[rows + start == columns].sum()), op=MPI.SUM)
    keys = rows * width + columns
    order = np.argsort(keys, kind="stable")
    keys, values = keys[order], values[order]

    errors = la.vector(index_map)
    positive = True
    for size in sorted({dofs.size for dofs in inside}):
        blocks = np.concatenate([cells[:, dofs] for dofs in inside if dofs.size == size])
        blocks = np.unique(np.sort(blocks, axis=1), axis=0)
        blocks = blocks[np.all(blocks < owned, axis=1)]
        unknowns = (blocks[:, :, None] * components + np.arange(components)).reshape(
            len(blocks), -1
        )
        some = ~fixed[unknowns].all(axis=1)
        blocks, unknowns = blocks[some], unknowns[some]
        if not len(blocks):
            continue
        wanted = unknowns[:, :, None].astype(np.int64) * width + (unknowns[:, None, :] + start)
        places = np.minimum(np.searchsorted(keys, wanted), len(keys) - 1)
        local = np.where(keys[places] == wanted, values[places], 0.0)
        load = loads[unknowns]
        held = fixed[unknowns]
        if held.any():  # some components only: each gives the equation e = 0, of a like size
            load[held] = 0.0
            local[held[:, :, None] | held[:, None, :]] = 0.0
            scale = np.abs(local).max(axis=(1, 2))
            entry, place = np.nonzero(held)
            local[entry, place, place] = np.where(scale > 0, scale, 1.0)[entry]
        symmetric = 0.5 * (local + local.transpose(0, 2, 1))
        if np.linalg.eigvalsh(symmetric).min() <= 0.0:
            positive = False
            continue
        correction = np.linalg.solve(local, load[:, :, None])[:, :, 0]
        squared = np.einsum("ni,nij,nj->n", correction, symmetric, correction)
        errors.array[blocks] = squared[:, None] / size
    if not comm.allreduce(positive, op=MPI.LAND):
        msg = (
            "mesh.adaptive measures the error in the energy norm, and the linearised equation is "
            "not positive on some cells, so it has none"
        )
        raise SimulationError(msg, ("mesh", "adaptive"))
    total = comm.allreduce(float(errors.array[:owned].sum()), op=MPI.SUM)
    errors.scatter_forward()

    owned_cells = space.mesh.topology.index_map(tdim).size_local
    interior = np.concatenate(inside)
    around = la.vector(index_map)
    np.add.at(around.array, cells[:owned_cells][:, interior].ravel(), 1.0)
    around.scatter_reverse(la.InsertMode.add)
    around.scatter_forward()
    mine = cells[:owned_cells][:, interior]
    return (errors.array[mine] / around.array[mine]).sum(axis=1), total, trace


# --------------------------------------------------------------------------- mark and refine


def mark_cells(shares: Any, fraction: float, comm: Any) -> Any:
    """Mark the fewest cells that hold ``fraction`` of the squared error (Dörfler 1996).

    Cells tied with the last one are marked too, so a symmetric problem keeps
    a symmetric mesh and the choice does not depend on the order of the cells.
    Returns the marked cells this process owns.
    """
    import numpy as np

    everyone = np.sort(np.concatenate(comm.allgather(shares)))[::-1]
    reached = np.cumsum(everyone)
    last = min(int(np.searchsorted(reached, fraction * reached[-1])), len(everyone) - 1)
    return np.flatnonzero(shares >= everyone[last] * (1 - TIE_TOLERANCE)).astype(np.int32)


def refine_mesh(meshed: MeshedGeometry, marked: Any) -> MeshedGeometry:
    """Split the marked cells, and those around them that the closure needs.

    ``dolfinx.mesh.refine`` bisects edges (Plaza and Carey 2000): the marked
    cells' edges, then the longest edge of every face with a split edge, so
    that no node hangs. Cells stay on the process of their parent.
    """
    import numpy as np
    from dolfinx import mesh as dmesh

    data = meshed.handle
    coarse = data.mesh
    topology = coarse.topology
    tdim = topology.dim
    topology.create_entities(1)
    topology.create_connectivity(tdim, 1)
    topology.create_connectivity(tdim, tdim - 1)
    topology.create_connectivity(tdim - 1, tdim)
    edges = dmesh.compute_incident_entities(topology, marked, tdim, 1)
    fine, parents, parent_facets = dmesh.refine(
        coarse, edges, option=dmesh.RefinementOption.parent_cell_and_facet
    )
    shape = meshed.shape
    regions, facets, *sides = _inherited(
        data,
        fine,
        np.asarray(parents),
        np.asarray(parent_facets, dtype=np.int64),
        [data.facet_tags, *([] if shape is None else [shape.sides])],
    )
    handle = data._replace(
        mesh=fine, cell_tags=regions, facet_tags=facets, ridge_tags=None, peak_tags=None
    )
    return replace(
        meshed,
        handle=handle,
        shape=None if shape is None else shape.refined(*sides),
        cells=fine.topology.index_map(tdim).size_global,
        vertices=fine.topology.index_map(0).size_global,
    )


def _inherited(
    data: Any, fine: Any, parents: Any, parent_facets: Any, facet_tags: list[Any]
) -> list[Any]:
    """Cell tags of a refined mesh and each of its facet tags, from those of its parent mesh.

    ``parents`` and ``parent_facets`` list the children as this process made
    them; the refined mesh numbers its cells anew, and
    ``original_cell_index`` gives the place of each in that list.
    (``dolfinx.mesh.transfer_meshtag`` refuses a mesh with ghost cells.)
    """
    import numpy as np
    from dolfinx import la
    from dolfinx import mesh as dmesh
    from mpi4py import MPI

    old, new = data.mesh.topology, fine.topology
    tdim = new.dim
    new.create_entities(tdim - 1)
    new.create_connectivity(tdim, tdim - 1)
    new.create_connectivity(tdim - 1, tdim)
    cell_map, facet_map = new.index_map(tdim), new.index_map(tdim - 1)
    owned = cell_map.size_local
    before = fine.comm.scan(len(parents), op=MPI.SUM) - len(parents)
    order = np.asarray(new.original_cell_index[:owned]) - before
    if fine.comm.allreduce(
        bool(np.any((order < 0) | (order >= len(parents)))), op=MPI.LOR
    ):  # pragma: no cover - the partition of the parent mesh is kept
        msg = "mesh.adaptive: a refined cell is not on the process of its parent"
        raise SimulationError(msg, ("mesh", "adaptive"))
    parents = parents[order]
    parent_facets = parent_facets.reshape(-1, tdim + 1)[order]

    def by_entity(tags: Any, dim: int) -> Any:
        entities = old.index_map(dim)
        values = np.zeros(entities.size_local + entities.num_ghosts, dtype=np.int32)
        values[tags.indices] = tags.values
        return values

    def tagged(values: Any, dim: int) -> Any:
        found = np.flatnonzero(values).astype(np.int32)
        return dmesh.meshtags(fine, dim, found, values[found].astype(np.int32))

    region = la.vector(cell_map, dtype=np.int32)
    region.array[:owned] = by_entity(data.cell_tags, tdim)[parents]
    region.scatter_forward()

    sides = tdim + 1
    old_facets = old.connectivity(tdim, tdim - 1).array.reshape(-1, sides)[parents]
    new_facets = new.connectivity(tdim, tdim - 1).array.reshape(-1, sides)[:owned]
    kept = parent_facets >= 0
    places = np.take_along_axis(old_facets, np.maximum(parent_facets, 0), 1)

    def on_facets(tags: Any) -> Any:
        if tags is None:  # a model that names no boundary and no interface
            return None
        inherited = np.where(kept, by_entity(tags, tdim - 1)[places], 0)
        values, times = (la.vector(facet_map, dtype=np.int32) for _ in range(2))
        np.maximum.at(values.array, new_facets.ravel(), inherited.ravel())
        times.array[:] = values.array > 0
        for vector in (values, times):  # a facet between two processes gets it from one or both
            vector.scatter_reverse(la.InsertMode.add)
            vector.scatter_forward()
        return tagged(values.array // np.maximum(times.array, 1), tdim - 1)

    return [tagged(region.array, tdim), *map(on_facets, facet_tags)]


# ------------------------------------------------------------------------- measures and quality


def _measures(meshed: MeshedGeometry) -> dict[str, float]:
    """Volume of each region and area of each boundary and interface (length in 2D, SI)."""
    import numpy as np
    from dolfinx.mesh import entities_to_geometry
    from mpi4py import MPI

    data = meshed.handle
    topology = data.mesh.topology
    tdim = topology.dim
    found: dict[str, float] = {}
    for tags, names, dim in (
        (data.cell_tags, meshed.region_tags, tdim),
        (data.facet_tags, {**meshed.boundary_tags, **meshed.interface_tags}, tdim - 1),
    ):
        for name, tag in names.items():
            entities = tags.find(int(tag))
            entities = entities[entities < topology.index_map(dim).size_local]
            size = 0.0
            if entities.size:
                corners = data.mesh.geometry.x[entities_to_geometry(data.mesh, dim, entities)]
                sides = corners[:, 1:] - corners[:, :1]
                gram = np.einsum("nik,njk->nij", sides, sides)
                size = float(np.sqrt(np.linalg.det(gram)).sum()) / (1, 1, 2, 6)[dim]
            found[name] = data.mesh.comm.allreduce(size, op=MPI.SUM)
    return found


def _check_measures(first: dict[str, float], last: dict[str, float]) -> None:
    """Refuse a refined mesh in which a region or a boundary changed size."""
    changed = [
        name for name, size in first.items() if abs(last[name] - size) > MEASURE_TOLERANCE * size
    ]
    if changed:
        msg = (
            "mesh.adaptive: the refined mesh does not keep the size of "
            f"{', '.join(changed)}; please report this as a bug"
        )
        raise SimulationError(msg, ("mesh", "adaptive"))


def refined_quality(meshed: MeshedGeometry) -> dict[str, Any]:
    """Quality report of the refined cells, with the measures of the first mesh (RF-04)."""
    import numpy as np

    from omphys.infrastructure.gmsh.quality import quality_report

    data = meshed.handle
    mesh = data.mesh
    owned = mesh.topology.index_map(mesh.topology.dim).size_local
    corners = mesh.geometry.x[mesh.geometry.dofmaps[0][:owned]]
    tags = np.zeros(owned, dtype=np.int64)
    mine = data.cell_tags.indices < owned
    tags[data.cell_tags.indices[mine]] = data.cell_tags.values[mine]
    gathered = mesh.comm.allgather(
        (
            *simplex_quality(corners),
            tags,
            corners.mean(axis=1),
            mesh.topology.original_cell_index[:owned],
        )
    )
    sicn, gamma, tags, centroids, numbers = (
        np.concatenate(parts) for parts in zip(*gathered, strict=True)
    )
    names = list(meshed.region_tags)
    owner = np.searchsorted(sorted(meshed.region_tags.values()), tags)
    by_tag = sorted(names, key=lambda name: meshed.region_tags[name])
    return quality_report(sicn, gamma, owner, by_tag, numbers, lambda i: centroids[i].tolist())


def simplex_quality(corners: Any) -> tuple[Any, Any]:
    """SICN and gamma, as Gmsh defines them, of triangles or tetrahedra ``(n, dim + 1, 3)``.

    The cells of a refined mesh are never inverted, so SICN is not signed.
    """
    import numpy as np

    pairs = [(i, j) for i in range(corners.shape[1]) for j in range(i)]
    squares = np.stack([((corners[:, i] - corners[:, j]) ** 2).sum(1) for i, j in pairs], axis=1)
    sides = corners[:, 1:] - corners[:, :1]
    if corners.shape[1] == 3:
        area = 0.5 * np.linalg.norm(np.cross(sides[:, 0], sides[:, 1]), axis=1)
        lengths = np.sqrt(squares)
        sicn = 4 * np.sqrt(3) * area / squares.sum(1)
        gamma = 16 * area**2 / (lengths.sum(1) * lengths.prod(1))
        return sicn, gamma
    volume = np.abs(np.linalg.det(sides)) / 6
    ideal = np.array([[1, 0, 0], [0.5, np.sqrt(3) / 2, 0], [0.5, np.sqrt(3) / 6, np.sqrt(2 / 3)]])
    jacobian = np.linalg.solve(ideal, sides)
    norms = [np.linalg.norm(m, axis=(1, 2)) for m in (jacobian, np.linalg.inv(jacobian))]
    faces = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))
    surface = sum(
        0.5
        * np.linalg.norm(
            np.cross(corners[:, b] - corners[:, a], corners[:, c] - corners[:, a]), axis=1
        )
        for a, b, c in faces
    )
    centre = np.linalg.solve(sides, 0.5 * (sides**2).sum(2)[:, :, None])[:, :, 0]
    gamma = 3 * (3 * volume / surface) / np.linalg.norm(centre, axis=1)
    return 3 / (norms[0] * norms[1]), gamma

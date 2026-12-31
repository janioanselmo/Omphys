r"""Refuse a step without storage where nothing fixes the value of a scalar field (ADR 0086).

Conduction acts on the gradient of a temperature, so with fluxes and sources alone a constant
may be added to the solution: the matrix is singular, and a direct solver divides by the
round-off of its last pivot and returns 1e14 K with no other sign of it. Each part of the domain
needs something that acts on the value: a prescribed value, convection, radiation, a reaction, a
contact with a part that has one. In a transient step the storage of a physics keeps the value from
the one before; a physics without it (``quasi_static``: electric currents) is solved again at each
instant and needs the same as in a stationary step.

A *part* is what the mesh joins by a vertex, plus what contact interfaces and periodic
conditions join. It is held if a degree of freedom of it is prescribed. Otherwise the residual
:math:`R(u; v)` is asked twice, with no matrix and nothing compiled:

- in the direction of a constant :math:`w` of the part, :math:`\partial_u R(u; v)[w] = 0` for
  every :math:`v`: the constant may be added to any solution;
- tested with a constant, :math:`\partial_u R(u; w) = 0`: the balance of the whole part,
  what enters less what leaves, does not depend on the field. This one sees the fluxes alone
  where the conductivity changes with the temperature, and a species in a closed flow.

Either one makes the Jacobian singular for every :math:`u`. UFL answers it: the
gradient of :math:`w` is taken as zero, so only the terms in the value of the field are left; a
term counts for the parts its cells or facets are in. Terms that cancel
only in number, not in symbols, are taken as holding the part: the check may miss a loose part (two
surfaces that radiate only to each other), never refuse a held one. In a transient step a
coefficient that is zero now may not be later (the time, a global variable that an event sets, a
value from a co-simulation): only the constants of the model file count as zero there.

dolfinx and UFL are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from omphys.application.ports import SimulationError
from omphys.domain.shared import Identifier
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.free_level import _connected

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext


@dataclass(frozen=True, slots=True)
class Block:
    """An equation of the field: that of the whole field, or of a part between contacts.

    Parameters
    ----------
    residual : ufl.Form
        ``R(u; v)``, linear in its one test function. Without the terms of the contacts, which
        act on the jump and hold no value.
    unknown : dolfinx.fem.Function
        The field in it.
    space : dolfinx.fem.FunctionSpace
        The space of the prescribed values.
    conditions : sequence of dolfinx.fem.DirichletBC
        The prescribed values on ``space``.
    cells : array or None, optional
        The cell of the mesh of the context of each cell of ``space``; ``None``: the same.
    """

    residual: Any
    unknown: Any
    space: Any
    conditions: Sequence[Any]
    cells: Any = None


def require_level(
    context: FenicsxContext, blocks: Sequence[Block], others: Iterable[Any] = ()
) -> None:
    """Raise if fluxes alone act on a part of the domain of a scalar field. Collective.

    Parameters
    ----------
    context : FenicsxContext
        The context of the physics, on the whole of its mesh.
    blocks : sequence of Block
        The equations of the field.
    others : iterable of dolfinx.fem.Function, optional
        Unknowns solved in the same system. A balance that reads one of them may be held through
        it, so then only what both questions above say of a part that reads none counts.

    Raises
    ------
    SimulationError
        Naming the parts that nothing holds and what to give.
    """
    advice = context.setup.interface.level_advice
    if not advice:
        return
    import numpy as np
    from mpi4py import MPI

    comm = context.mesh.comm
    part_of, count = _parts(context)
    held = np.zeros(count, dtype=np.int32)
    for block in blocks:
        cells = np.asarray(block.space.dofmap.list)
        prescribed = np.zeros(int(cells.max(initial=-1)) + 1, dtype=bool)
        for condition in block.conditions:
            dofs, _ = condition.dof_indices()
            prescribed[dofs[dofs < len(prescribed)]] = True
        touched = np.flatnonzero(prescribed[cells].any(axis=1))
        held[part_of[touched if block.cells is None else block.cells[touched]]] = 1
    comm.Allreduce(MPI.IN_PLACE, held, op=MPI.MAX)
    if held.all():
        return
    shifted, balanced = _acting(context, blocks, tuple(others), part_of, count)
    acting = np.stack([shifted, balanced]).astype(np.int32)
    comm.Allreduce(MPI.IN_PLACE, acting, op=MPI.MAX)
    loose = (held == 0) & (acting.min(axis=0) == 0)
    if loose.any():
        raise SimulationError(_refusal(context, part_of, loose, advice))


def _parts(context: FenicsxContext) -> tuple[Any, int]:
    """Return the part of each local cell, ghosts included, and the number of parts."""
    import numpy as np
    from mpi4py import MPI

    mesh = context.mesh
    dim = mesh.topology.dim
    vertices = mesh.topology.connectivity(dim, 0)
    count = vertices.num_nodes  # none, on a process without cells of a sub-mesh
    rows = np.asarray(vertices.array).reshape(count, len(vertices.array) // count if count else 1)
    labels, count = _connected(rows, mesh.topology.index_map(0), mesh.comm)
    part_of = labels[rows[:, 0]] if len(rows) else np.zeros(0, dtype=np.int64)
    names = np.arange(count)
    for constraint in context.model.constraints_of(str(context.setup.label)):
        cells = _beside(context, constraint.boundaries)
        met = np.zeros(count, dtype=np.int32)
        met[part_of[cells]] = 1
        mesh.comm.Allreduce(MPI.IN_PLACE, met, op=MPI.MAX)
        joined = np.unique(names[met > 0])
        if len(joined):
            names[np.isin(names, joined)] = joined[0]
    _, names = np.unique(names, return_inverse=True)
    names = names.reshape(-1)
    return names[part_of], int(names.max(initial=-1)) + 1


def _beside(context: FenicsxContext, boundaries: Iterable[Identifier]) -> Any:
    """Return the local cells with a facet on some outer boundaries."""
    import numpy as np

    facets = [context.facet_tags.find(context.facet_tag(name)) for name in boundaries]
    return _cells_of(context.mesh, np.concatenate(facets))


def _cells_of(mesh: Any, facets: Any) -> Any:
    """Return the local cells of some facets."""
    import numpy as np

    topology = mesh.topology
    dim = topology.dim
    topology.create_connectivity(dim - 1, dim)
    links = topology.connectivity(dim - 1, dim)
    facets = np.asarray(facets, dtype=np.int64)
    first, end = links.offsets[facets], links.offsets[facets + 1]  # one cell, or two
    return np.unique(np.concatenate([links.array[first], links.array[end - 1]]))


def _acting(
    context: FenicsxContext,
    blocks: Sequence[Block],
    others: tuple[Any, ...],
    part_of: Any,
    count: int,
) -> tuple[Any, Any]:
    """Return which parts a term in the value of the field acts on, asked in the two ways.

    First that of a constant added to the field, then that of the balance of the part.
    """
    import numpy as np
    import ufl
    from dolfinx import fem

    shifted, balanced = np.zeros(count, dtype=bool), np.zeros(count, dtype=bool)
    alone = np.ones(count, dtype=bool)  # parts whose balance reads no other unknown
    fixed = context.fixed if isinstance(context.step, Transient) else None
    for block in blocks:
        residual = _without_zeros(block.residual, fixed)
        constant = fem.Function(block.unknown.function_space)
        [test] = [a for a in residual.arguments() if a.number() == 0]
        change = _uniform(ufl.derivative(residual, block.unknown, constant), constant)
        balance = _uniform(ufl.replace(residual, {test: constant}), constant)
        _mark(context, block, change, part_of, shifted)
        _mark(context, block, _by(balance, block.unknown), part_of, balanced)
        for other in others:
            crossed = np.zeros(count, dtype=bool)
            _mark(context, block, _by(balance, other), part_of, crossed)
            alone &= ~crossed
    if others:  # a constant that the field may take can still move the others
        shifted[:] = True
        balanced |= ~alone
    return shifted, balanced


def _by(form: Any, unknown: Any) -> Any:
    """Return the derivative of a form of no test function by an unknown, worked out."""
    import ufl
    from ufl.algorithms import expand_derivatives

    return expand_derivatives(ufl.derivative(form, unknown))


def _uniform(form: Any, constant: Any) -> Any:
    """Work out the derivatives of a form and take those in space of ``constant`` as zero."""
    import ufl
    from ufl.algorithms import expand_derivatives
    from ufl.classes import Grad
    from ufl.corealg.traversal import unique_pre_traversal

    form = expand_derivatives(form)
    zeros = {}
    for integral in form.integrals():
        for node in unique_pre_traversal(integral.integrand()):
            root = node
            while isinstance(root, Grad):
                [root] = root.ufl_operands
            if root is not node and root == constant:
                zeros[node] = ufl.zero(node.ufl_shape)
    return ufl.replace(form, zeros) if zeros else form


def _without_zeros(form: Any, fixed: Sequence[Any] | None = None) -> Any:
    """Replace the constants that are zero by zero: a term they multiply holds nothing.

    With ``fixed``, only those among them; the others may change during the step.
    """
    import numpy as np
    import ufl
    from dolfinx import fem

    known = None if fixed is None else {id(c) for c in fixed}
    zeros = {
        c: ufl.as_ufl(0) if c.ufl_shape == () else ufl.zero(c.ufl_shape)
        for c in form.constants()
        if isinstance(c, fem.Constant)
        and (known is None or id(c) in known)
        and not np.any(c.value)
    }
    return ufl.replace(form, zeros) if zeros else form


def _mark(context: FenicsxContext, block: Block, form: Any, part_of: Any, acting: Any) -> None:
    """Mark the parts that the integrals of a form are over."""
    if form.empty():
        return
    for integral in form.integrals():
        cells = _cells_under(context, block, integral)
        if cells is None:  # over something this check does not follow: it may hold any part
            acting[:] = True
            return
        acting[part_of[cells]] = True


def _cells_under(context: FenicsxContext, block: Block, integral: Any) -> Any:
    """Return the cells of the context's mesh that an integral touches; ``None`` if unknown."""
    import numpy as np
    from dolfinx import mesh as dmesh

    mesh, parents = context.mesh, None
    domain = integral.ufl_domain()
    if domain != mesh.ufl_domain():
        mesh, parents = block.space.mesh, block.cells
        if parents is None or domain != mesh.ufl_domain():
            return None
    kind = integral.integral_type()
    width = {"cell": 1, "exterior_facet": 2, "interior_facet": 4}.get(kind)
    if width is None:
        return None
    dim = mesh.topology.dim
    data, where = integral.subdomain_data(), integral.subdomain_id()
    if where in ("everywhere", "otherwise"):
        if kind == "cell":
            cells = np.arange(mesh.topology.index_map(dim).size_local, dtype=np.int32)
        elif kind == "exterior_facet":
            mesh.topology.create_connectivity(dim - 1, dim)
            cells = _cells_of(mesh, dmesh.exterior_facet_indices(mesh.topology))
        else:
            return None
        return cells if parents is None else parents[cells]
    tags = where if isinstance(where, tuple) else (where,)
    found = [np.zeros(0, dtype=np.int32)]
    if hasattr(data, "find"):
        for tag in tags:
            entities = data.find(int(tag))
            found.append(entities if kind == "cell" else _cells_of(mesh, entities))
    elif isinstance(data, list | tuple):
        for tag, entities in data:
            if int(tag) in {int(t) for t in tags}:
                rows = np.asarray(entities).reshape(-1, width)
                found.append(rows[:, 0])
                if width == 4:
                    found.append(rows[:, 2])
    else:
        return None
    cells = np.concatenate(found)
    return cells if parents is None else parents[cells]


def _refusal(context: FenicsxContext, part_of: Any, loose: Any, advice: str) -> str:
    """Say which parts nothing holds and what to give. Collective."""
    import numpy as np

    setup = context.setup
    comm = context.mesh.comm
    field = str(setup.interface.variables[0].name).replace("_", " ")
    tags = context.cell_tags
    region = np.full(len(part_of), -1, dtype=np.int64)
    region[tags.indices] = tags.values
    middles = context.mesh.geometry.x[context.mesh.geometry.dofmaps[0][:, 0]]
    names: list[str] = []
    for part in np.flatnonzero(loose):
        mine = part_of == part
        for name in context.regions():
            tag = context.region_tag(name)
            here = mine & (region == tag)
            there = ~mine & (region == tag)
            inside, outside, points = zip(
                *comm.allgather((bool(here.any()), bool(there.any()), middles[here][:1].tolist())),
                strict=True,
            )
            if not any(inside):
                continue
            text = f"region {name}"
            if any(outside):  # the region has several pieces: say which
                at = next(p for p in points if p)[0]
                axes = context.model.geometry.space.coordinates
                place = ", ".join(f"{a} = {x:.3g} m" for a, x in zip(axes, at, strict=False))
                text = f"the piece of region {name} at {place}"
            names.append(text)
    where = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    later = "" if setup.quasi_static else ", or solve a transient step"
    gap = (
        " If it should touch the rest of the model, look for a gap between them in the geometry."
        if not loose.all()
        else ""
    )
    if isinstance(context.step, Transient):
        return (
            f"nothing fixes the {field} of {where}: only fluxes and sources act there and the "
            f"physics stores nothing in time, so any constant may be added to it and a transient "
            f"step has no single solution at any instant. Give {advice} there.{gap}"
        )
    return (
        f"nothing fixes the {field} of {where}: only fluxes and sources act there, so any "
        f"constant may be added to it and a stationary step has no single solution. Give "
        f"{advice} there{later}.{gap}"
    )

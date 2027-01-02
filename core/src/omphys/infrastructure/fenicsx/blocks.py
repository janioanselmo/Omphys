r"""Fields broken along contact interfaces: sub-meshes per continuity group and block systems.

ADR 0020, option J2. A physics with a condition of kind ``CONTACT`` (a
thermal contact resistance) has a field that jumps across those interfaces,
which no single continuous space represents. The regions are grouped into
*continuity groups* (regions joined by faces that are not on a contact
interface, :func:`~omphys.domain.geometry.continuity_groups`); each group gets
a sub-mesh of the parent mesh (``dolfinx.mesh.create_submesh``, ghost cells
included) on which the formulation builds its own space.

Every form is integrated on the **parent** mesh: the spaces live on the
sub-meshes, and dolfinx maps the integration entities to them through the
entity maps (``fem.form(..., entity_maps=...)``). A formulation is called once
per group with a :class:`GroupContext`, whose measures and degrees of freedom
cover only that group: ``dx`` over its regions, ``ds`` over its exterior facets
(one subdomain id per boundary and group), ``boundary_dofs`` on its sub-mesh.
The coupling across the contact interfaces is a bilinear form over ``dS`` whose
``'+'`` side (the first region of the interface) and ``'-'`` side use the
spaces of different groups; :func:`split_blocks` splits it into the blocks of
the system

.. math::

    \begin{bmatrix} A_{00} & \cdots & A_{0n} \\ \vdots & & \vdots \\
    A_{n0} & \cdots & A_{nn} \end{bmatrix}
    \begin{bmatrix} u_0 \\ \vdots \\ u_n \end{bmatrix} =
    \begin{bmatrix} b_0 \\ \vdots \\ b_n \end{bmatrix},

with the group's own forms on the diagonal. Nothing here knows a physics: the
same machinery serves any scalar or vector field, and the block machinery of
the monolithic coupling of ADR 0018 too, whose blocks are the physics of a
coupled group (each on its own space) instead of the continuity groups of one
field: :func:`block_norms` splits a residual of such a system by block, so each
physics is judged in its own units. dolfinx and ufl are imported inside the
functions.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.geometry import check_contact_separates, continuity_groups
from omphys.domain.physics import PhysicsSetup
from omphys.domain.physics.parameters import ParameterValue
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.infrastructure.fenicsx.context import FenicsxContext

__all__ = [
    "BlockForms",
    "BrokenField",
    "GroupContext",
    "add_forms",
    "bcs_by_block",
    "block_action",
    "block_norms",
    "contact_flows",
    "contact_interfaces",
    "split_blocks",
    "split_vector",
]


@dataclass(slots=True)
class BlockForms:
    """A linear problem split into blocks, ``sum_j a[i][j](u_j, v_i) = L[i](v_i)``.

    What the time scheme and Newton's method need of a broken field (one block
    per continuity group); the single-field counterpart is
    :class:`~omphys.infrastructure.fenicsx.context.LinearForms`.

    Parameters
    ----------
    field_name : str
        Name of the solved field.
    spaces : list
        The space of each block (on its group's sub-mesh).
    a : list of list
        UFL bilinear forms, ``None`` for an empty block; the coupling across the
        contact interfaces is in the off-diagonal blocks (and added to the diagonal).
    L : list
        UFL linear form of each block.
    bcs : list
        Dirichlet conditions of every block.
    entity_maps : list
        Entity maps of the sub-meshes, for compiling the forms.
    mesh : Any
        The parent mesh, where every form is integrated.
    measures : list
        Volume measure of each block's group (``GroupContext.dx()``).
    """

    field_name: str
    spaces: list[Any]
    a: list[list[Any | None]]
    L: list[Any]
    bcs: list[Any]
    entity_maps: list[Any]
    mesh: Any
    measures: list[Any] = field(default_factory=list)


def block_action(a: Sequence[Sequence[Any | None]], u: Sequence[Any]) -> list[Any]:
    """Row ``i`` of ``sum_j a[i][j](u_j, v_i)``: the action of a block matrix on functions.

    Every row needs at least one block (a group's own form is on the diagonal).
    """
    import ufl

    rows = []
    for row in a:
        acted = add_forms(
            *(None if block is None else ufl.action(block, u[j]) for j, block in enumerate(row))
        )
        if acted is None:  # pragma: no cover - the diagonal is never empty
            msg = "a block row without any form"
            raise ValueError(msg)
        rows.append(acted)
    return rows


def block_norms(vector: Any, spaces: Sequence[Any]) -> list[float]:
    """Euclidean norm of each block of a block vector, the same on every process.

    Parameters
    ----------
    vector : Any
        PETSc vector of kind ``"mpi"`` over ``spaces`` (one vector, the owned
        entries of block 0, then of block 1, ..., on each process), such as the
        residual of a block :class:`~omphys.infrastructure.fenicsx.nonlinear.NewtonSolver`.
    spaces : sequence
        The space of each block, in order.

    Returns
    -------
    list of float
        The norm of each block, in the unit of its rows, summed over the processes.
    """
    import math
    from itertools import pairwise

    import numpy as np
    from mpi4py import MPI

    local = vector.getArray(readonly=True)
    sizes = [V.dofmap.index_map.size_local * V.dofmap.index_map_bs for V in spaces]
    offsets = np.cumsum([0, *sizes])
    squares = np.array([float(np.dot(local[a:b], local[a:b])) for a, b in pairwise(offsets)])
    total = spaces[0].mesh.comm.allreduce(squares, op=MPI.SUM)
    return [math.sqrt(float(value)) for value in total]


def bcs_by_block(spaces: Sequence[Any], bcs: Sequence[Any]) -> list[list[Any]]:
    """Return the Dirichlet conditions of each block (those whose space is in its space).

    ``dolfinx.fem.bcs_by_block`` with the C++ spaces, which is what a condition
    reports as its space (the Python spaces fail on it in dolfinx 0.11).
    """
    from dolfinx.fem import bcs_by_block as by_block

    grouped: list[list[Any]] = by_block([getattr(V, "_cpp_object", V) for V in spaces], bcs)
    return grouped


def contact_interfaces(setup: PhysicsSetup) -> tuple[Identifier, ...]:
    """Interfaces of a physics setup with a condition that breaks the field, in condition order."""
    names: list[Identifier] = []
    for condition in setup.boundary_conditions:
        if setup.interface.boundary_condition_type(condition.type).kind.breaks_field:
            names.extend(b for b in condition.boundaries if b not in names)
    return tuple(names)


class BrokenField:
    """Continuity groups of a physics, their sub-meshes and the contexts that formulate on them.

    Building it sets the parent context's :attr:`~FenicsxContext.entity_maps`,
    so :meth:`FenicsxContext.form` compiles forms on the sub-meshes' spaces.
    Collective: every MPI process must build it.

    Parameters
    ----------
    context : FenicsxContext
        Context of the physics on the whole mesh.
    contacts : sequence of Identifier
        Interfaces where the field may jump (see :func:`contact_interfaces`).

    Raises
    ------
    SimulationError
        If a contact interface separates nothing: its two regions are joined
        by continuous faces (see
        :func:`~omphys.domain.geometry.check_contact_separates`).
    """

    def __init__(self, context: FenicsxContext, contacts: Sequence[Identifier]) -> None:
        import numpy as np
        from dolfinx import mesh as dmesh

        self.parent = context
        self.contacts = tuple(contacts)
        regions = context.model.regions_of(context.setup)
        groups = continuity_groups(regions, self._joined(context, contacts))
        sides = [(name, *context.interface_sides(name)) for name in contacts]
        try:
            check_contact_separates(groups, sides)
        except InvariantViolationError as error:
            raise SimulationError(str(error)) from error
        self.groups: tuple[tuple[Identifier, ...], ...] = groups
        """The continuity groups, each in the model's region order."""
        topology = context.mesh.topology
        tdim = topology.dim
        topology.create_connectivity(tdim, tdim - 1)
        topology.create_connectivity(tdim - 1, tdim)
        facet_map = topology.index_map(tdim - 1)
        facets = facet_map.size_local + facet_map.num_ghosts
        cell_facets = topology.connectivity(tdim, tdim - 1)
        per_cell = int(context.mesh.ufl_domain().ufl_cell().num_facets)
        parent_facets = np.asarray(cell_facets.array).reshape(-1, per_cell)
        self.submeshes: list[Any] = []
        self.parent_cells: list[Any] = []
        """For each group, the parent cell of each sub-mesh cell (local and ghost)."""
        self.facet_tags: list[Any] = []
        """For each group, the parent's facet tags carried to its sub-mesh."""
        cell_tags = context.cell_tags
        for group in groups:
            tags = [context.region_tag(r) for r in group]
            cells = np.sort(cell_tags.indices[np.isin(cell_tags.values, tags)]).astype(np.int32)
            submesh, entity_map, _, _ = dmesh.create_submesh(context.mesh, tdim, cells)
            sub = submesh.topology
            sub.create_connectivity(tdim, tdim - 1)
            sub.create_connectivity(tdim - 1, tdim)
            sub_cells = sub.index_map(tdim).size_local + sub.index_map(tdim).num_ghosts
            parents = np.asarray(
                entity_map.sub_topology_to_topology(np.arange(sub_cells, dtype=np.int32), False),
                dtype=np.int32,
            )
            # A sub-mesh cell keeps its parent's vertex order, so local facet k is the same.
            # A process may hold no cell of a group (its sub-mesh is empty there).
            own = np.asarray(sub.connectivity(tdim, tdim - 1).array).reshape(-1, per_cell)
            to_sub = np.full(facets, -1, dtype=np.int32)
            to_sub[parent_facets[parents].ravel()] = own.ravel()
            mapped = to_sub[context.facet_tags.indices]
            keep = mapped >= 0
            order = np.argsort(mapped[keep])
            self.facet_tags.append(
                dmesh.meshtags(
                    submesh,
                    tdim - 1,
                    mapped[keep][order],
                    np.asarray(context.facet_tags.values[keep][order], dtype=np.int32),
                )
            )
            self.submeshes.append(submesh)
            self.parent_cells.append(parents)
            context.entity_maps.append(entity_map)
        self.exterior_data = self._exterior_data(context)
        """Exterior-facet integration data of every (outer boundary, group) pair, for ``ds``."""
        self.contexts = tuple(GroupContext(context, self, g) for g in range(len(groups)))
        """One context per group, in the order of :attr:`groups`."""

    def gather(self, functions: Sequence[Any], whole: Any) -> Any:
        """Put the groups' functions (in order) into ``whole``, on the parent mesh; return it.

        ``whole`` is discontinuous Lagrange of the groups' degree and shape, so nothing is
        lost and the jumps stay.
        """
        import numpy as np

        for function, parents in zip(functions, self.parent_cells, strict=True):
            own = np.arange(len(parents), dtype=np.int32)
            whole.interpolate(function, cells0=own, cells1=parents)
        return whole

    def exterior_id(self, tag: int, group: int) -> int:
        """Subdomain id, in :attr:`exterior_data`, of an outer boundary's facets in a group."""
        return tag * len(self.groups) + group

    def group_of(self, region: Identifier) -> int:
        """Index of the continuity group of a region."""
        return next(g for g, group in enumerate(self.groups) if region in group)

    def _exterior_data(self, context: FenicsxContext) -> list[tuple[int, Any]]:
        """``(id, entities)`` of the exterior facets of each outer face in each group.

        The outer faces are the model's outer boundaries and, for a physics on
        part of the regions (ADR 0025), its one-sided interfaces, which are
        exterior facets of its sub-mesh.
        """
        import numpy as np
        from dolfinx import fem

        topology = context.mesh.topology
        cell_map = topology.index_map(topology.dim)
        group = np.full(cell_map.size_local + cell_map.num_ghosts, -1, dtype=np.int64)
        for index, parents in enumerate(self.parent_cells):
            group[parents] = index
        data: list[tuple[int, Any]] = []
        names = list(context.model.geometry.boundary_names)
        if context.view is not None:
            names.extend(Identifier(name) for name in context.view.one_sided)
        for name in names:
            if str(name) not in context.meshed.boundary_tags and str(name) not in (
                context.meshed.interface_tags
            ):  # pragma: no cover - mesher tags all
                continue
            tag = context.facet_tag(name)
            entities = fem.compute_integration_domains(
                fem.IntegralType.exterior_facet, topology, context.facet_tags.find(tag)
            )
            pairs = np.asarray(entities, dtype=np.int32).reshape(-1, 2)
            for index in range(len(self.groups)):
                chosen = pairs[group[pairs[:, 0]] == index]
                data.append((self.exterior_id(tag, index), chosen.ravel().copy()))
        return sorted(data, key=lambda item: item[0])

    @staticmethod
    def _joined(
        context: FenicsxContext, contacts: Sequence[Identifier]
    ) -> list[tuple[Identifier, Identifier]]:
        """Pairs of regions sharing an interior facet off the contact interfaces, on every rank."""
        import numpy as np

        topology = context.mesh.topology
        tdim = topology.dim
        topology.create_connectivity(tdim - 1, tdim)
        cell_map = topology.index_map(tdim)
        region = np.full(cell_map.size_local + cell_map.num_ghosts, -1, dtype=np.int64)
        region[context.cell_tags.indices] = context.cell_tags.values
        connectivity = topology.connectivity(tdim - 1, tdim)
        offsets = np.asarray(connectivity.offsets)
        interior = np.flatnonzero(np.diff(offsets) == 2)
        broken = np.concatenate(
            [context.facet_tags.find(context.interface_tag(n)) for n in contacts]
            or [np.array([], dtype=np.int32)]
        )
        interior = np.setdiff1d(interior, broken)
        cells = np.asarray(connectivity.array)
        first = region[cells[offsets[interior]]]
        second = region[cells[offsets[interior] + 1]]
        differ = (first != second) & (first >= 0) & (second >= 0)
        pairs_here = zip(first[differ], second[differ], strict=True)
        local = {(int(min(a, b)), int(max(a, b))) for a, b in pairs_here}
        pairs = set().union(*context.mesh.comm.allgather(local))
        names = {int(tag): Identifier(name) for name, tag in context.meshed.region_tags.items()}
        return [(names[a], names[b]) for a, b in sorted(pairs) if a in names and b in names]


class GroupContext(FenicsxContext):
    """The context of one continuity group of a broken field (ADR 0020, J2).

    The same as the parent's (mesh, tags, material fields, time, ``dS``),
    except that :meth:`function_space` builds spaces on the group's sub-mesh,
    :meth:`regions` are the group's, :meth:`dx` and :meth:`ds` integrate over
    the group's cells and exterior facets only, and :meth:`region_cells`,
    :meth:`boundary_facets` and :meth:`boundary_dofs` are those of the sub-mesh. A formulation's
    ``stationary`` called with it gives the group's diagonal block.

    Parameters
    ----------
    parent : FenicsxContext
        The context on the whole mesh.
    broken : BrokenField
        The groups and sub-meshes.
    index : int
        Which group.
    """

    def __init__(self, parent: FenicsxContext, broken: BrokenField, index: int) -> None:
        """Share the parent's state; the measures and spaces become the group's."""
        super().__init__(parent.model, parent.meshed, parent.setup, parent.step)
        self._updates = parent._updates
        self._clocks = parent._clocks
        self._followers = parent._followers
        self._field_conditions = parent._field_conditions
        self._used_properties = parent._used_properties
        self._optional_properties = parent._optional_properties
        self.fixed = parent.fixed
        self.entity_maps = parent.entity_maps
        for shared in ("time", "radius", "coordinates", "_interface_data"):
            self.__dict__[shared] = getattr(parent, shared)  # the same UFL objects in every form
        self.parent = parent
        self.broken = broken
        self.index = index
        self.submesh = broken.submeshes[index]
        self.sub_facet_tags = broken.facet_tags[index]

    def regions(self) -> tuple[Identifier, ...]:
        """Return the group's regions where the physics applies."""
        group = self.broken.groups[self.index]
        return tuple(r for r in self.model.regions_of(self.setup) if r in group)

    def function_space(self, element: Any) -> Any:
        """Return a dolfinx function space on the group's sub-mesh."""
        from dolfinx import fem

        return fem.functionspace(self.submesh, element)

    def dx(self, regions: Iterable[Identifier] = ()) -> Any:
        """Volume measure over the given regions inside the group (all of its own when empty)."""
        import ufl

        wanted = tuple(regions) or self.regions()
        tags = tuple(self.region_tag(r) for r in wanted if r in self.regions())
        if not tags:  # none of them in this group: a tag no cell has
            tags = (max(int(t) for t in self.meshed.region_tags.values()) + 1,)
        measure = ufl.Measure(
            "dx", domain=self.mesh, subdomain_data=self.cell_tags, metadata=self.quadrature
        )
        return self._weighted(measure(tags))

    def ds(self, boundaries: Iterable[Identifier]) -> Any:
        """Surface measure over the group's exterior facets of some outer boundaries."""
        import ufl

        data = self.broken.exterior_data
        measure = ufl.Measure(
            "ds", domain=self.mesh, subdomain_data=data, metadata=self.quadrature
        )
        ids = tuple(self.broken.exterior_id(self.facet_tag(b), self.index) for b in boundaries)
        return self._weighted(measure(ids))

    def spread(
        self,
        totals: Sequence[ParameterValue],
        boundaries: Sequence[Identifier],
        what: str,
        degree: int = 1,
    ) -> list[Any]:
        """Densities of totals over the faces of every group, whose areas count together."""
        return self.parent.spread(totals, boundaries, what, degree)

    def exterior_subdomain(self, name: Identifier) -> tuple[int, Any]:
        """Subdomain id and data of the group's exterior facets of an outer face."""
        return self.broken.exterior_id(self.facet_tag(name), self.index), (
            self.broken.exterior_data
        )

    def region_cells(self, region: Identifier) -> Any:
        """Cells of the group's sub-mesh in a region (none for a region of another group)."""
        import numpy as np

        parents = self.broken.parent_cells[self.index]
        return np.flatnonzero(np.isin(parents, super().region_cells(region))).astype(np.int32)

    def boundary_facets(self, boundaries: Iterable[Identifier]) -> Any:
        """Facets of the group's sub-mesh on some boundaries or interfaces."""
        import numpy as np

        return np.concatenate(
            [self.sub_facet_tags.find(self.facet_tag(b)) for b in boundaries]
        ).astype(np.int32)


def _replace_arguments(
    form: Any, trials: Sequence[Any], tests: Sequence[Any], row: int | None, column: int | None
) -> Any | None:
    """Keep the test function ``row`` and trial function ``column``; zero the others."""
    import ufl

    mapping: dict[Any, Any] = {}
    for index, test in enumerate(tests):
        if row is not None and index != row:
            mapping[test] = ufl.zero(test.ufl_shape)
    for index, trial in enumerate(trials):
        if column is not None and index != column:
            mapping[trial] = ufl.zero(trial.ufl_shape)
    split = ufl.replace(form, mapping)
    return split if split.integrals() else None


def split_blocks(form: Any, trials: Sequence[Any], tests: Sequence[Any]) -> list[list[Any | None]]:
    """Split a bilinear form over several spaces into its blocks.

    Parameters
    ----------
    form : Any
        UFL bilinear form whose arguments are among ``trials`` and ``tests``
        (e.g. a contact term coupling two groups across ``dS``); ``None`` gives
        empty blocks.
    trials, tests : sequence
        The trial and test functions of each block row and column.

    Returns
    -------
    list of list
        ``blocks[i][j]``: the part with test ``i`` and trial ``j``, or ``None``.
    """
    size = len(tests)
    if form is None:
        return [[None] * len(trials) for _ in range(size)]
    return [
        [_replace_arguments(form, trials, tests, i, j) for j in range(len(trials))]
        for i in range(size)
    ]


def split_vector(form: Any, tests: Sequence[Any]) -> list[Any | None]:
    """Split a linear form (or a residual) over several test spaces into its rows."""
    if form is None:
        return [None] * len(tests)
    return [_replace_arguments(form, (), tests, i, None) for i in range(len(tests))]


def contact_flows(
    broken: BrokenField,
    residuals: Sequence[Any | None],
    tests: Sequence[Any],
    component: int | None = None,
) -> list[tuple[str, str, str, float]]:
    """Consistent flow leaving each side of each contact interface, summed over the processes.

    The interior-facet terms of each group's residual on the contact
    interface, tested with 1: for a contact term ``h (u_a - u_b)(v_a - v_b) dS``
    at the solution that is ``∫ h (u_a - u_b) dS`` leaving the first region
    ``a``, and its opposite leaving ``b``. In a time step the residual weighs the
    two time levels (``θ C(u^{n+1}) + (1 - θ) C(u^n)``), so the flow refers to
    the same instant as the outer flows. It is what each group's residual
    exchanges through the interface, so with the outer flows it closes each
    group's balance exactly.

    Parameters
    ----------
    broken : BrokenField
        The groups.
    residuals : sequence
        The residual of each group at the solution: a linear form in that
        group's test function (``None`` for none).
    tests : sequence
        The test function of each group.
    component : int or None, optional
        For a vector field, the component whose flow is wanted: the residual is tested with
        the unit vector of that axis instead of 1. ``None`` for a scalar field.

    Returns
    -------
    list of (str, str, str, float)
        Interface, the region the flow leaves, the region it enters and the
        flow (unit of the residual): for each contact interface in order, its
        first region first.
    """
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.reaction import component_of

    context = broken.parent
    comm = context.mesh.comm
    values = []
    for name in broken.contacts:
        tag = context.interface_tag(name)
        first, second = context.interface_sides(name)
        for side, other in ((first, second), (second, first)):
            group = broken.group_of(side)
            row = residuals[group]
            integrals = []
            for integral in [] if row is None else row.integrals():
                where = integral.subdomain_id()
                ids = where if isinstance(where, tuple) else (where,)
                if integral.integral_type() == "interior_facet" and tag in ids:
                    integrals.append(integral.reconstruct(subdomain_id=tag))
            local = 0.0
            if integrals:
                space = tests[group].ufl_function_space()
                size, c = component_of(space, component)
                one = fem.Function(space)
                one.x.array[c::size] = 1.0
                tested = ufl.replace(ufl.Form(integrals), {tests[group]: one})
                local = float(fem.assemble_scalar(context.form(tested)))
            flow = float(comm.allreduce(local, MPI.SUM))
            values.append((str(name), str(side), str(other), flow))
    return values


def add_forms(*forms: Any | None) -> Any | None:
    """Sum the forms that are not ``None``; ``None`` if all are."""
    present = [f for f in forms if f is not None]
    if not present:
        return None
    total = present[0]
    for form in present[1:]:
        total = total + form
    return total

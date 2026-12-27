r"""Rigid motions that nothing holds, found before a static solve.

A static vector problem such as elasticity gives no force against a rigid motion: it is the
supports (prescribed components, periodic sides, springs) that make its matrix regular. If
they leave a motion free, the matrix is singular, and a direct solver returns, without a
word, whatever its round-off pivots give (a displacement of 1e9 m, or a plausible one when
the loads happen to balance). :class:`SupportCheck` says so before the solve.

The null space of such an operator is known: it is made of the rigid motions of each *part*
of the mesh whose cells are joined by facets (:func:`~.free_level.parts_by_facets`) that the
supports do not feel. Parts that share only a point or, in 3D, an edge move together there and
can turn about it. So nothing is read off the factorisation. With the coefficients :math:`c` of
the motions of every part, each about its own centre and scaled by its size:

1. the values of the motions at the prescribed degrees of freedom, :math:`D c = 0`, part by
   part (a singular value decomposition of at most 6 columns), and then the equal values of
   the parts at the nodes they share: first against the parts already held, one by one, then
   together for those that are left. In a supported model nothing is left here, and the check
   ends: it assembles nothing;
2. the values at the dependent degrees of freedom of a periodic condition (ADR 0052) must
   be the ones the condition gives them;
3. of what is left, the energy :math:`c^T a(r_i, r_j) c` in the bilinear form, which holds the
   springs, must be zero. It is integrated with the motions as functions, not taken from the
   matrix: the strain of a rigid motion cancels at each quadrature point, so the round-off
   is of order ``eps^2`` of the elastic energy instead of ``eps``, and a soft spring is not
   mistaken for none. Only this depends on the time, through the stiffness of the springs:
   :attr:`SupportCheck.varies` says that it must be repeated at every instant.

A formulation opts in with ``rigid_motions`` (:class:`RigidMotionsOf`). Every process takes
the same decision: the ranks are computed on one and broadcast. dolfinx is imported inside
the functions.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx.constraints import PeriodicSpace, copy_owned
from omphys.infrastructure.fenicsx.free_level import _reduced, bodies, parts_by_facets
from omphys.infrastructure.fenicsx.mixed import FieldView

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext, LinearForms

__all__ = [
    "Piece",
    "RigidMotions",
    "RigidMotionsOf",
    "SupportCheck",
    "supports_of_groups",
    "supports_of_one",
]

HELD_VALUE = 1.0e-8
"""Smallest singular value, over the largest, of the prescribed values of a motion that is held:
the size of a support over that of its body."""

HELD_ENERGY = 1.0e-14
"""Smallest energy of a motion that springs hold, relative to that of a strain of the same
size (or to the stiffest spring): below it the solution has no correct digit left."""

WEAK_ENERGY = 1.0e-6
"""The same, below which a motion is held but the user is told how weakly: a soft spring, or a
curved joint without tangential stiffness, held only by the facets that stand for the curve."""

HINGED_PARTS = 300
"""Most parts, beyond those apart from each other, that are told apart at points and edges: a
porous mesh of voxels may have any number, and those left free are solved for together."""

LISTED = 4
"""Bodies named in one message."""


@dataclass(frozen=True, slots=True)
class RigidMotions:
    """The motions of a vector field that its internal forces do not resist.

    Parameters
    ----------
    axes : tuple of str
        Name of each component of the field, along the first coordinates of the mesh.
    translations : tuple of int
        Components along which a uniform value costs nothing.
    rotations : mapping of str to (int, int)
        By the name of its axis, the components ``(i, j)`` of each rotation that costs
        nothing: ``u_i = -x_j``, ``u_j = x_i``.
    advice : str
        What to do about a free motion, a sentence for the message.
    large_rotations : bool, optional
        The equations hold for large rotations: the load may then stop a rotation that is
        free at the start (a pendulum), so a free rotation alone is a note, not an error.
    """

    axes: tuple[str, ...]
    translations: tuple[int, ...]
    rotations: Mapping[str, tuple[int, int]]
    advice: str
    large_rotations: bool = False

    @property
    def count(self) -> int:
        """Number of motions of a body."""
        return len(self.translations) + len(self.rotations)

    def at(self, points: Any) -> Any:
        """Return the values ``(points, components, motions)`` at points ``(n, 3)``."""
        import numpy as np

        values = np.zeros((len(points), len(self.axes), self.count))
        for k, axis in enumerate(self.translations):
            values[:, axis, k] = 1.0
        for k, (i, j) in enumerate(self.rotations.values(), start=len(self.translations)):
            values[:, i, k], values[:, j, k] = -points[:, j], points[:, i]
        return values


class RigidMotionsOf(Protocol):
    """Optional part of a ``FenicsxFormulation``: the motions its supports must stop."""

    def rigid_motions(self, context: FenicsxContext, setup: PhysicsSetup) -> RigidMotions | None:
        """Return the motions without internal force, ``None`` where there are none.

        Called before a solve without inertia. The bilinear form of ``stationary`` must hold
        every term that resists them (springs), and be symmetric and not negative on them.

        Parameters
        ----------
        context : FenicsxContext
            The same context given to ``stationary``.
        setup : PhysicsSetup
            The physics being formulated.
        """
        ...


class Piece:
    """The displacement on one function space: the whole field, or a group of a broken one.

    Parameters
    ----------
    space : Any
        The space of the unknown (mixed with ``primary``).
    bcs : sequence
        Its Dirichlet conditions.
    primary : int or None, optional
        The field's sub-space in a mixed space.
    periodic : PeriodicSpace or None, optional
        Its periodic conditions.
    cells : array of int or None, optional
        Cell of the context's mesh of each cell of the space's mesh; ``None`` if the same.
    """

    def __init__(
        self,
        space: Any,
        bcs: Sequence[Any],
        primary: int | None = None,
        periodic: PeriodicSpace | None = None,
        cells: Any = None,
    ) -> None:
        """Collapse the space, label its nodes by body and measure the bodies. Collective."""
        import numpy as np
        from mpi4py import MPI

        self.space = space
        self.periodic = periodic
        self.view = FieldView(space, primary, "motion")
        field = self.view.space
        self.size = field.dofmap.index_map_bs
        self.owned = field.dofmap.index_map.size_local * self.size
        labels, self.count = bodies(field)
        self.labels = labels[:: self.size]
        """Part of each local node; one of them, the same on every process, where several meet."""
        dofs = np.asarray(field.dofmap.list)
        self.cell_labels = self.labels[dofs[:, 0]]
        self.links = np.zeros((0, 2), dtype=np.int64)
        """Where parts meet without a common facet: local node, another part than its label."""
        self.hinged: set[int] = set()
        """The parts that meet others so, on every process."""
        self.unchecked = 0
        """Number of parts, where there are too many hinges to look for (:data:`HINGED_PARTS`)."""
        apart = self.count
        parts, count = parts_by_facets(field.mesh)
        if count > apart + HINGED_PARTS:
            self.unchecked = count
        elif count > apart:
            self.count, self.cell_labels = count, parts
            self._link(field, dofs, parts)
        self.nodes = field.tabulate_dof_coordinates()
        rows = [np.asarray(bc.dof_indices()[0]) for bc in self.view.conditions(list(bcs))]
        fixed = np.unique(np.concatenate([*rows, np.array([], dtype=np.int64)])).astype(np.int64)
        self.fixed = fixed[fixed < self.owned]
        """The prescribed components of this process (``size * node + component``)."""
        self.cells = cells
        low = np.full((self.count, 3), np.inf)
        high = np.full((self.count, 3), -np.inf)
        for nodes, about in ((slice(None), self.labels), (self.links[:, 0], self.links[:, 1])):
            np.minimum.at(low, about, self.nodes[nodes])
            np.maximum.at(high, about, self.nodes[nodes])
        comm = field.mesh.comm
        low, high = _reduced(low, comm, MPI.MIN), _reduced(high, comm, MPI.MAX)
        self.low, self.high = low.min(axis=0), high.max(axis=0)
        self.centres = (low + high) / 2
        self.radii = np.linalg.norm(high - low, axis=1) / 2

    def _link(self, field: Any, dofs: Any, parts: Any) -> None:
        """Label the nodes by the parts of their cells and list where parts meet. Collective."""
        import numpy as np
        from dolfinx import la

        index_map = field.dofmap.index_map
        chosen = la.vector(index_map, 1, dtype=np.float64)
        chosen.array[dofs] = parts[:, None]
        chosen.scatter_forward()  # the choice of the owner
        self.labels = chosen.array.astype(np.int64)
        cells, places = np.nonzero(self.labels[dofs] != parts[:, None])
        self.links = np.unique(np.stack([dofs[cells, places], parts[cells]], axis=1), axis=0)
        ends = np.unique([self.labels[self.links[:, 0]], self.links[:, 1]]).tolist()
        self.hinged = set().union(*field.mesh.comm.allgather(ends))

    def local(self, nodes: Any, about: Any = None) -> Any:
        """Coordinates of nodes about the centre of their part, or of ``about``, over its size."""
        about = self.labels[nodes] if about is None else about
        return (self.nodes[nodes] - self.centres[about]) / self.radii[about, None]

    def regions(self, context: FenicsxContext) -> list[set[int]]:
        """Return the tags of the regions of each body, on every process. Collective."""
        import numpy as np

        mesh = context.mesh
        cell_map = mesh.topology.index_map(mesh.topology.dim)
        tags = np.full(cell_map.size_local + cell_map.num_ghosts, -1, dtype=np.int64)
        tags[context.cell_tags.indices] = context.cell_tags.values
        tags = tags if self.cells is None else tags[self.cells]
        size = len(self.cell_labels)
        pairs = np.unique(np.stack([self.cell_labels, tags[:size]], axis=1), axis=0).tolist()
        found: list[set[int]] = [set() for _ in range(self.count)]
        for body, tag in (pair for part in mesh.comm.allgather(pairs) for pair in part):
            if tag >= 0:
                found[body].add(tag)
        return found


Energy = Callable[[Sequence[Any], Sequence[Any]], Any]
"""``energy(u, v)``: the bilinear form at two functions per piece, a UFL form without arguments."""


def supports_of_one(
    context: FenicsxContext,
    motions: RigidMotions | None,
    forms: LinearForms,
    periodic: PeriodicSpace | None = None,
    terms: Sequence[Any] = (),
) -> SupportCheck | None:
    """Return the check of a field on one space, of bilinear form ``forms.a``.

    ``terms`` are further bilinear forms that act on it.
    """
    if motions is None:
        return None
    import ufl

    def energy(u: Sequence[Any], v: Sequence[Any]) -> Any:
        return sum(
            (ufl.action(ufl.action(term, u[0]), v[0]) for term in terms),
            ufl.action(ufl.action(forms.a, u[0]), v[0]),
        )

    piece = Piece(forms.space, forms.bcs, forms.primary, periodic)
    return SupportCheck(context, motions, [piece], energy)


def supports_of_groups(
    context: FenicsxContext,
    motions: RigidMotions | None,
    pieces: Sequence[Piece],
    a: Sequence[Sequence[Any | None]],
) -> SupportCheck | None:
    """Return the check of a field broken on interfaces, one piece per group.

    ``a`` are the blocks of its bilinear form, with the springs across the interfaces.
    """
    if motions is None:
        return None
    import ufl

    from omphys.infrastructure.fenicsx.blocks import add_forms, block_action

    def energy(u: Sequence[Any], v: Sequence[Any]) -> Any:
        rows = zip(block_action(a, u), v, strict=True)
        return add_forms(*(ufl.action(row, w) for row, w in rows))

    return SupportCheck(context, motions, pieces, energy)


class SupportCheck:
    """The motions that the prescribed values leave free, and whether anything stops them.

    Parameters
    ----------
    context : FenicsxContext
        The context of the physics.
    motions : RigidMotions
        What its internal forces do not resist.
    pieces : sequence of Piece
        The displacement, on one space or on several.
    energy : callable
        The bilinear form (:data:`Energy`), which holds the springs.
    """

    def __init__(
        self,
        context: FenicsxContext,
        motions: RigidMotions,
        pieces: Sequence[Piece],
        energy: Energy,
    ) -> None:
        """Find the motions that the prescribed and the periodic values leave. Collective."""
        import numpy as np

        self.context = context
        self.motions = motions
        self.pieces = pieces
        comm = context.mesh.comm
        parts = [_unprescribed(piece, motions, comm) for piece in pieces]
        free = np.zeros((sum(len(part) for part in parts), sum(part.shape[1] for part in parts)))
        self._energy: _Energy | None = None
        if free.shape[1]:
            row = column = 0
            for part in parts:
                free[row : row + part.shape[0], column : column + part.shape[1]] = part
                row, column = row + part.shape[0], column + part.shape[1]
            fields = _Fields(context, motions, pieces)
            if any(piece.periodic is not None for piece in pieces):
                free = free @ _shared_null_space(fields.mismatch(free), comm)
            if free.shape[1]:
                self._energy = _Energy(fields, energy)
        self.free = free

    @property
    def varies(self) -> bool:
        """Whether the answer depends on the time: a motion that only springs of k(t) stop."""
        return self._energy is not None and self._energy.varies

    def __call__(self) -> str | None:
        """Raise if a rigid motion of a part is free, at the context's time. Collective.

        Returns
        -------
        str or None
            A warning, where the solution may still exist: a rotation free only at the start
            (:attr:`RigidMotions.large_rotations`), a motion almost free (:data:`WEAK_ENERGY`),
            or hinges too many to check (:data:`HINGED_PARTS`).

        Raises
        ------
        SimulationError
            Naming the parts, their free motions and what to do.
        """
        import numpy as np

        motions, free = self.motions, self.free
        if self._energy is None:
            return self._unchecked()
        still, weak = _by_energy(self._energy, free)
        if weak.shape[1] and not still.shape[1]:
            return (
                f"{self._described(free @ weak)} against almost no resistance (below "
                f"{WEAK_ENERGY:g} of the stiffness of the solid): the displacement may be large "
                f"and is less accurate. {motions.advice}"
            )
        free = free @ still
        if not free.shape[1]:
            return self._unchecked()
        certain = free
        if motions.large_rotations:  # only a translation is free whatever the load does
            turning = np.arange(len(free)) % motions.count >= len(motions.translations)
            certain = free @ _null_space(free[turning], HELD_VALUE)
        found = self._described(certain if certain.size else free)
        if certain.shape[1]:
            msg = (
                f"{found}: the displacement is undetermined and the matrix singular, even if the "
                f"loads balance. {motions.advice}"
            )
            raise SimulationError(msg)
        return (
            f"{found} until the load has turned it: the first iterations are singular, and the "
            f"solution, if it converges, depends on them. {motions.advice}"
        )

    def _described(self, free: Any) -> str:
        """Say which parts move and how."""
        return "; ".join(_described(self.context, self.motions, self.pieces, free))

    def _unchecked(self) -> str | None:
        """Say that hinges were not looked for, where there are too many."""
        count = sum(piece.unchecked for piece in self.pieces)
        if not count or not self.motions.rotations:
            return None
        return (
            f"the mesh has {count} parts that touch others only at points or along edges, too "
            "many to check that none of them turns freely there: look at the largest displacement"
        )


def _null_space(rows: Any, tolerance: float) -> Any:
    """Return an orthonormal basis (columns) of the null space of ``rows``.

    Singular values up to ``tolerance`` times the largest, or 1 if that is larger, are null.
    """
    import numpy as np

    size = rows.shape[1]
    padded = np.concatenate([rows, np.zeros((size, size))])  # one singular value per column
    _, values, right = np.linalg.svd(padded, full_matrices=False)
    return right[values <= tolerance * max(1.0, float(values.max(initial=0.0)))].T


def _shared_null_space(rows: Any, comm: Any) -> Any:
    """Return :func:`_null_space` of rows spread over the processes, on each one. Collective."""
    import numpy as np

    factors = comm.gather(np.linalg.qr(rows, mode="r") if len(rows) else rows, root=0)
    found = None if factors is None else _null_space(np.concatenate(factors), HELD_VALUE)
    return comm.bcast(found, root=0)


def _unprescribed(piece: Piece, motions: RigidMotions, comm: Any) -> Any:
    """Return a basis (columns) of the motions of the parts that the prescribed values allow.

    One row per part and motion. The parts agree where they meet. Collective.
    """
    import numpy as np

    nodes, components = np.divmod(piece.fixed, piece.size)
    values = motions.at(piece.local(nodes))[np.arange(len(nodes)), components]
    about = piece.labels[nodes]
    order = np.argsort(about, kind="stable")
    parts = np.split(values[order], np.searchsorted(about[order], np.arange(1, piece.count)))
    sent = [np.linalg.qr(p, mode="r") if len(p) else p for p in parts], _meetings(piece, motions)
    received = comm.gather(sent, root=0)
    result = None
    if received is not None:
        bases = [
            _null_space(np.concatenate(of_part), HELD_VALUE)
            for of_part in zip(*(rows for rows, _ in received), strict=True)
        ]
        result = _agreeing(bases, [link for _, links in received for link in links])
    return comm.bcast(result, root=0)


Meeting = tuple[int, int, Any]
"""Parts ``a`` and ``b`` and rows ``(R_a, R_b)``: they agree if ``R_a c_a + R_b c_b = 0``."""


def _meetings(piece: Piece, motions: RigidMotions) -> list[Meeting]:
    """Return the conditions of the nodes of this process where two parts meet."""
    import numpy as np

    nodes, others = piece.links.T
    owners = piece.labels[nodes]
    ours, theirs = (motions.at(piece.local(nodes, about)) for about in (owners, others))
    rows = np.concatenate([ours, -theirs], axis=2)  # (nodes, components, motions of both)
    found = []
    for a, b in np.unique(np.stack([owners, others], axis=1), axis=0).tolist():
        of_both = rows[(owners == a) & (others == b)].reshape(-1, rows.shape[2])
        found.append((a, b, np.linalg.qr(of_both, mode="r")))
    return found


def _agreeing(bases: list[Any], meetings: Sequence[Meeting]) -> Any:
    """Return the motions of all the parts, of those in ``bases``, that agree where they meet.

    A part that meets one already held loses the motions that would part them, and may then
    hold others: this settles most models at 6 columns a time. The parts still free are solved
    for together, in groups that meet.
    """
    import numpy as np

    size = bases[0].shape[0]
    around: dict[int, list[tuple[int, Any]]] = defaultdict(list)  # the other part, its rows
    for a, b, rows in meetings:
        around[a].append((b, rows[:, size:]))
        around[b].append((a, rows[:, :size]))
    held = [part for part in around if not bases[part].shape[1]]
    while held:
        for other, rows in around[held.pop()]:
            if bases[other].shape[1]:
                bases[other] = bases[other] @ _null_space(rows @ bases[other], HELD_VALUE)
                if not bases[other].shape[1]:
                    held.append(other)
    columns = []
    waiting = {part: None for part in range(len(bases)) if bases[part].shape[1]}
    while waiting:
        group, new = [], [next(iter(waiting))]
        while new:
            part = new.pop()
            if part in waiting:
                del waiting[part]
                group.append(part)
                new.extend(other for other, _ in around[part])
        ends = np.cumsum([0, *(bases[part].shape[1] for part in group)])
        place = {part: slice(*ends[i : i + 2]) for i, part in enumerate(group)}
        met = [link for link in meetings if link[0] in place and link[1] in place]
        conditions = []
        for a, b, rows in met:
            row = np.zeros((len(rows), ends[-1]))
            row[:, place[a]] = rows[:, :size] @ bases[a]
            row[:, place[b]] = rows[:, size:] @ bases[b]
            conditions.append(row)
        free = _null_space(np.concatenate(conditions), HELD_VALUE) if met else np.eye(ends[-1])
        whole = np.zeros((len(bases) * size, free.shape[1]))
        for part in group:
            whole[part * size : (part + 1) * size] = bases[part] @ free[place[part]]
        columns.append(whole)
    return np.concatenate([np.zeros((len(bases) * size, 0)), *columns], axis=1)


class _Fields:
    """The motions as dolfinx functions, one per piece."""

    def __init__(
        self, context: FenicsxContext, motions: RigidMotions, pieces: Sequence[Piece]
    ) -> None:
        import numpy as np

        self.context = context
        self.motions = motions
        self.pieces = pieces
        self.values = [
            motions.at(piece.local(np.arange(len(piece.nodes)))) for piece in pieces
        ]  # (nodes, components, motions)
        self.offsets = np.cumsum([0, *(piece.count for piece in pieces)]) * motions.count

    def new(self) -> list[Any]:
        """Return a zero function on the space of each piece."""
        from dolfinx import fem

        return [fem.Function(piece.space) for piece in self.pieces]

    def fill(self, functions: Sequence[Any], coefficients: Any) -> None:
        """Set the functions to the motion of the given coefficients (one per body and motion)."""
        import numpy as np

        for function, piece, values, start in zip(
            functions, self.pieces, self.values, self.offsets[:-1], strict=True
        ):
            own = coefficients[start : start + piece.count * self.motions.count]
            by_node = own.reshape(piece.count, -1)[piece.labels]
            self._put(function, piece, np.einsum("nck,nk->nc", values, by_node))

    def stretch(self, functions: Sequence[Any]) -> None:
        """Set the functions to one uniform strain, of values up to 1, along the first axis."""
        import numpy as np

        low = np.min([piece.low for piece in self.pieces], axis=0)
        high = np.max([piece.high for piece in self.pieces], axis=0)
        for function, piece in zip(functions, self.pieces, strict=True):
            values = np.zeros((len(piece.nodes), piece.size))
            values[:, 0] = (piece.nodes[:, 0] - low[0]) / np.linalg.norm(high - low)
            self._put(function, piece, values)

    @staticmethod
    def _put(function: Any, piece: Piece, values: Any) -> None:
        """Give a function the values of the field at the nodes."""
        from dolfinx import fem

        field = fem.Function(piece.view.space)
        field.x.array[:] = values.ravel()
        piece.view.put(field, function)

    def mismatch(self, free: Any) -> Any:
        """Return how far each motion (column) is from the periodic conditions, by unknown."""
        import numpy as np
        from dolfinx import fem

        functions = self.new()
        rows = [np.zeros((0, free.shape[1]))]
        for piece, own in zip(self.pieces, functions, strict=True):
            if piece.periodic is None:
                continue
            tied = fem.Function(piece.periodic.space)
            found = np.zeros((piece.owned, free.shape[1]))
            for column in range(free.shape[1]):
                self.fill(functions, free[:, column])
                copy_owned(tied, own)
                piece.periodic.complete(tied, offset=False)
                found[:, column] = tied.x.array[: piece.owned] - own.x.array[: piece.owned]
            rows.append(found[np.any(found != 0, axis=1)])
        return np.concatenate(rows)


class _Energy:
    """The bilinear form on motions, its integrals apart by kind, compiled once."""

    def __init__(self, fields: _Fields, energy: Energy) -> None:
        import ufl

        self.fields = fields
        self.u, self.v = fields.new(), fields.new()
        whole = energy(self.u, self.v)
        kinds: dict[bool, list[Any]] = {}
        for integral in whole.integrals():
            kinds.setdefault(integral.integral_type() == "cell", []).append(integral)
        context = fields.context
        time = vars(context).get("time")  # absent if nothing asked for it
        self.forms = []
        """Each compiled form, and whether it depends on the time."""
        for integrals in kinds.values():
            form = ufl.Form(integrals)
            follows = time is not None and any(c is time for c in form.constants())
            self.forms.append((context.form(form), follows))
        self.varies = any(follows for _, follows in self.forms)
        self._strained: float | None = None

    def total(self, form: Any) -> float:
        """Integrate a form over the processes."""
        from dolfinx import fem
        from mpi4py import MPI

        comm = self.fields.context.mesh.comm
        return float(comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM))

    @property
    def strained(self) -> float:
        """The energy of one uniform strain, the scale of the others; at the first time asked."""
        if self._strained is None:
            for functions in (self.u, self.v):
                self.fields.stretch(functions)
            self._strained = abs(sum(self.total(form) for form, _ in self.forms))
        return self._strained

    def acting(self, motion: Any, floor: float) -> list[Any]:
        """Return the forms above ``floor`` at a motion.

        One that does not and never changes is not asked for again (the volume's).
        """
        for functions in (self.u, self.v):
            self.fields.fill(functions, motion)
        found = [(form, follows, abs(self.total(form)) > floor) for form, follows in self.forms]
        self.forms = [(form, follows) for form, follows, acts in found if acts or follows]
        return [form for form, _, acts in found if acts]


def _by_energy(energy: _Energy, free: Any) -> tuple[Any, Any]:
    """Return the combinations of the motions ``free`` without energy, and those with little.

    As columns of coefficients of the columns of ``free``. Collective.
    """
    import numpy as np

    fields, strained = energy.fields, energy.strained
    scale = HELD_ENERGY * strained
    size = free.shape[1]
    # A form that is not negative and vanishes at a combination of them all vanishes at each:
    # the volume's, without foundations, always; then only the interfaces are integrated.
    acting = energy.acting(free @ np.cos(1.0 + np.arange(size)), scale)
    if not acting:
        return np.eye(size), np.zeros((size, 0))
    matrix = np.zeros((size, size))
    for i in range(size):
        fields.fill(energy.u, free[:, i])
        for j in range(i, size):
            fields.fill(energy.v, free[:, j])
            matrix[i, j] = matrix[j, i] = sum(energy.total(form) for form in acting)
    values, vectors = np.linalg.eigh(matrix)
    values = np.abs(values)
    still = values <= max(scale, HELD_ENERGY * float(values.max()))
    weak = ~still & (values <= WEAK_ENERGY * strained)
    comm = fields.context.mesh.comm
    found: tuple[Any, Any] = comm.bcast((vectors[:, still], vectors[:, weak]), root=0)
    return found


def _described(
    context: FenicsxContext, motions: RigidMotions, pieces: Sequence[Piece], free: Any
) -> list[str]:
    """Say which bodies move and how, bodies that move together in one phrase. Collective."""
    import numpy as np

    size = motions.count
    regions = [tags for piece in pieces for tags in piece.regions(context)]
    hinged = [part in piece.hinged for piece in pieces for part in range(piece.count)]
    centres = np.concatenate([piece.centres for piece in pieces])
    names = [(context.region_tag(r), str(r)) for r in context.model.regions_of(context.setup)]
    basis, _, _ = np.linalg.svd(free, full_matrices=False)
    count = len(regions)
    projector = (basis @ basis.T).reshape(count, size, count, size)
    linked = np.abs(projector).max(axis=(1, 3)) > HELD_VALUE
    waiting = [body for body in range(count) if linked[body, body]]
    phrases = []
    while waiting:
        group, new = set(), {waiting[0]}
        while new:
            group |= new
            new = {int(b) for a in new for b in np.flatnonzero(linked[a])} - group
        waiting = [body for body in waiting if body not in group]
        tags = set().union(*(regions[body] for body in group))
        own = [name for tag, name in names if tag in tags]
        what = f"region{'s' if len(own) > 1 else ''} {', '.join(own)}"
        if any(tags & regions[body] for body in range(count) if body not in group):
            centre = ", ".join(
                f"{x:.4g}" for x in centres[min(group)][: context.mesh.geometry.dim]
            )
            what = f"the part of {what} centred at ({centre}) m"
        if any(hinged[body] for body in group):
            what += ", touching others only at a point or along an edge,"
        ways = _ways(motions, [basis.reshape(count, size, -1)[body] for body in sorted(group)])
        phrases.append(f"{what} can move without deforming ({', '.join(ways)})")
    if len(phrases) > LISTED:
        phrases = [*phrases[:LISTED], f"and {len(phrases) - LISTED} more parts"]
    return phrases


def _ways(motions: RigidMotions, moving: Sequence[Any]) -> list[str]:
    """Name the motions of a group of bodies: ``translation along x``, ``rotation about z``.

    ``moving`` holds, for each body, the coefficients (rows) of the free motions (columns).
    """
    import numpy as np

    shifts = len(motions.translations)
    straight = []  # translations: the combinations that do not turn the body
    for body in moving:
        columns = body[:shifts]
        if shifts < len(body):
            _, values, right = np.linalg.svd(body[shifts:])
            rank = int((values > HELD_VALUE).sum())
            columns = columns @ right[rank:].T
        straight.append(columns)
    turns = np.concatenate([body[shifts:] for body in moving], axis=1)
    axes = [motions.axes[i] for i in motions.translations]
    return [
        *_directions("translation along", axes, np.concatenate(straight, axis=1)),
        *_directions("rotation about", list(motions.rotations), turns),
    ]


def _directions(what: str, axes: Sequence[str], vectors: Any) -> list[str]:
    """Name the span of some vectors (columns): by axis where it holds one, else by direction."""
    import numpy as np

    if not vectors.size:
        return []
    left, values, _ = np.linalg.svd(vectors, full_matrices=False)
    span = left[:, values > HELD_VALUE]
    inside = [i for i in range(len(axes)) if np.linalg.norm(span[i]) > 1 - 1e-6]
    names = [f"{what} {axes[i]}" for i in inside]
    rest = span.copy()
    rest[inside] = 0.0
    left, values, _ = np.linalg.svd(rest, full_matrices=False)
    for vector in left[:, values > 1e-3].T:
        size = np.abs(vector)  # the first of the largest is positive, whatever the round-off
        vector = vector * np.sign(vector[np.argmax(size > 0.999 * size.max())])
        rounded: Any = np.round(vector, 3)
        along = ", ".join(f"{x + 0.0:.2g}" for x in rounded)
        names.append(f"{what} ({along})")
    return names

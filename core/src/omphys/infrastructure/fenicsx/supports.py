r"""Rigid motions that nothing holds, found before a static solve.

A static vector problem such as elasticity gives no force against a rigid motion: it is the
supports (prescribed components, periodic sides, springs) that make its matrix regular. If
they leave a motion free, the matrix is singular, and a direct solver returns, without a
word, whatever its round-off pivots give (a displacement of 1e9 m, or a plausible one when
the loads happen to balance). :func:`require_supports` says so before the solve.

The null space of such an operator is known: it is made of the rigid motions of each *body*
(a part of the mesh joined by shared nodes, :func:`~.free_level.bodies`) that the supports
do not feel. So nothing is read off the factorisation. With the coefficients :math:`c` of
the motions of every body, each about its own centre and scaled by its size:

1. the values of the motions at the prescribed degrees of freedom, :math:`D c = 0`, body by
   body (a singular value decomposition of at most 6 columns). In a supported model nothing
   is left here, and the check ends: it assembles nothing;
2. the values at the dependent degrees of freedom of a periodic condition (ADR 0052) must
   be the ones the condition gives them;
3. of what is left, the energy :math:`c^T a(r_i, r_j) c` in the bilinear form, which holds the
   springs, must be zero. It is integrated with the motions as functions, not taken from the
   matrix: the strain of a rigid motion cancels at each quadrature point, so the round-off
   is of order ``eps^2`` of the elastic energy instead of ``eps``, and a soft spring is not
   mistaken for none.

A formulation opts in with ``rigid_motions`` (:class:`RigidMotionsOf`). Every process takes
the same decision: the ranks are computed on one and broadcast. dolfinx is imported inside
the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx.constraints import PeriodicSpace, copy_owned
from omphys.infrastructure.fenicsx.free_level import _reduced, bodies
from omphys.infrastructure.fenicsx.mixed import FieldView

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext, LinearForms

__all__ = ["Piece", "RigidMotions", "RigidMotionsOf", "require_supports", "supports_of_one"]

HELD_VALUE = 1.0e-8
"""Smallest singular value, over the largest, of the prescribed values of a motion that is held:
the size of a support over that of its body."""

HELD_ENERGY = 1.0e-14
"""Smallest energy of a motion that springs hold, relative to that of a strain of the same
size (or to the stiffest spring): below it the solution has no correct digit left."""

WEAK_ENERGY = 1.0e-6
"""The same, below which a motion is held but the user is told how weakly: a soft spring, or a
curved joint without tangential stiffness, held only by the facets that stand for the curve."""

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
        """Body of each local node."""
        self.nodes = field.tabulate_dof_coordinates()
        rows = [np.asarray(bc.dof_indices()[0]) for bc in self.view.conditions(list(bcs))]
        fixed = np.unique(np.concatenate([*rows, np.array([], dtype=np.int64)])).astype(np.int64)
        self.fixed = fixed[fixed < self.owned]
        """The prescribed components of this process (``size * node + component``)."""
        self.cells = cells
        self.cell_labels = self.labels[np.asarray(field.dofmap.list)[:, 0]]
        low = np.full((self.count, 3), np.inf)
        high = np.full((self.count, 3), -np.inf)
        np.minimum.at(low, self.labels, self.nodes)
        np.maximum.at(high, self.labels, self.nodes)
        comm = field.mesh.comm
        low, high = _reduced(low, comm, MPI.MIN), _reduced(high, comm, MPI.MAX)
        self.low, self.high = low.min(axis=0), high.max(axis=0)
        self.centres = (low + high) / 2
        self.radii = np.linalg.norm(high - low, axis=1) / 2

    def local(self, nodes: Any) -> Any:
        """Coordinates of some nodes about the centre of their body, over its size."""
        about = self.labels[nodes]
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
) -> str | None:
    """Apply :func:`require_supports` to a field on one space, of bilinear form ``forms.a``.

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
    return require_supports(context, motions, [piece], energy)


def supports_of_groups(
    context: FenicsxContext,
    motions: RigidMotions | None,
    pieces: Sequence[Piece],
    a: Sequence[Sequence[Any | None]],
) -> str | None:
    """Apply :func:`require_supports` to a field broken on interfaces, one piece per group.

    ``a`` are the blocks of its bilinear form, with the springs across the interfaces.
    """
    if motions is None:
        return None
    import ufl

    from omphys.infrastructure.fenicsx.blocks import add_forms, block_action

    def energy(u: Sequence[Any], v: Sequence[Any]) -> Any:
        rows = zip(block_action(a, u), v, strict=True)
        return add_forms(*(ufl.action(row, w) for row, w in rows))

    return require_supports(context, motions, pieces, energy)


def require_supports(
    context: FenicsxContext, motions: RigidMotions, pieces: Sequence[Piece], energy: Energy
) -> str | None:
    """Raise if a rigid motion of a body is free (module docstring). Collective.

    Returns
    -------
    str or None
        A warning, where the solution may still exist: a rotation free only at the start
        (:attr:`RigidMotions.large_rotations`), or a motion almost free (:data:`WEAK_ENERGY`).

    Raises
    ------
    SimulationError
        Naming the bodies, their free motions and what to do.
    """
    import numpy as np

    comm = context.mesh.comm
    blocks = [_unprescribed(piece, motions, comm) for piece in pieces]
    total = sum(block.shape[1] for part in blocks for block in part)
    if not total:
        return None
    free = np.zeros((sum(piece.count for piece in pieces) * motions.count, total))
    row = column = 0
    for block in (block for part in blocks for block in part):
        free[row : row + block.shape[0], column : column + block.shape[1]] = block
        row, column = row + block.shape[0], column + block.shape[1]
    fields = _Fields(context, motions, pieces)
    if any(piece.periodic is not None for piece in pieces):
        free = free @ _shared_null_space(fields.mismatch(free), comm)
    if free.shape[1]:
        still, weak = _by_energy(fields, free, energy)
        if weak.shape[1] and not still.shape[1]:
            found = "; ".join(_described(context, motions, pieces, free @ weak))
            return (
                f"{found} against almost no resistance (below {WEAK_ENERGY:g} of the stiffness of "
                f"the solid): the displacement may be large and is less accurate. {motions.advice}"
            )
        free = free @ still
    if not free.shape[1]:
        return None
    certain = free
    if motions.large_rotations:  # only a translation is free whatever the load does
        turning = np.arange(len(free)) % motions.count >= len(motions.translations)
        certain = free @ _null_space(free[turning], HELD_VALUE)
    found = "; ".join(_described(context, motions, pieces, certain if certain.size else free))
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


def _unprescribed(piece: Piece, motions: RigidMotions, comm: Any) -> list[Any]:
    """Return, for each body, a basis of the motions that vanish where values are prescribed."""
    import numpy as np

    nodes, components = np.divmod(piece.fixed, piece.size)
    values = motions.at(piece.local(nodes))[np.arange(len(nodes)), components]
    about = piece.labels[nodes]
    order = np.argsort(about, kind="stable")
    parts = np.split(values[order], np.searchsorted(about[order], np.arange(1, piece.count)))
    factors = comm.gather([np.linalg.qr(p, mode="r") if len(p) else p for p in parts], root=0)
    found = None
    if factors is not None:
        found = [
            _null_space(np.concatenate(of_body), HELD_VALUE)
            for of_body in zip(*factors, strict=True)
        ]
    result: list[Any] = comm.bcast(found, root=0)
    return result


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


def _by_energy(fields: _Fields, free: Any, energy: Energy) -> tuple[Any, Any]:
    """Return the combinations of the motions ``free`` without energy, and those with little.

    As columns of coefficients of the columns of ``free``. Collective.
    """
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    comm = fields.context.mesh.comm
    u, v = fields.new(), fields.new()
    whole = energy(u, v)
    kinds: dict[bool, list[Any]] = {}
    for integral in whole.integrals():
        kinds.setdefault(integral.integral_type() == "cell", []).append(integral)
    parts = [fields.context.form(ufl.Form(integrals)) for integrals in kinds.values()]

    def total(form: Any) -> float:
        return float(comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM))

    for functions in (u, v):
        fields.stretch(functions)
    strained = abs(sum(total(form) for form in parts))
    scale = HELD_ENERGY * strained
    size = free.shape[1]
    # A form that is not negative and vanishes at a combination of them all vanishes at each:
    # the volume's, without foundations, always; then only the interfaces are integrated.
    for functions in (u, v):
        fields.fill(functions, free @ np.cos(1.0 + np.arange(size)))
    acting = [form for form in parts if abs(total(form)) > scale]
    if not acting:
        return np.eye(size), np.zeros((size, 0))
    matrix = np.zeros((size, size))
    for i in range(size):
        fields.fill(u, free[:, i])
        for j in range(i, size):
            fields.fill(v, free[:, j])
            matrix[i, j] = matrix[j, i] = sum(total(form) for form in acting)
    values, vectors = np.linalg.eigh(matrix)
    values = np.abs(values)
    still = values <= max(scale, HELD_ENERGY * float(values.max()))
    weak = ~still & (values <= WEAK_ENERGY * strained)
    found: tuple[Any, Any] = comm.bcast((vectors[:, still], vectors[:, weak]), root=0)
    return found


def _described(
    context: FenicsxContext, motions: RigidMotions, pieces: Sequence[Piece], free: Any
) -> list[str]:
    """Say which bodies move and how, bodies that move together in one phrase. Collective."""
    import numpy as np

    size = motions.count
    regions = [tags for piece in pieces for tags in piece.regions(context)]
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
        vector = vector * np.sign(vector[np.argmax(np.abs(vector))])
        along = ", ".join(f"{x + 0.0:.2g}" for x in np.round(vector, 3))
        names.append(f"{what} ({along})")
    return names

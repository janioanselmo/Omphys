r"""The level of a region that nothing but far weaker surroundings hold (ADR 0089).

A piece of metal inside an insulator takes its potential from the currents that the insulator
carries, which are small. In the matrix, the row of a node on its surface adds the conductances of
both sides, and in double precision the sum keeps 16 digits: with a contrast of 1e12 between them,
four are left of those that decide the potential of the metal, and with 1e16 none. The direct
solver and the iterative one then return a wrong potential for the metal, and no other sign of it.
A metal that touches an electrode is held by its own conductance, and is right. So it is with
temperatures, concentrations and permittivities, and with a whole body held by a film far weaker
than its conduction.

**Where it may happen** is read in the matrix (:func:`weakly_held`), so no physics declares
anything. Unknowns joined by entries above a threshold form a *part*; the sum of the entries of
:math:`A` inside it, :math:`g`, is what holds its level. The threshold goes down by
:data:`STRIDE` at a time, which finds parts inside parts. What the round-off of the matrix does to
the level of a part of :math:`n` unknowns out of :math:`N`, in :math:`d` dimensions, is taken as

.. math::

    \epsilon \sqrt{n}\, N^{1/d}\, \frac{\max_i A_{ii}}{g}\, \frac{\max |u|}{\max u - \min u} ,

(:math:`N^{1/d}`: :math:`g` is the conductance of one layer of cells, and the surroundings have
many in series). Below :data:`SUSPECT` the part is left alone, and nothing else is done.

**The error is then measured**, not estimated. The residual *assembled from its form*,
:math:`R(u; v)`, does not lose the weak side: each cell adds the same flux to its nodes with
opposite signs, so the sum over the rows of the part, :math:`\rho`, is what really enters it less
what leaves. With :math:`\varphi` the field that is one on the part and solves the equations
around it (the matrix with the rows of the parts taken out, which has no contrast left;
:func:`_fields` for a part inside another),

.. math::

    \alpha = -\rho(u) \,/\, \big(\rho(u + \varphi) - \rho(u)\big)

is by how much the level is wrong: one small system for the parts of the same threshold. After
a correction the whole system is solved again for the residual that is left, until the
solution stays within :data:`CORRECTED`; one that does not is refused.

**What is done** (:class:`FloatingParts`). In a linear problem :math:`\alpha \varphi` is added to
the solution where :math:`\alpha` passes :data:`CORRECTED` of the range of the field, and a note
says so if it passes :data:`DOUBTFUL`; below the first, the solution is left as it is, to the
last bit. Where that is not possible (Newton's method, coupled groups), a level wrong by more than
:data:`WRONG` of the range in one solve stops the run and one above :data:`DOUBTFUL` leaves a note.

dolfinx and petsc4py are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.free_level import _connected, regions_of

if TYPE_CHECKING:
    from omphys.infrastructure.fenicsx.context import FenicsxContext

__all__ = [
    "FloatingParts",
    "FloatingSteps",
    "Part",
    "floating_parts",
    "newton_system",
    "weakly_held",
]

SUSPECT = 1.0e-7
"""Estimated error of a level, relative to the range of the field, from which it is measured."""

STRIDE = 1.0e-2
"""Ratio between one threshold and the next. Contrasts that matter are above 1e5."""

CORRECTED = 1.0e-6
"""Smallest error of a level that is corrected, relative to the range of the field."""

DOUBTFUL = 1.0e-4
"""Smallest error of a level that a person is told of, corrected or not.

Well above what Newton's method leaves with its usual tolerance."""

WRONG = 1.0e-2
"""Largest error of a level, in one solve, accepted where it cannot be corrected.

What converged may be off by its tolerance, and a person is told; by a hundredth of the range of
the field the result is not what the model says, whatever left it so. What adds up over the steps
never stops a run: part of it decays, which is not measured."""

UNIFORM = 1.0e-3
"""Smallest range, relative to the largest value, that an error not corrected is compared with."""

FLOOR = 1.0e-4
"""Smallest range of a field, relative to its largest value: 300 K everywhere has none."""

MOST_PARTS = 200
"""Most parts of one threshold whose level is measured: each takes a solve."""

ROUNDS = 6
"""Most corrections of the parts of one threshold."""

NOISE = 16 * 2.0**-52
"""Largest balance of a part taken as zero, relative to the norm of the rows added in it."""

MARK = "omphys_floating_parts"
"""Name of what tells a matrix already looked at."""


@dataclass(frozen=True, slots=True)
class Part:
    """Unknowns whose level only weak entries of the matrix hold.

    Parameters
    ----------
    rows : array of int
        Its unknowns among those this process owns, from 0.
    first : int
        The lowest number of them in the matrix.
    size : int
        How many it has over the processes.
    risk : float
        What round-off may do to its level, relative to the largest value of the field.
    """

    rows: Any
    first: int
    size: int
    risk: float

    @property
    def key(self) -> tuple[int, int]:
        """What tells it from the others: of those with an unknown, no two have one size."""
        return self.first, self.size


def weakly_held(matrix: Any, dimension: int, least: float) -> list[list[Part]]:
    """Return the parts whose level the round-off of a matrix may spoil, by threshold.

    Collective. The parts of one list have no unknown in common; those of a later list may
    contain those of an earlier one.

    Parameters
    ----------
    matrix : petsc4py.PETSc.Mat
        The assembled matrix of a scalar field, with the rows and columns of the prescribed values
        zero but for the diagonal.
    dimension : int
        Of the mesh.
    least : float
        Smallest :attr:`Part.risk` of a part returned.
    """
    import numpy as np
    from dolfinx import common
    from mpi4py import MPI

    comm = matrix.getComm().tompi4py()
    starts, columns, values = matrix.getValuesCSR()
    low, high = matrix.getOwnershipRange()
    total = matrix.getSize()[0]
    count = high - low
    rows = np.repeat(np.arange(count), np.diff(starts))
    size = np.abs(values)
    across = columns != rows + low
    strength = np.zeros(count)
    np.maximum.at(strength, rows[across], size[across])
    joined = strength > 0  # not the prescribed values
    ends = np.array([strength.max(initial=0.0), -strength[joined].min(initial=np.inf)])
    comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
    largest, smallest = float(ends[0]), float(-ends[1])
    if not (np.isfinite(ends).all() and largest > 0):
        return []
    scale = np.finfo(float).eps * total ** (1 / dimension)

    theirs = np.unique(columns[(columns < low) | (columns >= high)])
    bounds = np.asarray(comm.allgather(high))
    owners = np.searchsorted(bounds, theirs, side="right").astype(np.int32)
    index_map = common.IndexMap(comm, count, theirs.astype(np.int64), owners, 1)
    local = np.where(
        (columns >= low) & (columns < high),
        columns - low,
        count + np.searchsorted(theirs, columns),
    )
    links = np.stack([rows, local], axis=1)
    diagonal = np.zeros(count)
    diagonal[rows[~across]] = size[~across]

    def at(threshold: float) -> list[Part]:
        kept = across & (size >= threshold) & (size > 0)
        labels, parts = _connected(links[kept], index_map, comm)
        mine = labels[:count]
        inside = labels[local] == mine[rows]
        sums = np.zeros((2, parts))
        sums[0] = np.bincount(mine[joined], minlength=parts)
        # of a row of a part found before, the diagonal has lost what is weak: what leaves is used
        plain = inside & ~covered[rows]
        leaving = across & ~inside & covered[rows]
        sums[1] = np.bincount(mine[rows[plain]], values[plain], minlength=parts)
        sums[1] -= np.bincount(mine[rows[leaving]], values[leaving], minlength=parts)
        most = np.zeros(parts)
        fresh = joined & ~covered  # what is in a part found before has its level of its own
        np.maximum.at(most, mine[fresh], diagonal[fresh])
        comm.Allreduce(MPI.IN_PLACE, sums, op=MPI.SUM)
        comm.Allreduce(MPI.IN_PLACE, most, op=MPI.MAX)
        loss = scale * np.sqrt(sums[0]) * most
        with np.errstate(divide="ignore", invalid="ignore"):
            risks = np.where(sums[0] > 0, loss / np.abs(sums[1]), 0.0)
        parts_found = []
        for part in np.flatnonzero(risks > least):
            own = np.flatnonzero((mine == part) & joined)
            first = comm.allreduce(int(own[0]) + low if len(own) else total, MPI.MIN)
            parts_found.append(Part(own, first, int(sums[0, part]), float(risks[part])))
        return parts_found

    covered = np.zeros(count, dtype=bool)
    found: list[list[Part]] = []
    known: set[tuple[int, int]] = set()

    def keep(parts: list[Part]) -> None:
        new = [part for part in parts if part.key not in known]
        known.update(part.key for part in new)
        for part in new:
            covered[part.rows] = True
        if new:
            found.append(new)

    # no part is held by less than the weakest row, whatever its threshold
    if scale * np.sqrt(total) * largest / smallest > least:
        threshold = largest * STRIDE
        while threshold > smallest:
            keep(at(threshold))
            threshold *= STRIDE
    keep(at(0.0))  # what the mesh joins: held by a film, or by nothing
    return found


@dataclass(slots=True)
class _Level:
    """The parts of one threshold and the fields that move their levels."""

    parts: Sequence[Part]
    fields: list[Any]
    """The values this process owns of the field of each part."""
    slopes: Any = None
    """How the balance of each part changes with the level of each other."""


def _fields(
    matrix: Any, found: Sequence[Sequence[Part]], options: Mapping[str, Any]
) -> list[_Level]:
    """Solve for the field of every part, from the inner ones out (collective).

    The field of a part is one on it and is then solved shell by shell: inside the parts of the
    next threshold, with zero around them, and so on, and last in what is in no part. A system
    with all the shells would lose the level of an outer part as the whole matrix does.
    """
    import numpy as np

    count = matrix.getLocalSize()[0]
    inside = []
    for parts in found:
        marks = np.zeros(count, dtype=bool)
        for part in parts:
            marks[part.rows] = True
        inside.append(marks)
    covered = np.zeros(count, dtype=bool)
    shells = []
    for index, marks in enumerate(inside):
        covered |= marks
        last = index + 1 == len(inside)
        shells.append(~covered if last else inside[index + 1] & ~covered)
    values = [[np.zeros(count) for _ in parts] for parts in found]
    for index, shell in enumerate(shells):
        solve = _Shell(matrix, shell, options)
        try:
            for level, parts in zip(values[: index + 1], found, strict=False):
                for field, part in zip(level, parts, strict=True):
                    field[part.rows] = 1.0
                    solve(field)
        finally:
            solve.close()
    return [_Level(parts, fields) for parts, fields in zip(found, values, strict=True)]


class _Shell:
    """Solves the equations of some unknowns, with the others as they are."""

    def __init__(self, matrix: Any, unknown: Any, options: Mapping[str, Any]) -> None:
        """Factorise the rows ``unknown`` (a mark for each this process owns)."""
        import numpy as np
        from petsc4py import PETSc

        from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver

        self._matrix, self._unknown = matrix, unknown
        low, _ = matrix.getOwnershipRange()
        self._inner = matrix.copy()
        known = np.flatnonzero(~unknown) + low
        self._inner.zeroRowsColumns(known.astype(PETSc.IntType), diag=1.0)
        self._solver = PETSc.KSP().create(matrix.getComm())
        prefix = "omphys_floating_parts_"
        settings = PETSc.Options()
        self._solver.setOptionsPrefix(prefix)
        chosen = {k: v for k, v in options.items() if k.startswith(("ksp_", "pc_", "mat_", "mg_"))}
        for key, value in chosen.items():
            settings[f"{prefix}{key}"] = value
        self._solver.setFromOptions()
        for key in chosen:
            del settings[f"{prefix}{key}"]
        self._solver.setOperators(self._inner)
        prepare_linear_solver(self._solver)
        self._x, self._b = matrix.createVecs()

    def __call__(self, values: Any) -> None:
        """Fill the unknown ones of ``values`` from the others, without sources (collective)."""
        import numpy as np

        self._x.setArray(np.where(self._unknown, 0.0, values))
        self._matrix.mult(self._x, self._b)
        self._b.setArray(np.where(self._unknown, -self._b.getArray(readonly=True), 0.0))
        self._solver.solve(self._b, self._x)
        values[self._unknown] = self._x.getArray(readonly=True)[self._unknown]

    def close(self) -> None:
        """Free the PETSc objects."""
        for held in (self._solver, self._inner, self._x, self._b):
            held.destroy()


class FloatingParts:
    """Measures, and corrects, the levels of the weakly held parts of a solution.

    Parameters
    ----------
    context : FenicsxContext
        The context of the physics.
    residual : ufl.Form or list of ufl.Form
        ``R(u; v)`` of what was solved, at the functions ``unknowns``; a row for each of them if
        the field is broken on interfaces.
    unknowns : sequence of dolfinx.fem.Function
        The functions that hold the solution, in the order of the matrix.
    options : Mapping
        PETSc options of the linear solver.
    periodic : PeriodicSpace, optional
        The periodic conditions of the matrix; the unknown is on the formulation's space.
    parents : sequence of array, optional
        For each unknown on a mesh of its own, the cell of the context's mesh of each of its cells.
    correct : bool, optional
        Whether the problem is linear in the unknowns, so that the solution may be corrected.
    adds_up : bool, optional
        Whether each solve starts from the last one, as a time step does, so that what is not
        corrected adds up.
    """

    def __init__(
        self,
        context: FenicsxContext,
        residual: Any,
        unknowns: Sequence[Any],
        options: Mapping[str, Any],
        periodic: Any = None,
        parents: Sequence[Any] = (),
        *,
        correct: bool = True,
        adds_up: bool = False,
    ) -> None:
        import numpy as np

        self._context = context
        self._residual = residual
        self._unknowns = list(unknowns)
        self._options = dict(options)
        self._periodic = periodic
        self._parents = list(parents)
        self._correct = correct
        self._adds_up = adds_up
        self._said: dict[tuple[Any, ...], tuple[float, str]] = {}
        self._comm = context.mesh.comm
        self._form: Any = None
        self._mark = object()
        self._seen = -1
        self._uniformity = 1.0
        self._levels: list[_Level] = []
        self._tied: Any = None  # the rows that are no equation: prescribed or periodic values
        self._drift: dict[tuple[int, int], float] = {}
        self._span = (np.inf, -np.inf)  # least and largest values of every solve, with adds_up
        sizes = [_owned(u) for u in self._unknowns]
        self._ends = [sum(sizes[: i + 1]) for i in range(len(sizes))]

    @property
    def found(self) -> bool:
        """Whether the last matrix had a part whose level is measured."""
        return bool(self._levels)

    def look(self, matrix: Any) -> bool:
        """Find the parts of a matrix, if it is not the last one; return whether it has any."""
        if not matrix.isAssembled():
            return False  # Newton's method had nothing to solve
        # a mark on the matrix itself: another one may take the address of one that is gone
        same = matrix.getAttr(MARK) is self._mark and matrix.stateGet() == self._seen
        _, _, size, spread = self._range()
        if size == 0.0:
            return False  # a field that is zero everywhere has no error
        # the same matrix matters more to a field that has become more uniform
        if not same or spread / size < 0.1 * self._uniformity:
            matrix.setAttr(MARK, self._mark)
            self._seen, self._uniformity = matrix.stateGet(), spread / size
            dimension = self._context.mesh.topology.dim
            found = weakly_held(matrix, dimension, SUSPECT * spread / size)
            for parts in found:
                if len(parts) > MOST_PARTS:
                    self._note(
                        parts,
                        f"only far weaker surroundings hold {len(parts)} separate pieces: the "
                        f"round-off of the matrix may shift the {self._field()} there, and "
                        f"that is not measured for more than {MOST_PARTS} pieces. "
                        f"{self._advice()}",
                    )
            found = [parts for parts in found if len(parts) <= MOST_PARTS]
            self._levels = _fields(matrix, found, self._options)
            self._tied = _tied(matrix) if found else None
        return bool(self._levels)

    def settle(self, matrix: Any, solver: Any = None) -> None:
        """Correct the levels of the present solution of ``matrix``, or check them (collective).

        Parameters
        ----------
        matrix : petsc4py.PETSc.Mat
            The matrix of the solution.
        solver : petsc4py.PETSc.KSP, optional
            What solved it. Required to correct.

        Raises
        ------
        SimulationError
            If a level is wrong by more than :data:`WRONG` and cannot be corrected.
        """
        if not self.look(matrix):
            return
        if not self._correct:
            for level in self._levels:
                self._judge(level, self._shift(level))
            return
        moved = [(level, largest) for level in self._levels if (largest := self._move(level))]
        if not moved:
            return
        self._confirm(matrix, solver)
        unit = self._context.setup.interface.variables[0].si_symbol
        for level, largest in moved:
            if largest <= DOUBTFUL * self._range()[3]:
                continue
            self._note(
                level.parts,
                f"the {self._field()} in {self._names(level.parts)}, which only far weaker "
                f"surroundings hold, was lost in the round-off of the matrix by up to "
                f"{largest:.3g} {unit}, and was corrected with what enters and leaves there. "
                "The flux inside it may still be round-off: read it around it",
            )

    def _move(self, level: _Level) -> float:
        """Correct the levels of some parts; return the largest error there was, or 0."""
        import numpy as np

        largest = 0.0
        for _ in range(ROUNDS):
            shift = self._shift(level)
            if not np.isfinite(shift).all():
                self._unheld(level)
                return 0.0
            size = float(np.abs(shift).max())
            if size <= CORRECTED * self._range()[3]:
                return largest
            largest = max(largest, size)
            self._add(sum(a * field for a, field in zip(shift, level.fields, strict=True)))
        self._judge(level, self._shift(level))
        return largest

    def _confirm(self, matrix: Any, solver: Any) -> None:
        """Solve again for what is left of the residual, until the solution stays (collective).

        The levels are right when this starts. What it checks is the rest: that a part moved as one
        piece, which is what :func:`_fields` takes for granted.
        """
        import numpy as np
        from mpi4py import MPI

        left, change = matrix.createVecs()
        try:
            for _ in range(ROUNDS):
                before = [u.x.array.copy() for u in self._unknowns]
                left.setArray(np.where(self._tied, 0.0, -self._rows()))
                solver.solve(left, change)
                if solver.getConvergedReason() < 0:
                    break
                self._add(change.getArray().copy())
                for level in self._levels:
                    self._move(level)
                moved = max(
                    float(np.abs(u.x.array - values).max(initial=0.0))
                    for u, values in zip(self._unknowns, before, strict=True)
                )
                if self._comm.allreduce(moved, op=MPI.MAX) <= CORRECTED * self._range()[3]:
                    return
        finally:
            left.destroy()
            change.destroy()
        raise SimulationError(self._refusal(self._levels[0], None))

    def _rows(self, forms: Sequence[Any] | None = None) -> Any:
        """Return the residual at the solution in the rows of the matrix this process owns.

        Or other compiled linear ``forms``, one for each unknown.
        """
        import numpy as np
        from petsc4py import PETSc

        if self._periodic is None:
            return np.concatenate(
                [
                    row[: _owned(u)]
                    for u, row in zip(self._unknowns, self._assembled(forms), strict=True)
                ]
            )
        from omphys.infrastructure.fenicsx.constraints import ConstrainedAssembly

        assembly = ConstrainedAssembly(self._periodic)
        vector = assembly.create_vector()
        try:
            assembly.assemble_vector(vector, (forms or self._compiled())[0])
            vector.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
            return vector.getArray().copy()
        finally:
            vector.destroy()

    def explain(self, matrix: Any) -> str:
        """Return what to say of a solve of ``matrix`` that failed, empty if there is no part."""
        from petsc4py import PETSc

        if not matrix.isAssembled():
            return ""
        try:
            size, spread = self._range()[2:]
            dimension = self._context.mesh.topology.dim
            found = weakly_held(matrix, dimension, SUSPECT * spread / size if size else SUSPECT)
        except PETSc.Error:
            return ""
        if not found:
            return ""
        return (
            f"only far weaker surroundings hold the {self._field()} in {self._names(found[0])}, "
            "and the round-off of the matrix may be what stops the solver. "
            "Give that region a property closer to that of its surroundings (1e5 times theirs "
            "already makes its field uniform), or prescribe its value at a boundary if it is known"
        )

    def _judge(self, level: _Level, shift: Any) -> None:
        """Raise, or leave a note, if levels that cannot be corrected are wrong."""
        import numpy as np

        low, high, size, _ = self._range()
        if self._adds_up:  # an error of a step is compared with the change over all of them
            self._span = (min(low, self._span[0]), max(high, self._span[1]))
            low, high = self._span
        spread = max(high - low, UNIFORM * size)
        if not np.isfinite(shift).all():
            self._unheld(level)
            return
        wrong = float(np.abs(shift).max()) / spread
        if wrong > WRONG:
            raise SimulationError(self._refusal(level, wrong))
        if self._adds_up:
            for index, part in enumerate(level.parts):
                self._drift[part.key] = self._drift.get(part.key, 0.0) + float(shift[index])
                wrong = max(wrong, abs(self._drift[part.key]) / spread)
        if wrong > DOUBTFUL:
            self._note(
                level.parts,
                f"the {self._field()} in {self._names(level.parts)}, which only far weaker "
                f"surroundings hold, is off by about {_percent(wrong)} of its range from "
                f"the round-off of the matrix. {self._advice()}",
                wrong,
            )

    def _unheld(self, level: _Level) -> None:
        self._note(
            level.parts,
            f"nothing that the equations keep holds the {self._field()} in "
            f"{self._names(level.parts)}: its level may be any",
        )

    def _refusal(self, level: _Level, wrong: float | None) -> str:
        by = "" if wrong is None else f" by {_percent(wrong)} of its range"
        return (
            f"the {self._field()} in {self._names(level.parts)} is wrong{by}: what enters it is "
            f"not what leaves it, and only far weaker surroundings hold it. {self._advice()}"
        )

    def _advice(self) -> str:
        """Return what a person can do where the level cannot be corrected."""
        return (
            "Give that region a property closer to that of its surroundings (1e5 times theirs "
            "already makes its field uniform), or prescribe its value at a boundary if it is known"
        )

    def _field(self) -> str:
        return str(self._context.setup.interface.variables[0].name)

    def _names(self, parts: Sequence[Part]) -> str:
        """Name the regions of some parts (collective)."""
        import numpy as np

        found: list[str] = []
        for part in parts:
            marks = np.zeros(self._ends[-1])
            marks[part.rows] = 1.0
            for u, values in zip(self._unknowns, self._completed(marks), strict=True):
                inside = (values[u.function_space.dofmap.list] > 0.5).all(axis=1)
                found += self._regions(u, inside)
        return ", ".join(dict.fromkeys(found)) or "'part of the mesh'"

    def _regions(self, u: Any, cells: Any) -> list[str]:
        """Return the regions with a cell marked in ``cells``, those of the mesh of ``u``."""
        import numpy as np

        context = self._context
        if u.function_space.mesh is context.mesh:
            return list(regions_of(context, cells))
        if not self._parents:
            return []
        parents = self._parents[next(i for i, v in enumerate(self._unknowns) if v is u)]
        dim = context.mesh.topology.dim
        cells_map = context.mesh.topology.index_map(dim)
        whole = np.zeros(cells_map.size_local + cells_map.num_ghosts, dtype=bool)
        whole[parents[cells[: len(parents)]]] = True
        return list(regions_of(context, whole))

    def _note(self, parts: Sequence[Part], text: str, wrong: float = 0.0) -> None:
        """Keep a note of the run: of the same parts one, that of the largest error."""
        key = tuple(part.key for part in parts)
        notes = self._context.notes
        last = self._said.get(key)
        if last is not None:
            if wrong < 2 * last[0] or last[1] not in notes:
                return
            notes.remove(last[1])
        said = f"physics {self._context.setup.label}: {text}"
        self._said[key] = (wrong, said)
        notes.append(said)

    def _range(self) -> tuple[float, float, float, float]:
        """Return the least and largest values, the largest magnitude, and the range."""
        import numpy as np
        from mpi4py import MPI

        ends = np.full(2, -np.inf)
        for u in self._unknowns:
            values = u.x.array[: _owned(u)]
            if len(values):
                ends = np.maximum(ends, [-values.min(), values.max()])
        self._comm.Allreduce(MPI.IN_PLACE, ends, op=MPI.MAX)
        low, high = -float(ends[0]), float(ends[1])
        size = max(abs(low), abs(high))
        return low, high, size, max(high - low, FLOOR * size)

    def _completed(self, values: Any) -> list[Any]:
        """Return owned values of the system as those of each unknown, ghosts included.

        The targets of a periodic condition take those of their sources.
        """
        from dolfinx import fem

        from omphys.infrastructure.fenicsx.constraints import copy_owned

        found, start = [], 0
        for u, end in zip(self._unknowns, self._ends, strict=True):
            function = fem.Function(u.function_space)
            if self._periodic is None:
                function.x.array[: end - start] = values[start:end]
                function.x.scatter_forward()
            else:
                work = fem.Function(self._periodic.space)
                work.x.array[: end - start] = values[start:end]
                work.x.scatter_forward()
                self._periodic.complete(work, offset=False)
                copy_owned(function, work)
            found.append(function.x.array)
            start = end
        return found

    def _add(self, values: Any) -> None:
        """Add a field, given by its owned values, to the solution."""
        for u, change in zip(self._unknowns, self._completed(values), strict=True):
            u.x.array[:] += change

    def _compiled(self) -> list[Any]:
        """Return the residual of each unknown, compiled at its first use."""
        if self._form is None:
            several = isinstance(self._residual, list | tuple)
            forms = list(self._residual) if several else [self._residual]
            self._form = [self._context.form(form) for form in forms]
        return list(self._form)

    def _assembled(self, forms: Sequence[Any] | None = None) -> list[Any]:
        """Assemble the residual at the solution, on the space of each unknown (collective)."""
        from dolfinx import fem, la

        rows = []
        for form in forms or self._compiled():
            vector = fem.assemble_vector(form)
            vector.scatter_reverse(la.InsertMode.add)
            rows.append(vector.array.copy())
        return rows

    def _balances(self, level: _Level) -> Any:
        """Return the sum of the assembled residual over the rows of each part.

        Zero where it is no more than the round-off of the rows added: loads that cancel, as
        those of a mean gradient over a periodic cell, leave such a sum, which says nothing.
        """
        import numpy as np

        rows = self._assembled()
        sums = []
        for part in level.parts:
            marks = np.zeros(self._ends[-1])
            marks[part.rows] = 1.0
            total, squares = 0.0, 0.0
            for u, row, test in zip(self._unknowns, rows, self._completed(marks), strict=True):
                chosen = np.flatnonzero(test[: _owned(u)])
                added = row[chosen] * test[chosen]
                total += float(added.sum())
                squares += float((added**2).sum())
            sums.append((total, squares))
        totals, squares = self._comm.allreduce(np.array(sums)).T
        return np.where(np.abs(totals) > NOISE * np.sqrt(squares), totals, 0.0)

    def _shift(self, level: _Level) -> Any:
        """Return by how much each level of the parts must move (collective)."""
        import numpy as np

        now = self._balances(level)
        if not now.any():
            return now
        if level.slopes is None:
            # of a linear problem any step gives the slopes: a large one loses fewer digits
            size, spread = self._range()[2:]
            spread = (size if self._correct else spread) or 1.0
            kept = [u.x.array.copy() for u in self._unknowns]
            columns = []
            for field in level.fields:
                self._add(spread * field)
                columns.append((self._balances(level) - now) / spread)
                for u, values in zip(self._unknowns, kept, strict=True):
                    u.x.array[:] = values
            level.slopes = np.array(columns).T
        try:
            return -np.linalg.solve(level.slopes, now)
        except np.linalg.LinAlgError:
            return np.full(len(now), np.nan)


class FloatingSteps:
    """A stepper whose every solution has its weakly held parts settled.

    :meth:`advance` wraps the stepper's; everything else is the wrapped stepper's.
    """

    def __init__(
        self, stepper: Any, parts: FloatingParts, system: Callable[[], tuple[Any, Any]]
    ) -> None:
        """Wrap ``stepper``; ``system`` gives the matrix and the solver of its last solve."""
        self.stepper = stepper
        self.parts = parts
        self.system = system

    def __getattr__(self, name: str) -> Any:
        """Read the wrapped stepper's attributes (``newton``, ``residual``, ...)."""
        return getattr(self.stepper, name)

    def advance(self, new_time: float, dt: float, theta: float | None = None) -> Any:
        """Solve the step to ``new_time`` (s) and settle the levels."""
        state = self.stepper.advance(new_time, dt, theta)
        try:
            self.parts.settle(*self.system())
        except SimulationError as error:
            raise SimulationError(f"at t = {new_time:g} s: {error}", error.location) from error
        return state


def floating_parts(
    context: FenicsxContext,
    residual: Any,
    unknowns: Sequence[Any],
    options: Mapping[str, Any],
    periodic: Any = None,
    parents: Sequence[Any] = (),
    *,
    correct: bool = True,
    adds_up: bool = False,
    primary: int | None = None,
) -> FloatingParts | None:
    """Return the :class:`FloatingParts` of a solution.

    For a vector field with its components at the same nodes, the
    :class:`~.refinement.RefinedSolution`; ``None`` for any other. ``primary`` is the sub-space of
    the field in a mixed space (:class:`~.mixed.FieldView`).
    """
    from omphys.infrastructure.fenicsx.refinement import RefinedSolution

    rank = _rank(unknowns, primary)
    if rank is None or (rank == 0 and primary is not None):
        return None
    if rank == 0:
        return FloatingParts(
            context,
            residual,
            unknowns,
            options,
            periodic,
            parents,
            correct=correct,
            adds_up=adds_up,
        )
    return RefinedSolution(
        context, residual, unknowns, options, periodic, parents, correct=correct, primary=primary
    )


def _rank(unknowns: Sequence[Any], primary: int | None = None) -> int | None:
    """Return 0 for a scalar field and 1 for a vector with its components at the same nodes.

    ``None`` for any other, complex ones among them.
    """
    import numpy as np

    shapes = set()
    for u in unknowns:
        space = u.function_space
        if primary is not None:
            space = space.sub(primary).collapse()[0]
        shape = space.ufl_element().reference_value_shape
        if shape not in ((), (space.dofmap.index_map_bs,)) or np.iscomplexobj(u.x.array):
            return None
        if shape == () and space.dofmap.index_map_bs != 1:
            return None
        shapes.add(len(shape))
    return shapes.pop() if len(shapes) == 1 else None


def newton_system(newton: Any) -> tuple[Any, Any]:
    """Return the matrix of the last iteration of a Newton solver and what solves it."""
    snes = newton.problem.solver
    return snes.getJacobian()[1], snes.getKSP()


def _tied(matrix: Any) -> Any:
    """Return which rows of this process have nothing but their diagonal."""
    import numpy as np

    starts, columns, values = matrix.getValuesCSR()
    rows = np.repeat(np.arange(len(starts) - 1), np.diff(starts))
    across = (columns != rows + matrix.getOwnershipRange()[0]) & (values != 0)
    return np.bincount(rows[across], minlength=len(starts) - 1) == 0


def _owned(u: Any) -> int:
    """Return the number of owned entries of a function's array."""
    dofmap = u.function_space.dofmap
    return int(dofmap.index_map.size_local * dofmap.index_map_bs)


def _percent(value: float) -> str:
    return f"{100 * value:.2g} %"

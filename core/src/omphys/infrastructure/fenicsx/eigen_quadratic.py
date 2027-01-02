r"""Damped modes ``(lambda^2 M + lambda C + K) u = 0`` (ADR 0051, note on damped modes).

``K``, ``C`` and ``M`` are real and symmetric; ``lambda = -zeta w0 +- i wd``, in 1/s, of the
free motion ``u exp(lambda t)``. A conjugate pair is one mode.

**The slowest modes** (:class:`_Slowest`), those of smallest ``|lambda|``: SLEPc's ``PEP`` (TOAR,
scaled) by inversion of ``K``, factorised once by MUMPS as a general matrix, so ``K`` may be
indefinite (an unstable equilibrium). For a free body, of
``sigma^2 M + sigma C + K`` with a small real ``sigma``.

**The modes around a frequency** (:class:`_Around`), those closest to ``i w``. PETSc works in
real numbers here, and ``PEP`` takes no complex shift. With ``A`` the operator of the first-order
form, whose eigenvalues are the ``lambda``, ``w^2 (A^2 + w^2)^-1`` is real and largest at them:
it is ``w Im (A - i w)^-1``, one solve with ``K - w^2 M + i w C``, factorised once as a real matrix
of twice the size. ``EPS`` finds its eigenvectors, and as ``lambda`` and ``-lambda`` have the
same eigenvalue there, the modes are those of the problem projected on their span.

**Rigid motions** (``K r = 0``) are found first, by the undamped problem. Each is a mode with
``lambda = 0``, a double eigenvalue where the damping does not act on it, which rounding
turns into a slow oscillation that does not exist. So what a search finds near zero with a
rigid vector is left out, and the motions themselves are put in (:class:`_Rigid`); the decay
of a rigid velocity, ``lambda = -r^T C r`` to first order, is a mode of its own and stays.

**Nothing left out in silence.** A Krylov method may pass over copies of a repeated
eigenvalue, and ``PEP`` takes no deflation space: the search is repeated from another random
vector, which gives another vector of the same eigenspace, until a search brings nothing new
(:func:`_unknown`). And a search ranks the eigenvalues in its own way: more are asked for
until the last mode given is surely nearer than any not found (``covers``).

**Dirichlet rows** have 1 on the diagonal of ``K`` and nothing in ``C`` and ``M``: eigenvalues
at infinity, which come as large finite numbers whose vectors do not solve the problem. A
mode is zero in those rows, so they are cleared in every vector: what is left of the vector
of a constrained row is nothing, or noise that solves nothing (:meth:`_Problem.pair`).

**Error.** The matrices are symmetric, so the left vector is the right one, and a change
``r`` of the problem moves ``lambda`` by ``u^T r / u^T (2 lambda M + C) u``: the divisor
vanishes at critical damping, where two eigenvalues and their vectors meet.

``slepc4py`` and ``petsc4py`` are imported inside the functions.
"""

from __future__ import annotations

import cmath
import math
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from types import TracebackType
from typing import Any

from omphys.application.ports.eigen import EigenProblem, EigenRequest
from omphys.application.ports.simulation import SENSITIVE, ModeSummary, SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldVariable
from omphys.domain.study import Eigenfrequency
from omphys.infrastructure.fenicsx.direct import retry_with_more_memory, set_up_eigensolver
from omphys.infrastructure.fenicsx.eigen import (
    ModeResult,
    SlepcEigenSolver,
    diagonal_ratio,
    free_failed,
    has_modal_mass,
    normalise_pair,
    petsc_code,
)
from omphys.infrastructure.fenicsx.mixed import FieldView
from omphys.infrastructure.fenicsx.output import FieldOutput, mode_file

HELD = 1e-12
"""A motion is rigid if its ``mu`` in ``K x = mu M x`` is below this fraction of the largest.

A rigid mode has about 1e-16. The undamped problem tests 1e-14; here a body held so softly
that the rounding of ``K`` alone moves ``lambda`` by 1e-4 of its size is taken as free."""

NEARER = 1e-6
"""A mode was missed if ``|lambda|`` is smaller than the last one's by this relative margin."""

CLOSE = 1e-4
"""Eigenvalues within this relative distance may be the same one, found by two searches."""

SAME = 1e-7
"""Eigenvalues within this relative distance are copies of a repeated one."""

INDEPENDENT = 1e-3
"""A vector is a new one if this part of it, at least, is outside the span of those known."""

SOLVED = 1e-2
"""A pair with a relative residual below this is a mode; that of a constrained row has about 1.

That of a mode may be larger, as the terms of ``K u`` cancel in one much slower than the mesh
allows (a body softly held, a thin one that bends). It is a mode too if an inverse iteration
moves its vector by less than this fraction."""

ROUNDING = 4
"""Rounding of ``u^T K u`` over ``eps max(K_ii / M_ii) u^T M u``: ``|K|`` is up to twice its
diagonal, and so are the errors of the products and of the sum."""

PROJECTED = 1e-4
"""The same limit around a frequency, where the values of the projected problem that are not of
the whole one must be told too."""

RIGID = 1e-3
"""A vector is rigid if the part of it that is not is smaller than this."""

CLEANINGS = 6
"""Inverse iterations, at most, to see it: ``PEP`` gives poor vectors for a zero eigenvalue."""

STILL = 1e-6
"""An eigenvalue is zero below this fraction of the fastest frequency of the mesh.

Rounding puts the double zero of a free body at about 1e-8 of it (the square root of the machine
precision)."""

STILL_AT_LEAST = 5e-8
"""The smallest value of that fraction, for the slow decay of a rigid velocity."""

OFFSET = 1e-5
"""Shift for a free body, as a fraction of the fastest frequency of the mesh."""

SPARE = 4
"""Eigenvalues asked for beyond those needed: the search ranks them a little differently."""

WIDER = 4
"""Times the number asked for is doubled, at most, to be sure of the last mode."""

SEARCHES = 20
"""Searches for missed copies, at most."""

STARTS = 3
"""Random vectors a search starts from, at most, when LAPACK fails."""

LIBRARY = 76
"""PETSc's error for a failure in another library (``PETSC_ERR_LIB``)."""

SEED = 20
"""Seed of the random start vectors: the same modes on every run."""


@dataclass(frozen=True, slots=True)
class DampedPair:
    """An eigenvalue and its vector, the one of a conjugate pair with ``Im lambda > 0``.

    Parameters
    ----------
    value : complex
        ``lambda``, in 1/s.
    vector : Any
        Owned values of ``u``: a complex array, whose imaginary part is zero for a real one.
    residual : float
        ``||(lambda^2 M + lambda C + K) u||`` over the largest of the three terms' norms.
    error : float
        Estimated error of ``lambda``, in 1/s: the residual, the solver's tolerance or the
        rounding of ``K``, to first order. Infinite at a critically damped mode.
    """

    value: complex
    vector: Any
    residual: float
    error: float


@dataclass(frozen=True, slots=True)
class DampedPairs:
    """The modes closest to the target, by ascending ``|lambda|``.

    ``converged`` counts the eigenvalues of the first search, constrained rows included, and
    ``complete`` is false when the searches ended while still finding copies or without being
    sure of the last mode. ``left_out`` are the ``|lambda|``, in 1/s, nearer than the last mode
    which came with a vector that does not solve the problem; there should be none.
    """

    pairs: tuple[DampedPair, ...]
    converged: int
    complete: bool
    left_out: tuple[float, ...] = ()


def solve_damped_modes(
    result: ModeResult,
    matrices: tuple[Any, Any, Any],
    view: FieldView,
    variable: FieldVariable,
    step: Eigenfrequency,
    model: SimulationModel,
    output_dir: Path,
    stem: str,
    where: tuple[str, int, str],
) -> None:
    """Solve the damped modes of one physics, write them and put them in ``result``.

    The real parts of the shapes go to ``<stem>``, as undamped modes, and the imaginary ones
    to ``<stem>_imaginary``, each at the instant of its mode number. Collective.

    Parameters
    ----------
    result : ModeResult
        The files, modes, notes and settings are added to it.
    matrices : tuple
        ``K``, ``C`` and ``M``, assembled with the Dirichlet rows.
    view, variable, step, model
        The field written, its variable, the step and the model.
    output_dir, stem
        Folder and name of the files.
    where : tuple of (str, int, str)
        Study, number of the step and label of the physics.

    Raises
    ------
    SimulationError
        If the solve fails, or for a free body whose damping is too weak to tell.
    """
    from dolfinx import fem

    study, number_of_step, label = where
    place = f"study {study}, step {number_of_step}, physics {label}"
    k, c, m = matrices
    settings = step.eigensolver
    prefix = f"omphys_{stem}_"
    ratio = diagonal_ratio(k, m)
    request = EigenRequest(
        step.modes,
        2 * math.pi * step.around.si_value,
        settings.tolerance,
        prefix,
        settings.max_iterations,
        EigenProblem.QUADRATIC,
        settings.option_map,
    )
    solved = solve_quadratic(k, c, m, ratio, request)
    result.settings = {
        "study": study,
        "step": number_of_step,
        "physics": label,
        "problem": request.problem.value,
        "target": request.target,
        "tolerance": request.tolerance,
        "max_iterations": request.max_iterations,
        "options": dict(request.options),
        "prefix": request.prefix,
        "converged": solved.converged,
    }
    formats = model.output.formats
    missing = ""
    if has_modal_mass(variable):
        missing = "no participation factors nor effective masses for damped modes"
        result.notes.append(f"physics {label}: {missing}")
    real, imaginary = (fem.Function(view.space, name=str(variable.name)) for _ in range(2))
    vectors = k.createVecRight(), k.createVecRight()
    other = f"{stem}_imaginary"
    with (
        FieldOutput(output_dir, stem, view.space, str(variable.name), formats) as output,
        FieldOutput(output_dir, other, view.space, str(variable.name), formats) as second,
    ):
        for number, pair in enumerate(solved.pairs, start=1):
            for vector, function, part in zip(
                vectors, (real, imaginary), (pair.vector.real, pair.vector.imag), strict=True
            ):
                vector.array[:] = part
                function.x.array[: part.size] = part
            shown = tuple(f.x.array[: pair.vector.size] for f in (real, imaginary))
            normalise_pair(vectors, m, step.normalization, (shown[0], shown[1]))
            for function, writer in ((real, output), (imaginary, second)):
                function.x.scatter_forward()
                writer.write(function, float(number))
            result.modes.append(
                ModeSummary(
                    study,
                    number_of_step,
                    label,
                    str(variable.name),
                    "eigenfrequency",
                    number,
                    abs(pair.value) ** 2,
                    pair.residual,
                    pair.value == 0,
                    file=mode_file(output_dir, stem, formats),
                    modal_mass_note=missing,
                    error=pair.error if math.isfinite(pair.error) else None,
                    root=pair.value,
                    imaginary_file=mode_file(output_dir, other, formats),
                    zero_flag=variable.zero_mode,
                )
            )
    for vector in vectors:
        vector.destroy()
    result.files.extend((*output.files, *second.files))
    if output.note is not None:
        result.notes.append(output.note)
    result.notes.extend(f"{place}: {text}" for text in _notes(solved, result.modes, step.modes))


def _notes(solved: DampedPairs, modes: list[ModeSummary], wanted: int) -> list[str]:
    """Return what the run should say of its damped modes."""
    notes = []
    for flag, meaning in (
        ("unstable", "grow(s) in time: the equilibrium is not stable"),
        (
            "sensitive",
            f"may be off by more than {SENSITIVE:g} of the size of the eigenvalue: close to "
            "critical damping, where two eigenvalues meet, or much slower than the mesh allows",
        ),
    ):
        if named := ", ".join(str(mode.number) for mode in modes if mode.flag == flag):
            notes.append(f"mode(s) {named} {meaning} (ADR 0051)")
    if len(modes) < wanted:
        notes.append(f"{len(modes)} of {wanted} modes converged")
    if not solved.complete:
        notes.append(
            "the search ended before it was sure to have every mode up to the last one given: "
            "ask for a different number of modes"
        )
    if solved.left_out:
        sizes = ", ".join(f"{size:.4g}" for size in solved.left_out)
        notes.append(
            f"{len(solved.left_out)} eigenvalue(s) of size {sizes} 1/s left out, as their "
            "vectors do not solve the problem: a mode may be missing"
        )
    return notes


def solve_quadratic(k: Any, c: Any, m: Any, ratio: float, request: EigenRequest) -> DampedPairs:
    """Find the ``request.count`` modes closest to ``i request.target``, a pair as one. Collective.

    With a target of 0, those of smallest ``|lambda|``. ``ratio`` is the largest
    ``K_ii / M_ii``, of the order of the largest ``omega^2`` of the mesh.

    Raises
    ------
    SimulationError
        If the solve fails, or for a free body whose damping is too weak to tell.
    """
    from petsc4py import PETSc

    count, target = request.count, 1j * request.target
    problem = _Problem(k, c, m, ratio, request.tolerance)
    rigid = _Rigid(problem, request.prefix)

    def far(pair: DampedPair) -> float:
        return abs(pair.value - target)

    known: list[DampedPair] = []
    converged, complete, sure = 0, False, False
    wrong: list[complex] = []
    random = PETSc.Random().create(k.getComm())
    random.setSeed(SEED)
    # each rigid motion may bring a double zero, and the two members of a pair count
    wanted = 2 * count + 1 + SPARE + 2 * len(rigid.motions)
    everything = 2 * k.getSize()[0]
    try:
        for _ in range(WIDER + 1):
            wanted = min(wanted, everything)
            known, wrong, complete = [*rigid.modes()], [], False
            offset = OFFSET * math.sqrt(ratio) if rigid.motions else 0.0
            kind = _Around if request.target else _Slowest
            with kind(problem, request, wanted, offset) as search:
                for number in range(SEARCHES):
                    found = _orthogonal(search.run(random, wrong, rigid), problem)
                    if number == 0:
                        converged = search.converged
                        known = sorted([*known, *found], key=far)
                        continue
                    last = far(known[count - 1]) if len(known) >= count else math.inf
                    new = _unknown(found, known, problem)
                    known = sorted([*known, *new], key=far)
                    if all(far(pair) >= last * (1 - NEARER) for pair in new):
                        complete = True
                        break
                sure = len(known) < count or search.covers(far(known[count - 1]))
                sure = sure or wanted == everything
            if sure:
                break
            wanted *= 2
    except (PETSc.Error, SystemError) as error:  # SystemError: raised in a callback
        msg = f"the eigensolver failed (PETSc error {petsc_code(error)})"
        raise SimulationError(msg) from error
    finally:
        random.destroy()
    kept = known[:count]
    last = far(kept[-1]) if len(kept) == count else 0.0
    left_out = tuple(abs(value) for value in wrong if abs(value - target) < last)
    return DampedPairs(tuple(sorted(kept, key=_size)), converged, complete and sure, left_out)


def _size(pair: DampedPair) -> float:
    """``|lambda|``."""
    return abs(pair.value)


class _Problem:
    """The three matrices, and the residual and the error of a pair of theirs."""

    def __init__(self, k: Any, c: Any, m: Any, ratio: float, tolerance: float) -> None:
        self.matrices = (k, c, m)
        self.ratio = ratio
        self.tolerance = tolerance
        self.inverse: Callable[[Any], Any] | None = None
        """Applies the inverse of ``K + sigma C + sigma^2 M``, or of a multiple of it."""
        self.shift: complex = 0.0
        """``sigma``, in 1/s."""
        self.comm = k.getComm().tompi4py()
        diagonal = k.getDiagonal()
        self.diagonal = abs(diagonal.array_r)
        diagonal.destroy()
        self.fixed = self._constrained()
        """Whether each owned row is one of a Dirichlet condition."""

    def _constrained(self) -> Any:
        """Find the rows with a 1 on the diagonal of ``K`` and nothing else in the three."""
        from petsc4py import PETSc

        random = PETSc.Random().create(self.matrices[0].getComm())
        random.setSeed(SEED)
        given, product = self.matrices[0].createVecs()
        given.setRandom(random)
        rows = self.diagonal == 1
        for matrix, factor in zip(self.matrices, (1.0, 0.0, 0.0), strict=True):
            matrix.mult(given, product)
            rows = rows & (product.array_r == factor * given.array_r)
        for thing in (random, given, product):
            thing.destroy()
        return rows

    def dot(self, x: Any, y: Any) -> complex:
        """Return ``x^T y``, without conjugation, over every process."""
        return complex(self.comm.allreduce(complex(x @ y)))

    def norm(self, x: Any) -> float:
        """Euclidean norm over every process."""
        return math.sqrt(max(self.dot(x.conj(), x).real, 0.0))

    def times(self, matrix: Any, x: Any) -> Any:
        """Return the product of a real matrix and a complex vector (owned values)."""
        return self.apply(matrix.mult, x)

    def apply(self, operator: Callable[[Any, Any], None], x: Any) -> Any:
        given, product = self.matrices[0].createVecs()
        parts = []
        for part in (x.real, x.imag):
            given.array[:] = part
            operator(given, product)
            parts.append(product.array_r.copy())
        given.destroy()
        product.destroy()
        return parts[0] + 1j * parts[1]

    def cleared(self, x: Any) -> Any:
        """Return ``x`` with nothing in the constrained rows."""
        x = x.copy()
        x[self.fixed] = 0
        return x

    def iterated(self, value: complex, x: Any) -> Any:
        """Return ``x`` after an inverse iteration, which leaves the vector of ``value`` as it is.

        The parts of the modes farther from the shift shrink, and those of nearer ones grow.
        """
        assert self.inverse is not None
        _, c, m = self.matrices
        shift = self.shift
        pushed = (shift**2 - value**2) * self.times(m, x) + (shift - value) * self.times(c, x)
        return self.inverse(pushed)

    def pair(self, value: complex, x: Any, limit: float = SOLVED) -> DampedPair | None:
        """Return the pair with its residual and its error; ``None`` if it is no mode."""
        whole = self.norm(x)
        x = self.cleared(x)
        if self.norm(x) <= SAME * whole:  # the vector of a constrained row
            return None
        x = x / self.norm(x)
        if self.residual(value, x) > limit:
            for _ in range(CLEANINGS):
                after = self.iterated(value, x)
                size = self.norm(after)
                if size == 0:
                    return None
                still = self.norm(after - x) <= limit
                # it takes out the faster modes, but may bring in slower ones
                after = after / size
                if still:
                    x = min(x, after, key=lambda y: self.residual(value, y))
                    break
                x = after
            else:
                return None
        return self._refined(value, x)

    def _refined(self, value: complex, x: Any) -> DampedPair:
        """Return the pair with ``lambda`` one step closer to the Rayleigh quotient of ``x``.

        ``x^T (lambda^2 M + lambda C + K) x = 0``: the error left is of second order in that of
        the vector, and the size of the step stays in the error reported. The vector is first
        turned to be as real as it can, or the rounding of ``K x`` would enter the decay.
        """
        size = self.dot(x, self.times(self.matrices[2], x))
        if x.imag.any() and size:
            x = x * cmath.exp(-0.5j * cmath.phase(size))
        terms, m_x, c_x = self._terms(value, x)
        slope, left = self.dot(x, 2 * value * m_x + c_x), self.dot(x, sum(terms))
        if not slope:
            return DampedPair(value, x, self.residual(value, x), math.inf)
        moved = max(
            abs(left),
            self.tolerance * max(self.norm(term) for term in terms),
            ROUNDING * sys.float_info.epsilon * self.ratio * self.dot(x.conj(), m_x).real,
        )
        closer = value - left / slope
        # not near critical damping, where the step is no small one
        if abs(closer - value) <= CLOSE * abs(value) and (closer.imag > 0) == (value.imag > 0):
            value = closer
        return DampedPair(value, x, self.residual(value, x), moved / abs(slope))

    def residual(self, value: complex, x: Any) -> float:
        """Return the norm of the residual over that of the largest of its three terms."""
        terms, _, _ = self._terms(value, x)
        return self.norm(sum(terms)) / (max(self.norm(term) for term in terms) or 1.0)

    def _terms(self, value: complex, x: Any) -> tuple[tuple[Any, Any, Any], Any, Any]:
        """Return the three terms of the problem, ``M x`` and ``C x``."""
        k_x, c_x, m_x = (self.times(matrix, x) for matrix in self.matrices)
        return (k_x, value * c_x, value**2 * m_x), m_x, c_x


class _Rigid:
    """The rigid motions of a problem, and what they do to its eigenvalues near zero.

    Raises
    ------
    SimulationError
        If the damping of a rigid motion is too weak to tell its decay from rounding.
    """

    def __init__(self, problem: _Problem, prefix: str) -> None:
        import numpy as np

        self.problem = problem
        self.motions = _rigid_motions(problem, prefix)
        fastest = math.sqrt(problem.ratio)
        self.still = STILL * fastest
        """An eigenvalue below this, in 1/s, with a rigid vector is the zero of a motion."""
        if not self.motions:
            return
        _, c, m = problem.matrices
        by_mass, by_damping = (
            np.array([[problem.dot(r, problem.times(x, q)).real for q in self.motions]
                      for r in self.motions])
            for x in (m, c)
        )  # fmt: skip
        try:
            rates = np.linalg.eigvals(np.linalg.solve(by_mass, by_damping)).real
        except np.linalg.LinAlgError as error:
            msg = "a part of the body free to move has no mass, so its motion is not determined"
            raise SimulationError(msg) from error
        strongest = diagonal_ratio(c, m)
        acting = [abs(rate) for rate in rates if abs(rate) > SAME**2 * strongest]
        if acting:
            self.still = min(self.still, 0.1 * min(acting))
        if self.still < STILL_AT_LEAST * fastest:
            msg = (
                f"the damping slows a free motion of the body at {min(acting):.3g} 1/s only, too "
                f"slowly to tell from rounding beside its fastest vibration ({fastest:.3g} 1/s): "
                "hold the body, or leave the damping out for the undamped modes (ADR 0051)"
            )
            raise SimulationError(msg)

    def modes(self) -> list[DampedPair]:
        """Return each motion as a mode with ``lambda = 0``."""
        k = self.problem.matrices[0]
        found = []
        for r in self.motions:
            left = self.problem.norm(self.problem.times(k, r))
            found.append(DampedPair(0j, r, left / self.problem.norm(self.problem.diagonal * r), 0))
        return found

    def zero(self, value: complex, x: Any) -> bool:
        """Whether an eigenvalue is the zero of a rigid motion, which is known already."""
        if not self.motions or abs(value) > self.still:
            return False
        x = self.problem.cleared(x)
        for _ in range(CLEANINGS):
            size = self.problem.norm(x)
            if size == 0:
                return False
            if self.problem.norm(_outside(x / size, self.modes(), self.problem)) <= RIGID:
                return True
            x = self.problem.iterated(value, x / size)
        return False


def _rigid_motions(problem: _Problem, prefix: str) -> list[Any]:
    """Return the vectors of ``K x = mu M x`` with ``mu`` zero to rounding. Collective.

    Relative to the largest ``mu`` of the mesh: the test does not depend on the units nor on
    how slow the body is.
    """
    k, _, m = problem.matrices
    zero = HELD * problem.ratio
    wanted = 1
    while True:
        pairs = SlepcEigenSolver().solve(
            k, m, EigenRequest(wanted, -10 * zero, prefix=f"{prefix}free_")
        )
        found = [
            vector.array_r.astype(complex)
            for value, vector in zip(pairs.values, pairs.vectors, strict=True)
            if abs(value) <= zero
        ]
        for vector in pairs.vectors:
            vector.destroy()
        if len(found) < wanted:
            return [x / problem.norm(x) for x in found]
        wanted = 2 * wanted + 5


class _Slowest:
    """The eigenvalues closest to a small real shift, by ``PEP``."""

    def __init__(
        self, problem: _Problem, request: EigenRequest, wanted: int, offset: float
    ) -> None:
        self._problem = problem
        self._offset = offset
        self._configured = _configured(*problem.matrices, request, wanted, offset)
        self.converged = 0
        self._reach = 0.0

    def __enter__(self) -> _Slowest:
        """Build the solver."""
        self._pep = self._configured.__enter__()
        solver = self._pep.getST().getKSP()
        self._problem.inverse = lambda x: self._problem.apply(solver.solve, x)
        self._problem.shift = self._offset
        self._problem.tolerance = float(self._pep.getTolerances()[0])
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        failure: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Free it."""
        self._problem.inverse = None
        self._configured.__exit__(kind, failure, trace)

    def covers(self, distance: float) -> bool:
        """Whether every eigenvalue with ``|lambda|`` up to ``distance`` was found."""
        return distance <= self._reach - self._offset

    def run(self, random: Any, wrong: list[complex], rigid: _Rigid) -> list[DampedPair]:
        """Return the modes found from a random vector, one of each conjugate pair.

        Without the zeros of ``rigid``. The eigenvalues whose vectors solve nothing go to
        ``wrong``.
        """
        k = self._problem.matrices[0]
        real, imaginary = k.createVecRight(), k.createVecRight()
        _search(self._pep, real, random)
        self.converged = int(self._pep.getConverged())
        pairs: list[DampedPair] = []
        before = 0j
        reach = 0.0
        for index in range(self.converged):
            value = complex(self._pep.getEigenpair(index, real, imaginary))
            reach = max(reach, abs(value - self._offset))
            if value.imag < 0:
                value = value.conjugate()
                imaginary.scale(-1.0)
                if abs(value - before) <= SAME * abs(value):  # the conjugate of the one before
                    before = 0j
                    continue
            before = value if value.imag else 0j
            x = real.array_r + 1j * imaginary.array_r
            if rigid.zero(value, x):
                continue
            pair = self._problem.pair(value, x)
            if pair is None:
                wrong.append(value)
            elif not rigid.zero(value, pair.vector):  # the inverse iteration cleaned it
                pairs.append(pair)
        self._reach = reach
        real.destroy()
        imaginary.destroy()
        return pairs


class _Around:
    """The eigenvalues closest to ``i w``, by ``EPS`` on ``w^2 (A^2 + w^2)^-1`` in real numbers.

    With ``z = (u, lambda u / w)``, ``A`` is that of ``(lambda^2 M + lambda C + K) u = 0`` in first
    order, and the operator takes ``(f, g)`` to ``(w u_i, w u_r)``, where
    ``(K - w^2 M + i w C) (u_r + i u_i) = -(w M g + C f) - i w M f``.
    """

    def __init__(
        self, problem: _Problem, request: EigenRequest, wanted: int, offset: float
    ) -> None:
        del offset
        self._problem = problem
        self._request = request
        self._wanted = wanted
        self._speed = request.target  # w, in 1/s
        self.converged = 0
        self._reach = 0.0

    def __enter__(self) -> _Around:
        """Factorise the matrix of the shift and build the eigensolver."""
        from petsc4py import PETSc
        from slepc4py import SLEPc

        k, c, m = self._problem.matrices
        w = self._speed
        near = k.copy()
        different = PETSc.Mat.Structure.DIFFERENT_NONZERO_PATTERN
        near.axpy(-(w**2), m, different)
        across = c.copy()
        across.scale(w)
        back = across.copy()
        back.scale(-1.0)
        nest = PETSc.Mat().createNest([[near, back], [across, near]], comm=k.getComm())
        self._matrix = nest.convert("aij", PETSc.Mat())
        for matrix in (nest, near, across, back):
            matrix.destroy()
        self._ksp = PETSc.KSP().create(k.getComm())
        self._ksp.setOperators(self._matrix)
        self._ksp.setType(PETSc.KSP.Type.PREONLY)
        pc = self._ksp.getPC()
        pc.setType(PETSc.PC.Type.LU)
        pc.setFactorSolverType("mumps")
        self._ksp.setOptionsPrefix(f"{self._request.prefix}shift_")
        # enough here: EPS gets an operator without a matrix, and has nothing to factorise itself
        retry_with_more_memory(self._ksp)
        self._work = self._matrix.createVecs()
        self._parts = k.createVecs()
        sizes = self._matrix.getSizes()
        self._shell = PETSc.Mat().createPython(sizes, self, comm=k.getComm())
        self._shell.setUp()
        self._eps = SLEPc.EPS().create(k.getComm())
        self._given = [f"{self._request.prefix}{name}" for name in self._request.options]
        database = PETSc.Options()
        for name, value in self._request.options.items():
            database.setValue(f"{self._request.prefix}{name}", value)
        eps = self._eps
        eps.setOptionsPrefix(self._request.prefix)
        eps.setOperators(self._shell)
        eps.setProblemType(SLEPc.EPS.ProblemType.NHEP)
        eps.setType(SLEPc.EPS.Type.KRYLOVSCHUR)
        eps.setWhichEigenpairs(SLEPc.EPS.Which.LARGEST_MAGNITUDE)
        eps.setDimensions(self._wanted, PETSc.DECIDE, PETSc.DECIDE)
        eps.setTolerances(self._request.tolerance, self._request.max_iterations)
        eps.setFromOptions()
        self._problem.tolerance = float(eps.getTolerances()[0])
        self._problem.inverse = self._solve
        self._problem.shift = 1j * w
        return self

    def _solve(self, x: Any) -> Any:
        """Solve the system of the shift for a complex vector."""
        right, solution = self._work
        right.array[: x.size] = x.real
        right.array[x.size :] = x.imag
        self._ksp.solve(right, solution)
        return solution.array_r[: x.size] + 1j * solution.array_r[x.size :]

    def __exit__(
        self,
        kind: type[BaseException] | None,
        failure: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        """Free the solvers and the options."""
        from petsc4py import PETSc

        self._problem.inverse = None
        if failure is None:
            self._eps.destroy()
        else:
            free_failed(self._eps, failure)
        for thing in (self._shell, self._ksp, self._matrix, *self._work, *self._parts):
            thing.destroy()
        database = PETSc.Options()
        for name in self._given:
            database.delValue(name)

    def covers(self, distance: float) -> bool:
        """Whether every eigenvalue closer to ``i w`` than ``distance`` was found.

        The search takes those of smallest ``|lambda - i w| |lambda + i w|``, and the second
        factor is at most ``2 w`` more than the first.
        """
        return distance * (2 * self._speed + distance) <= self._reach

    def mult(self, matrix: Any, x: Any, y: Any) -> None:
        """Apply the operator (called by PETSc)."""
        del matrix
        _, c, m = self._problem.matrices
        w = self._speed
        right, solution = self._work
        given, product = self._parts
        size = given.getLocalSize()
        f, g = x.array_r[:size], x.array_r[size:]
        given.array[:] = f
        c.mult(given, product)
        top = -product.array_r
        m.mult(given, product)
        right.array[size:] = -w * product.array_r
        given.array[:] = g
        m.mult(given, product)
        right.array[:size] = top - w * product.array_r
        self._ksp.solve(right, solution)
        y.array[:size] = w * solution.array_r[size:]
        y.array[size:] = w * solution.array_r[:size]

    def run(self, random: Any, wrong: list[complex], rigid: _Rigid) -> list[DampedPair]:
        """Return the modes found from a random vector, one of each conjugate pair.

        Without the zeros of ``rigid``. The eigenvalues whose vectors solve nothing go to
        ``wrong``.
        """
        real, imaginary = self._shell.createVecs()
        _search(self._eps, real, random)
        self.converged = int(self._eps.getConverged())
        size = self._parts[0].getLocalSize()
        inverses: list[complex] = []
        span: list[Any] = []
        for index in range(self.converged):
            inverses.append(complex(self._eps.getEigenpair(index, real, imaginary)))
            for vector in (real, imaginary):
                span += [vector.array_r[:size].copy(), vector.array_r[size:].copy()]
        real.destroy()
        imaginary.destroy()
        w = self._speed
        self._reach = max((w**2 / abs(theta) for theta in inverses if theta), default=0.0)
        pairs, met = [], set()
        for value, x in _projected(span, self._problem, w):
            if value.imag < 0 or value == 0:
                continue
            theta = w**2 / (value**2 + w**2)
            same = {
                i for i, other in enumerate(inverses)
                if min(abs(other - theta), abs(other.conjugate() - theta)) <= CLOSE * abs(theta)
            }  # fmt: skip
            if same and rigid.zero(value, x):
                met |= same
                continue
            pair = self._problem.pair(value, x, PROJECTED) if same else None
            if pair is not None:
                met |= same
                pairs.append(self._bounded(pair))
        for i, theta in enumerate(inverses):
            if i not in met and theta:
                root = w * cmath.sqrt(1 / theta - 1)
                wrong.append(complex(-abs(root.real), abs(root.imag)))
        return pairs

    def _bounded(self, pair: DampedPair) -> DampedPair:
        """Return the pair with an error that holds among eigenvalues close to each other too.

        The vector may then mix theirs, and ``lambda`` be a mean, with nothing left to first
        order. An inverse iteration moves the part of a mode ``lambda_2`` in it by about
        ``(lambda - lambda_2) / (i w - lambda_2)`` of its size.
        """
        moved = self._problem.norm(self._problem.iterated(pair.value, pair.vector) - pair.vector)
        far = abs(pair.value - 1j * self._speed)
        return replace(pair, error=max(pair.error, moved * far))


def _search(solver: Any, start: Any, random: Any) -> None:
    """Solve from a random vector, and from another if LAPACK fails. Collective.

    It may refuse to put in order a small matrix with eigenvalues almost equal, as those of
    several copies of a mode are.
    """
    from petsc4py import PETSc

    for left in reversed(range(STARTS)):
        start.setRandom(random)
        solver.setInitialSpace(start)
        try:
            solver.solve()
        except (PETSc.Error, SystemError) as error:  # SystemError: raised in a callback
            if not left or petsc_code(error) != LIBRARY:
                raise
        else:
            return


def _projected(span: list[Any], problem: _Problem, scale: float) -> list[tuple[complex, Any]]:
    """Return the eigenvalues and vectors of the problem projected on real vectors.

    ``scale``, in 1/s, is the size of the eigenvalues of interest.
    """
    import numpy as np

    basis: list[Any] = []
    for vector in span:
        vector = problem.cleared(vector)
        size = problem.norm(vector)
        if size == 0:
            continue
        rest = vector / size
        for _ in range(2):
            for known in basis:
                rest = rest - problem.dot(known, rest).real * known
        size = problem.norm(rest)
        if size > SAME:
            basis.append(rest / size)
    if not basis:
        return []
    k, c, m = (
        np.array([[problem.dot(x, problem.times(a, y)).real for y in basis] for x in basis])
        for a in problem.matrices
    )
    count = len(basis)
    left = np.block([[np.zeros((count, count)), np.eye(count)], [-k, -scale * c]])
    right = np.block(
        [[np.eye(count), np.zeros((count, count))], [np.zeros((count, count)), scale**2 * m]]
    )
    # inverted about the real number ``scale``, a growth no body has: the projected mass may be
    # singular (a part without mass), and the real eigenvalues stay real
    values, vectors = np.linalg.eig(np.linalg.solve(left - right, right))
    together = np.array(basis)
    return [
        ((1 + 1 / complex(value)) * scale, vector[:count] @ together)
        for value, vector in zip(values, vectors.T, strict=True)
        if abs(value) > sys.float_info.epsilon * abs(values).max()
    ]


def _unknown(
    found: list[DampedPair], known: list[DampedPair], problem: _Problem
) -> list[DampedPair]:
    """Return the pairs of ``found`` whose vectors are not among ``known``.

    Of a copy of a repeated eigenvalue only the part outside the known ones is kept.
    """
    new: list[DampedPair] = []
    for pair in found:
        near = [q for q in [*known, *new] if abs(q.value - pair.value) <= CLOSE * _size(pair)]
        if problem.norm(_outside(pair.vector, near, problem)) < INDEPENDENT:
            continue
        kept = _apart(pair, near, problem)
        if kept is not None:
            new.append(kept)
    return new


def _orthogonal(found: list[DampedPair], problem: _Problem) -> list[DampedPair]:
    """Return the pairs of one search, the copies of each repeated eigenvalue made orthogonal.

    Two whose vectors hardly differ are left as they are: near critical damping two eigenvalues
    and their vectors meet, and nothing outside the first is a mode.
    """
    kept: list[DampedPair] = []
    for pair in found:
        kept.append(_apart(pair, kept, problem) or pair)
    return kept


def _apart(pair: DampedPair, others: list[DampedPair], problem: _Problem) -> DampedPair | None:
    """Return a pair with the part of its vector outside its copies among ``others``.

    ``None`` if that part is too small or, checked again, no mode.
    """
    copies = [q for q in others if abs(q.value - pair.value) <= SAME * _size(pair)]
    if not copies:
        return pair
    rest = _outside(pair.vector, copies, problem)
    if problem.norm(rest) < INDEPENDENT:
        return None
    return problem.pair(pair.value, rest)


def _outside(x: Any, pairs: list[DampedPair], problem: _Problem) -> Any:
    """Return the part of ``x`` orthogonal to the vectors of ``pairs``."""
    basis: list[Any] = []
    for vector in [*(pair.vector for pair in pairs), x]:
        rest = vector
        for _ in range(2):  # twice: the first pass leaves the rounding of a small rest
            for known in basis:
                rest = rest - problem.dot(known.conj(), rest) * known
        size = problem.norm(rest)
        if vector is x:
            return rest
        if size > SAME:
            basis.append(rest / size)
    raise AssertionError  # pragma: no cover - x is the last one


@contextmanager
def _configured(
    k: Any, c: Any, m: Any, request: EigenRequest, wanted: int, shift: float
) -> Iterator[Any]:
    """Give the ``PEP`` of a request, options applied; it and they go at the end. Collective.

    Raises
    ------
    SimulationError
        If the options are not taken.
    """
    from petsc4py import PETSc
    from slepc4py import SLEPc

    pep = SLEPc.PEP().create(k.getComm())
    database = PETSc.Options()
    given = [f"{request.prefix}{name}" for name in request.options]
    try:
        for name, value in request.options.items():
            database.setValue(f"{request.prefix}{name}", value)
        pep.setOptionsPrefix(request.prefix)
        pep.setOperators([k, c, m])
        pep.setProblemType(SLEPc.PEP.ProblemType.GENERAL)
        pep.setType(SLEPc.PEP.Type.TOAR)
        # SLEPc would take the size of K from the 1 of its constrained rows, if that is the largest
        pep.setScale(SLEPc.PEP.Scale.SCALAR, math.sqrt(diagonal_ratio(k, m)))
        pep.setDimensions(wanted, PETSc.DECIDE, PETSc.DECIDE)
        pep.setTolerances(request.tolerance, request.max_iterations)
        pep.setTarget(shift)
        pep.setWhichEigenpairs(SLEPc.PEP.Which.TARGET_MAGNITUDE)
        transform = pep.getST()
        transform.setType(SLEPc.ST.Type.SINVERT)
        ksp = transform.getKSP()
        ksp.setType(PETSc.KSP.Type.PREONLY)
        pc = ksp.getPC()
        pc.setType(PETSc.PC.Type.LU)
        pc.setFactorSolverType("mumps")
        del transform, ksp, pc  # as in :func:`.eigen.configured`
        try:
            pep.setFromOptions()
            set_up_eigensolver(pep)
        except (PETSc.Error, SystemError) as error:
            msg = f"the eigensolver failed (PETSc error {petsc_code(error)})"
            raise SimulationError(msg) from error
        yield pep
    except BaseException as failure:
        free_failed(pep, failure)
        raise
    else:
        pep.destroy()
    finally:
        for name in given:
            database.delValue(name)

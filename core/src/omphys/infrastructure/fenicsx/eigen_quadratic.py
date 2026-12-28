r"""Damped modes ``(lambda^2 M + lambda C + K) u = 0`` (ADR 0051, note on damped modes).

``K``, ``C`` and ``M`` are real and symmetric; ``lambda = -zeta w0 +- i wd``, in 1/s, of the
free motion ``u exp(lambda t)``. SLEPc's ``PEP`` (TOAR, scaled) solves it by inversion of
``K``, factorised once by MUMPS as a general matrix, so ``K`` may be indefinite (an unstable
equilibrium). The target is 0: PETSc works in real numbers here, so no shift can be near
``i w``, and the eigenvalues found are those of smallest ``|lambda|``.

**A free body** (``K`` singular) is refused, not only because ``K`` has to be factorised:
its zero is a double eigenvalue without a second vector wherever the damping does not act on
the rigid motion, and rounding turns it into a slow oscillation that does not exist.
:func:`stiffness_is_singular` compares the slowest undamped mode with the fastest one of the
mesh.

**Nothing left out in silence.** A conjugate pair is one mode, so twice the modes asked for,
and one, are sought. A Krylov method may pass over copies of a repeated eigenvalue, and
``PEP`` takes no deflation space: the search is repeated from another random vector, which
gives another vector of the same eigenspace, until a search brings nothing new
(:func:`_unknown`).

**Dirichlet rows** have 1 on the diagonal of ``K`` and nothing in ``C`` and ``M``: eigenvalues
at infinity, which come as large finite numbers whose vectors do not solve the problem.
They are told by ``K^-1 (lambda^2 M + lambda C) u``, which is ``-u`` for a mode and nothing for
them (:meth:`_Problem.pair`).

**Error.** The matrices are symmetric, so the left vector is the right one, and a change
``r`` of the problem moves ``lambda`` by ``u^T r / u^T (2 lambda M + C) u``: the divisor
vanishes at critical damping, where two eigenvalues and their vectors meet.

``slepc4py`` and ``petsc4py`` are imported inside the functions.
"""

from __future__ import annotations

import math
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omphys.application.ports.eigen import EigenProblem, EigenRequest
from omphys.application.ports.simulation import SENSITIVE, ModeSummary, SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import FieldVariable
from omphys.domain.study import Eigenfrequency
from omphys.infrastructure.fenicsx.direct import set_up_eigensolver
from omphys.infrastructure.fenicsx.eigen import (
    ModeResult,
    SlepcEigenSolver,
    diagonal_ratio,
    has_modal_mass,
    normalise_pair,
    petsc_code,
)
from omphys.infrastructure.fenicsx.mixed import FieldView
from omphys.infrastructure.fenicsx.output import FieldOutput, mode_file

HELD = 1e-12
"""``K`` is singular if ``K x = mu M x`` has a ``mu`` below this fraction of its largest.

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

The mode of a softly held body, much slower than the mesh allows, may pass it too, as the terms
of ``K u`` cancel. One inverse iteration then takes the faster modes out of its vector."""

CANCELLED = 10
"""After that, the residual must be within this many tolerances of the terms ``K_ii u_i``."""

SEARCHES = 20
"""Searches for missed copies, at most."""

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
    """The modes of smallest ``|lambda|``, ascending.

    ``converged`` counts the eigenvalues of the first search, constrained rows included, and
    ``complete`` is false when the searches ended while still finding copies. ``left_out``
    are the ``|lambda|``, in 1/s, below that of the last mode which came with a vector that
    does not solve the problem; there should be none.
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
        For a body free to move, or if the solve fails.
    """
    from dolfinx import fem

    study, number_of_step, label = where
    place = f"study {study}, step {number_of_step}, physics {label}"
    k, c, m = matrices
    settings = step.eigensolver
    prefix = f"omphys_{stem}_"
    ratio = diagonal_ratio(k, m)
    if stiffness_is_singular(k, m, ratio, prefix):
        msg = (
            f"physics {label}: nothing holds the field against a uniform shift or another "
            "motion without stiffness, or so little that rounding hides it, and damped modes "
            "are not solved then: the zero eigenvalue of that motion may be double, and "
            "rounding would turn it into a slow oscillation. Hold it (a dirichlet condition, "
            "or an elastic support: a boundary absorption or an absorption coefficient), or "
            "leave the damping out for the undamped modes, which do take a free body (ADR 0051)"
        )
        raise SimulationError(msg)
    request = EigenRequest(
        step.modes,
        0.0,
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
                    file=mode_file(output_dir, stem, formats),
                    modal_mass_note=missing,
                    error=pair.error if math.isfinite(pair.error) else None,
                    root=pair.value,
                    imaginary_file=mode_file(output_dir, other, formats),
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
        notes.append("copies of repeated modes were still being found when the search ended")
    if solved.left_out:
        sizes = ", ".join(f"{size:.4g}" for size in solved.left_out)
        notes.append(
            f"{len(solved.left_out)} eigenvalue(s) of size {sizes} 1/s left out, as their "
            "vectors do not solve the problem: a mode may be missing"
        )
    return notes


def stiffness_is_singular(k: Any, m: Any, ratio: float, prefix: str) -> bool:
    """Whether ``K x = mu M x`` has a zero to rounding, relative to ``ratio``. Collective.

    ``ratio`` is the largest ``K_ii / M_ii``, of the order of the largest ``mu`` of the mesh:
    the test does not depend on the units nor on how slow the body is.
    """
    zero = HELD * ratio
    request = EigenRequest(1, -10 * zero, prefix=f"{prefix}free_")
    pairs = SlepcEigenSolver().solve(k, m, request)
    for vector in pairs.vectors:
        vector.destroy()
    return any(abs(value) <= zero for value in pairs.values)


def solve_quadratic(k: Any, c: Any, m: Any, ratio: float, request: EigenRequest) -> DampedPairs:
    """Find the ``request.count`` modes of smallest ``|lambda|``, a pair as one. Collective.

    ``ratio`` as in :func:`stiffness_is_singular`; ``K`` must not be singular.

    Raises
    ------
    SimulationError
        If the solve fails.
    """
    from petsc4py import PETSc

    count = request.count
    known: list[DampedPair] = []
    converged, complete = 0, False
    wrong: list[float] = []
    with _configured(k, c, m, request) as pep:
        tolerance = float(pep.getTolerances()[0])
        problem = _Problem(k, c, m, ratio, tolerance, pep.getST().getKSP())
        random = PETSc.Random().create(k.getComm())
        random.setSeed(SEED)
        start = k.createVecRight()
        try:
            for search in range(SEARCHES):
                start.setRandom(random)
                pep.setInitialSpace(start)
                pep.solve()
                found = _read(pep, problem, wrong)
                if search == 0:
                    converged = int(pep.getConverged())
                    known = found
                    continue
                last = _size(known[count - 1]) if len(known) >= count else math.inf
                new = _unknown(found, known, problem)
                known = sorted([*known, *new], key=_size)
                if all(_size(pair) >= last * (1 - NEARER) for pair in new):
                    complete = True
                    break
        except (PETSc.Error, SystemError) as error:  # SystemError: raised in a callback
            msg = f"the eigensolver failed (PETSc error {petsc_code(error)})"
            raise SimulationError(msg) from error
        finally:
            start.destroy()
            random.destroy()
    kept = tuple(known[:count])
    last = _size(kept[-1]) if len(kept) == count else 0.0
    return DampedPairs(kept, converged, complete, tuple(v for v in wrong if v < last))


def _size(pair: DampedPair) -> float:
    """``|lambda|``."""
    return abs(pair.value)


class _Problem:
    """The three matrices, and the residual and the error of a pair of theirs."""

    def __init__(
        self, k: Any, c: Any, m: Any, ratio: float, tolerance: float, inverse: Any
    ) -> None:
        self.matrices = (k, c, m)
        self.ratio = ratio
        self.tolerance = tolerance
        self.inverse = inverse
        """The linear solver of ``K``, or of a multiple of it."""
        self.comm = k.getComm().tompi4py()
        self.diagonal = abs(k.getDiagonal().array_r)

    def dot(self, x: Any, y: Any) -> complex:
        """Return ``x^T y``, without conjugation, over every process."""
        return complex(self.comm.allreduce(complex(x @ y)))

    def norm(self, x: Any) -> float:
        """Euclidean norm over every process."""
        return math.sqrt(max(self.dot(x.conj(), x).real, 0.0))

    def times(self, matrix: Any, x: Any) -> Any:
        """Return the product of a real matrix and a complex vector (owned values)."""
        return self._apply(matrix.mult, x)

    def _apply(self, operator: Callable[[Any, Any], None], x: Any) -> Any:
        given, product = self.matrices[0].createVecs()
        parts = []
        for part in (x.real, x.imag):
            given.array[:] = part
            operator(given, product)
            parts.append(product.array_r.copy())
        given.destroy()
        product.destroy()
        return parts[0] + 1j * parts[1]

    def pair(self, value: complex, x: Any) -> DampedPair | None:
        """Return the pair with its residual and its error; ``None`` if it is no mode."""
        x, terms, m_x, c_x = self._terms(value, x)
        left, largest = self.norm(sum(terms)), max(self.norm(term) for term in terms)
        if left > SOLVED * largest:
            x = self._apply(self.inverse.solve, terms[1] + terms[2])
            if self.norm(x) == 0:
                return None
            x, terms, m_x, c_x = self._terms(value, x)
            left, largest = self.norm(sum(terms)), max(self.norm(term) for term in terms)
            if left > CANCELLED * self.tolerance * self.norm(self.diagonal * x):
                return None
        divisor = abs(self.dot(x, 2 * value * m_x + c_x))
        moved = max(
            abs(self.dot(x, sum(terms))),
            self.tolerance * largest,
            sys.float_info.epsilon * self.ratio * self.dot(x.conj(), m_x).real,
        )
        error = moved / divisor if divisor > 0 else math.inf
        return DampedPair(value, x, left / largest, error)

    def _terms(self, value: complex, x: Any) -> tuple[Any, tuple[Any, Any, Any], Any, Any]:
        """Return ``x`` scaled to 1, the three terms of the problem, ``M x`` and ``C x``."""
        x = x / self.norm(x)
        k_x, c_x, m_x = (self.times(matrix, x) for matrix in self.matrices)
        return x, (k_x, value * c_x, value**2 * m_x), m_x, c_x


def _read(pep: Any, problem: _Problem, wrong: list[float]) -> list[DampedPair]:
    """Return the converged modes of ``pep``, one of each conjugate pair, by ``|lambda|``.

    Those of the pairs that are no modes go to ``wrong``.
    """
    k = problem.matrices[0]
    real, imaginary = k.createVecRight(), k.createVecRight()
    pairs: list[DampedPair] = []
    before = 0j
    for index in range(int(pep.getConverged())):
        value = complex(pep.getEigenpair(index, real, imaginary))
        if value.imag < 0:
            value = value.conjugate()
            imaginary.scale(-1.0)
            if abs(value - before) <= SAME * abs(value):  # the conjugate of the one before
                before = 0j
                continue
        before = value if value.imag else 0j
        pair = problem.pair(value, real.array_r + 1j * imaginary.array_r)
        if pair is None:
            wrong.append(abs(value))
        else:
            pairs.append(pair)
    real.destroy()
    imaginary.destroy()
    return sorted(pairs, key=_size)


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
        copies = [q for q in near if abs(q.value - pair.value) <= SAME * _size(pair)]
        kept = problem.pair(pair.value, _outside(pair.vector, copies, problem))
        if kept is not None:
            new.append(kept)
    return new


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
def _configured(k: Any, c: Any, m: Any, request: EigenRequest) -> Iterator[Any]:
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
        pep.setScale(SLEPc.PEP.Scale.SCALAR)
        wanted = min(2 * request.count + 1, 2 * k.getSize()[0])
        pep.setDimensions(wanted, PETSc.DECIDE, PETSc.DECIDE)
        pep.setTolerances(request.tolerance, request.max_iterations)
        pep.setTarget(request.target)
        pep.setWhichEigenpairs(SLEPc.PEP.Which.TARGET_MAGNITUDE)
        transform = pep.getST()
        transform.setType(SLEPc.ST.Type.SINVERT)
        ksp = transform.getKSP()
        ksp.setType(PETSc.KSP.Type.PREONLY)
        pc = ksp.getPC()
        pc.setType(PETSc.PC.Type.LU)
        pc.setFactorSolverType("mumps")
        try:
            pep.setFromOptions()
            set_up_eigensolver(pep)
        except (PETSc.Error, SystemError) as error:
            msg = f"the eigensolver failed (PETSc error {petsc_code(error)})"
            raise SimulationError(msg) from error
        yield pep
    finally:
        pep.destroy()
        for name in given:
            database.delValue(name)

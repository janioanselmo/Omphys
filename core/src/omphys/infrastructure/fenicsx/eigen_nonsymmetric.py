r"""Non-symmetric eigenproblems ``K phi = lambda M phi`` (ADR 0051, note of 2026-12-27).

Transport by a velocity makes ``K`` (and ``M``, with streamline stabilisation) real and not
symmetric. SLEPc solves ``GNHEP`` with Krylov-Schur on the shift-and-invert transformation of
the symmetric problem (:mod:`.eigen`), and finds the eigenvalues closest to the target in the
complex plane. A complex one comes with its conjugate; :class:`_Mode` holds one of the two,
the one with a positive imaginary part.

**Sensitivity.** The eigenvalues of such a matrix may be ill-conditioned: a residual moves
one by up to ``|M^T psi| |phi| / |psi^T M phi|`` times its size, where the left vector ``psi``
(``psi^T K = lambda psi^T M``) may be almost orthogonal to ``M phi``. So the transposed
problem is solved too, and its vectors combined so that each is ``M``-orthogonal to every
mode found but its own. The error reported is the largest of three estimates
(:func:`_errors`): that factor times the tolerance the solver met, on the operator it
iterates; the first-order shift ``psi^T r / psi^T M phi`` of the residual ``r`` as computed;
and the distance to the closest eigenvalue of the transposed problem, which the same
rounding moves elsewhere.

**Repeated eigenvalues.** The modes found are deflated and the solver looks again, as in
the symmetric problem. What it then finds, ``v``, is an eigenvector only up to the modes
deflated: ``(K - lambda M) v`` is a combination of the ``M phi_j``, and ``v`` plus that of
the ``phi_j / (lambda - lambda_j)`` cancels it.

**Symmetric but indefinite.** The buckling of a nonlinear model in a mixed formulation has two
symmetric matrices, none definite, and may have complex pairs too. The left vectors are then
the right ones, and the transposed problem is not solved.

``slepc4py`` and ``petsc4py`` are imported inside the functions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.eigen import EigenPairs, EigenProblem, EigenRequest
from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.eigen import (
    NOTHING_LEFT,
    configured,
    petsc_code,
)

NEARER = 1e-6
"""A mode was missed if it is nearer than the last one found by this relative margin.

Wider than in the symmetric problem, whose eigenvalues are better conditioned."""

SAME = 1e-6
"""Eigenvalues within this relative distance are copies of a repeated one."""

MORE_LEFT = 4
"""Modes of the transposed problem asked for beyond those of the problem itself."""

SEARCHES = 20
"""Searches for missed copies, at most."""


@dataclass(frozen=True, slots=True)
class _Mode:
    """An eigenvalue and its vector ``real + i imaginary`` (``None`` for a real one)."""

    value: complex
    real: Any
    imaginary: Any = None

    @property
    def vectors(self) -> list[Any]:
        """The PETSc vectors: one, or two for a complex pair."""
        return [self.real] if self.imaginary is None else [self.real, self.imaginary]

    def times(self, matrix: Any) -> _Mode:
        """Return the product of a real matrix and the vector, with the same value."""
        products = []
        for vector in self.vectors:
            product = matrix.createVecLeft()
            matrix.mult(vector, product)
            products.append(product)
        return _Mode(self.value, *products)

    def dot(self, other: _Mode, *, conjugate: bool = False) -> complex:
        """Return ``self^T other``, or ``self^H other``. Collective."""
        found = complex(self.real.dot(other.real))
        sign = -1 if conjugate else 1
        if other.imaginary is not None:
            found += 1j * self.real.dot(other.imaginary)
        if self.imaginary is not None:
            found += sign * 1j * self.imaginary.dot(other.real)
        if self.imaginary is not None and other.imaginary is not None:
            found -= sign * self.imaginary.dot(other.imaginary)
        return found

    def norm(self) -> float:
        """Euclidean norm. Collective."""
        return math.hypot(*(float(vector.norm()) for vector in self.vectors))

    def destroy(self) -> None:
        """Free the vectors."""
        for vector in self.vectors:
            vector.destroy()


def solve_nonsymmetric(a: Any, b: Any, request: EigenRequest) -> EigenPairs:
    """Find the ``request.count`` eigenvalues of ``A x = lambda B x`` closest to the target.

    One more if the last is one of a complex pair. Collective.

    Raises
    ------
    SimulationError
        If the solve fails.
    """
    from petsc4py import PETSc

    modes, converged, met = _search(a, b, request, request.count)
    if request.problem is EigenProblem.INDEFINITE:  # symmetric: the left vectors are the right
        errors, residuals = _errors(a, b, b, modes, modes, met)
        return _as_pairs(modes, converged, errors, residuals)
    transposed = a.transpose(PETSc.Mat()), b.transpose(PETSc.Mat())
    left: list[_Mode] = []
    try:
        left, _, _ = _search(*transposed, request, request.count + MORE_LEFT)
        errors, residuals = _errors(a, b, transposed[1], modes, left, met)
    finally:
        for mode in left:
            mode.destroy()
        for matrix in transposed:
            matrix.destroy()
    return _as_pairs(modes, converged, errors, residuals)


def _as_pairs(
    modes: Sequence[_Mode], converged: int, errors: Sequence[float], residuals: Sequence[float]
) -> EigenPairs:
    """Return the modes in ascending order, the two vectors of a pair one after the other."""
    order = sorted(range(len(modes)), key=lambda i: (modes[i].value.real, modes[i].value.imag))
    values, imaginary, vectors, found, sizes = [], [], [], [], []
    for i in order:
        mode = modes[i]
        signs = (0.0,) if mode.imaginary is None else (1.0, -1.0)
        for sign, vector in zip(signs, mode.vectors, strict=True):
            values.append(mode.value.real)
            imaginary.append(sign * abs(mode.value.imag))
            vectors.append(vector)
            found.append(residuals[i])
            sizes.append(errors[i])
    return EigenPairs(
        tuple(values), tuple(vectors), tuple(found), converged, tuple(imaginary), tuple(sizes)
    )


def _search(
    a: Any, b: Any, request: EigenRequest, count: int
) -> tuple[list[_Mode], int, tuple[complex, float]]:
    """Return the modes closest to the target, a pair as one, and how many converged.

    Then the target and the tolerance used, which the options may have changed.
    """
    from petsc4py import PETSc

    with configured(a, b, request, count) as eps:
        try:
            eps.solve()
            converged = int(eps.getConverged())
            target, tolerance = complex(eps.getTarget()), float(eps.getTolerances()[0])
            modes = _nearest(_modes(eps, a, converged), target, count)
            if converged >= count:
                modes = _with_missed(eps, a, b, modes, target, count)
        except (PETSc.Error, SystemError) as error:  # SystemError: raised in a callback
            msg = f"the eigensolver failed (PETSc error {petsc_code(error)})"
            raise SimulationError(msg) from error
    return modes, converged, (target, tolerance)


def _modes(eps: Any, a: Any, converged: int) -> list[_Mode]:
    """Read the converged modes of ``eps``, one of each complex pair."""
    modes = []
    for index in range(converged):
        real, imaginary = a.createVecRight(), a.createVecRight()
        value = complex(eps.getEigenpair(index, real, imaginary))
        if value.imag > 0:
            modes.append(_Mode(value, real, imaginary))
            continue
        imaginary.destroy()
        if value.imag < 0:  # the conjugate of the one before
            real.destroy()
        else:
            modes.append(_Mode(value, real))
    return modes


def _nearest(modes: list[_Mode], target: complex, count: int) -> list[_Mode]:
    """Keep the closest modes to the target that hold ``count`` real vectors; free the rest."""
    modes = sorted(modes, key=lambda mode: abs(mode.value - target))
    held = 0
    for index, mode in enumerate(modes):
        if held >= count:
            for left in modes[index:]:
                left.destroy()
            return modes[:index]
        held += len(mode.vectors)
    return modes


def _with_missed(
    eps: Any, a: Any, b: Any, modes: list[_Mode], target: complex, count: int
) -> list[_Mode]:
    """Add the copies of repeated eigenvalues the solve passed over. Collective."""
    from petsc4py import PETSc

    eps.setDimensions(1, PETSc.DECIDE, PETSc.DECIDE)
    for _ in range(min(count, SEARCHES)):
        eps.setDeflationSpace([vector for mode in modes for vector in mode.vectors])
        try:
            eps.solve()
        except (PETSc.Error, SystemError) as error:
            if petsc_code(error) == NOTHING_LEFT:
                break
            raise
        found = _nearest(_modes(eps, a, int(eps.getConverged())), target, 1)
        last = abs(modes[-1].value - target)
        if not found or abs(found[0].value - target) >= last - NEARER * last:
            for mode in found:
                mode.destroy()
            break
        _complete(a, b, found[0], modes)
        modes = _nearest([*modes, *found], target, count)
    return modes


def _expanded(modes: Sequence[_Mode]) -> list[tuple[int, bool]]:
    """Every eigenvector of the modes: its mode and whether it is the conjugate."""
    return [
        (index, conjugate)
        for index, mode in enumerate(modes)
        for conjugate in ((False,) if mode.imaginary is None else (False, True))
    ]


def _gram(left: Sequence[_Mode], right: Sequence[_Mode], *, conjugate: bool = False) -> Any:
    """Return the products of two sets of modes, over all their eigenvectors. Collective."""
    import numpy as np

    rows, columns = _expanded(left), _expanded(right)
    # x^T y and x^T conj(y) give the other two by conjugation
    plain = {(i, j): x.dot(y) for i, x in enumerate(left) for j, y in enumerate(right)}
    mixed = {
        (i, j): x.dot(y, conjugate=True) for i, x in enumerate(left) for j, y in enumerate(right)
    }  # conj(x)^T y
    found = np.empty((len(rows), len(columns)), dtype=complex)
    for r, (i, first) in enumerate(rows):
        for c, (j, second) in enumerate(columns):
            first_ = first != conjugate
            if first_ == second:
                value = plain[i, j]
                found[r, c] = value.conjugate() if first_ else value
            else:
                value = mixed[i, j]
                found[r, c] = value if first_ else value.conjugate()
    return found


def _complete(a: Any, b: Any, new: _Mode, known: Sequence[_Mode]) -> None:
    """Make a vector found with the ``known`` ones deflated an eigenvector, in place."""
    import numpy as np

    residual = _residual(a, b, new)
    others = [mode for mode in known if abs(mode.value - new.value) > SAME * abs(new.value)]
    images = [mode.times(b) for mode in others]
    try:
        if not others:
            return
        gram = _gram(images, images, conjugate=True)
        sides = _gram(images, [residual], conjugate=True)[:, 0]
        parts = np.linalg.lstsq(gram, sides, rcond=None)[0]
        for (index, conjugate), part in zip(_expanded(others), parts, strict=True):
            other = others[index]
            value = other.value.conjugate() if conjugate else other.value
            # (K - lambda M) phi_j = (lambda_j - lambda) M phi_j
            factor = part / (new.value - value)
            _add(new, factor, other, conjugate=conjugate)
    finally:
        for mode in (residual, *images):
            mode.destroy()


def _add(mode: _Mode, factor: complex, other: _Mode, *, conjugate: bool) -> None:
    """Add ``factor`` times an eigenvector to a mode; a real mode keeps the real part."""
    mode.real.axpy(factor.real, other.real)
    if mode.imaginary is not None:
        mode.imaginary.axpy(factor.imag, other.real)
    if other.imaginary is not None:
        sign = -1 if conjugate else 1
        mode.real.axpy(-sign * factor.imag, other.imaginary)
        if mode.imaginary is not None:
            mode.imaginary.axpy(sign * factor.real, other.imaginary)


def _residual(a: Any, b: Any, mode: _Mode) -> _Mode:
    """Return ``A x - lambda B x``."""
    residual, image = mode.times(a), mode.times(b)
    minus = _Mode(-mode.value, image.real, image.imaginary)
    _add(residual, minus.value, minus, conjugate=False)
    image.destroy()
    return residual


def _errors(
    a: Any,
    b: Any,
    b_transposed: Any,
    modes: Sequence[_Mode],
    left: Sequence[_Mode],
    met: tuple[complex, float],
) -> tuple[list[float], list[float]]:
    """Return the estimated error and the relative residual of each mode. Collective.

    ``met`` is the target ``s`` and the tolerance: the solver iterates on ``(K - s M)^-1 M``,
    whose eigenvalue ``1 / (lambda - s)`` has the left vector ``M^T psi``, and stops when its
    relative residual is below the tolerance.
    """
    images = [mode.times(b) for mode in modes]
    leftovers = [_residual(a, b, mode) for mode in modes]
    residuals = []
    for mode, image, leftover in zip(modes, images, leftovers, strict=True):
        scale = abs(mode.value) * image.norm()
        residuals.append(leftover.norm() / (scale if scale > 0 else 1.0))
    if left and modes:
        errors = _estimates(b_transposed, modes, left, images, leftovers, met)
    else:
        errors = [math.inf] * len(modes)
    for vector in (*images, *leftovers):
        vector.destroy()
    return errors, residuals


def _estimates(
    b_transposed: Any,
    modes: Sequence[_Mode],
    left: Sequence[_Mode],
    images: Sequence[_Mode],
    leftovers: Sequence[_Mode],
    met: tuple[complex, float],
) -> list[float]:
    """Return the estimated error of each mode (:func:`_errors`). Collective."""
    import numpy as np

    target, tolerance = met
    products = _gram(left, images)  # psi_i^T B phi_j
    # psi = sum_i c_i psi_i with psi^T B phi_j = 1 for its own mode, 0 for the others
    own = np.eye(products.shape[1])
    parts = np.linalg.lstsq(products.T, own, rcond=None)[0]
    lefts = [mode.times(b_transposed) for mode in left]
    lengths = _gram(lefts, lefts, conjugate=True)
    for vector in lefts:
        vector.destroy()
    shifts = _gram(left, leftovers)  # psi_i^T r_j
    values = np.array([left[i].value for i, _ in _expanded(left)])  # Im >= 0, as in modes
    errors = []
    for column, (index, conjugate) in enumerate(_expanded(modes)):
        if conjugate:
            continue
        part = parts[:, column]
        length = math.sqrt(max(float((part.conj() @ lengths @ part).real), 0.0))
        away = float(np.abs(values - modes[index].value).min())
        mode = modes[index]
        spread = length * mode.norm() * tolerance * abs(mode.value - target)
        errors.append(max(spread, abs(complex(part @ shifts[:, column])), away))
    return errors

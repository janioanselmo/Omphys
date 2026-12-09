r"""The radiosity (net-radiation) balance of a grey, diffuse enclosure (ADR 0022, §1).

For patches ``a = 1 .. n`` with emissivity :math:`\varepsilon_a`, view factors
:math:`F_{ab}`, ambient factor :math:`F_{a,amb}` and ambient emissive power
:math:`e_a = \sigma T_{amb,a}^4`, the irradiation :math:`G` and the radiosity
:math:`J` satisfy

.. math::

    G_a = \sum_b F_{ab} J_b + F_{a,amb} e_a, \qquad
    J_a = E_a + (1 - \varepsilon_a) G_a,

with :math:`E_a` the patch-mean emitted power, :math:`(1/A_a)\int_a \varepsilon \sigma T^4`.
Eliminating :math:`J`:

.. math::

    (I - F R) G = F E + F_{amb} e, \qquad R = \mathrm{diag}(1 - \varepsilon).

The surface then loses :math:`q = \varepsilon \sigma T^4 - \varepsilon G_a` per unit area
(W/m², positive leaving), so the patch's net radiation is :math:`A_a (E_a - \varepsilon_a
G_a)`. With reciprocity and, on closed patches, summation, the net radiation of a closed
enclosure adds up to zero. The matrix is diagonally dominant by columns when some
:math:`\varepsilon > 0` or some patch is open; :func:`irradiation` solves it directly
(dense LU), which is right for the small systems of ``patches: boundaries``.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

from omphys_heat.infrastructure.radiation.surfaces import FloatArray


def irradiation(
    factors: FloatArray,
    ambient_factors: FloatArray,
    emissivity: FloatArray,
    emitted: FloatArray,
    ambient_power: FloatArray,
) -> FloatArray:
    """Solve the radiosity balance for the irradiation of each patch, W/m².

    Parameters
    ----------
    factors : ndarray, shape (n, n)
        View factors ``F_ab`` (dimensionless), reciprocity and summation corrected.
    ambient_factors : ndarray, shape (n,)
        ``F_a,amb`` (zero on closed patches).
    emissivity : ndarray, shape (n,)
        Emissivity of each patch, in [0, 1].
    emitted : ndarray, shape (n,)
        Patch-mean emitted power ``E_a``, W/m².
    ambient_power : ndarray, shape (n,)
        ``sigma T_amb**4`` of the ambient each patch sees, W/m² (any value on closed
        patches, where it is multiplied by zero).

    Returns
    -------
    ndarray, shape (n,)
        Irradiation ``G_a``, W/m².

    Raises
    ------
    numpy.linalg.LinAlgError
        If the balance is singular: a closed enclosure of perfect reflectors
        (every emissivity zero), whose irradiation is undetermined.
    """
    n = emissivity.size
    system = np.eye(n) - factors * (1.0 - emissivity)[None, :]
    rhs = factors @ emitted + ambient_factors * ambient_power
    return np.asarray(np.linalg.solve(system, rhs), dtype=np.float64)


def radiosity(emissivity: FloatArray, emitted: FloatArray, irradiation: FloatArray) -> FloatArray:
    """Radiosity ``J_a = E_a + (1 - eps_a) G_a`` of each patch, W/m²."""
    return np.asarray(emitted + (1.0 - emissivity) * irradiation, dtype=np.float64)


DIRECT_LIMIT = 4000
"""Most patches for which :class:`RadiositySolver` inverts the balance once (dense);
above it, each solve is iterative (GMRES with dense products by the view factors).
Measured choice, see ADR 0022 (note on PR 5)."""

GMRES_TOLERANCE = 1e-13
"""Relative residual of the iterative radiosity solves (tight: the residual of Newton's
method must be exact, and its Jacobian too, for quadratic convergence)."""


class RadiositySolver:
    r"""The radiosity balance of fixed view factors and emissivities, solved many times.

    With :math:`M = I - F R` (see the module docstring), :meth:`irradiation` gives
    :math:`G = M^{-1}(F E + F_{amb} e)` and :meth:`coupling` the derivative's factor
    :math:`K y = -M^{-1} F (y / A)` (and :math:`K^\mathsf{T}`). Up to
    :data:`DIRECT_LIMIT` patches, :math:`H = M^{-1} F` is computed once (dense LU,
    ``O(n³)`` once, then ``O(n²)`` per solve); above it every solve is GMRES on
    :math:`M` (``O(n²)`` per iteration, no extra ``n²`` storage). The matrix is
    diagonally dominant by columns when some emissivity is positive or some patch is
    open, so GMRES needs few iterations.

    Parameters
    ----------
    factors : ndarray, shape (n, n)
        Corrected view factors ``F_ab``.
    ambient_factors : ndarray, shape (n,)
        ``F_a,amb``.
    emissivity : ndarray, shape (n,)
        Emissivity of each patch.
    areas : ndarray, shape (n,)
        Patch areas (m², or m on planar 2D models).
    ambient_power : ndarray, shape (n,)
        ``sigma T_amb**4`` of the ambient each patch sees, W/m².
    direct : bool or None, optional
        Force the dense inverse (``True``) or GMRES (``False``); by default by size.

    Raises
    ------
    numpy.linalg.LinAlgError
        If the balance is singular (a closed enclosure whose emissivities are all
        zero); with GMRES, when a solve does not converge.
    """

    def __init__(
        self,
        factors: FloatArray,
        ambient_factors: FloatArray,
        emissivity: FloatArray,
        areas: FloatArray,
        ambient_power: FloatArray,
        direct: bool | None = None,
    ) -> None:
        """Factorise (dense) or keep the matrices for GMRES."""
        n = emissivity.size
        self.factors = factors
        self.reflectivity = 1.0 - emissivity
        self.areas = areas
        self.direct = n <= DIRECT_LIMIT if direct is None else direct
        self.iterations = 0
        """GMRES iterations so far (iterative solves only)."""
        source = ambient_factors * ambient_power
        if self.direct:
            system = np.eye(n) - factors * self.reflectivity[None, :]
            solved = np.linalg.solve(system, np.column_stack([factors, source]))
            self._ambient = np.ascontiguousarray(solved[:, -1])
            self._h = np.ascontiguousarray(solved[:, :-1])
        else:
            self._ambient = self._solve(source, transpose=False)

    def irradiation(self, emitted: FloatArray) -> FloatArray:
        """Irradiation ``G`` of each patch, W/m², for patch-mean emitted powers ``E``."""
        if self.direct:
            return np.asarray(self._h @ emitted + self._ambient, dtype=np.float64)
        return self._solve(self.factors @ emitted, transpose=False) + self._ambient

    def coupling(self, values: FloatArray, transpose: bool = False) -> FloatArray:
        """``K y`` (or ``K^T y``), the derivative's factor (see the class docstring)."""
        if self.direct:
            if transpose:
                return np.asarray(-(self._h.T @ values) / self.areas, dtype=np.float64)
            return np.asarray(-(self._h @ (values / self.areas)), dtype=np.float64)
        if transpose:  # K^T = -diag(1/A) F^T M^-T
            solved = self._solve(values, transpose=True)
            return np.asarray(-(self.factors.T @ solved) / self.areas, dtype=np.float64)
        return -self._solve(self.factors @ (values / self.areas), transpose=False)

    def _apply(self, x: FloatArray, transpose: bool) -> FloatArray:
        if transpose:  # M^T x = x - R F^T x
            return np.asarray(x - self.reflectivity * (self.factors.T @ x), dtype=np.float64)
        return np.asarray(x - self.factors @ (self.reflectivity * x), dtype=np.float64)

    def _solve(self, rhs: FloatArray, transpose: bool) -> FloatArray:
        x, iterations = gmres(lambda v: self._apply(v, transpose), rhs, GMRES_TOLERANCE)
        self.iterations += iterations
        return x


def gmres(
    apply: Callable[[FloatArray], FloatArray],
    rhs: FloatArray,
    tolerance: float,
    restart: int = 100,
    max_iterations: int = 2000,
) -> tuple[FloatArray, int]:
    """Solve ``A x = rhs`` by restarted GMRES (Givens rotations), from ``x = 0``.

    Deterministic: the same operations in the same order on every process.

    Returns
    -------
    tuple of (ndarray, int)
        The solution and the iterations made.

    Raises
    ------
    numpy.linalg.LinAlgError
        If the relative residual is still above ``tolerance`` after
        ``max_iterations`` iterations.
    """
    n = rhs.size
    x = np.zeros(n)
    norm_b = float(np.linalg.norm(rhs))
    if norm_b == 0.0:
        return x, 0
    goal = tolerance * norm_b
    total = 0
    r = rhs.copy()
    while True:
        beta = float(np.linalg.norm(r))
        if beta <= goal:
            return x, total
        if total >= max_iterations:
            msg = f"GMRES did not converge in {max_iterations} iterations ({beta / norm_b:.3g})"
            raise np.linalg.LinAlgError(msg)
        m = min(restart, n)
        basis = np.zeros((m + 1, n))
        hess = np.zeros((m + 1, m))
        cs, sn = np.zeros(m), np.zeros(m)
        g = np.zeros(m + 1)
        g[0] = beta
        basis[0] = r / beta
        k = 0
        for k in range(m):
            w = apply(basis[k])
            for i in range(k + 1):
                hess[i, k] = float(basis[i] @ w)
                w = w - hess[i, k] * basis[i]
            h_next = float(np.linalg.norm(w))
            for i in range(k):  # earlier rotations
                a, b = hess[i, k], hess[i + 1, k]
                hess[i, k], hess[i + 1, k] = cs[i] * a + sn[i] * b, -sn[i] * a + cs[i] * b
            rho = math.hypot(hess[k, k], h_next)
            cs[k], sn[k] = hess[k, k] / rho, h_next / rho
            hess[k, k] = rho
            g[k + 1] = -sn[k] * g[k]
            g[k] = cs[k] * g[k]
            total += 1
            if h_next > 0:
                basis[k + 1] = w / h_next
            if abs(g[k + 1]) <= goal or h_next == 0 or total >= max_iterations:
                break
        y = np.linalg.solve(np.triu(hess[: k + 1, : k + 1]), g[: k + 1])
        x = x + basis[: k + 1].T @ y
        r = rhs - apply(x)

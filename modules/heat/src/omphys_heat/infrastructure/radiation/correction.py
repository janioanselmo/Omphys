"""Reciprocity and summation correction of computed view factors (ADR 0022, §2).

Exact view factors satisfy reciprocity, ``A_a F_ab = A_b F_ba``, and, for a patch inside
a closed enclosure, summation, ``Σ_b F_ab = 1``. Numerical ones violate both a little,
which breaks energy conservation. :func:`correct_view_factors`:

1. symmetrises the exchange areas, ``S ← (S + Sᵀ) / 2``;
2. checks every **closed** patch (one without an ambient): if its factors sum to less
   than ``1 - tolerance`` (default 2 %, answer 2 of the ADR) the geometry is open and
   :class:`OpenEnclosureError` says so;
3. rescales symmetrically, ``S_ab ← d_a S_ab d_b`` with ``d = 1`` on open patches,
   iterated until the closed rows sum to their areas (a symmetric Sinkhorn scaling, in
   the spirit of Larsen and Howell 1986 and Lawson 1995), so both properties hold to
   round-off;
4. gives each **open** patch the ambient factor ``1 - Σ_b F_ab``, clipped at zero and
   reported when it was negative beyond the tolerance.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from omphys_heat.infrastructure.radiation.surfaces import BoolArray, FloatArray
from omphys_heat.infrastructure.radiation.view_factors import ViewFactors

DEFAULT_TOLERANCE = 0.02
"""Shortfall of ``Σ_b F_ab`` below one beyond which a closed patch is an error."""

_MAX_ITERATIONS = 1000


class OpenEnclosureError(ValueError):
    """A patch declared closed sees too little of its enclosure."""


@dataclass(frozen=True, slots=True, eq=False)
class CorrectedViewFactors:
    """View factors that satisfy reciprocity and, on closed patches, summation.

    Attributes
    ----------
    exchange_areas : ndarray, shape (n, n)
        Corrected ``S_ab = A_a F_ab`` (symmetric), m² (m on planar 2D models).
    areas : ndarray, shape (n,)
        Patch areas, as computed.
    ambient_factors : ndarray, shape (n,)
        ``F_a,amb``: zero on closed patches, ``max(0, 1 - Σ_b F_ab)`` on open ones.
    reciprocity_correction : float
        Largest change of a view factor made by the symmetrisation (dimensionless).
    summation_correction : float
        Largest change of a view factor made by the rescaling (dimensionless).
    closure_residual : float
        Largest ``|Σ_b F_ab - 1|`` over the closed patches before the rescaling.
    negative_ambient : tuple of int
        Open patches whose ambient factor was below ``-tolerance`` before clipping (their
        factors are too large: too coarse a computation, or occlusion ignored).
    iterations : int
        Iterations of the rescaling.
    """

    exchange_areas: FloatArray
    areas: FloatArray
    ambient_factors: FloatArray
    reciprocity_correction: float
    summation_correction: float
    closure_residual: float
    negative_ambient: tuple[int, ...]
    iterations: int

    @property
    def factors(self) -> FloatArray:
        """Corrected view factors ``F_ab`` (dimensionless)."""
        return np.asarray(self.exchange_areas / self.areas[:, None], dtype=np.float64)


def correct_view_factors(
    view_factors: ViewFactors,
    closed: bool | BoolArray = True,
    tolerance: float = DEFAULT_TOLERANCE,
) -> CorrectedViewFactors:
    """Enforce reciprocity and, on closed patches, summation.

    Parameters
    ----------
    view_factors : ViewFactors
        The computed exchange areas.
    closed : bool or ndarray of bool, shape (n_patches,)
        Which patches are closed (see no ambient). ``True``: all; ``False``: none.
    tolerance : float
        Allowed shortfall of a closed row sum below one, and excess of an open one above.

    Returns
    -------
    CorrectedViewFactors

    Raises
    ------
    OpenEnclosureError
        If a closed patch's factors sum to less than ``1 - tolerance``.
    """
    s_raw = view_factors.exchange_areas
    areas = view_factors.areas
    n = areas.size
    mask = np.broadcast_to(np.asarray(closed, dtype=bool), (n,))
    s = 0.5 * (s_raw + s_raw.T)
    reciprocity = float((np.abs(s - s_raw) / areas[:, None]).max()) if n else 0.0
    row = s.sum(axis=1) / areas
    short = np.nonzero(mask & (row < 1.0 - tolerance))[0]
    if short.size:
        listed = ", ".join(f"patch {int(a)} sees {1 - row[a]:.1%} outside" for a in short[:5])
        more = f" (and {short.size - 5} more)" if short.size > 5 else ""
        rays = ", or more rays if an obstacle hides part of it" if view_factors.occluded else ""
        raise OpenEnclosureError(
            f"{listed}{more}: beyond the {tolerance:.0%} tolerance of a closed enclosure; "
            f"give the surface an ambient temperature or add the missing surfaces{rays}"
        )
    residual = float(np.abs(row[mask] - 1.0).max()) if mask.any() else 0.0
    d = np.ones(n)
    iterations = 0
    if mask.any():
        for iterations in range(1, _MAX_ITERATIONS + 1):  # noqa: B007
            sums = d * (s @ d)
            if np.abs(sums[mask] / areas[mask] - 1.0).max() < 1e-14:
                break
            d[mask] = np.sqrt(d[mask] * areas[mask] / (s[mask] @ d))
    corrected = d[:, None] * s * d[None, :]
    summation = float((np.abs(corrected - s) / areas[:, None]).max()) if n else 0.0
    ambient = np.where(mask, 0.0, 1.0 - corrected.sum(axis=1) / areas)
    negative = tuple(int(a) for a in np.nonzero(ambient < -tolerance)[0])
    return CorrectedViewFactors(
        exchange_areas=corrected,
        areas=areas,
        ambient_factors=np.maximum(ambient, 0.0),
        reciprocity_correction=reciprocity,
        summation_correction=summation,
        closure_residual=residual,
        negative_ambient=negative,
        iterations=iterations,
    )

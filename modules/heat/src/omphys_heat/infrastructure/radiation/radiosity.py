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

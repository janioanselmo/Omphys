r"""Arrhenius thermal damage of tissue (ADR 0032, item 5.2): the rate and its time integral.

The damage integral of Henriques and Moritz (1947), reviewed by Pearce (2013):

.. math::

    \Omega(t) = \Omega(t_0) + \int_{t_0}^{t} A \, e^{-E_a / (R T(\tau))} \, d\tau

with :math:`A` the frequency factor (1/s), :math:`E_a` the activation energy
(J/mol), :math:`R` the molar gas constant and :math:`T` the absolute
temperature (K). :math:`\Omega` is dimensionless; :math:`\Omega = 1` (63 % of
the cells damaged, :math:`1 - e^{-1}`) is the usual lesion boundary.

The FEniCSx formulation advances :math:`\Omega` after every accepted time step
with the trapezoidal rule, :math:`\Omega \mathrel{+}= \tfrac{\Delta t}{2}
(k(T^n) + k(T^{n+1}))`, exact for a constant temperature and of order 2 in
:math:`\Delta t` otherwise. This module holds the scalar rule, in pure Python, so
the unit tests check it without the FEM engine. Quantities are in SI.

Damage feeding back into the blood perfusion (vascular stasis):
:func:`perfusion_factor` gives the fraction of the undamaged perfusion left,
:math:`\omega_b = \omega_{b,0}(T) \, f(\Omega)`, for the ``bioheat`` option
``perfusion_damage`` (see ``docs/theory/bioheat.md`` for the models and their
sources).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from omphys.domain.shared import InvariantViolationError, Quantity

GAS_CONSTANT = 8.314462618
"""Molar gas constant R, in J/(mol*K) (exact in the 2019 SI: N_A k_B)."""

LESION_THRESHOLD = 1.0
"""Damage at the usual lesion boundary, Omega = 1 (63 % of the cells damaged)."""


@dataclass(frozen=True, slots=True)
class ArrheniusDamage:
    """Arrhenius damage parameters of one tissue.

    Parameters
    ----------
    frequency_factor : Quantity
        :math:`A`, in a unit of 1/s, positive.
    activation_energy : Quantity
        :math:`E_a`, in a unit of J/mol, positive.

    Raises
    ------
    InvariantViolationError
        If either is not positive.
    """

    frequency_factor: Quantity
    activation_energy: Quantity

    def __post_init__(self) -> None:
        """Check the units (by conversion) and the signs."""
        a = self.frequency_factor.to("1/s")
        e = self.activation_energy.to("J/mol")
        if not (a > 0 and e > 0):
            msg = f"Arrhenius damage needs A > 0 and E_a > 0, got A = {a} 1/s, E_a = {e} J/mol"
            raise InvariantViolationError(msg)

    @property
    def log_frequency_factor(self) -> float:
        r""":math:`\ln A`, with :math:`A` in 1/s (A may be near the largest float)."""
        return math.log(self.frequency_factor.to("1/s"))

    @property
    def activation_temperature(self) -> float:
        """:math:`E_a / R`, in K."""
        return self.activation_energy.to("J/mol") / GAS_CONSTANT

    def rate(self, temperature: float) -> float:
        """Damage rate :math:`A e^{-E_a/(R T)}`, in 1/s, at ``temperature`` in K (0 at T <= 0)."""
        if temperature <= 0:
            return 0.0
        return math.exp(self.log_frequency_factor - self.activation_temperature / temperature)

    def increment(self, dt: float, before: float, after: float) -> float:
        """Damage added over a step of ``dt`` s from ``before`` K to ``after`` K (trapezoid)."""
        return 0.5 * dt * (self.rate(before) + self.rate(after))


NO_FEEDBACK = "none"
"""``perfusion_damage`` choice: the damage does not change the perfusion."""
EXPONENTIAL = "exponential"
"""``perfusion_damage`` choice: :math:`\\omega_b = \\omega_{b,0} e^{-\\Omega}`."""
STASIS = "stasis"
"""``perfusion_damage`` choice: :math:`\\omega_b = 0` where :math:`\\Omega \\geq \\Omega_c`."""
PERFUSION_DAMAGE_MODELS = (NO_FEEDBACK, EXPONENTIAL, STASIS)


def perfusion_factor(model: str, damage: float, critical: float = LESION_THRESHOLD) -> float:
    r"""Fraction of the undamaged perfusion left at the damage ``damage`` (dimensionless).

    - ``none``: 1;
    - ``exponential``: :math:`e^{-\Omega} = 1 - F_d`, the fraction of the
      vessels still undamaged when the vascular damage follows the same
      first-order Arrhenius process (:math:`F_d = 1 - e^{-\Omega}`);
    - ``stasis``: 1 below ``critical`` (:math:`\Omega_c`, 1 by default), 0 from it on.

    Raises
    ------
    ValueError
        If ``model`` is none of :data:`PERFUSION_DAMAGE_MODELS`.
    """
    if model == NO_FEEDBACK:
        return 1.0
    if model == EXPONENTIAL:
        return math.exp(-damage)
    if model == STASIS:
        return 0.0 if damage >= critical else 1.0
    msg = f"unknown perfusion_damage model {model!r}; expected one of {PERFUSION_DAMAGE_MODELS}"
    raise ValueError(msg)

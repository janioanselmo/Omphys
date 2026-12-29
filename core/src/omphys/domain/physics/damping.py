r"""Rayleigh damping of a second-order physics (ADR 0028).

:math:`\mathbf{C} = a_M \mathbf{M} + b_K \mathbf{K}`, with :math:`a_M` in 1/s and
:math:`b_K` in s. The modal damping ratio at the angular frequency :math:`\omega`
is :math:`\zeta(\omega) = a_M / (2 \omega) + b_K \omega / 2`. A model gives either
the two coefficients or two (frequency, ratio) pairs, from which
:meth:`RayleighDamping.from_ratios` solves them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from omphys.domain.shared import ANGULAR_FREQUENCY, InvariantViolationError, Quantity

__all__ = ["RayleighDamping"]


@dataclass(frozen=True, slots=True)
class RayleighDamping:
    """Mass- and stiffness-proportional damping ``C = a_M M + b_K K``.

    Parameters
    ----------
    mass : Quantity
        :math:`a_M`, with the dimension of 1/s; not negative.
    stiffness : Quantity
        :math:`b_K`, with the dimension of s; not negative.

    Raises
    ------
    InvariantViolationError
        If a coefficient has the wrong dimension or is negative.
    """

    mass: Quantity
    stiffness: Quantity

    def __post_init__(self) -> None:
        """Validate the dimensions and signs."""
        for name, value, unit in (("mass", self.mass, "1/s"), ("stiffness", self.stiffness, "s")):
            if not value.has_dimension_of(unit):
                msg = f"Rayleigh {name} coefficient must have the dimension of {unit}, got {value}"
                raise InvariantViolationError(msg)
            if value.si_value < 0:
                msg = f"Rayleigh {name} coefficient must not be negative, got {value}"
                raise InvariantViolationError(msg)

    @property
    def coefficients(self) -> tuple[float, float]:
        """``(a_M, b_K)`` in SI: 1/s and s."""
        return self.mass.si_value, self.stiffness.si_value

    def ratio(self, frequency: float) -> float:
        """Modal damping ratio at ``frequency``, in Hz (dimensionless)."""
        omega = 2 * math.pi * frequency
        a_m, b_k = self.coefficients
        return a_m / (2 * omega) + b_k * omega / 2

    @classmethod
    def from_ratios(
        cls, first: tuple[Quantity, float], second: tuple[Quantity, float]
    ) -> RayleighDamping:
        """Solve the coefficients that give two damping ratios at two frequencies.

        Parameters
        ----------
        first, second : tuple of (Quantity, float)
            A frequency (dimension 1/s, given in Hz) and the damping ratio
            wanted there (dimensionless, in [0, 1)).

        Raises
        ------
        InvariantViolationError
            If the frequencies are not positive or equal, a ratio is out of
            range, or the pairs give a negative coefficient.
        """
        omegas = []
        for frequency, ratio in (first, second):
            if frequency.si_unit == ANGULAR_FREQUENCY:
                raise InvariantViolationError(frequency.misfit("Hz", name="Rayleigh damping"))
            if not frequency.has_dimension_of("Hz") or frequency.si_value <= 0:
                msg = f"Rayleigh damping needs a positive frequency, got {frequency}"
                raise InvariantViolationError(msg)
            if not 0 <= ratio < 1:
                msg = f"Rayleigh damping ratio must be in [0, 1), got {ratio}"
                raise InvariantViolationError(msg)
            omegas.append(2 * math.pi * frequency.si_value)
        w1, w2 = omegas
        z1, z2 = first[1], second[1]
        if math.isclose(w1, w2):
            msg = "Rayleigh damping needs two different frequencies"
            raise InvariantViolationError(msg)
        denominator = w2**2 - w1**2
        a_m = 2 * w1 * w2 * (z1 * w2 - z2 * w1) / denominator
        b_k = 2 * (z2 * w2 - z1 * w1) / denominator
        if a_m < 0 or b_k < 0:
            msg = (
                "these Rayleigh damping ratios need a negative coefficient "
                f"(a_M = {a_m:.3g} 1/s, b_K = {b_k:.3g} s): choose ratios closer together"
            )
            raise InvariantViolationError(msg)
        return cls(Quantity.of(a_m, "1/s"), Quantity.of(b_k, "s"))

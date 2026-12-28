"""The medium of the wave at the frequency of the model, as the weak form reads it (ADR 0072)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from omphys.domain.physics import PhysicsSetup
from omphys.domain.property_needs import models_of
from omphys.domain.shared import Quantity
from omphys.infrastructure.fenicsx import FenicsxContext

LIGHT_SPEED = 299_792_458.0
"""Speed of light in vacuum, in m/s (exact)."""
MU_0 = 1.256_637_061_27e-6
"""Magnetic constant, in H/m (CODATA 2022)."""


@dataclass(frozen=True, slots=True)
class Medium:
    """What the materials give at one frequency, as UFL expressions.

    Parameters
    ----------
    omega : float
        Angular frequency, in rad/s.
    omega_mu : dolfinx.fem.Constant
        ``omega mu_0``, in ohm/m.
    permeability : Any
        Relative permeability.
    storage : Any
        ``k0^2 eps'``, in 1/m^2.
    loss : Any or None
        ``k0^2 eps'' + omega mu_0 sigma``, in 1/m^2; ``None`` if no material gives losses.
    """

    omega: float
    omega_mu: Any
    permeability: Any
    storage: Any
    loss: Any | None

    @property
    def k_squared(self) -> tuple[Any, Any]:
        """Real part of ``k^2`` and minus its imaginary part (0.0 without losses), in 1/m^2."""
        loss = 0.0 if self.loss is None else self.permeability * self.loss
        return self.permeability * self.storage, loss

    def loss_density(self, real: Any, imag: Any) -> Any | None:
        """Return the mean power absorbed per unit volume, in W/m^3; ``None`` without losses.

        ``(omega eps_0 eps'' + sigma) |E|^2 / 2``, ``E`` being a peak value; ``loss`` is
        ``omega mu_0`` times that bracket.
        """
        import ufl

        if self.loss is None:
            return None
        square = ufl.inner(real, real) + ufl.inner(imag, imag)
        return self.loss / (2 * self.omega_mu) * square

    @classmethod
    def of(cls, context: FenicsxContext, setup: PhysicsSetup) -> Medium:
        """Read the materials of the physics."""
        from dolfinx import default_scalar_type, fem

        frequency = setup.parameter("frequency")
        assert isinstance(frequency, Quantity)
        omega = 2 * math.pi * frequency.si_value
        # constants of the mesh, not numbers in the form: a sweep compiles it once
        k0_squared, omega_mu = (
            fem.Constant(context.mesh, default_scalar_type(value))
            for value in ((omega / LIGHT_SPEED) ** 2, omega * MU_0)
        )
        losses = [
            factor * context.material_field(name, 0.0)
            for name, factor in (
                ("dielectric_loss", k0_squared),
                ("electrical_conductivity", omega_mu),
            )
            if any(given is not None for _, _, given in models_of(context.model, setup, name))
        ]
        return cls(
            omega,
            omega_mu,
            context.material_field("relative_permeability", 1.0),
            k0_squared * context.material_field("relative_permittivity"),
            sum(losses[1:], losses[0]) if losses else None,
        )


def cell_values(context: FenicsxContext, expression: Any) -> Any:
    """Return an expression at the middle of every cell of the process, as an array."""
    import numpy as np
    from dolfinx import fem

    space = fem.functionspace(context.mesh, ("DG", 0))
    if isinstance(expression, int | float):
        cells = space.dofmap.index_map
        return np.full(cells.size_local + cells.num_ghosts, float(expression))
    values = fem.Function(space)
    values.interpolate(fem.Expression(expression, space.element.interpolation_points))
    return values.x.array

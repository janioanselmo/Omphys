"""The medium of the wave at the frequency of the model, as the weak form reads it (ADR 0072)."""

from __future__ import annotations

import math
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup
from omphys.domain.property_needs import models_of, names_read
from omphys.domain.shared import Identifier, Quantity
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.field_conditions import cells_between
from omphys_rf.domain.constants import LIGHT_SPEED, MU_0
from omphys_rf.domain.electromagnetic_waves import names_followed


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
    def of(cls, context: FenicsxContext, setup: PhysicsSetup, *, fixed: bool = False) -> Medium:
        """Read the materials of the physics.

        ``fixed`` is for what is computed once, before the fields that the materials read are
        solved (a port, a matched layer): its values mean nothing in the regions of
        :func:`~omphys_rf.domain.electromagnetic_waves.names_followed`.
        """
        from dolfinx import default_scalar_type, fem

        one = fem.Constant(context.mesh, default_scalar_type(1.0))
        if fixed:
            names = set().union(*names_followed(context.model, setup).values())
            read = dict.fromkeys(names, one)
        else:
            read = _where_read(context, setup, one)

        def of_material(name: str, default: float | None = None) -> Any:
            given = [g for _, _, g in models_of(context.model, setup, name) if g is not None]
            if not any(names_read(model) for model in given):
                return context.material_field(name, default)
            if default is not None:
                # material_expression has no default of its own: material_field declares it, and
                # then refuses the values that read a field
                with suppress(SimulationError):
                    context.material_field(name, default)
            return context.material_expression(name, read)

        frequency = setup.parameter("frequency")
        assert isinstance(frequency, Quantity)
        omega = 2 * math.pi * frequency.si_value
        # constants of the mesh, not numbers in the form: a sweep compiles it once
        k0_squared, omega_mu = (
            fem.Constant(context.mesh, default_scalar_type(value))
            for value in ((omega / LIGHT_SPEED) ** 2, omega * MU_0)
        )
        losses = [
            factor * of_material(name, 0.0)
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
            k0_squared * of_material("relative_permittivity"),
            sum(losses[1:], losses[0]) if losses else None,
        )


def _where_read(context: FenicsxContext, setup: PhysicsSetup, one: Any) -> dict[str, Any]:
    """Return the fields that the materials read, each with the value ``one`` elsewhere.

    A temperature solved in part of the regions is zero in the others, where a property such as
    ``1 / temperature`` times the zero of an indicator would be no number.
    """
    import ufl
    from dolfinx import fem

    regions: dict[str, list[Identifier]] = {}
    for region, names in names_followed(context.model, setup).items():
        for name in names & set(context.fields):
            regions.setdefault(name, []).append(region)
    found = {}
    for name, here in regions.items():
        inside = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
        for region in here:
            inside.x.array[context.region_cells(region)] = 1.0
        found[name] = ufl.conditional(ufl.gt(inside, 0.5), context.fields[name], one)
    return found


def on_the_mesh(context: FenicsxContext, expression: Any) -> Any:
    """Return an expression to interpolate: what it reads of another mesh, copied to this one.

    A temperature solved in part of the regions lives on their mesh. The copy has its present
    values, and zero in the cells where it is not solved.

    Raises
    ------
    SimulationError
        If a field is on a mesh not related to that of the physics.
    """
    import ufl
    from dolfinx import fem
    from ufl.algorithms.analysis import extract_coefficients

    copies = {}
    for function in extract_coefficients(expression):
        source = function.function_space
        if source.mesh is context.mesh:
            continue
        cells = cells_between(source.mesh, context.mesh, context.entity_maps)
        if cells is None:
            raise SimulationError(
                f"physics {context.setup.label}: a property reads {function.name}, solved on "
                "another mesh, not related to that of the physics"
            )
        copy = fem.Function(fem.functionspace(context.mesh, source.ufl_element()))
        copy.interpolate(function, cells0=cells[0], cells1=cells[1])
        copy.x.scatter_forward()
        copies[function] = copy
    return ufl.replace(expression, copies) if copies else expression


def cell_values(context: FenicsxContext, expression: Any) -> Any:
    """Return an expression at the middle of every cell of the process, as an array."""
    import numpy as np
    from dolfinx import fem

    space = fem.functionspace(context.mesh, ("DG", 0))
    if isinstance(expression, int | float):
        cells = space.dofmap.index_map
        return np.full(cells.size_local + cells.num_ghosts, float(expression))
    values = fem.Function(space)
    expression = on_the_mesh(context, expression)
    values.interpolate(fem.Expression(expression, space.element.interpolation_points))
    return values.x.array

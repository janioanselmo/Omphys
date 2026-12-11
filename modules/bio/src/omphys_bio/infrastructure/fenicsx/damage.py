r"""Arrhenius thermal damage as a state variable of ``bioheat`` (ADR 0032 item 5.2, ADR 0038).

With the option ``thermal_damage: arrhenius`` the formulation returns one state
variable, ``thermal_damage`` (dimensionless), that the backend starts at the
start of a transient step and advances after every accepted step:

.. math::

    \Omega^{n+1} = \Omega^n + \frac{\Delta t}{2}
    \left(k(T^n) + k(T^{n+1})\right), \qquad
    k(T) = A \, e^{-E_a / (R T)},

the rule of :class:`omphys_bio.domain.damage.ArrheniusDamage`, applied to
arrays. :math:`A` and :math:`E_a` are the material properties
``damage_frequency_factor`` and ``damage_activation_energy`` of each region
(constants). Two placements, by the option ``damage_field``:

- ``nodal`` (default; ADR 0032, answer 5): :math:`\Omega` in the temperature's
  Lagrange space, integrated at its nodes from the nodal temperatures. The ODE
  is pointwise, so this is the exact ODE at each node, with no projection. A
  node shared by tissues with different parameters takes the larger rate (the
  lesion boundary is then on the safe side); the rate at a node is computed from
  the cells the process holds and the owner's value is sent to the ghosts.
- ``cellwise``: one value per cell (DG0), from the temperature interpolated at
  the cell's midpoint; cheaper on coarse 3D meshes.

Regions whose material gives neither property accumulate no damage (an
electrode); a material giving only one of them is an error. dolfinx and numpy
are imported inside the functions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.materials import ConstantModel
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys_bio.domain.damage import ArrheniusDamage

NAME = "thermal_damage"
"""Name of the damage field in the results."""
FREQUENCY_FACTOR = "damage_frequency_factor"
ACTIVATION_ENERGY = "damage_activation_energy"


@dataclass(slots=True)
class _Part:
    """The degrees of freedom of one region and its damage parameters."""

    dofs: Any
    log_a: float
    theta: float  # E_a / R, in K


@dataclass(slots=True)
class ArrheniusDamageField:
    """The state variable ``thermal_damage``: Omega, advanced by the trapezoidal rule.

    Parameters
    ----------
    function : Any
        dolfinx function holding Omega (starts at zero).
    parts : list of _Part
        Degrees of freedom of ``function`` in each damaged region, with A and E_a/R.
    sample : Any
        Callable returning the temperature, in K, at the degrees of freedom of
        ``function`` (all local entries), from the solution.
    """

    function: Any
    parts: list[_Part]
    sample: Any
    name: str = NAME
    unit: str = "1"
    _time: float = 0.0
    _rate: Any = field(default=None)

    def rates(self, temperature: Any) -> Any:
        """Damage rate in 1/s at every entry: the larger over the regions sharing it."""
        import numpy as np

        rate = np.zeros_like(temperature)
        for part in self.parts:
            t = temperature[part.dofs]
            positive = t > 0
            local = np.where(
                positive, np.exp(part.log_a - part.theta / np.where(positive, t, 1.0)), 0.0
            )
            rate[part.dofs] = np.maximum(rate[part.dofs], local)
        return rate

    def start(self, time: float, u: Any) -> None:
        """Record the rate at the start of the span."""
        self._time = time
        self._rate = self.rates(self.sample(u))

    def advance(self, time: float, u: Any) -> None:
        """Add ``dt/2 (k_old + k_new)`` and record the new rate."""
        rate = self.rates(self.sample(u))
        dt = time - self._time
        if dt != 0.0:
            self.function.x.array[:] += 0.5 * dt * (self._rate + rate)
            self.function.x.scatter_forward()
        self._time, self._rate = time, rate


def damage_parameters(context: FenicsxContext) -> dict[Any, ArrheniusDamage]:
    """Return the Arrhenius parameters of each region of the physics that has them.

    Raises
    ------
    SimulationError
        If a material gives one of the two properties without the other, tabulates
        one, or no region has them.
    """
    found: dict[Any, ArrheniusDamage] = {}
    for region in context.regions():
        material = context.model.material_of(region)
        if material is None:
            continue
        given = [material.has_property(n) for n in (FREQUENCY_FACTOR, ACTIVATION_ENERGY)]
        if not any(given):
            continue
        if not all(given):
            msg = (
                f"material {material.id}: thermal_damage needs both {FREQUENCY_FACTOR} and "
                f"{ACTIVATION_ENERGY}"
            )
            raise SimulationError(msg)
        values = []
        for name in (FREQUENCY_FACTOR, ACTIVATION_ENERGY):
            model = material.get_property(name).model
            if not isinstance(model, ConstantModel):
                msg = (
                    f"material {material.id}: {name} is tabulated; thermal_damage needs it "
                    "constant"
                )
                raise SimulationError(msg)
            values.append(model.value)
        found[region] = ArrheniusDamage(values[0], values[1])
    if not found:
        msg = (
            f"thermal_damage: arrhenius, but no material of the physics gives {FREQUENCY_FACTOR} "
            f"and {ACTIVATION_ENERGY}"
        )
        raise SimulationError(msg)
    return found


def check_damage(context: FenicsxContext, setup: PhysicsSetup) -> None:
    """Check the damage parameters before the solve; note the regions left without damage.

    Raises
    ------
    SimulationError
        As :func:`damage_parameters`.
    """
    parameters = damage_parameters(context)
    skipped = [str(r) for r in context.regions() if r not in parameters]
    if skipped:
        note = (
            f"physics {setup.label}: no thermal damage in {', '.join(skipped)} (the material "
            f"gives no {FREQUENCY_FACTOR} and {ACTIVATION_ENERGY})"
        )
        if note not in context.notes:
            context.notes.append(note)


def arrhenius_damage(context: FenicsxContext, setup: PhysicsSetup, u: Any) -> ArrheniusDamageField:
    """Build the ``thermal_damage`` state variable for the temperature ``u`` (see the module).

    Raises
    ------
    SimulationError
        As :func:`damage_parameters`.
    """
    import numpy as np
    from dolfinx import fem

    parameters = damage_parameters(context)
    cellwise = setup.option("damage_field") == "cellwise"
    space = fem.functionspace(context.mesh, ("DG", 0)) if cellwise else u.function_space
    omega = fem.Function(space, name=NAME)
    parts = []
    for region, damage in parameters.items():
        cells = context.cell_tags.find(context.region_tag(region))
        dofs = np.unique(space.dofmap.list[cells].ravel())
        parts.append(_Part(dofs, damage.log_frequency_factor, damage.activation_temperature))
    if cellwise:
        at_cells = fem.Function(space)

        def sample(temperature: Any) -> Any:
            at_cells.interpolate(temperature)
            return at_cells.x.array.copy()

    else:

        def sample(temperature: Any) -> Any:
            return temperature.x.array.copy()

    return ArrheniusDamageField(omega, parts, sample)

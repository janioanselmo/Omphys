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

**Between the nodes.** The damage runs over many orders of magnitude within a few cells (its
logarithm follows :math:`-E_a / (R T)`, hundreds of units), so the quadratic interpolant of its
nodal values falls below zero in a coarse cell, where :math:`e^{-\Omega}` would be above 1 and
grow without a limit. In elements of degree 2 or more the forms and the lesion volume therefore
interpolate the *logarithm* of the nodal values, of the damage and of its rate:

.. math::

    \Omega(x) = \exp\Bigl(\sum_i \varphi_i(x) \ln \Omega_i\Bigr) > 0,

equal to :math:`\Omega_i` at the nodes, positive everywhere, and of the same order as the
interpolant of a smooth field, since the logarithm is as smooth as the temperature. A
Lagrange interpolant of degree 1 stays between its nodal values; it is kept as it is.

Regions whose material gives neither property accumulate no damage (an
electrode); a material giving only one of them is an error.

At the end of each transient step the variable reports the **lesion volume**
``lesion_volume``, the measure of the set where the damage reached 1
(:math:`1 - e^{-1} \approx 63\%` of the cells dead, the usual lesion boundary):

.. math::

    V_{les} = \int_{R} [\Omega \geq 1] \, dx

in each damaged region :math:`R` and in total (their sum), in m³ (per
metre of depth, m², on plane 2D models; m in 1D; with the weight :math:`2 \pi r`
on axisymmetric ones), summed over the MPI processes. The indicator is
evaluated at the quadrature points of a rule of degree
:data:`LESION_QUADRATURE_DEGREE`: cellwise it is constant per cell and the
volume is that of the cells reached; nodal it is that of the field's
interpolant. Either way the volume converges at order 1 in the mesh size, from
below or above (the cut cells), within half a cell layer along the lesion
boundary. A
node on the interface between two damaged tissues carries the larger rate, so
the lesion of the faster tissue may enter the cells of the other by less than
one cell. dolfinx, ufl and numpy are imported inside the functions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.materials import ConstantModel
from omphys.domain.physics import PhysicsSetup
from omphys.infrastructure.fenicsx import FenicsxContext, StateQuantity
from omphys.infrastructure.fenicsx.context import WeightedMeasure
from omphys_bio.domain.bioheat import damage_across_contacts, damage_needs
from omphys_bio.domain.damage import ArrheniusDamage

NAME = "thermal_damage"
"""Name of the damage field in the results."""
FREQUENCY_FACTOR = "damage_frequency_factor"
ACTIVATION_ENERGY = "damage_activation_energy"
LESION_VOLUME = "lesion_volume"
"""Name of the lesion volume in the run manifest's ``region_quantities``."""
LESION_THRESHOLD = 1.0
"""Damage at the lesion boundary (dimensionless)."""
LOG_FLOOR = 1e-16
"""Damage, and rate in 1/s, below which the logarithm is not followed: ``exp(-Omega)`` is 1."""
LESION_QUADRATURE_DEGREE = 8
"""Degree of the quadrature rule of the lesion volume's indicator (see the module)."""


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
    volumes : list of (str, Any)
        Each damaged region's name and the compiled form of its lesion volume.
    volume_unit : str
        SI unit of the volumes (that of the context's volume measure).
    last_rate : Any, optional
        dolfinx function (same space as ``function``) holding the rate at the
        last recorded instant, :math:`k(T^n)` in 1/s; zero until :meth:`start`.
    last_time : Any, optional
        dolfinx constant holding that instant, :math:`t_n` in s.
    log_function, log_rate : Any, optional
        dolfinx functions (same space) holding the logarithms of the nodal values of
        ``function`` and ``last_rate``, floored at :data:`LOG_FLOOR`; ``None`` where the
        interpolants themselves are used (see the module).
    damaged : Any, optional
        DG0 field, 1 in the regions that accumulate damage and 0 elsewhere, if there are
        others: they take nothing from the nodes they share.
    """

    function: Any
    parts: list[_Part]
    sample: Any
    volumes: list[tuple[str, Any]] = field(default_factory=list)
    volume_unit: str = "m^3"
    name: str = NAME
    unit: str = "1"
    last_rate: Any = None
    last_time: Any = None
    log_function: Any = None
    log_rate: Any = None
    damaged: Any = None
    _time: float = 0.0
    _rate: Any = field(default=None)

    def _record(self, time: float, rate: Any) -> None:
        """Keep the instant and the rate, also in ``last_time`` and ``last_rate`` (the forms')."""
        self._time, self._rate = time, rate
        if self.last_rate is not None:
            self.last_rate.x.array[:] = rate
        if self.last_time is not None:
            self.last_time.value = time
        if self.log_function is not None:
            _set_logarithm(self.log_function, self.function)
            _set_logarithm(self.log_rate, self.last_rate)

    def predicted(self, time: Any) -> Any:
        r"""UFL of the damage predicted at ``time``: :math:`\Omega^n + (t - t_n) k(T^n)`.

        ``time`` is the forms' time constant (:attr:`FenicsxContext.time`). At
        :math:`t = t_n` it is the recorded :math:`\Omega^n`; at
        :math:`t_{n+1}` the explicit (forward Euler) predictor of
        :math:`\Omega^{n+1}`, whose error is :math:`O(\Delta t^2)` per step
        (see :mod:`omphys_bio.infrastructure.fenicsx.formulation`). Never negative between the
        nodes (see the module).
        """
        import ufl

        if self.log_function is None:
            return self.function + (time - self.last_time) * self.last_rate
        omega = ufl.exp(self.log_function) + (time - self.last_time) * ufl.exp(self.log_rate)
        return omega if self.damaged is None else self.damaged * omega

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
        self._record(time, self.rates(self.sample(u)))

    def advance(self, time: float, u: Any) -> None:
        """Add ``dt/2 (k_old + k_new)`` and record the new rate."""
        rate = self.rates(self.sample(u))
        dt = time - self._time
        if dt != 0.0:
            self.function.x.array[:] += 0.5 * dt * (self._rate + rate)
            self.function.x.scatter_forward()
        self._record(time, rate)

    def region_quantities(self) -> list[StateQuantity]:
        """Return the lesion volume of each damaged region and the total (see the module)."""
        from dolfinx import fem
        from mpi4py import MPI

        comm = self.function.function_space.mesh.comm
        quantities = []
        total = 0.0
        for region, form in self.volumes:
            value = float(comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM))
            total += value
            quantities.append(StateQuantity(LESION_VOLUME, region, self.volume_unit, value))
        if quantities:
            quantities.append(StateQuantity(LESION_VOLUME, None, self.volume_unit, total))
        return quantities


def _set_logarithm(logarithm: Any, function: Any) -> None:
    """Set a function to the logarithm of another's nodal values, at least ln(LOG_FLOOR)."""
    import numpy as np

    logarithm.x.array[:] = np.log(np.maximum(function.x.array, LOG_FLOOR))
    logarithm.x.scatter_forward()


def damage_parameters(context: FenicsxContext) -> dict[Any, ArrheniusDamage]:
    """Return the Arrhenius parameters of each region of the context that has them.

    With a contact interface the context is one continuity group: a group may have none, as
    long as another region of the physics does.

    Raises
    ------
    SimulationError
        If a material gives one of the two properties without the other, tabulates
        one, or no region of the physics has them.
    """
    for finding in damage_needs(context.model, context.setup, context.step):
        raise SimulationError(finding.message, finding.path)
    found: dict[Any, ArrheniusDamage] = {}
    for region in context.model.regions_of(context.setup):
        material = context.model.material_of(region)
        if material is None or not material.has_property(FREQUENCY_FACTOR):
            continue
        a, energy = (
            material.get_property(name).model for name in (FREQUENCY_FACTOR, ACTIVATION_ENERGY)
        )
        assert isinstance(a, ConstantModel)
        assert isinstance(energy, ConstantModel)
        found[region] = ArrheniusDamage(a.value, energy.value)
    here = set(context.regions())
    return {region: damage for region, damage in found.items() if region in here}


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
        As :func:`damage_parameters`, or if the temperature jumps on an interface in a
        transient step (the validation says it too).
    """
    for finding in damage_across_contacts(context.model, setup, context.step):
        raise SimulationError(finding.message, finding.path)
    import numpy as np
    from dolfinx import default_scalar_type, fem

    parameters = damage_parameters(context)
    cellwise = setup.option("damage_field") == "cellwise"
    space = context.function_space(("DG", 0)) if cellwise else u.function_space
    omega = fem.Function(space, name=NAME)
    parts = []
    for region, damage in parameters.items():
        dofs = np.unique(space.dofmap.list[context.region_cells(region)].ravel())
        parts.append(_Part(dofs, damage.log_frequency_factor, damage.activation_temperature))
    if cellwise:
        at_cells = fem.Function(space)

        def sample(temperature: Any) -> Any:
            at_cells.interpolate(temperature)
            return at_cells.x.array.copy()

    else:

        def sample(temperature: Any) -> Any:
            return temperature.x.array.copy()

    last_rate = fem.Function(space, name=f"{NAME}_rate")
    log_function = log_rate = damaged = None
    if space.element.basix_element.degree >= 2:
        log_function = fem.Function(space, name=f"{NAME}_log")
        log_rate = fem.Function(space, name=f"{NAME}_log_rate")
        for function in (log_function, log_rate):
            function.x.array[:] = np.log(LOG_FLOOR)
        if len(parameters) < len(context.regions()):
            damaged = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
            for region in parameters:
                damaged.x.array[context.region_cells(region)] = 1.0
    followed, threshold = (
        (omega, LESION_THRESHOLD)
        if log_function is None
        else (log_function, float(np.log(LESION_THRESHOLD)))
    )
    volumes = [
        (str(region), lesion_form(context, followed, region, threshold)) for region in parameters
    ]
    last_time = fem.Constant(context.mesh, default_scalar_type(context.time.value))
    return ArrheniusDamageField(
        omega,
        parts,
        sample,
        volumes,
        context.volume_measure_unit,
        last_rate=last_rate,
        last_time=last_time,
        log_function=log_function,
        log_rate=log_rate,
        damaged=damaged,
    )


def lesion_form(
    context: FenicsxContext, omega: Any, region: Any, threshold: float = LESION_THRESHOLD
) -> Any:
    """Compile ``[omega >= threshold] dx`` over one region, weighted if axisymmetric.

    ``omega`` is the damage, or its logarithm with that of the threshold (see the module).
    """
    import ufl

    indicator = ufl.conditional(ufl.ge(omega, threshold), 1.0, 0.0)
    metadata = {"quadrature_degree": LESION_QUADRATURE_DEGREE}
    measure = context.dx([region])
    if isinstance(measure, WeightedMeasure):
        weighted = measure.measure.reconstruct(metadata=metadata)
        return context.form(indicator * measure.weight * weighted)
    return context.form(indicator * measure.reconstruct(metadata=metadata))

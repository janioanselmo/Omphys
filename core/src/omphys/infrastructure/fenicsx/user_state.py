r"""State variables written by the user: an ODE per point, integrated after each step (ADR 0042).

For each :class:`~omphys.domain.physics.StateVariableSpec` of a physics,
:func:`prepare_user_states` builds a :class:`UserStateVariable` *before* the
formulation builds its forms, so that the forms can read it, and the backend
treats it as any state variable of ADR 0038 (:func:`state_variables_of` adds it
to the formulation's own): it is started at the start of a transient step,
advanced after every accepted step, written at the output instants and carried
to the next step of the study.

**Values.** :math:`y` lives in discontinuous Lagrange elements of degree
:math:`k` (``degree``, by default the carrier's) on the carrier's mesh. The ODE is
pointwise, so it is integrated at every degree of freedom of the cells of its
regions, with the rate evaluated by interpolation into the same space, cell by
cell: a gradient of the solved field (``norm(grad(V))``) is taken in the cell,
and a jump of a coefficient between regions does not leak into the neighbouring
cells. Elsewhere :math:`y = 0`.

**Schemes** (:class:`~omphys.domain.physics.StateScheme`), from :math:`t_n` to
:math:`t_{n+1} = t_n + \Delta t`, with :math:`u^{n+1}` the solution of the step:

- ``exponential``, for :math:`f = a - b\,y` (:math:`a`, :math:`b` read from the
  rate: :math:`a = f|_{y=0}` and :math:`b = -\partial f / \partial y`, by UFL,
  never by a difference that would cancel):

  .. math::

      y^{n+1} = y^n + (\bar a - \bar b\, y^n)\, \Delta t\, \varphi_1(-\bar b \Delta t),
      \qquad \varphi_1(z) = \frac{e^z - 1}{z},

  with :math:`\bar a`, :math:`\bar b` the means of the values at both ends;
  exact for constant coefficients, second order otherwise, and bounded
  however large :math:`b \Delta t` (:math:`b \geq 0`);
- ``explicit``: Heun's method, :math:`\hat y = y^n + \Delta t f^n`,
  :math:`y^{n+1} = y^n + \tfrac{\Delta t}{2} (f^n + f(\hat y, u^{n+1}, t_{n+1}))`;
- ``implicit``: the trapezoidal rule,
  :math:`y^{n+1} = y^n + \tfrac{\Delta t}{2} (f^n + f(y^{n+1}, u^{n+1}, t_{n+1}))`,
  solved at every point by Newton's method with :math:`\partial f / \partial y`
  from UFL.

**Feedback.** In the carrier's forms (and those of a physics solved with it on
the same mesh) the variable is the explicit predictor written with the forms'
time constant :math:`t`, :math:`\tau = t - t_n`:

.. math::

    y^*(t) = y^n + (a^n - b^n y^n)\, \tau\, \varphi_1(-b^n \tau)
    \quad \text{(exponential)}, \qquad
    y^*(t) = y^n + \tau f^n \quad \text{(otherwise)},

the exponential Euler step (bounded for stiff rates) or the forward Euler one,
which equals :math:`y^n` at :math:`t_n` and is wrong by :math:`O(\Delta t^2)` at
:math:`t_{n+1}`: the rule of ADR 0038 (note of 11/12/2026). A form that reads it
depends on time, so it belongs in Newton's residual (the backend refuses it in
``a``). Other physics, solved later, read the stored values. dolfinx, ufl and
numpy are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup, StateScheme, StateVariableSpec
from omphys.domain.shared import Quantity, si_symbol
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.expressions import UflScope, to_ufl

STORE_KEY = "omphys:user_states"
"""Key of the context's :attr:`FenicsxContext.store` that holds its user state variables."""

SMALL = 1e-6
"""Below this :math:`|z|`, phi_1(z) is its Taylor polynomial (relative error 1e-19)."""

NEWTON_TOLERANCE = 1e-12
"""Relative change of the implicit scheme's Newton iterations at which they stop."""

NEWTON_ITERATIONS = 50
"""Most Newton iterations of the implicit scheme per step."""


def phi1(z: Any) -> Any:
    r"""Return :math:`\varphi_1(z) = (e^z - 1)/z` elementwise (numpy), without cancellation."""
    import numpy as np

    small = np.abs(z) < SMALL
    safe = np.where(small, 1.0, z)
    return np.where(small, 1.0 + z / 2 + z * z / 6, np.expm1(safe) / safe)


def _phi1_ufl(z: Any) -> Any:
    r""":math:`\varphi_1(z)` in UFL (see :func:`phi1`)."""
    import ufl

    small = ufl.lt(abs(z), SMALL)
    safe = ufl.conditional(small, 1.0, z)
    return ufl.conditional(small, 1.0 + z / 2 + z * z / 6, (ufl.exp(safe) - 1.0) / safe)


@dataclass(slots=True)
class _Rate:
    """The compiled pieces of a rate: what each scheme evaluates."""

    value: Any = None
    """``f(y, u, t)``, ``y`` the function :attr:`UserStateVariable.trial` (explicit, implicit)."""
    derivative: Any = None
    """``df/dy`` there (implicit)."""
    a: Any = None
    """``f`` at ``y = 0`` (exponential)."""
    b: Any = None
    """``-df/dy`` (exponential)."""


@dataclass(slots=True)
class UserStateVariable:
    """A state variable of the model file, on its carrier's mesh (ADR 0042).

    Built by :func:`prepare_user_states`; the backend drives it through the
    protocol :class:`~omphys.infrastructure.fenicsx.context.StateVariable`.

    Parameters
    ----------
    spec : StateVariableSpec
        Its declaration.
    context : FenicsxContext
        The carrier's context.
    function : Any
        dolfinx function holding :math:`y` (DG, zero outside the regions).
    cells : Any
        Local cells (owned and ghost) of its regions.
    dofs : Any
        Degrees of freedom of ``function`` on those cells.
    """

    spec: StateVariableSpec
    context: FenicsxContext
    function: Any
    cells: Any
    dofs: Any
    name: str = ""
    unit: str = ""
    user_defined: bool = True
    """Marks a variable of the model file: the backend also probes and aggregates it."""
    last_time: Any = None
    """dolfinx constant holding :math:`t_n` (s), read by the predictor."""
    last_a: Any = None
    """Function holding :math:`a^n` (exponential) or :math:`f^n` (other schemes)."""
    last_b: Any = None
    """Function holding :math:`b^n` (exponential only)."""
    trial: Any = None
    """Function holding the ``y`` at which the rate is evaluated (explicit, implicit)."""
    scratch: Any = None
    clock: Any = None
    """dolfinx constant: the time at which the rate is evaluated."""
    driver: Any = None
    """Copy of the carrier's solution the rate reads."""
    rate: _Rate = field(default_factory=_Rate)
    _time: float = 0.0

    @property
    def regions(self) -> tuple[Any, ...]:
        """Regions of the variable: its own, or else the carrier's."""
        return self.spec.regions or self.context.regions()

    @property
    def scheme(self) -> StateScheme:
        """The time scheme (:attr:`StateVariableSpec.resolved_scheme`)."""
        return self.spec.resolved_scheme

    # ------------------------------------------------------------------ building

    def predicted(self, time: Any) -> Any:
        """UFL of the predictor :math:`y^*(t)` at the forms' time ``time`` (see the module)."""
        tau = time - self.last_time
        if self.scheme is StateScheme.EXPONENTIAL:
            y = self.function
            return y + (self.last_a - self.last_b * y) * tau * _phi1_ufl(-self.last_b * tau)
        return self.function + tau * self.last_a

    def bind(self, u: Any, fields: Mapping[str, Any]) -> None:
        """Compile the rate with the carrier's solution ``u`` and the other ``fields``.

        Raises
        ------
        SimulationError
            If the rate reads a field the carrier neither solves nor sees.
        """
        import ufl
        from dolfinx import default_scalar_type, fem
        from ufl.algorithms import expand_derivatives

        context = self.context
        mesh = context.mesh
        self.driver = fem.Function(u.function_space, name=f"omphys_{self.name}_driver")
        own = str(context.setup.interface.variables[0].name)
        known = {**dict(fields), own: self.driver}
        space = self.function.function_space
        points = space.element.interpolation_points
        # A value folded to a constant has no mesh: adding 0*x (a constant 0, which UFL
        # does not fold) gives it one.
        nothing = fem.Constant(mesh, default_scalar_type(0.0)) * ufl.SpatialCoordinate(mesh)[0]

        def compiled(expression: Any) -> Any:
            return fem.Expression(expand_derivatives(expression + nothing), points)

        def translate(y: Any) -> Any:
            scope = UflScope(context.coordinates, self.clock, {**known, self.name: y})
            try:
                return to_ufl(self.spec.rate, scope)
            except SimulationError as error:
                msg = f"state variable {self.name}: rate: {error}"
                raise SimulationError(msg) from error

        if self.scheme is StateScheme.EXPONENTIAL:
            zero = fem.Constant(mesh, default_scalar_type(0.0))
            y = ufl.variable(zero)
            f = translate(y)
            self.rate.a = compiled(f)  # y is the constant 0
            self.rate.b = compiled(-ufl.diff(f, y))
        else:
            y = ufl.variable(self.trial)
            f = translate(y)
            self.rate.value = compiled(f)
            if self.scheme is StateScheme.IMPLICIT:
                self.rate.derivative = compiled(ufl.diff(f, y))

    # ------------------------------------------------------------------ evaluation

    def _sample(self, time: float, u: Any) -> None:
        """Set the rate's clock to ``time`` and its copy of the solution to ``u``."""
        self.clock.value = time
        if u.function_space is self.driver.function_space:
            self.driver.x.array[:] = u.x.array
        else:
            self.driver.interpolate(u)
        self.driver.x.scatter_forward()

    def _evaluate(self, compiled: Any) -> Any:
        """Values of a compiled rate piece at the variable's degrees of freedom (local)."""
        self.scratch.x.array[:] = 0.0
        self.scratch.interpolate(compiled, cells0=self.cells)
        return self.scratch.x.array[self.dofs].copy()

    def _rate_at(self, y: Any) -> Any:
        """``f(y)`` at the dofs, for the values ``y`` there (explicit, implicit)."""
        self.trial.x.array[self.dofs] = y
        return self._evaluate(self.rate.value)

    def _record(self, time: float) -> None:
        """Store the coefficients at ``time`` (the forms' predictor reads them)."""
        if self.scheme is StateScheme.EXPONENTIAL:
            self.last_a.x.array[self.dofs] = self._evaluate(self.rate.a)
            self.last_b.x.array[self.dofs] = self._evaluate(self.rate.b)
        else:
            self.last_a.x.array[self.dofs] = self._rate_at(self.function.x.array[self.dofs])
        self._time = time
        self.last_time.value = time

    def start(self, time: float, u: Any) -> None:
        """Record the coefficients at the start of the span (``u`` the solution there)."""
        self._sample(time, u)
        self._record(time)

    def advance(self, time: float, u: Any) -> None:
        """Integrate from the last recorded instant to ``time`` (s), ``u`` the solution there.

        Raises
        ------
        SimulationError
            If the implicit scheme's Newton iterations do not converge.
        """
        dt = time - self._time
        self._sample(time, u)
        if dt != 0.0:
            y0 = self.function.x.array[self.dofs].copy()
            if self.scheme is StateScheme.EXPONENTIAL:
                a = 0.5 * (self.last_a.x.array[self.dofs] + self._evaluate(self.rate.a))
                b = 0.5 * (self.last_b.x.array[self.dofs] + self._evaluate(self.rate.b))
                y1 = y0 + (a - b * y0) * dt * phi1(-b * dt)
            elif self.scheme is StateScheme.EXPLICIT:
                k0 = self.last_a.x.array[self.dofs].copy()
                k1 = self._rate_at(y0 + dt * k0)
                y1 = y0 + 0.5 * dt * (k0 + k1)
            else:
                y1 = self._implicit(y0, dt)
            self.function.x.array[self.dofs] = y1
            self.function.x.scatter_forward()
        self._record(time)

    def _implicit(self, y0: Any, dt: float) -> Any:
        """Solve the trapezoidal rule at every point by Newton's method."""
        import numpy as np
        from mpi4py import MPI

        k0 = self.last_a.x.array[self.dofs].copy()
        base = y0 + 0.5 * dt * k0
        y = y0 + dt * k0
        converged = False
        for _ in range(NEWTON_ITERATIONS):
            f = self._rate_at(y)
            self.trial.x.array[self.dofs] = y
            slope = self._evaluate(self.rate.derivative)
            residual = y - base - 0.5 * dt * f
            jacobian = 1.0 - 0.5 * dt * slope
            jacobian = np.where(jacobian == 0.0, 1.0, jacobian)
            change = residual / jacobian
            y = y - change
            scale = np.maximum(np.abs(y), np.abs(y0))
            if np.all(np.abs(change) <= NEWTON_TOLERANCE * np.where(scale > 0, scale, 1.0)):
                converged = True
                break
        comm = self.function.function_space.mesh.comm
        if not comm.allreduce(converged, op=MPI.LAND):
            msg = (
                f"state variable {self.name}: the implicit scheme did not converge in "
                f"{NEWTON_ITERATIONS} Newton iterations; try a smaller time step"
            )
            raise SimulationError(msg)
        return y


def user_states(context: FenicsxContext) -> list[UserStateVariable]:
    """Return the user state variables :func:`prepare_user_states` built for a context."""
    store = getattr(context, "store", None)  # scripts and tests may pass a bare context
    found: list[UserStateVariable] = [] if store is None else store.get(STORE_KEY, [])
    return found


def prepare_user_states(
    model: SimulationModel,
    context: FenicsxContext,
    setup: PhysicsSetup,
    states: Mapping[str, Any] | None = None,
    *,
    transient: bool,
) -> list[UserStateVariable]:
    """Build the user state variables a physics carries and let its forms read them (ADR 0042).

    Each variable starts from its entry in ``states`` (``<label>:<name>``, left
    by an earlier step of the study) or else from its initial value; the
    context's :attr:`FenicsxContext.state_fields` get the predictor in a
    transient step and the values in a stationary one.

    Raises
    ------
    SimulationError
        If the physics is solved on a field broken on contact interfaces.
    """
    import numpy as np
    from dolfinx import default_scalar_type, fem

    specs = model.state_variables_of(setup.label)
    if not specs:
        return []
    from omphys.infrastructure.fenicsx.state import state_key

    created: list[UserStateVariable] = []
    mesh = context.mesh
    for spec in specs:
        degree = context.degree if spec.degree is None else spec.degree
        space = fem.functionspace(mesh, ("DG", degree))
        name = str(spec.name)
        function = fem.Function(space, name=name)
        regions = spec.regions or context.regions()
        found = [context.cell_tags.find(context.region_tag(r)) for r in regions]
        cells = np.unique(np.concatenate(found)).astype(np.int32)
        dofs = np.unique(space.dofmap.list[cells].ravel()) if len(cells) else np.empty(0, int)
        variable = UserStateVariable(
            spec,
            context,
            function,
            cells,
            dofs,
            name=name,
            unit=si_symbol(spec.unit) or "1",
            last_time=fem.Constant(mesh, default_scalar_type(float(context.time.value))),
            last_a=fem.Function(space),
            last_b=fem.Function(space),
            trial=fem.Function(space),
            scratch=fem.Function(space),
            clock=fem.Constant(mesh, default_scalar_type(float(context.time.value))),
        )
        previous = (states or {}).get(state_key(str(setup.label), name))
        if previous is not None:
            function.interpolate(previous)
        else:
            _initial(variable, spec.initial)
        function.x.scatter_forward()
        context.state_fields[name] = (
            variable.predicted(context.time) if transient else variable.function
        )
        created.append(variable)
    context.store[STORE_KEY] = created
    return created


def _initial(variable: UserStateVariable, value: Quantity | Expression) -> None:
    """Fill the variable's regions with its initial value (zero elsewhere)."""
    function = variable.function
    function.x.array[:] = 0.0
    if isinstance(value, Quantity):
        function.x.array[variable.dofs] = value.si_value
        return
    scratch = variable.scratch
    variable.context.interpolate(scratch, value, f"the initial value of {variable.name}")
    function.x.array[variable.dofs] = scratch.x.array[variable.dofs]
    scratch.x.array[:] = 0.0


def bind_user_states(context: FenicsxContext, u: Any) -> list[UserStateVariable]:
    """Compile the rates of a context's user state variables with the solution ``u``.

    The rate of each one sees the carrier's field (``u``), the other physics'
    fields (:attr:`FenicsxContext.fields`), the stored values of the other
    state variables and the global variables (ADR 0043).
    """
    variables = user_states(context)
    for variable in variables:
        others = {v.name: v.function for v in variables if v is not variable}
        others.update(
            {
                key: value
                for key, value in context.state_fields.items()
                if key not in others and key != variable.name
            }
        )
        variable.bind(u, {**context.global_fields, **context.fields, **others})
    return variables

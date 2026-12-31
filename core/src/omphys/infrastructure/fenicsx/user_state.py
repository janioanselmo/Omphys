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
``a``). Other physics, solved later, read the stored values.

**Implicit coupling** (``coupling: implicit``, ADR 0042). On a carrier with a time
derivative the variable takes the carrier's θ rule and is eliminated inside its forms
(:mod:`~omphys.infrastructure.fenicsx.state_elimination`, decision of 23/12/2026); it
is then :attr:`UserStateVariable.eliminated` and nothing below applies to it.

On a quasi-static carrier (addendum of 12/12/2026) the forms read the line from
:math:`y^n` to an estimate :math:`\hat y` of :math:`y^{n+1}`,

.. math::

    y^*(t) = y^n + \tau\, s, \qquad s = (\hat y - y^n) / (t_{n+1} - t_n),

and :class:`ImplicitStates` iterates the step: solve the field with :math:`s`,
integrate the ODE with that solution (the variable's scheme, nothing stored),
and solve again with the new end value, until it changes by less than
``coupling_tolerance`` times the variable's size. The first :math:`s` is the
explicit predictor's; the iterates are relaxed by Aitken's factor (Irons and
Tuck), over all the implicit variables of the solve together. Converged, the
step is the field's θ scheme and the variable's scheme solved together, both at
:math:`t_{n+1}`, with no lag.

**Maximum** (``maximum``, ADR 0068). A variable that keeps the highest value of an
expression :math:`g` has no rate: after every accepted step, and at the start of the span,
:math:`y^{n+1} = \max(y^n, g(u^{n+1}, t_{n+1}))` at its degrees of freedom. In a transient
step the forms read :math:`\max(y^n, g(u, t))` of the field being solved
(:class:`~omphys.infrastructure.fenicsx.state_elimination.StateElimination` writes it), so
there is no lag; in a stationary step they read the stored values. The maxima are
updated before the variables with a rate, which may read them.

**An exchange is not conserved by the explicit coupling** (ADR 0042, note of 23/12/2026). When
the field's equation balances the rate (a species that binds: the source is
:math:`-f`), the field loses :math:`\Delta t\,[(1-\theta) f^n + \theta f(y^*,
u^{n+1})]` while the variable gains :math:`y^{n+1} - y^n` by a scheme of its own.
The two are equal only for the trapezoidal rule on both sides. For backward
Euler and :math:`b \Delta t \gg 1`, the variable goes to equilibrium with the
*mean* of :math:`u^n` and :math:`u^{n+1}`, so the end rate the field reads is
:math:`a'(u^{n+1} - u^n)/2`, which vanishes only if the field does not change: it
locks. No scheme is refused, since a field may read a state without an exchange
(a conductivity): :meth:`UserStateVariable.finish` notes the measured difference
when it passes :data:`BALANCE_LIMIT`. The eliminated variables conserve it.

**Between the nodes.** With elements of degree 2 or more, a steep variable that is positive at its
nodes may be negative between them. :meth:`UserStateVariable.finish` notes it when an expression
of the model reads the variable there (:mod:`~omphys.infrastructure.fenicsx.below_nodes`).
dolfinx, ufl and numpy are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.expressions import Expression
from omphys.domain.expressions.nodes import Call, Table, Variable, children
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup, StateCoupling, StateScheme, StateVariableSpec
from omphys.domain.physics.state import unknown_until_solved
from omphys.domain.shared import Identifier, Quantity, si_symbol
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.below_nodes import BelowNodes, warning
from omphys.infrastructure.fenicsx.components import components_over
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.expressions import UflScope, to_ufl
from omphys.infrastructure.fenicsx.nodal_measure import nodal_measure

STORE_KEY = "omphys:user_states"
"""Key of the context's :attr:`FenicsxContext.store` that holds its user state variables."""

SHARED_KEY = "omphys:shared_user_states"
"""Key of the variables of the other physics of its group on the same mesh, which it may read."""

SMALL = 1e-6
"""Below this :math:`|z|`, phi_1(z) is its Taylor polynomial (relative error 1e-19)."""

NEWTON_TOLERANCE = 1e-12
"""Relative change of the implicit scheme's Newton iterations at which they stop."""

NEWTON_ITERATIONS = 50
"""Most Newton iterations of the implicit scheme per step."""

COUPLING_ITERATIONS = 50
"""Most solves of the field per step with the implicit coupling."""

AITKEN_LIMIT = 2.0
"""Bound on the magnitude of the implicit coupling's Aitken factor (as in the coupled groups)."""

BALANCE_LIMIT = 0.05
"""Part of a variable's largest value that an exchange with the field may lose or create
before the run notes it. In a closed box with backward Euler it is reached at a rate
constant times step of about 0.05."""

INTERPOLATION_LIMIT = 0.01
"""The same for a variable solved with its field, which loses only what is read between its
nodes: that adds up over the steps, so it is said earlier."""

SAME_INSTANT = 1e-6
"""Two instants closer than this part of a step are the same."""

HALVES = 0.75
"""Weight of the new level in a step taken as two backward Euler halves, with the rate at the
middle taken as the mean of the ends: half of it at the middle, half at the end."""

_MARCHED = (
    "_time",
    "fresh",
    "startup",
    "unbalanced",
    "worst",
    "largest",
    "ended",
    "defect",
    "base_defect",
)
"""What a step changes in a variable besides its functions (:meth:`UserStateVariable.snapshot`)."""


ADVICE_IMPLICIT = (
    "Give the variable coupling: implicit, which conserves it on a physics with a time "
    "derivative, or take smaller steps"
)
"""What to do about an exchange that was not conserved, with the explicit coupling."""

ADVICE_QUASI_STATIC = (
    "Carry the variable on the physics it exchanges with, which has a time derivative, or "
    "take smaller steps"
)
"""The same for a variable carried by a quasi-static physics, already ``coupling: implicit``."""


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
    maximum: Any = None
    """The expression whose highest value is kept (ADR 0068), in place of a rate."""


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
    slope: Any = None
    """Function holding :math:`s` of the implicit coupling (see the module)."""
    fresh: bool = True
    """Whether the implicit coupling has not yet set :attr:`slope` since the last record."""
    owned: Any = None
    """Mask of :attr:`dofs` owned by this process (inner products, sizes)."""
    theta: float | None = None
    """Weight of the new level in a step of the carrier, when the exchange with the field is
    followed (see :func:`_may_exchange`); ``None`` when it is not."""
    startup: int = 0
    """Steps still to come of Crank-Nicolson's start-up, each two backward Euler halves."""
    unbalanced: Any = None
    """At the dofs: what the variable gained minus what the field's equation read, so far."""
    worst: float = 0.0
    """Largest magnitude of :attr:`unbalanced` so far, on this process."""
    largest: float = 0.0
    """Largest magnitude of the variable so far, on this process."""
    eliminated: bool = False
    """Whether it takes the carrier's θ rule and is solved inside its forms (see the module)."""
    base: Any = None
    r"""Function holding the :math:`y^n` of the last solve (eliminated only)."""
    anchor: Any = None
    """dolfinx constant holding the time of :attr:`base`, in s (eliminated only)."""
    ended: tuple[float, Any, float] | None = None
    """End of the last solve, in s, the values there at the dofs and the :attr:`defect` there
    (eliminated only)."""
    exchanges: bool = False
    """Whether an eliminated variable may exchange with a field (:func:`_may_exchange`)."""
    defect: float = 0.0
    """Integral of what is stored minus that of what the forms read, so far: the error of the
    interpolation (eliminated only)."""
    base_defect: float = 0.0
    """:attr:`defect` at :attr:`base`."""
    nodal: Any = None
    """Measure on its nodes (:func:`~omphys.infrastructure.fenicsx.nodal_measure.nodal_measure`),
    for an eliminated variable that may exchange with a field, where there is one."""
    between: bool = False
    """Whether an equation reads it between its nodes, at the usual quadrature points."""
    at_nodes: bool = False
    """Whether an equation reads it at its nodes (:attr:`nodal`)."""
    nodal_readers: set[str] = field(default_factory=set)
    """Labels of the physics whose equations read it at its nodes (:attr:`nodal`)."""
    below: BelowNodes | None = None
    """What looks for negative values between its nodes, where there may be any."""
    begun: float = 0.0
    """Start of the span, in s."""
    _time: float = 0.0

    @property
    def regions(self) -> tuple[Any, ...]:
        """Regions of the variable: its own, or else the carrier's."""
        return self.spec.regions or self.context.regions()

    @property
    def degree(self) -> int:
        """Degree of its element: its own, or else the carrier's."""
        return self.context.degree if self.spec.degree is None else self.spec.degree

    @property
    def scheme(self) -> StateScheme:
        """The time scheme (:attr:`StateVariableSpec.resolved_scheme`)."""
        return self.spec.resolved_scheme

    @property
    def keeps_maximum(self) -> bool:
        """Whether it keeps the highest value of an expression (ADR 0068), with no rate."""
        return self.spec.maximum is not None

    @property
    def implicit(self) -> bool:
        """Whether the carrier's forms see it through the implicit coupling."""
        return self.spec.coupling is StateCoupling.IMPLICIT

    @property
    def recorded(self) -> float:
        """The instant, in s, of the stored values :math:`y^n`."""
        return self._time

    # ------------------------------------------------------------------ building

    def predicted(self, time: Any) -> Any:
        """UFL of the predictor :math:`y^*(t)` at the forms' time ``time`` (see the module).

        For a maximum, the stored values: the forms read more
        (:class:`~omphys.infrastructure.fenicsx.state_elimination.StateElimination`).
        """
        if self.keeps_maximum:
            return self.function
        tau = time - self.last_time
        if self.implicit:
            return self.function + tau * self.slope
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

        if self.eliminated:  # its rate is compiled with the forms' own functions
            return
        context = self.context
        mesh = context.mesh
        self.driver = fem.Function(u.function_space, name=f"omphys_{self.name}_driver")
        own = str(context.setup.interface.variables[0].name)
        solved = components_over(fields, {own: self.driver}, context.coordinates)
        known = {**dict(fields), **solved}
        space = self.function.function_space
        points = space.element.interpolation_points
        # A value folded to a constant has no mesh: adding 0*x (a constant 0, which UFL
        # does not fold) gives it one.
        nothing = fem.Constant(mesh, default_scalar_type(0.0)) * ufl.SpatialCoordinate(mesh)[0]

        def compiled(expression: Any) -> Any:
            return fem.Expression(expand_derivatives(expression + nothing), points)

        key, definition = self.spec.definition

        def translate(y: Any) -> Any:
            scope = UflScope(context.coordinates, self.clock, {**known, self.name: y})
            try:
                return to_ufl(definition, scope)
            except SimulationError as error:
                msg = f"state variable {self.name}: {key}: {error}"
                raise SimulationError(msg, error.location) from error

        if self.keeps_maximum:
            self.rate.maximum = compiled(translate(self.function))
            return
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

    def sample(self, compiled: Any) -> Any:
        """Values of a compiled expression at the variable's degrees of freedom (local)."""
        self.scratch.x.array[:] = 0.0
        self.scratch.interpolate(compiled, cells0=self.cells)
        return self.scratch.x.array[self.dofs].copy()

    def _rate_at(self, y: Any) -> Any:
        """``f(y)`` at the dofs, for the values ``y`` there (explicit, implicit)."""
        self.trial.x.array[self.dofs] = y
        return self.sample(self.rate.value)

    def _record(self, time: float) -> None:
        """Store the coefficients at ``time`` (the forms' predictor reads them)."""
        if self.keeps_maximum:
            pass  # nothing but the values
        elif self.scheme is StateScheme.EXPONENTIAL:
            self.last_a.x.array[self.dofs] = self.sample(self.rate.a)
            self.last_b.x.array[self.dofs] = self.sample(self.rate.b)
        else:
            self.last_a.x.array[self.dofs] = self._rate_at(self.function.x.array[self.dofs])
        self._time = time
        self.last_time.value = time
        self.fresh = True

    def start(self, time: float, u: Any) -> None:
        """Record the coefficients at the start of the span (``u`` the solution there).

        A maximum takes nothing from ``u``, which on a quasi-static physics is not solved
        yet: the march calls :meth:`advance` at the start of the span too.
        """
        if self.eliminated:
            self._keep(time)
        else:
            self._sample(time, u)
            self._record(time)
        self.begun = time
        self._look(time)

    def advance(self, time: float, u: Any) -> None:
        """Integrate from the last recorded instant to ``time`` (s), ``u`` the solution there.

        Raises
        ------
        SimulationError
            If the implicit scheme's Newton iterations do not converge.
        """
        if self.eliminated:
            self._take(time)
            self._look(time)
            return
        dt = time - self._time
        self._sample(time, u)
        if self.keeps_maximum:
            self._keep_highest()
        elif dt != 0.0:
            values = self._integrate(dt)
            if self.theta is not None:
                self._balance(time, values, HALVES if self.startup > 0 else self.theta)
                self.startup = max(self.startup - 1, 0)
            self.function.x.array[self.dofs] = values
            self.function.x.scatter_forward()
        self._record(time)
        self._look(time)

    def _look(self, time: float) -> None:
        """Look for negative values between the nodes, at ``time`` (s)."""
        if self.below is not None:
            self.below.look(time, self.function.x.array)

    def _keep_highest(self) -> None:
        """Raise the stored values to those of the expression where it is higher."""
        import numpy as np

        values = self.function.x.array
        values[self.dofs] = np.maximum(values[self.dofs], self.sample(self.rate.maximum))
        self.function.x.scatter_forward()

    def _keep(self, time: float) -> None:
        """Make the stored values the start :math:`y^n` the forms read, at ``time`` (s)."""
        self.base.x.array[:] = self.function.x.array
        self.base_defect = self.defect
        self.anchor.value = time
        self._time = time

    def _take(self, time: float) -> None:
        """Store the values the last solve ended with, at ``time`` (s).

        The forms go on reading them as the end of that solve, so its residual stays that
        of the step. Called again at the same instant (an event changed something the rate
        reads), they read the stored values.
        """
        if time == self._time:
            self._keep(time)
            return
        if self.ended is None or abs(self.ended[0] - time) > SAME_INSTANT * abs(time - self._time):
            msg = f"state variable {self.name}: no solve ended at t = {time:g} s"
            raise SimulationError(msg)
        self.function.x.array[self.dofs] = self.ended[1]
        self.function.x.scatter_forward()
        self.defect = self.ended[2]
        self.worst = max(self.worst, abs(self.defect))
        self._time = time

    def rebase(self, time: float, dt: float) -> None:
        """Set :attr:`base` for a solve of length ``dt`` (s) from ``time`` (s).

        From the stored values, or from the end of the last solve (the second half of a
        step), or from the start it had (the same solve again).
        """

        def at(instant: float) -> bool:
            return abs(instant - time) <= SAME_INSTANT * dt + 1e-14 * abs(time)

        if at(self._time):
            self.base.x.array[:] = self.function.x.array
            self.base_defect = self.defect
        elif self.ended is not None and at(self.ended[0]):
            self.base.x.array[self.dofs] = self.ended[1]
            self.base_defect = self.ended[2]
        elif not at(float(self.anchor.value)):
            msg = f"state variable {self.name}: its value at t = {time:g} s is not known"
            raise SimulationError(msg)

    def snapshot(self) -> tuple[list[Any], dict[str, Any]]:
        """Copy what :meth:`advance` and the implicit coupling change (ADR 0053).

        The balance of the exchange is part of it: :meth:`finish` must not count a time
        window that was then solved again.
        """
        held = (self.function, self.last_a, self.last_b, self.slope, self.base)
        arrays = [None if f is None else f.x.array.copy() for f in held]
        values = {name: getattr(self, name) for name in _MARCHED}
        values["unbalanced"] = None if self.unbalanced is None else self.unbalanced.copy()
        if self.below is not None:
            values["below"] = self.below.seen
        if self.eliminated:
            values["base_time"] = float(self.anchor.value)
        return arrays, values

    def restore(self, saved: tuple[list[Any], dict[str, Any]]) -> None:
        """Put back a :meth:`snapshot`: the start of a time window solved again."""
        arrays, values = saved
        held = (self.function, self.last_a, self.last_b, self.slope, self.base)
        for function, array in zip(held, arrays, strict=True):
            if function is not None:
                function.x.array[:] = array
        for name in _MARCHED:
            setattr(self, name, values[name])
        if self.below is not None:
            self.below.seen = values["below"]
        if self.eliminated:
            self.anchor.value = values["base_time"]
        if self.unbalanced is not None:  # advanced in place; the snapshot may serve again
            self.unbalanced = self.unbalanced.copy()
        self.last_time.value = self._time

    def _balance(self, time: float, values: Any, theta: float) -> None:
        """Add a step to the balance of an exchange: ``values`` are the new ones, not yet stored.

        The field's equation read the rate with the value of the variable its forms saw,
        with the weight ``theta`` on the new level. For a step taken as two halves
        (:data:`HALVES`) this is an estimate.
        """
        import numpy as np

        dt = time - self._time
        old = self.function.x.array[self.dofs]
        if self.scheme is StateScheme.EXPONENTIAL:
            a, b = self.last_a.x.array[self.dofs], self.last_b.x.array[self.dofs]
            before = a - b * old
            seen = old + before * dt * phi1(-b * dt)
        else:
            before = self.last_a.x.array[self.dofs]
            seen = old + before * dt
        if self.implicit:
            seen = self.used(time)
        if self.scheme is StateScheme.EXPONENTIAL:
            after = self.sample(self.rate.a) - self.sample(self.rate.b) * seen
        else:
            after = self._rate_at(seen)
        read = dt * ((1.0 - theta) * before + theta * after)
        if self.unbalanced is None:
            self.unbalanced = np.zeros_like(old)
        self.unbalanced += (values - old) - read
        self.worst = max(self.worst, float(np.max(np.abs(self.unbalanced), initial=0.0)))
        self.largest = max(self.largest, float(np.max(np.abs(values), initial=0.0)))

    def finish(self) -> None:
        """Note in the context's notes what went wrong with the variable (every process).

        That is an exchange that was not conserved, and negative values between its nodes.
        """
        import numpy as np

        self._finish_below()
        if self.eliminated:
            self._finish_eliminated()
            return
        if self.theta is None:
            return
        comm = self.function.function_space.mesh.comm
        found = np.empty(2)
        comm.Allreduce(np.array([self.worst, self.largest]), found, op=_max())
        if found[0] <= BALANCE_LIMIT * found[1]:
            return
        self.context.notes.append(
            f"WARNING: state variable {self.name} (physics {self.spec.physics}): if an equation "
            "that reads it balances its rate (an exchange between a field and the variable), "
            f"the exchange was not conserved from {self.begun:g} s to {self._time:g} s: up to "
            f"{100 * found[0] / found[1]:.3g} % of the variable's largest value appeared or was "
            "lost at a point, and a fast exchange can stop the field from changing. "
            f"{ADVICE_IMPLICIT if not self.implicit else ADVICE_QUASI_STATIC} (ADR 0042)"
        )

    def _finish_below(self) -> None:
        """Note negative values between the nodes, where an expression reads them."""
        dip = None if self.below is None else self.below.seen.dip
        if dip is not None and read_between(self):
            self.context.notes.append(warning(self.name, str(self.spec.physics), self.unit, dip))

    def _finish_eliminated(self) -> None:
        """Note an exchange whose stored values are not what the forms read (every process).

        The rule conserves it at every point; the nodes the variable is kept at do not carry
        the integral of a rate that is not linear, or of a richer field, on a coarse mesh.
        """
        if self.worst <= INTERPOLATION_LIMIT * self.largest or not self.largest:
            return
        self.context.notes.append(
            f"WARNING: state variable {self.name} (physics {self.spec.physics}): if an equation "
            "that reads it balances its rate (an exchange between a field and the variable), "
            f"the exchange was not conserved from {self.begun:g} s to {self._time:g} s: up to "
            f"{100 * self.worst / self.largest:.3g} % of the variable's integral appeared or was "
            "lost because it is kept at the nodes of its elements and read between them. Give "
            "the variable the field's degree and the regions of the source that reads it, write "
            "the exchange as a source and not as a weak contribution, or refine the mesh "
            "(ADR 0061, item 6)"
        )

    def _integrate(self, dt: float) -> Any:
        """Return :math:`y` at the dofs a step ``dt`` after the stored values (clock set)."""
        y0 = self.function.x.array[self.dofs].copy()
        if self.scheme is StateScheme.EXPONENTIAL:
            a = 0.5 * (self.last_a.x.array[self.dofs] + self.sample(self.rate.a))
            b = 0.5 * (self.last_b.x.array[self.dofs] + self.sample(self.rate.b))
            return y0 + (a - b * y0) * dt * phi1(-b * dt)
        if self.scheme is StateScheme.EXPLICIT:
            k0 = self.last_a.x.array[self.dofs].copy()
            k1 = self._rate_at(y0 + dt * k0)
            return y0 + 0.5 * dt * (k0 + k1)
        return self._implicit(y0, dt)

    # ------------------------------------------------------------------ implicit coupling

    def begin(self, time: float) -> None:
        """Set :attr:`slope` to the explicit predictor's, toward ``time`` (s), if not yet set.

        Kept when already set since the last record (the second backward Euler
        half-step of a Crank-Nicolson start-up, the attempts of an adaptive step):
        the last estimate is the better start.
        """
        if not self.fresh:
            return
        h = time - self._time
        dofs = self.dofs
        if self.scheme is StateScheme.EXPONENTIAL:
            a, b = self.last_a.x.array[dofs], self.last_b.x.array[dofs]
            y = self.function.x.array[dofs]
            slope = (a - b * y) * phi1(-b * h)
        else:
            slope = self.last_a.x.array[dofs]
        self.slope.x.array[:] = 0.0
        self.slope.x.array[dofs] = slope
        self.fresh = False

    def used(self, time: float) -> Any:
        r"""Return the value the forms read at ``time`` (s), :math:`y^n + \tau s`, at the dofs."""
        h = time - self._time
        return self.function.x.array[self.dofs] + h * self.slope.x.array[self.dofs]

    def end(self, time: float, u: Any) -> Any:
        """Return :math:`y` at ``time`` (s) by the scheme with the solution ``u``; not stored.

        Raises
        ------
        SimulationError
            If the implicit scheme's Newton iterations do not converge.
        """
        self._sample(time, u)
        return self._integrate(time - self._time)

    def aim(self, time: float, values: Any) -> None:
        """Set :attr:`slope` so that the forms read ``values`` (at the dofs) at ``time`` (s)."""
        h = time - self._time
        self.slope.x.array[self.dofs] = (values - self.function.x.array[self.dofs]) / h
        self.fresh = False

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
            slope = self.sample(self.rate.derivative)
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


def exchange_measure(
    context: FenicsxContext, name: str, regions: Iterable[Identifier] = ()
) -> Any:
    """Volume measure for the exchange of a field with a variable its source brings (ADR 0061).

    Over some regions of the variable, or all, on its nodes where that is possible: the field then
    loses what the variable gains to the solver's tolerance, over any number of steps.
    """
    [variable] = [v for v in user_states(context) if v.name == name]
    chosen = tuple(regions) or variable.regions
    if variable.nodal is None:
        variable.between = True
        return context.dx(chosen)
    variable.at_nodes = True
    variable.nodal_readers.add(str(context.setup.label))
    return variable.nodal(chosen)


def reaction_measure(
    context: FenicsxContext,
    term: Any,
    reaction: Any,
    regions: Iterable[Identifier] = (),
    *,
    on_field: bool = False,
    pointwise: bool = True,
) -> Any:
    """Volume measure for a term without derivatives of the field, which may be an exchange.

    An exchange written by hand (``state_variables`` with ``coupling: implicit`` and a source
    that balances the rate) loses the error of the interpolation in every step if the
    variable, kept at its nodes, is read between them (ADR 0061, item 6). So where a value of
    ``reaction`` reads such a variable, the term is integrated at the nodes of the variable. The
    exchange may be written in several terms (``absorption: k`` and ``source: k*y``), of
    which only some read the variable: all of them need the same measure. A term of space and
    time alone is no part of it and keeps the usual one, which a jump inside the mesh or a
    narrow source needs.

    The usual measure is kept where the nodes do not serve: the regions go beyond the
    variable's (a jump written with coordinates falls on the nodes), the variable has a lower
    degree than the field, variables of different degrees are read, or the nodes have
    negative weights. The run then warns of what is lost
    (:meth:`UserStateVariable.finish`).

    Parameters
    ----------
    context : FenicsxContext
        The physics' context.
    term : Any
        The values (domain objects) of the term.
    reaction : Any
        The values of all such terms of the physics, this one's included.
    regions : iterable of Identifier
        Regions of the integral; all of the physics when empty.
    on_field : bool
        Whether the term multiplies the field; a value that reads a solved field counts too.
    pointwise : bool
        Whether the term is a value times the test function; a term with the gradient of
        the test function is not integrated at the nodes.
    """
    usual = context.dx(regions)
    store = getattr(context, "store", None) or {}
    visible = [*user_states(context), *store.get(SHARED_KEY, ())]
    found = [v for v in visible if v.eliminated and v.exchanges]
    if not found:
        return usual

    def read(values: Any) -> list[UserStateVariable]:
        names = {name for e in _expressions(values) for name in e.variables}
        return [v for v in found if v.name in names]

    where = tuple(regions) or tuple(context.regions())
    chosen = set(where)
    variables = read(reaction)
    if not on_field and not any(e.fields for e in _expressions(term)):
        return usual
    at_nodes = (
        pointwise
        and bool(variables)
        and all(v.nodal is not None and chosen <= set(v.regions) for v in variables)
        and len({v.degree for v in variables}) == 1
        and variables[0].degree >= context.degree
    )
    if at_nodes:
        for variable in read(term):
            variable.at_nodes = True
            variable.nodal_readers.add(str(context.setup.label))
        return variables[0].nodal(where)
    for variable in variables:  # also where only another term of the exchange reads it
        if chosen & set(variable.regions):
            variable.between = True
    return usual


def prepare_user_states(
    model: SimulationModel,
    context: FenicsxContext,
    setup: PhysicsSetup,
    states: Mapping[str, Any] | None = None,
    step: Transient | None = None,
) -> list[UserStateVariable]:
    """Build the user state variables a physics carries and let its forms read them (ADR 0042).

    Each variable starts from its entry in ``states`` (``<label>:<name>``, left
    by an earlier step of the study) or else from its initial value; the
    context's :attr:`FenicsxContext.state_fields` get the predictor in a
    transient step (``step`` given) and the values in a stationary one. The variables to
    eliminate get theirs from
    :func:`~omphys.infrastructure.fenicsx.state_elimination.eliminate_states`.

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
    theta, startup = (None, 0) if step is None else _weights(step)
    storing = step is not None and not setup.quasi_static
    for spec in specs:
        eliminated = storing and spec.coupling is StateCoupling.IMPLICIT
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
            slope=fem.Function(space),
            owned=dofs < space.dofmap.index_map.size_local * space.dofmap.index_map_bs,
            clock=fem.Constant(mesh, default_scalar_type(float(context.time.value))),
            theta=theta if not eliminated and _may_exchange(model, spec) else None,
            startup=startup,
            eliminated=eliminated,
            base=fem.Function(space) if eliminated else None,
            exchanges=eliminated and _may_exchange(model, spec),
            below=BelowNodes(space, cells, pure=si_symbol(spec.unit) in ("", "1"))
            if step is not None and may_dip(spec, degree)
            else None,
        )
        previous = (states or {}).get(state_key(str(setup.label), name))
        if previous is not None:
            function.interpolate(previous)
        else:
            _initial(variable, spec.initial)
        function.x.scatter_forward()
        if eliminated:
            variable.base.x.array[:] = function.x.array
            if spec.origin or variable.exchanges:
                variable.nodal = nodal_measure(context, space, regions)
        context.state_fields[name] = (
            variable.function if step is None else variable.predicted(context.time)
        )
        created.append(variable)
    context.store[STORE_KEY] = created
    return created


def _weights(step: Transient) -> tuple[float, int]:
    """Weight of the new level in a step, and the number of start-up steps before it holds."""
    from omphys.infrastructure.fenicsx.transient import STARTUP_STEPS, THETA

    theta = THETA[step.scheme]
    startup = STARTUP_STEPS if theta != 1 else 0
    if step.adaptive is not None and theta == 1:  # each step is taken as two halves
        theta = HALVES
    return theta, startup


def _may_exchange(model: SimulationModel, spec: StateVariableSpec) -> bool:
    """Whether a field that stores (not quasi-static) may exchange with the variable.

    So it is when the rate reads the value of a solved field (not only its
    gradient) and something of the model reads the variable: a physics with a time
    derivative, a material or a coupling.
    """
    states = {str(s.name) for s in model.state_variables}
    solved = {str(v.name) for p in model.physics for v in p.interface.variables} - states
    if spec.rate is None or not solved & _values_read(spec.rate.root):
        return False
    readers = [p for p in model.physics if not p.quasi_static]
    found = _expressions([readers, model.materials, model.couplings] if readers else [])
    return any(str(spec.name) in e.variables for e in found)


def may_dip(spec: StateVariableSpec, degree: int) -> bool:
    """Whether the variable may be negative between positive nodes, and that be read.

    Not with elements of degree 0 or 1. A maximum is read as the larger of its interpolant and
    of the present value of its expression, and one that a source brings (ADR 0061) only in an
    exchange linear in it, whose balance is followed.
    """
    return degree > 1 and spec.maximum is None and not spec.origin


def read_by(variable: UserStateVariable, labels: Iterable[str]) -> bool:
    """Whether the equations of some physics, by label, may read the variable at any point."""
    model, chosen = variable.context.model, set(labels)
    if variable.spec.origin or variable.between or variable.nodal_readers & chosen:
        return True
    readers = [p for p in model.physics if str(p.label) in chosen]
    found = _expressions([readers, model.materials, model.couplings])
    return any(variable.name in e.variables for e in found)


def read_between(variable: UserStateVariable, labels: Iterable[str] | None = None) -> bool:
    """Whether some expression of the model reads the variable between its nodes.

    The rates of the state variables of its degree on its physics read it at the nodes, and so
    do the sources and the equations of :attr:`UserStateVariable.nodal_readers`. With ``labels``,
    only what the equations of those physics read counts: not the outputs, nor the rates.
    """
    if variable.between:
        return True
    model, spec = variable.context.model, variable.spec
    chosen = None if labels is None else set(labels)
    readers: list[Any] = [
        getattr(model, f.name)
        for f in fields(model)
        if f.name not in ("physics", "state_variables")
        and (chosen is None or f.name in ("materials", "couplings"))
    ]
    for setup in model.physics:
        if chosen is not None and str(setup.label) not in chosen:
            continue
        at_nodes = str(setup.label) in variable.nodal_readers
        skipped = ("interface", "sources", "specification") if at_nodes else ("interface",)
        readers.extend(getattr(setup, f.name) for f in fields(setup) if f.name not in skipped)
    for other in model.state_variables if chosen is None else ():
        if (other.physics, other.degree) != (spec.physics, spec.degree):
            readers.append(other)
    return any(variable.name in e.variables for e in _expressions(readers))


def _values_read(root: Any) -> set[str]:
    """Names of the variables an expression tree reads outside ``grad`` and ``diff``."""
    if isinstance(root, Variable):
        return {root.name}
    if isinstance(root, Table):
        return {root.variable}
    if isinstance(root, Call) and root.function == "grad":
        return set()
    return {name for child in children(root) for name in _values_read(child)}


def _expressions(item: Any) -> list[Expression]:
    """Every expression in a tree of domain objects, sequences and mappings."""
    if isinstance(item, Expression):
        return [item]
    parts: list[Any] = []
    if isinstance(item, Mapping):
        parts = list(item.values())
    elif isinstance(item, (list, tuple)):
        parts = list(item)
    elif is_dataclass(item) and not isinstance(item, type):
        parts = [getattr(item, f.name) for f in fields(item) if f.name != "interface"]
    return [found for part in parts for found in _expressions(part)]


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
    state variables and the global variables (ADR 0043). The maxima (ADR 0068) come
    first: a rate that reads one is then evaluated with its value at the same instant.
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
        variable.bind(u, {**context.fields, **context.global_fields, **others})
    return sorted(variables, key=lambda v: not v.keeps_maximum)


def settle_steady(
    context: FenicsxContext, u: Any, residuals: Sequence[Any]
) -> list[UserStateVariable]:
    """Give the variables that have a steady value theirs, after a stationary solve (ADR 0061).

    Each one whose declaration has :attr:`StateVariableSpec.steady` takes it at its degrees
    of freedom, for the solution ``u``, and the context's notes say so. Return them.

    Parameters
    ----------
    context : FenicsxContext
        The carrier's context.
    u : Any
        The carrier's solution.
    residuals : sequence of UFL forms
        The equations just solved: they may not read such a variable, whose value was not
        yet known.

    Raises
    ------
    SimulationError
        If they do, or a steady value reads another such variable.
    """
    import ufl
    from dolfinx import default_scalar_type, fem
    from ufl.algorithms import extract_coefficients

    settled = [v for v in user_states(context) if v.spec.steady is not None]
    if not settled:
        return []
    names = {v.name for v in settled}
    own = str(context.setup.interface.variables[0].name)
    read = {c for form in residuals for c in extract_coefficients(form)}
    nothing = fem.Constant(context.mesh, default_scalar_type(0.0))
    values = []
    for variable in settled:
        steady = variable.spec.steady
        assert steady is not None
        others = sorted(names & set(steady.fields) - {variable.name})
        if variable.function in read or others:
            what = f"its rate reads {', '.join(others)}" if others else "an equation reads it"
            raise SimulationError(unknown_until_solved(variable.name, what))
        # adding 0*x gives a value folded to a constant a mesh
        value = context.value(steady, {own: u}) + nothing * ufl.SpatialCoordinate(context.mesh)[0]
        points = variable.function.function_space.element.interpolation_points
        values.append(variable.sample(fem.Expression(value, points)))
    for variable, array in zip(settled, values, strict=True):
        variable.function.x.array[variable.dofs] = array
        variable.function.x.scatter_forward()
        context.notes.append(
            f"stationary step: {variable.name} (physics {variable.spec.physics}) is at its "
            f"steady value at every point, {variable.spec.steady}, and exchanges nothing with "
            "the field (ADR 0061)"
        )
    return settled


@dataclass(slots=True)
class ImplicitStates:
    """The implicit coupling of the user state variables of one solve (see the module).

    Parameters
    ----------
    variables : sequence of (UserStateVariable, callable)
        Each variable with ``coupling: implicit`` and a function returning, when
        called, the carrier's current solution (the ``u`` its rate reads).
    """

    variables: Sequence[tuple[UserStateVariable, Callable[[], Any]]]
    solves: int = 0
    """Solves of the field taken with the coupling active (each step's first included)."""
    steps: int = 0
    """Steps (and half-steps) taken with the coupling active."""
    most: int = 0
    """Most solves in one step."""

    def __bool__(self) -> bool:
        """Whether any variable is coupled implicitly."""
        return bool(self.variables)

    def note(self, span: tuple[float, float]) -> str:
        """Return the line the run manifest's notes get: what the coupling cost over ``span``."""
        names = ", ".join(sorted(v.name for v, _ in self.variables))
        mean = self.solves / self.steps if self.steps else 0.0
        return (
            f"implicit coupling of the state variables {names} from {span[0]:g} s to "
            f"{span[1]:g} s: {self.steps} steps, {self.solves} solves of the field "
            f"({mean:.2f} per step, at most {self.most}) (ADR 0042)"
        )

    def solve(self, time: float, first: Callable[[], None], again: Callable[[], None]) -> None:
        """Solve the field at ``time`` (s) and the states together.

        ``first`` solves the field from the start of the step; ``again`` solves it
        once more from the start, with the forms' new estimate of the states (the
        caller restores what ``first`` changed). An instant already recorded (the
        quasi-static first solve) is solved once.

        Raises
        ------
        SimulationError
            If the states do not settle in :data:`COUPLING_ITERATIONS` solves.
        """
        import math

        import numpy as np

        live = [(v, f) for v, f in self.variables if time != v.recorded]
        if not live:
            first()
            return
        for variable, _ in live:
            variable.begin(time)
        comm = live[0][0].function.function_space.mesh.comm
        omega, last = 1.0, None
        first()
        for solves in range(1, COUPLING_ITERATIONS + 1):
            used = [v.used(time) for v, _ in live]
            found = [v.end(time, u()) for v, u in live]
            local = []
            for (variable, _), a, b in zip(live, used, found, strict=True):
                y0 = variable.function.x.array[variable.dofs]
                local.append(float(np.max(np.abs(b - a), initial=0.0)))
                local.append(float(max(np.max(np.abs(b), initial=0.0),
                                       np.max(np.abs(y0), initial=0.0))))  # fmt: skip
            reduced = np.empty(len(local))
            comm.Allreduce(np.array(local), reduced, op=_max())
            scales = [s if s > 0 else 1.0 for s in reduced[1::2]]
            ratio = max(
                change / (v.spec.coupling_tolerance * scale)
                for (v, _), change, scale in zip(live, reduced[0::2], scales, strict=True)
            )
            if ratio <= 1.0:
                self.solves += solves
                self.steps += 1
                self.most = max(self.most, solves)
                return
            if solves == COUPLING_ITERATIONS:
                break
            change = np.concatenate(
                [
                    ((b - a) / scale)[v.owned]
                    for (v, _), a, b, scale in zip(live, used, found, scales, strict=True)
                ]
            )
            if last is not None:
                difference = change - last
                products = np.empty(2)
                comm.Allreduce(
                    np.array([float(last @ difference), float(difference @ difference)]),
                    products,
                    op=_sum(),
                )
                if products[1] > 0:
                    factor = -omega * float(products[0]) / float(products[1])
                    if math.isfinite(factor) and factor != 0.0:
                        omega = min(max(factor, -AITKEN_LIMIT), AITKEN_LIMIT)
            last = change
            for (variable, _), a, b in zip(live, used, found, strict=True):
                variable.aim(time, a + omega * (b - a))
            again()
        names = ", ".join(v.name for v, _ in live)
        msg = (
            f"state variables {names}: the implicit coupling did not converge in "
            f"{COUPLING_ITERATIONS} solves at t = {time:g} s; try a smaller time step or a "
            "larger coupling_tolerance"
        )
        raise SimulationError(msg)


def _max() -> Any:
    from mpi4py import MPI

    return MPI.MAX


def _sum() -> Any:
    from mpi4py import MPI

    return MPI.SUM


def implicit_states(
    pairs: Sequence[tuple[FenicsxContext, Callable[[], Any]]],
) -> ImplicitStates:
    """Collect the user state variables of some contexts whose coupling is iterated.

    Parameters
    ----------
    pairs : sequence of (FenicsxContext, callable)
        Each carrier's context and a function returning its current solution.
    """
    return ImplicitStates(
        [
            (v, field)
            for context, field in pairs
            for v in user_states(context)
            if v.implicit and not v.eliminated
        ]
    )

r"""User state variables solved with their carrier, eliminated at every point (ADR 0042).

With ``coupling: implicit`` on a physics with a time derivative, a state variable
:math:`y` is integrated by the carrier's own θ rule,

.. math::

    y^{n+1} = y^n + \Delta t\,[(1 - \theta) f^n + \theta f(u^{n+1}, y^{n+1})],

so what a field's equation takes out through :math:`f` is what the variable gains, for
any rate constant times step. The rule is solved for :math:`y^{n+1}` *inside* the forms:
they read

.. math::

    y^*(t) = y^n + (t - t_n)\, s(u), \qquad s = \hat s + G^{-1} r, \qquad
    r = (1 - \theta) f^n + \theta f(u, \hat y) - \hat s, \qquad
    G = I - \Delta t\, \theta\, \partial f / \partial y,

with :math:`\hat y = y^n + \Delta t\, \hat s` a frozen estimate and :math:`u` the unknown
of Newton's method, all at the quadrature point. This is one Newton iteration of the
rule from :math:`\hat y`:

- a rate affine in the state variables is solved exactly from :math:`\hat y = y^n`, and
  the forms need nothing else;
- for any other, :math:`\hat y` is solved at the variable's degrees of freedom before every
  residual evaluation (:meth:`StateElimination.settle`), so at the quadrature points the
  error is the square of the interpolation's.

Either way the derivative of :math:`y^*` with :math:`\hat y` frozen is that of the implicit
function, so Newton's method has its exact tangent and no iteration between field
and variable is left. Variables that read each other are one small system, whose
matrix :math:`G` is factorised symbolically.

**Stored values.** :math:`y^{n+1}` is kept at the degrees of freedom of the variable, by
interpolation of the same expression. The terms of the field that exchange with it are
integrated at those nodes where that is possible
(:func:`~omphys.infrastructure.fenicsx.user_state.reaction_measure`; ADR 0061, item 6): they
then read the stored values and the exchange is conserved to the solver's tolerance. Where it
is not, the forms read the variable between its nodes, and unless :math:`f` is linear in the
field and the variable has the field's degree the exchange is conserved to the
interpolation's error only, whose integral is followed and warned about like the explicit
coupling's (:meth:`UserStateVariable.finish`).

**Levels.** The march calls :meth:`StateElimination.begin` before and
:meth:`StateElimination.finish` after each solve, half-steps and rejected attempts
included; the solve starts from the recorded values, or from those of the last
solve if it starts where that one ended. :meth:`UserStateVariable.advance` only takes
the values of the accepted one. The forms keep the level of the last solve until the
next, so its residual, and the flows taken from it, stay those of the step.

**Maxima** (``maximum``, ADR 0068). A variable that keeps the highest value of an
expression :math:`g` has nothing to solve: in a transient step the forms read
:math:`y^*(t) = \max(y^n, g(u, t))`, on the same stand-ins, on any carrier. Between the
nodes where :math:`y^n` is kept, the larger of its interpolation and of :math:`g` is read.

ufl, dolfinx and numpy are imported inside the functions.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx.clocks import clock, settled
from omphys.infrastructure.fenicsx.components import components_over
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.expressions import UflScope, to_ufl
from omphys.infrastructure.fenicsx.user_state import (
    NEWTON_ITERATIONS,
    NEWTON_TOLERANCE,
    UserStateVariable,
    user_states,
)


class _PointSystem:
    """The eliminated variables of one mesh, solved together at every point."""

    def __init__(
        self,
        carriers: Sequence[tuple[FenicsxContext, Sequence[UserStateVariable]]],
        neighbours: Sequence[FenicsxContext],
        fields: Mapping[str, Any],
        maxima: Callable[[Any, Any], Mapping[str, Any]],
    ) -> None:
        """Write the end values as UFL expressions of ``fields`` (stand-ins of the solved ones).

        ``maxima(mesh, time)`` gives the variables that keep a maximum, as the rates read them.
        """
        import ufl
        from dolfinx import default_scalar_type, fem
        from ufl.algorithms import expand_derivatives, extract_coefficients
        from ufl.constantvalue import Zero

        self.variables = [v for _, variables in carriers for v in variables]
        self.mesh = self.variables[0].context.mesh

        def constant(value: float) -> Any:
            return fem.Constant(self.mesh, default_scalar_type(value))

        start = float(self.variables[0].context.time.value)
        self.last = clock(self.mesh, start)
        """Time of the start of the solve, :math:`t_n`, in s."""
        for variable in self.variables:
            variable.anchor = self.last
        self.clock = clock(self.mesh, start)
        """Time the rates are evaluated at, in s."""
        self.step = constant(1.0)
        """Length of the solve, in s."""
        self.weight = constant(1.0)
        """Weight θ of its end."""
        spaces = [v.function.function_space for v in self.variables]
        self.old = [fem.Function(space) for space in spaces]
        """Rates at the start of the solve (read when θ < 1)."""
        self.guess = [fem.Function(space) for space in spaces]
        r"""The frozen estimates :math:`\hat y`."""
        guesses = [ufl.variable(g) for g in self.guess]
        values = {v.name: g for v, g in zip(self.variables, guesses, strict=True)}
        self.rates: list[Any] = []
        for context, variables in carriers:
            solved = components_over(context.fields, fields, context.coordinates)
            seen = {**context.fields, **solved, **context.global_fields}
            for neighbour in neighbours:  # those the forms read by a predictor
                for other in user_states(neighbour):
                    if not other.eliminated:
                        seen[other.name] = other.predicted(self.clock)
            seen.update(maxima(self.mesh, self.clock))
            seen.update(values)
            scope = UflScope(context.coordinates, self.clock, seen)
            for variable in variables:
                try:
                    rate = ufl.as_ufl(to_ufl(variable.spec.definition[1], scope))
                except SimulationError as error:
                    msg = f"state variable {variable.name}: rate: {error}"
                    raise SimulationError(msg, error.location) from error
                self.rates.append(_inside(variable, rate))
        # G and the residual of the rule, both divided by the step
        size = len(self.variables)
        derivatives = [
            [expand_derivatives(ufl.diff(rate, y)) for y in guesses] for rate in self.rates
        ]
        self.affine = not any(
            g in extract_coefficients(d) for row in derivatives for d in row for g in self.guess
        )
        """Whether every rate is affine in the variables (then the estimates stay at the start)."""
        matrix: list[list[Any]] = [
            [
                (1.0 if i == j else None)
                if isinstance(d, Zero)
                else (1.0 if i == j else 0.0) - self.step * self.weight * d
                for j, d in enumerate(row)
            ]
            for i, row in enumerate(derivatives)
        ]
        slopes = [
            0.0 if self.affine else (g - v.base) / self.step
            for g, v in zip(self.guess, self.variables, strict=True)
        ]
        rows = [
            (1.0 - self.weight) * old + self.weight * rate - slope
            for old, rate, slope in zip(self.old, self.rates, slopes, strict=True)
        ]
        solution = _solve_symbolic(matrix, rows)
        self.slopes = [slopes[i] + solution[i] for i in range(size)]
        self.kept = [fem.Function(space) for space in spaces]
        """The values stored at the end of a solve, to be compared with what the forms read."""
        self._rates: list[Any] = []
        self._ends: list[Any] = []
        self._read: list[Any] = []
        self._defects: list[Any] = []

    def _defect_forms(self, index: int) -> Any:
        """Forms of :meth:`_defect`, with the measure the equations took for the variable.

        Written at the first solve, when all the equations are.
        """
        if self._defects[index] is None:
            v, kept = self.variables[index], self.kept[index]
            at_nodes = v.at_nodes and not v.between
            dx = v.nodal(v.regions) if at_nodes else v.context.dx(v.regions)
            lost = (kept - self._read[index]) * dx
            self._defects[index] = (v.context.form(lost), v.context.form(kept * dx))
        return self._defects[index]

    def value(self, index: int, time: Any) -> Any:
        """UFL of variable ``index`` at the forms' time ``time`` (see the module)."""
        return self.variables[index].base + (time - self.last) * self.slopes[index]

    def compile(self, replace: Any) -> None:
        """Compile the rates and end values, for the solved fields' own functions."""
        import ufl
        from dolfinx import default_scalar_type, fem
        from ufl.algorithms import expand_derivatives

        # A value folded to a constant has no mesh: adding 0*x gives it one.
        zero = fem.Constant(self.mesh, default_scalar_type(0.0))
        nothing = zero * ufl.SpatialCoordinate(self.mesh)[0]

        def compiled(value: Any, variable: UserStateVariable) -> Any:
            points = variable.function.function_space.element.interpolation_points
            return fem.Expression(settled(expand_derivatives(replace(value) + nothing)), points)

        pairs = list(zip(self.variables, self.rates, self.slopes, strict=True))
        self._rates = [compiled(rate, v) for v, rate, _ in pairs]
        self._ends = [compiled(v.base + self.step * slope, v) for v, _, slope in pairs]
        self._read = [replace(v.base + self.step * slope) for v, _, slope in pairs]
        self._defects = [None] * len(pairs)

    def _evaluate(self, pieces: Sequence[Any]) -> list[Any]:
        return [v.sample(piece) for v, piece in zip(self.variables, pieces, strict=True)]

    def begin(self, new: float, dt: float, theta: float) -> None:
        """Set the level a solve to ``new`` (s) starts from, the fields holding its values."""
        old = new - dt
        for variable, guess in zip(self.variables, self.guess, strict=True):
            variable.rebase(old, dt)
            guess.x.array[:] = variable.base.x.array
        self.last.value = old
        if theta != 1.0:  # the rates at the start, as the forms' old level reads them
            self.clock.value = old
            for variable, function, values in zip(
                self.variables, self.old, self._evaluate(self._rates), strict=True
            ):
                function.x.array[variable.dofs] = values
        self.clock.value = new
        self.step.value = new - old
        self.weight.value = theta

    def settle(self) -> bool:
        """Solve the rule at the degrees of freedom for the fields' present values (collective).

        Return whether it converged on every process; the estimates are then its solution.
        """
        import numpy as np
        from mpi4py import MPI

        for fresh in (False, True):  # again from the start of the step if the last one is lost
            for variable, guess in zip(self.variables, self.guess, strict=True):
                if fresh:
                    guess.x.array[:] = variable.base.x.array
            for _ in range(1 if self.affine else NEWTON_ITERATIONS):
                found = self._evaluate(self._ends)
                done = True
                for variable, guess, values in zip(self.variables, self.guess, found, strict=True):
                    before = guess.x.array[variable.dofs]
                    size = np.maximum(np.abs(values), np.abs(variable.base.x.array[variable.dofs]))
                    floor = 1e-2 * float(np.max(size, initial=0.0))
                    limit = NEWTON_TOLERANCE * np.maximum(size, floor)
                    done = done and bool(np.all(np.abs(values - before) <= limit))
                    guess.x.array[variable.dofs] = values
                if self.mesh.comm.allreduce(done or self.affine, op=MPI.LAND):
                    return True
        return False

    def finish(self, new: float) -> None:
        """Keep the values at the end of a solve, ``new`` (s), at the degrees of freedom."""
        if self.affine:
            values = self._evaluate(self._ends)
        else:
            if not self.settle():
                names = ", ".join(v.name for v in self.variables)
                msg = (
                    f"state variables {names}: the implicit coupling did not converge at a "
                    f"point in {NEWTON_ITERATIONS} Newton iterations at t = {new:g} s; try a "
                    "smaller time step"
                )
                raise SimulationError(msg)
            values = [
                g.x.array[v.dofs].copy() for v, g in zip(self.variables, self.guess, strict=True)
            ]
        for index, (variable, array) in enumerate(zip(self.variables, values, strict=True)):
            defect, size = self._defect(index, array)
            variable.ended = (new, array, variable.base_defect + defect)
            variable.largest = max(variable.largest, size)

    def _defect(self, index: int, values: Any) -> tuple[float, float]:
        """Integrals of what is stored minus what the forms read in a solve, and of the first."""
        import numpy as np
        from dolfinx import fem
        from mpi4py import MPI

        if not self.variables[index].exchanges:
            return 0.0, 0.0
        self.kept[index].x.array[self.variables[index].dofs] = values
        local = np.array([fem.assemble_scalar(form) for form in self._defect_forms(index)])
        found = np.empty_like(local)
        self.mesh.comm.Allreduce(local, found, op=MPI.SUM)
        return float(found[0]), abs(float(found[1]))


class StateElimination:
    """The state variables of one solve that are eliminated inside its forms (see the module).

    Built by :func:`eliminate_states` on stand-ins of the solved fields, before the
    forms; :meth:`bind` gives it the fields once they exist.

    Parameters
    ----------
    carriers : sequence of (FenicsxContext, sequence of UserStateVariable)
        Each carrier's context with its eliminated variables.
    stand_ins : mapping of str to Any
        By name, a function that stands for each field solved here.
    contexts : sequence of FenicsxContext
        Every physics solved here: the rates also read their other state variables.
    maxima : sequence of (FenicsxContext, sequence of UserStateVariable)
        Each carrier's context with its variables that keep a maximum (ADR 0068).
    """

    def __init__(
        self,
        carriers: Sequence[tuple[FenicsxContext, Sequence[UserStateVariable]]],
        stand_ins: Mapping[str, Any],
        contexts: Sequence[FenicsxContext] = (),
        maxima: Sequence[tuple[FenicsxContext, Sequence[UserStateVariable]]] = (),
    ) -> None:
        """Write the variables' values into the contexts' :attr:`FenicsxContext.state_fields`."""
        self.carriers = list(carriers)
        self.maxima = list(maxima)
        self.contexts = list(contexts) or [c for c, _ in (*self.carriers, *self.maxima)]
        self.stand_ins = dict(stand_ins)
        self.mapping: dict[Any, Any] = {}
        """Each stand-in's field, filled by :meth:`bind`."""
        self.systems: list[_PointSystem] = []
        meshes: list[Any] = []
        for context, _ in self.carriers:
            if not any(context.mesh is mesh for mesh in meshes):
                meshes.append(context.mesh)
        for mesh in meshes:
            here = [(c, v) for c, v in self.carriers if c.mesh is mesh]
            self.systems.append(
                _PointSystem(
                    here, [c for c in contexts if c.mesh is mesh], self.stand_ins, self._highest
                )
            )
        self.values: dict[str, Any] = {}
        """UFL of each variable at the forms' time, on the stand-ins."""
        for system in self.systems:
            for index, variable in enumerate(system.variables):
                self.values[variable.name] = system.value(index, variable.context.time)
        for context, variables in self.maxima:
            for variable in variables:
                self.values[variable.name] = self._maximum(context, variable, context.time)
        self.show(on_stand_ins=True)

    def _maximum(self, context: FenicsxContext, variable: UserStateVariable, time: Any) -> Any:
        """UFL of a maximum at ``time``: the stored one or that of the stand-ins, the larger."""
        import ufl

        key, expression = variable.spec.definition
        solved = components_over(context.fields, self.stand_ins, context.coordinates)
        seen = {**context.fields, **solved, **context.global_fields}
        try:
            value = to_ufl(expression, UflScope(context.coordinates, time, seen))
        except SimulationError as error:
            msg = f"state variable {variable.name}: {key}: {error}"
            raise SimulationError(msg, error.location) from error
        return _inside(variable, ufl.max_value(variable.function, value))

    def _highest(self, mesh: Any, time: Any) -> dict[str, Any]:
        """UFL at ``time`` of every maximum kept on ``mesh``, by name."""
        return {
            variable.name: self._maximum(context, variable, time)
            for context, variables in self.maxima
            if context.mesh is mesh
            for variable in variables
        }

    @property
    def solves(self) -> bool:
        """Whether some variable is solved at every point, not only maxima."""
        return bool(self.systems)

    @property
    def affine(self) -> bool:
        """Whether the forms need no estimate of the variables (:meth:`settle` does nothing)."""
        return all(system.affine for system in self.systems)

    def show(self, *, on_stand_ins: bool) -> None:
        """Let the contexts read the variables as functions of the stand-ins, or of the fields.

        The storage form needs the stand-ins until its old level is written: a capacity that
        reads the variable takes its new value at both levels.
        """
        for context, variables in (*self.carriers, *self.maxima):
            for v in variables:
                value = self.values[v.name]
                context.state_fields[v.name] = value if on_stand_ins else self.replace(value)

    def show_stored(self) -> None:
        """Let every context read the stored values from now on: the forms are written.

        What is evaluated after a step (region integrals, fluxes) then reads the values of the
        instant, also when a time window's steps are written later (ADR 0053).
        """
        for context in self.contexts:
            for _, variables in (*self.carriers, *self.maxima):
                for variable in variables:
                    if variable.name in context.state_fields:
                        context.state_fields[variable.name] = variable.function

    def bind(self, fields: Mapping[str, Any]) -> None:
        """Give the solved fields by name: what each stand-in stands for.

        ``fields`` may have others, which no rate reads (the pressure of a flow).
        """
        self.mapping = {function: fields[name] for name, function in self.stand_ins.items()}
        for system in self.systems:
            system.compile(self.replace)
        self.show(on_stand_ins=False)

    def replace(self, form: Any) -> Any:
        """Return a form or expression with the fields in place of their stand-ins."""
        import ufl

        return ufl.replace(form, self.mapping) if self.reads(form) else form

    def reads(self, form: Any) -> bool:
        """Whether a form or expression reads a stand-in or, bound, the end of a variable.

        Bound, a form that reads a maximum reads its stored values and the field.
        """
        from ufl.algorithms import extract_coefficients

        if form is None or isinstance(form, (int, float)):
            return False
        found = extract_coefficients(form)
        bases = [v.base for system in self.systems for v in system.variables]
        bases += [v.function for _, variables in self.maxima for v in variables]
        return any(c in found for c in (*self.stand_ins.values(), *bases))

    def begin(self, new: float, dt: float, theta: float) -> None:
        """Start a solve to ``new`` (s) of length ``dt`` (s), the fields holding its start."""
        for system in self.systems:
            system.begin(new, dt, theta)

    def settle(self, _: Any = None) -> None:
        """Update the estimates for the fields' present values, before a residual evaluation.

        A point that does not converge at an iterate of Newton's method is left to the
        next one; :meth:`finish` raises if it stays so.
        """
        for system in self.systems:
            if not system.affine:
                system.settle()

    def finish(self, new: float) -> None:
        """Keep the variables' values at the end of a solve, ``new`` (s).

        Raises
        ------
        SimulationError
            If the rule is not solved at some point.
        """
        for system in self.systems:
            system.finish(new)

    def notes(self, span: tuple[float, float]) -> list[str]:
        """Lines for the run manifest: the variables, and those whose ``scheme`` is not used."""
        variables = [v for system in self.systems for v in system.variables]
        if not variables:
            return []
        names = ", ".join(sorted(v.name for v in variables))
        found = [
            f"implicit coupling of the state variables {names} from {span[0]:g} s to "
            f"{span[1]:g} s: solved with the field at every point by the time scheme of the "
            "step (ADR 0042)"
        ]
        found.extend(
            f"state variable {v.name}: scheme: {v.spec.scheme.value} is not used; with "
            "coupling: implicit on a physics with a time derivative the variable takes the "
            "time scheme of the step (ADR 0042)"
            for v in variables
            if v.spec.scheme is not None
        )
        return found


def eliminate_states(
    contexts: Sequence[FenicsxContext], fields: Callable[[], Mapping[str, Any]]
) -> StateElimination | None:
    """Eliminate the variables of some contexts that ask for it; ``None`` if none does.

    With them, in a transient step, those that keep a maximum (ADR 0068).

    Called after :func:`~omphys.infrastructure.fenicsx.user_state.prepare_user_states` and
    once the contexts know the other fields they read, before the forms.

    Parameters
    ----------
    contexts : sequence of FenicsxContext
        The contexts of the physics solved together.
    fields : callable
        Returns a stand-in for the field of every one of them, by name (see
        :func:`stand_in`): not a function used elsewhere in the forms. Called if needed.
    """
    carriers = [(c, [v for v in user_states(c) if v.eliminated]) for c in contexts]
    carriers = [(c, variables) for c, variables in carriers if variables]
    maxima = [
        (c, [v for v in user_states(c) if v.keeps_maximum])
        for c in contexts
        if isinstance(c.step, Transient)
    ]
    maxima = [(c, variables) for c, variables in maxima if variables]
    if not carriers and not maxima:
        return None
    return StateElimination(carriers, fields(), contexts, maxima)


def stand_in(mesh: Any, vector: bool) -> Any:
    """Return a function standing for a solved field until its space exists.

    Continuous P1, not a cell-wise constant: UFL simplifies the gradient of a cell-wise
    constant to zero when the form is written, so an expression reading the gradient would
    lose it before the stand-in is replaced (ADR 0026, PR 7).
    """
    from dolfinx import fem

    if vector:
        return fem.Function(fem.functionspace(mesh, ("Lagrange", 1, (mesh.geometry.dim,))))
    return fem.Function(fem.functionspace(mesh, ("Lagrange", 1)))


def _inside(variable: UserStateVariable, rate: Any) -> Any:
    """Return ``rate`` on the variable's regions and zero elsewhere."""
    import ufl
    from dolfinx import fem

    context = variable.context
    if set(map(str, variable.regions)) >= set(map(str, context.regions())):
        return rate
    indicator = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
    indicator.x.array[variable.cells] = 1.0
    indicator.x.scatter_forward()
    return ufl.conditional(ufl.gt(indicator, 0.5), rate, 0.0)


def _solve_symbolic(matrix: Sequence[Sequence[Any]], rows: Sequence[Any]) -> list[Any]:
    """Solve a small system of UFL scalars by elimination; ``None`` is a structural zero.

    Without pivoting: the matrix is the identity minus the step times the rates' derivatives,
    so a pivot vanishes only for a growth rate of the order of the inverse of the step, which
    the step does not resolve.
    """
    size = len(rows)
    a = [list(row) for row in matrix]
    b = list(rows)
    for k in range(size):
        for i in range(k + 1, size):
            if a[i][k] is None:
                continue
            factor = a[i][k] / a[k][k]
            for j in range(k + 1, size):
                if a[k][j] is not None:
                    a[i][j] = (0.0 if a[i][j] is None else a[i][j]) - factor * a[k][j]
            b[i] = b[i] - factor * b[k]
    x: list[Any] = [None] * size
    for i in reversed(range(size)):
        value = b[i]
        for j in range(i + 1, size):
            if a[i][j] is not None:
                value = value - a[i][j] * x[j]
        x[i] = value / a[i][i]
    return x

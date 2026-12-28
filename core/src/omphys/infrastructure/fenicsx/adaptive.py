r"""Adaptive mesh refinement of physics with one field each (ADR 0062, ADR 0071).

Solve, estimate, mark, refine, until the target is reached or a limit stops it.

**Estimator.** Hierarchical (Bank and Smith 1993; Ainsworth and Oden 2000,
chapter 5): the residual of the discrete solution is tested with functions one
degree higher than the field. For each edge, face and cell :math:`S` of the
mesh, with :math:`W_S` the functions of degree :math:`p + 1` whose nodes are
inside it, the local problem

.. math::

    J(e_S, w) = -R(u_h; w) \quad \forall w \in W_S

gives :math:`\eta_S^2 = J(e_S, e_S)`, shared equally by the cells around
:math:`S`. :math:`R` is the residual the physics gives the backend and
:math:`J` its derivative, so every source, boundary condition and coefficient
of the weak form is in the estimate and no physics has to describe its flux.
It is an estimate, not a bound: the true error may be larger, by about a third
in the 3D cases measured.

A vector field has all its components in each local problem, without those that are
prescribed there (a roller). A physics on part of the regions (ADR 0025) is estimated on
the sub-mesh of its regions; the refined mesh is always the whole one.

**Several physics.** Their energies have different units, so the shares of each physics are
divided by the squared energy norm of its own solution before they are summed to mark the
cells, and each physics has to reach the target. The estimate of a physics takes the fields it
reads as exact: what it inherits from their errors is not in it.

**Transient steps** (ADR 0071). One mesh serves the whole step, which is solved again from its
start on each mesh; the shares of the cells are summed over the time (:class:`TimeEstimate`).

**Several study steps.** One mesh serves them all, and every round solves all of them again. Each
physics has an error in each step, over the energy norm of its solution there, and they are
marked with and held to the target as those of several physics are.

**Tags.** A child cell takes the region of its parent, and a facet that lies on
a facet of the parent takes its boundary or interface. The measures of every
region, boundary and interface are compared with those of the first mesh.

**Curved sides.** The nodes that a refinement puts on the chord of a curved side are moved
onto it (:mod:`~omphys.infrastructure.fenicsx.curved_sides`). The measures then change, so
they are compared across each refinement, before the nodes move.

dolfinx, ufl and numpy are imported inside the functions (infrastructure rule).
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable, Iterable
from contextlib import nullcontext
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import MeshedGeometry, SimulationError, SolveResult
from omphys.domain.geometry import AdaptiveRefinement
from omphys.domain.model import TIME_ERROR_NOTE, SimulationModel
from omphys.domain.physics import BoundaryConditionKind, PhysicsSetup
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import progress as events
from omphys.infrastructure.fenicsx.curved_sides import curve_cells, follow_sides, largest_gap
from omphys.infrastructure.fenicsx.optimized import optimize_refined

MEASURE_TOLERANCE = 1e-9
"""Largest relative change of the measure of a region or boundary over the refinements."""

ROUND_OFF = 1e-12
"""Error of a scalar field, over its largest value, that is only round-off: a uniform field."""

TIE_TOLERANCE = 1e-9
"""Cells whose indicators are this close (relative) to the last one marked are marked too."""


@dataclass(frozen=True, slots=True)
class ErrorEstimate:
    r"""The estimated error of a solution, in the energy norm.

    Parameters
    ----------
    energy : float
        Estimated error :math:`(\sum_S \eta_S^2)^{1/2}`, in the square root of
        the unit of the energy of the weak form.
    relative : float
        The same over the energy norm of the solution (minus its mean, for a scalar).
    cells : numpy.ndarray
        Share of the squared error of each cell of the whole mesh this process owns;
        zero outside the regions of the physics.
    unknowns : int
        Unknowns of the solution (all processes).
    label : str
        The physics.
    step : (str, int), optional
        The study and the number of its step, from 1.
    """

    energy: float
    relative: float
    cells: Any
    unknowns: int
    label: str
    step: tuple[str, int] = ("", 1)

    def weighted(self) -> Any:
        """Shares of the cells without their unit, to be summed with those of other physics."""
        if self.relative == 0.0:
            return 0.0 * self.cells
        if self.relative == math.inf:  # no solution to compare with: all of it is error
            return self.cells / self.energy**2
        return self.cells * (self.relative / self.energy) ** 2


class Estimator:
    """Receives, from the backend, what the errors of a round are estimated from."""

    def __init__(self) -> None:
        self._found: list[tuple[tuple[str, int], ErrorEstimate | TimeEstimate]] = []
        self._step = ("", 1)
        self._due: list[tuple[tuple[str, int], str]] = []

    def begin_step(self, study: str, number: int, labels: Iterable[str]) -> None:
        """Say which step the next estimates are of, and the physics solved there.

        ``number`` counts from 1.
        """
        self._step = (study, number)
        self._due.extend((self._step, label) for label in labels)

    def __call__(
        self, context: Any, forms: Any, residual: Any, setup: PhysicsSetup, uh: Any
    ) -> None:
        """Estimate the error of a stationary solution (:func:`estimate_error`)."""
        self._found.append((self._step, estimate_error(context, forms, residual, setup, uh)))

    def over_time(
        self,
        context: Any,
        forms: Any,
        spatial: Any,
        content: Any,
        setup: PhysicsSetup,
        uh: Any,
        start: float,
    ) -> TimeEstimate:
        """Begin the estimate of a transient step at ``start`` (s).

        ``spatial`` is the residual without the time derivative, and ``content`` what the
        derivative is taken of, both at ``uh``; ``None`` for a quasi-static physics.
        """
        estimate = TimeEstimate(_Estimator(context, forms, spatial, setup, uh), content, start)
        self._found.append((self._step, estimate))
        return estimate

    def take(self) -> list[ErrorEstimate]:
        """Return the estimates of the round, one per physics and step, and forget them.

        Raises
        ------
        SimulationError
            If a physics solved in a step gave none: its error would pass for zero.
        """
        found = [
            replace(e.result() if isinstance(e, TimeEstimate) else e, step=step)
            for step, e in self._found
        ]
        given = {(e.step, e.label) for e in found}
        for (study, number), label in self._due:
            if ((study, number), label) not in given:
                msg = (
                    f"mesh.adaptive: physics {label} gave no error estimate in step {number} of "
                    f"study {study}"
                )
                raise SimulationError(msg, ("mesh", "adaptive"))
        self._found.clear()
        self._due.clear()
        return found


def solve_adaptively(
    solve: Callable[[SimulationModel, MeshedGeometry, Path, Estimator], SolveResult],
    model: SimulationModel,
    mesh: MeshedGeometry,
    output_dir: Path,
    settings: AdaptiveRefinement,
) -> SolveResult:
    """Solve ``model`` on a sequence of refined meshes; return the result on the last one.

    Parameters
    ----------
    solve : callable
        Solves the model on a mesh, writes its files (those of the round before
        are replaced) and calls the estimator it is given.
    model, mesh, output_dir
        As in :meth:`~omphys.application.ports.simulation.SolverBackend.solve`.
    settings : AdaptiveRefinement
        The target, the limits and the fraction to mark.

    Returns
    -------
    SolveResult
        Of the last round, with its mesh in ``mesh`` and the rounds under
        ``info["adaptive"]``.

    Raises
    ------
    SimulationError
        For a mesh file of second-order cells, or what :func:`estimate_error` refuses.
    """
    if mesh.handle.mesh.geometry.cmaps[0].degree > 1:
        msg = (
            "mesh.adaptive refines first-order cells only, and this mesh file has second-order "
            "ones"
        )
        raise SimulationError(msg, ("mesh", "adaptive"))
    first = _measures(mesh)
    rounds: list[dict[str, Any]] = []
    kinds = {isinstance(step, Transient) for study in model.studies for step in study.steps}
    transient = True in kinds
    moved = left = held = improved = 0
    gap = 0.0
    curved = mesh.shape is not None and model.mesh.geometric_order > 1

    estimator = Estimator()
    comm = mesh.handle.mesh.comm
    with nullcontext() if mesh.shape is None else mesh.shape.projector(comm) as projector:
        while True:
            started = time.perf_counter()
            solved = mesh  # the refined mesh stays straight
            if curved:
                solved, held = curve_cells(mesh, projector)
            result = solve(model, solved, output_dir, estimator)
            estimates = estimator.take()
            relative = max(e.relative for e in estimates)
            rounds.append(
                {"cells": mesh.cells, "vertices": mesh.vertices, **_round_entry(estimates)}
            )
            stopped = ""
            if relative <= settings.target_energy_error:
                stopped = "target_energy_error"
            elif len(rounds) > settings.max_rounds:
                stopped = "max_rounds"
            else:
                shares = (
                    estimates[0].cells
                    if len(estimates) == 1
                    else sum(e.weighted() for e in estimates)
                )
                marked = mark_cells(shares, settings.marking, comm)
                finer = refine_mesh(mesh, marked)
                if finer.cells > settings.max_cells:
                    stopped = "max_cells"
                elif finer.shape is not None:
                    _check_measures(_measures(mesh), _measures(finer))
                    count, left = follow_sides(finer, projector)
                    moved += count
                if not stopped and model.mesh.optimize:
                    better = optimize_refined(finer, settings.max_cells)
                    if better is not None:
                        _check_measures(_measures(finer), _measures(better))
                        finer, improved = better, improved + 1
            rounds[-1]["elapsed_s"] = round(time.perf_counter() - started, 3)
            if stopped:
                break
            mesh = finer
            events.emit("mesh_end", cells=mesh.cells, vertices=mesh.vertices)
        if mesh.shape is not None:
            gap = largest_gap(solved, projector)
    if len(rounds) > 1:
        if mesh.shape is None:
            _check_measures(first, _measures(mesh))
        mesh = replace(mesh, quality=refined_quality(mesh))
    info = dict(result.info)
    info["adaptive"] = {
        "estimator": "hierarchical",
        "norm": (
            "energy"
            if not transient
            else "energy, integrated over time"
            if False not in kinds
            else "energy, integrated over time in the transient steps"
        ),
        **({"time_error": "not estimated"} if transient else {}),
        "target_energy_error": settings.target_energy_error,
        "target_reached": stopped == "target_energy_error",
        "stopped_by": stopped,
        "marking": settings.marking,
        "rounds": rounds,
        **({"optimized_meshes": improved} if model.mesh.optimize else {}),
    }
    if stopped != "target_energy_error":
        limit = getattr(settings, stopped)
        warning = (
            f"mesh.adaptive did not reach its target: it stopped at {stopped} ({limit}) with an "
            "estimated relative error in the energy norm of "
            f"{rounds[-1]['estimated_relative_energy_error']:.3g}"
            f"{_worst(estimates)}, and the target is {settings.target_energy_error:g}"
        )
        if rounds[-1]["estimated_relative_energy_error"] == math.inf:
            warning += (
                ". The solution has no positive energy to compare with: it is uniform on this "
                "mesh, or its source grows with it, as near a thermal runaway, where the "
                "estimate may be far below the error"
            )
        info["adaptive"]["warning"] = warning
        events.emit("warning", message=warning)
    if transient:
        info["notes"] = [*info.get("notes", []), f"mesh.adaptive: {TIME_ERROR_NOTE}"]
    if several := _reads_coarser(model):
        info["notes"] = [*info.get("notes", []), *several]
    if mesh.shape is not None:
        info["adaptive"]["curved_sides"] = {
            "nodes_moved": moved,
            "nodes_left": left,
            "largest_gap_m": gap,
            **({"cells_held_back": held} if curved else {}),
        }
        note = (
            "mesh.adaptive: the nodes added on the curved sides of the geometry were moved onto "
            f"them, {'and' if curved else 'but'} the cells are "
            f"{'curved' if curved else 'straight'}, and up to {gap:.3g} m away between the nodes; "
            "the estimated error does not include that difference"
        )
        if not curved and any(p.discretization.degree > 1 for p in model.physics):
            note += (
                ", which may be the larger part with elements of degree 2 or more: "
                "mesh.geometric_order: 2 gives cells that follow the sides"
            )
        if held:
            note += (
                f". {held} cell(s) would fold over if they followed their side all the way, and "
                "stop before it"
            )
        if left:
            note += (
                f". {left} node(s) stay off their side, where moving them would fold or flatten a "
                "cell: a smaller mesh.max_size, or mesh.refinements there, avoids it"
            )
        info["notes"] = [*info.get("notes", []), note]
    return replace(result, info=info, mesh=mesh)


def _round_entry(estimates: list[ErrorEstimate]) -> dict[str, Any]:
    """Unknowns and errors of a round; per step, and per physics, when there are several.

    The energies of several physics cannot be summed, nor those of a stationary and of a
    transient step, so only the largest relative error is given for the round. The unknowns are
    those of the step with most of them.
    """
    steps = list(dict.fromkeys(e.step for e in estimates))
    if len(steps) == 1:
        return _step_entry(estimates)
    each = [_step_entry([e for e in estimates if e.step == step]) for step in steps]
    return {
        "unknowns": max(entry["unknowns"] for entry in each),
        "estimated_relative_energy_error": max(e.relative for e in estimates),
        "steps": [
            {"study": study, "step": number, **entry}
            for (study, number), entry in zip(steps, each, strict=True)
        ],
    }


def _step_entry(estimates: list[ErrorEstimate]) -> dict[str, Any]:
    """Unknowns and errors of one step of a round."""
    each = [
        {
            "unknowns": e.unknowns,
            "estimated_energy_error": e.energy,
            "estimated_relative_energy_error": e.relative,
        }
        for e in estimates
    ]
    if len(each) == 1:
        return each[0]
    return {
        "unknowns": sum(e.unknowns for e in estimates),
        "estimated_relative_energy_error": max(e.relative for e in estimates),
        "physics": {e.label: entry for e, entry in zip(estimates, each, strict=True)},
    }


def _reads_coarser(model: SimulationModel) -> list[str]:
    """Note the physics whose elements are of a higher degree than those of what they read.

    What a physics inherits is of a higher order than the error of the physics it reads, but
    not than its own when its elements are richer.
    """
    degree = {p.label: p.discretization.degree for p in model.physics}
    read = dict.fromkeys(
        (need.physics, solver)
        for need in model.field_needs()
        for solver in model.solvers_of(need.field)
        if solver != need.physics
    )
    return [
        f"mesh.adaptive: the estimated error of physics {label} does not include what it inherits "
        f"from physics {other}, which may be the larger part: its elements are of degree "
        f"{degree[label]}, and those of {other} of degree {degree[other]}"
        for label, other in read
        if degree[label] > degree[other]
    ]


def _worst(estimates: list[ErrorEstimate]) -> str:
    """Name the physics, and the step, with the largest relative error, if there are several."""
    worst = max(estimates, key=lambda e: e.relative)
    study, number = worst.step
    names = [f"physics {worst.label}"] if len({e.label for e in estimates}) > 1 else []
    if len({e.step for e in estimates}) > 1:
        names.append(f"step {number} of study {study}")
    return f" ({', '.join(names)})" if names else ""


# ------------------------------------------------------------------------------------ estimate


def estimate_error(
    context: Any, forms: Any, residual: Any, setup: PhysicsSetup, uh: Any
) -> ErrorEstimate:
    """Estimate the error of ``uh`` from the residual of its weak form (see the module).

    Parameters
    ----------
    context : FenicsxContext
        The context the forms were built on.
    forms : LinearForms
        The forms and the essential conditions.
    residual : ufl.Form
        The residual, linear in the test function, at the solution ``uh``.
    setup : PhysicsSetup
        The physics, for the boundaries where the field is prescribed.
    uh : dolfinx.fem.Function
        The solution.

    Raises
    ------
    SimulationError
        If the field is not one scalar or vector of Lagrange elements, a value is
        prescribed away from the boundaries of the physics' conditions, or the
        linearised equation is not positive on some edge, face or cell (the
        energy norm does not exist).
    """
    estimator = _Estimator(context, forms, residual, setup, uh)
    return estimator.summary(*estimator.measure(residual))


class _Estimator:
    """The local problems of one physics on one mesh, compiled once.

    ``spatial`` is the residual without time derivatives: its derivative gives the matrix of
    the local problems and the energy norm. The residual measured may have a time derivative.
    """

    def __init__(
        self, context: Any, forms: Any, spatial: Any, setup: PhysicsSetup, uh: Any
    ) -> None:
        import ufl
        from dolfinx import fem

        space = forms.space
        element = space.ufl_element()
        self.shape = shape = element.reference_value_shape
        if forms.primary is not None or len(shape) > 1:
            msg = "mesh.adaptive needs a physics that solves one scalar or vector field"
            raise SimulationError(msg, ("mesh", "adaptive"))
        if element.family_name != "P" or element.discontinuous:
            msg = "mesh.adaptive needs continuous Lagrange elements"
            raise SimulationError(msg, ("mesh", "adaptive"))
        self.context, self.space, self.uh = context, space, uh
        self.label = str(setup.label)
        mesh = context.mesh
        self.richer = fem.functionspace(mesh, ("Lagrange", element.degree + 1, shape))
        self.test = ufl.TestFunction(self.richer)
        expand = ufl.algorithms.expand_derivatives
        lifted = self._lifted(spatial)
        tangent = self._compiled(
            expand(ufl.derivative(lifted, uh, ufl.TrialFunction(self.richer)))
        )
        fixed = _prescribed(context, forms, setup, self.richer)
        self.problems = _LocalProblems(self.richer, tangent, fixed)
        self.deviation = fem.Function(space)
        (own_test,) = spatial.arguments()
        self.norm = self._compiled(
            ufl.replace(
                expand(ufl.derivative(expand(spatial), uh, self.deviation)),
                {own_test: self.deviation},
            )
        )
        volume = ufl.Measure("dx", domain=mesh)
        self.integrals = (
            () if shape else tuple(fem.form(f * volume) for f in (uh, fem.Constant(mesh, 1.0)))
        )
        self.load: tuple[Any, Any] | None = None  # the last residual, and its compiled form
        self.read: list[Any] = []  # what they were assembled with, and what was found
        self.found: tuple[Any, float, float] | None = None

    def _lifted(self, residual: Any) -> Any:
        """Return ``residual`` tested with the richer functions."""
        import ufl

        expand = ufl.algorithms.expand_derivatives
        (own_test,) = residual.arguments()
        return _raised(expand(ufl.replace(expand(residual), {own_test: self.test})))

    def _compiled(self, form: Any) -> Any:
        from dolfinx import fem

        return fem.form(form, entity_maps=self.context.entity_maps)

    def _total(self, form: Any) -> float:
        from dolfinx import fem
        from mpi4py import MPI

        comm = self.context.mesh.comm
        return float(comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))

    def measure(self, residual: Any, noise: float = 0.0) -> tuple[Any, float, float]:
        """Return the cells' shares, the squared error and the squared norm of ``uh`` as it is.

        An error that is only round-off is zero; ``noise`` is what the time derivative adds to
        the squared error of a field of size 1 (:meth:`content`).
        """
        import numpy as np
        from mpi4py import MPI

        comm = self.context.mesh.comm
        if self.load is None or self.load[0] is not residual:
            self.load = (residual, self._compiled(self._lifted(residual)))
            self.found = None
        read = _data_of(self.load[1])
        same = self.found is not None and all(map(np.array_equal, self.read, read))
        if comm.allreduce(same, op=MPI.LAND) and self.found is not None:
            return self.found  # a quasi-static field whose data did not change
        self.read = read
        loads = _assembled_vector(self.load[1], self.richer)
        shares, squared, trace = self.problems.solve(loads)
        self.deviation.x.array[:] = self.uh.x.array
        if self.integrals:  # the zero of a scale is arbitrary; u_r of an axisymmetric solid is not
            integral, size = map(self._total, self.integrals)
            self.deviation.x.array[:] -= integral / size
        largest = comm.allreduce(float(np.abs(self.uh.x.array).max(initial=0.0)), op=MPI.MAX)
        if not self.shape and squared <= (ROUND_OFF * largest) ** 2 * (trace + noise):
            shares, squared = 0.0 * shares, 0.0
        self.found = shares, squared, self._total(self.norm)
        return self.found

    def content(self, content: Any) -> float:
        """Return the squared error if ``content`` were the residual, over that of ``uh`` = 1."""
        import numpy as np
        from mpi4py import MPI

        loads = _assembled_vector(self._compiled(self._lifted(content)), self.richer)
        _, squared, _ = self.problems.solve(loads)
        comm = self.context.mesh.comm
        largest = comm.allreduce(float(np.abs(self.uh.x.array).max(initial=0.0)), op=MPI.MAX)
        return squared / largest**2 if largest else 0.0

    def summary(self, shares: Any, squared: float, norm_squared: float) -> ErrorEstimate:
        """Return the estimate of what :meth:`measure` gave, or of a sum of it."""
        energy = math.sqrt(squared)
        if energy == 0.0:
            relative = 0.0
        elif norm_squared > 0.0:
            relative = energy / math.sqrt(norm_squared)
        else:
            relative = math.inf
        dofmap = self.space.dofmap
        unknowns = dofmap.index_map.size_global * dofmap.index_map_bs
        shares = _on_whole_mesh(shares, self.context)
        return ErrorEstimate(energy, relative, shares, unknowns, self.label)


class TimeEstimate:
    r"""The error of the mesh in a transient step, integrated over the time.

    After every accepted step, the residual of that step is measured with the local problems
    of the equation without its time derivative:

    .. math::

        \eta^2 = \sum_n \Delta t_n \sum_S J(e_S^n, e_S^n), \qquad
        J(e_S^n, w) = -R^n(u_h; w)

    with :math:`R^n` the whole residual of the step, :math:`(u^n - u^{n-1})/\Delta t` in it, and
    :math:`J` the derivative of the rest. The mass over the step is left out of :math:`J`: with
    it, the norm of the solution would grow as the step gets short, and the relative error
    would vanish without a better mesh. The error of the time steps is not estimated.

    The difference of two nearly equal fields over a short step is mostly round-off, which
    grows as the step gets shorter: ``content``, what the derivative is taken of, says how large
    it can be. A quasi-static physics has none: its residual is that of a stationary problem at
    every instant, the start of the span included, and the trapezoidal rule sums them. A state
    that only exists at the start (the first pair of electrodes of ADR 0069) is then in the sum.
    """

    def __init__(self, estimator: _Estimator, content: Any, start: float) -> None:
        self.estimator = estimator
        self.content = content
        self.noise: float | None = None  # of a step of 1 s; that of a step goes with 1/dt^2
        self.last = start
        self.before: tuple[Any, float, float] | None = None  # quasi-static: at ``last``
        self.shares: Any = 0.0
        self.squared = 0.0
        self.norm_squared = 0.0

    def add(self, at: float, residual: Any, dt: float | None) -> None:
        """Add the step just accepted, which ends at ``at`` (s).

        ``dt`` is the length of its last solve (s), ``None`` for a quasi-static physics, whose
        solution at the start of the span counts. That of the others is given, not solved.
        """
        length = at - self.last  # not that of the last solve, which may be half a step
        if self.content is None:
            now = self.estimator.measure(residual)
            if self.before is not None and length > 0.0:
                for shares, squared, norm_squared in (self.before, now):
                    self._sum(length / 2, shares, squared, norm_squared)
            self.before, self.last = now, at
            return
        if length <= 0.0:
            return
        if self.noise is None:
            self.noise = self.estimator.content(self.content)
        noise = self.noise / dt**2 if self.noise and dt is not None else 0.0
        self._sum(length, *self.estimator.measure(residual, noise))
        self.last = at

    def _sum(self, length: float, shares: Any, squared: float, norm_squared: float) -> None:
        """Add what :meth:`_Estimator.measure` gave, over ``length`` (s)."""
        self.shares = self.shares + length * shares
        self.squared += length * squared
        self.norm_squared += length * norm_squared

    def result(self) -> ErrorEstimate:
        """Return the estimate over the steps added."""
        return self.estimator.summary(self.shares, self.squared, self.norm_squared)


def _data_of(form: Any) -> list[Any]:
    """Return what a compiled form depends on, other than the mesh, as it is now."""
    from dolfinx import fem

    packed = fem.pack_coefficients(form)
    coefficients = packed.values() if isinstance(packed, dict) else [packed]
    return [fem.pack_constants(form), *coefficients]


def _on_whole_mesh(shares: Any, context: Any) -> Any:
    """Give the shares of the cells of a sub-mesh (ADR 0025) to their parent cells."""
    import numpy as np

    view = context.view
    if view is None:
        return shares
    topology = view.parent.handle.mesh.topology
    whole = np.zeros(topology.index_map(topology.dim).size_local)
    whole[view.parent_cells[: len(shares)]] = shares  # a cell keeps its owner in the sub-mesh
    return whole


def _raised(form: Any) -> Any:
    """Raise by two the quadrature degree a form asks for: its two arguments gained one each."""
    import ufl

    integrals = []
    for integral in form.integrals():
        metadata = dict(integral.metadata())
        if isinstance(metadata.get("quadrature_degree"), int):
            metadata["quadrature_degree"] += 2
        integrals.append(integral.reconstruct(metadata=metadata))
    return ufl.Form(integrals)


def _assembled_vector(form: Any, space: Any) -> Any:
    """Assemble a compiled linear form: the values of the owned degrees of freedom."""
    from dolfinx import fem, la

    vector = fem.assemble_vector(form)
    vector.scatter_reverse(la.InsertMode.add)
    return vector.array[: space.dofmap.index_map.size_local * space.dofmap.index_map_bs].copy()


def _prescribed(context: Any, forms: Any, setup: PhysicsSetup, richer: Any) -> Any:
    """Flag the owned degrees of freedom of ``richer`` where the field is prescribed.

    They lie on the boundaries of the physics' Dirichlet conditions; for a vector field
    ``forms.held`` says which components. The essential conditions of ``forms`` must be
    there too: one that is elsewhere would leave the reaction that holds it in the
    residual, as if it were an error.
    """
    import numpy as np
    from dolfinx import la
    from mpi4py import MPI

    mesh = context.mesh
    size = forms.space.dofmap.index_map_bs
    held_on = forms.held
    if not forms.space.ufl_element().reference_value_shape:
        held_on = [
            (condition.boundaries, (0,))
            for condition in setup.boundary_conditions
            if setup.interface.boundary_condition_type(condition.type).kind
            is BoundaryConditionKind.DIRICHLET
        ]

    def flags(space: Any) -> Any:
        flagged = np.zeros((space.dofmap.index_map.size_local, size), dtype=bool)
        for boundaries, components in held_on:
            nodes = context.boundary_dofs(space, boundaries)
            nodes = nodes[nodes < len(flagged)]
            flagged[np.ix_(nodes, components)] = True
        return flagged.ravel()

    on_boundaries = flags(forms.space)
    held = la.vector(forms.space.dofmap.index_map, size)
    for condition in forms.bcs:
        dofs, _ = condition.dof_indices()
        held.array[dofs] = 1.0
    held_owned = held.array[: len(on_boundaries)] > 0
    if mesh.comm.allreduce(bool(np.any(held_owned & ~on_boundaries)), op=MPI.LOR):
        msg = (
            f"physics {setup.label}: mesh.adaptive does not support a value prescribed away from "
            "the boundaries of its conditions"
        )
        raise SimulationError(msg, ("mesh", "adaptive"))
    return flags(richer)


class _LocalProblems:
    """The problem of each edge, face and cell of one mesh.

    A transient step solves them once per time step, so what depends only on the mesh is
    prepared once, and the matrices are inverted again only when they change.
    """

    def __init__(self, space: Any, tangent: Any, fixed: Any) -> None:
        import numpy as np
        from dolfinx import la

        self.space, self.tangent = space, tangent
        index_map = space.dofmap.index_map
        owned, components = index_map.size_local, space.dofmap.index_map_bs
        layout, cells = space.dofmap.dof_layout, space.dofmap.list
        tdim = space.mesh.topology.dim
        counts = {2: (3, 1), 3: (6, 4, 1)}[tdim]  # edges, faces and cells of a cell
        inside = [
            np.asarray(layout.entity_dofs(d, k), dtype=np.int32)
            for d, number in enumerate(counts, start=1)
            for k in range(number)
        ]
        inside = [dofs for dofs in inside if dofs.size]
        self.groups = []  # of one size: the nodes, the unknowns, and which are prescribed
        for size in sorted({dofs.size for dofs in inside}):
            blocks = np.concatenate([cells[:, dofs] for dofs in inside if dofs.size == size])
            blocks = np.unique(np.sort(blocks, axis=1), axis=0)
            blocks = blocks[np.all(blocks < owned, axis=1)]
            unknowns = (blocks[:, :, None] * components + np.arange(components)).reshape(
                len(blocks), -1
            )
            some = ~fixed[unknowns].all(axis=1)
            blocks, unknowns = blocks[some], unknowns[some]
            if len(blocks):
                self.groups.append((blocks, unknowns, fixed[unknowns]))

        owned_cells = space.mesh.topology.index_map(tdim).size_local
        self.mine = cells[:owned_cells][:, np.concatenate(inside)]
        around = la.vector(index_map)
        np.add.at(around.array, self.mine.ravel(), 1.0)
        around.scatter_reverse(la.InsertMode.add)
        around.scatter_forward()
        self.around = around.array[self.mine]  # cells that share each node
        self.errors = la.vector(index_map)
        self.places: list[tuple[Any, Any]] = []  # of each group's matrices in the global one
        self.read: list[Any] | None = None  # what the matrices were assembled with
        self.trace = 0.0
        self.positive = True
        self.solved: list[tuple[Any, Any]] = []  # symmetric part and inverse, by group

    def solve(self, loads: Any) -> tuple[Any, float, float]:
        """Return the cells' shares, the total and the trace of the matrix."""
        import numpy as np
        from dolfinx.fem import petsc
        from mpi4py import MPI

        comm = self.space.mesh.comm
        read = _data_of(self.tangent)
        same = self.read is not None and all(map(np.array_equal, self.read, read))
        if not comm.allreduce(same, op=MPI.LAND):
            matrix = petsc.assemble_matrix(self.tangent)
            matrix.assemble()
            offsets, columns, values = matrix.getValuesCSR()
            matrix.destroy()
            if self.read is None:
                self._find(offsets, columns)
            self.read = read
            self._invert(values)
        trace = comm.allreduce(self.trace, op=MPI.SUM)
        if not comm.allreduce(self.positive, op=MPI.LAND):
            msg = (
                "mesh.adaptive measures the error in the energy norm, and the linearised equation "
                "is not positive on some cells, so it has none"
            )
            raise SimulationError(msg, ("mesh", "adaptive"))
        errors = self.errors
        errors.array[:] = 0.0
        for (blocks, unknowns, held), (symmetric, inverse) in zip(
            self.groups, self.solved, strict=True
        ):
            load = np.where(held, 0.0, loads[unknowns])
            correction = np.einsum("nij,nj->ni", inverse, load)
            squared = np.einsum("ni,nij,nj->n", correction, symmetric, correction)
            errors.array[blocks] = squared[:, None] / blocks.shape[1]
        owned = self.space.dofmap.index_map.size_local
        total = comm.allreduce(float(errors.array[:owned].sum()), op=MPI.SUM)
        errors.scatter_forward()
        return (errors.array[self.mine] / self.around).sum(axis=1), total, trace

    def _find(self, offsets: Any, columns: Any) -> None:
        """Find the entries of the matrix of each problem; the pattern is always the same."""
        import numpy as np

        dofmap = self.space.dofmap
        components = dofmap.index_map_bs
        start = dofmap.index_map.local_range[0] * components
        width = dofmap.index_map.size_global * components
        count = dofmap.index_map.size_local * components
        rows = np.repeat(np.arange(count, dtype=np.int64), np.diff(offsets))
        self.diagonal = rows + start == columns
        keys = rows * width + columns
        order = np.argsort(keys, kind="stable")
        keys = keys[order]
        for _, unknowns, _ in self.groups:
            wanted = unknowns[:, :, None].astype(np.int64) * width + (unknowns[:, None, :] + start)
            places = np.minimum(np.searchsorted(keys, wanted), len(keys) - 1)
            self.places.append((order[places], keys[places] == wanted))

    def _invert(self, values: Any) -> None:
        import numpy as np

        self.trace = float(values[self.diagonal].sum())
        self.positive = True
        self.solved = []
        for (_, _, held), (places, present) in zip(self.groups, self.places, strict=True):
            local = np.where(present, values[places], 0.0)
            if held.any():  # some components only: each gives the equation e = 0, of a like size
                local[held[:, :, None] | held[:, None, :]] = 0.0
                scale = np.abs(local).max(axis=(1, 2))
                entry, place = np.nonzero(held)
                local[entry, place, place] = np.where(scale > 0, scale, 1.0)[entry]
            symmetric = 0.5 * (local + local.transpose(0, 2, 1))
            if np.linalg.eigvalsh(symmetric).min() <= 0.0:
                self.positive = False
                return
            self.solved.append((symmetric, np.linalg.inv(local)))


# --------------------------------------------------------------------------- mark and refine


def mark_cells(shares: Any, fraction: float, comm: Any) -> Any:
    """Mark the fewest cells that hold ``fraction`` of the squared error (Dörfler 1996).

    Cells tied with the last one are marked too, so a symmetric problem keeps
    a symmetric mesh and the choice does not depend on the order of the cells.
    Returns the marked cells this process owns.
    """
    import numpy as np

    everyone = np.sort(np.concatenate(comm.allgather(shares)))[::-1]
    reached = np.cumsum(everyone)
    last = min(int(np.searchsorted(reached, fraction * reached[-1])), len(everyone) - 1)
    return np.flatnonzero(shares >= everyone[last] * (1 - TIE_TOLERANCE)).astype(np.int32)


def refine_mesh(meshed: MeshedGeometry, marked: Any) -> MeshedGeometry:
    """Split the marked cells, and those around them that the closure needs.

    ``dolfinx.mesh.refine`` bisects edges (Plaza and Carey 2000): the marked
    cells' edges, then the longest edge of every face with a split edge, so
    that no node hangs. Cells stay on the process of their parent.
    """
    import numpy as np
    from dolfinx import mesh as dmesh

    data = meshed.handle
    coarse = data.mesh
    topology = coarse.topology
    tdim = topology.dim
    topology.create_entities(1)
    topology.create_connectivity(tdim, 1)
    topology.create_connectivity(tdim, tdim - 1)
    topology.create_connectivity(tdim - 1, tdim)
    edges = dmesh.compute_incident_entities(topology, marked, tdim, 1)
    fine, parents, parent_facets = dmesh.refine(
        coarse, edges, option=dmesh.RefinementOption.parent_cell_and_facet
    )
    shape = meshed.shape
    regions, facets, *sides = _inherited(
        data,
        fine,
        np.asarray(parents),
        np.asarray(parent_facets, dtype=np.int64),
        [data.facet_tags, *([] if shape is None else [shape.sides])],
    )
    handle = data._replace(
        mesh=fine, cell_tags=regions, facet_tags=facets, ridge_tags=None, peak_tags=None
    )
    return replace(
        meshed,
        handle=handle,
        shape=None if shape is None else shape.refined(*sides),
        cells=fine.topology.index_map(tdim).size_global,
        vertices=fine.topology.index_map(0).size_global,
    )


def _inherited(
    data: Any, fine: Any, parents: Any, parent_facets: Any, facet_tags: list[Any]
) -> list[Any]:
    """Cell tags of a refined mesh and each of its facet tags, from those of its parent mesh.

    ``parents`` and ``parent_facets`` list the children as this process made
    them; the refined mesh numbers its cells anew, and
    ``original_cell_index`` gives the place of each in that list.
    (``dolfinx.mesh.transfer_meshtag`` refuses a mesh with ghost cells.)
    """
    import numpy as np
    from dolfinx import la
    from dolfinx import mesh as dmesh
    from mpi4py import MPI

    old, new = data.mesh.topology, fine.topology
    tdim = new.dim
    new.create_entities(tdim - 1)
    new.create_connectivity(tdim, tdim - 1)
    new.create_connectivity(tdim - 1, tdim)
    cell_map, facet_map = new.index_map(tdim), new.index_map(tdim - 1)
    owned = cell_map.size_local
    before = fine.comm.scan(len(parents), op=MPI.SUM) - len(parents)
    order = np.asarray(new.original_cell_index[:owned]) - before
    if fine.comm.allreduce(
        bool(np.any((order < 0) | (order >= len(parents)))), op=MPI.LOR
    ):  # pragma: no cover - the partition of the parent mesh is kept
        msg = "mesh.adaptive: a refined cell is not on the process of its parent"
        raise SimulationError(msg, ("mesh", "adaptive"))
    parents = parents[order]
    parent_facets = parent_facets.reshape(-1, tdim + 1)[order]

    def by_entity(tags: Any, dim: int) -> Any:
        entities = old.index_map(dim)
        values = np.zeros(entities.size_local + entities.num_ghosts, dtype=np.int32)
        values[tags.indices] = tags.values
        return values

    def tagged(values: Any, dim: int) -> Any:
        found = np.flatnonzero(values).astype(np.int32)
        return dmesh.meshtags(fine, dim, found, values[found].astype(np.int32))

    region = la.vector(cell_map, dtype=np.int32)
    region.array[:owned] = by_entity(data.cell_tags, tdim)[parents]
    region.scatter_forward()

    sides = tdim + 1
    old_facets = old.connectivity(tdim, tdim - 1).array.reshape(-1, sides)[parents]
    new_facets = new.connectivity(tdim, tdim - 1).array.reshape(-1, sides)[:owned]
    kept = parent_facets >= 0
    places = np.take_along_axis(old_facets, np.maximum(parent_facets, 0), 1)

    def on_facets(tags: Any) -> Any:
        if tags is None:  # a model that names no boundary and no interface
            return None
        inherited = np.where(kept, by_entity(tags, tdim - 1)[places], 0)
        values, times = (la.vector(facet_map, dtype=np.int32) for _ in range(2))
        np.maximum.at(values.array, new_facets.ravel(), inherited.ravel())
        times.array[:] = values.array > 0
        for vector in (values, times):  # a facet between two processes gets it from one or both
            vector.scatter_reverse(la.InsertMode.add)
            vector.scatter_forward()
        return tagged(values.array // np.maximum(times.array, 1), tdim - 1)

    return [tagged(region.array, tdim), *map(on_facets, facet_tags)]


# ------------------------------------------------------------------------- measures and quality


def _measures(meshed: MeshedGeometry) -> dict[str, float]:
    """Volume of each region and area of each boundary and interface (length in 2D, SI)."""
    import numpy as np
    from dolfinx.mesh import entities_to_geometry
    from mpi4py import MPI

    data = meshed.handle
    topology = data.mesh.topology
    tdim = topology.dim
    found: dict[str, float] = {}
    for tags, names, dim in (
        (data.cell_tags, meshed.region_tags, tdim),
        (data.facet_tags, {**meshed.boundary_tags, **meshed.interface_tags}, tdim - 1),
    ):
        for name, tag in names.items():
            entities = tags.find(int(tag))
            entities = entities[entities < topology.index_map(dim).size_local]
            size = 0.0
            if entities.size:
                corners = data.mesh.geometry.x[entities_to_geometry(data.mesh, dim, entities)]
                sides = corners[:, 1:] - corners[:, :1]
                gram = np.einsum("nik,njk->nij", sides, sides)
                size = float(np.sqrt(np.linalg.det(gram)).sum()) / (1, 1, 2, 6)[dim]
            found[name] = data.mesh.comm.allreduce(size, op=MPI.SUM)
    return found


def _check_measures(first: dict[str, float], last: dict[str, float]) -> None:
    """Refuse a refined mesh in which a region or a boundary changed size."""
    changed = [
        name for name, size in first.items() if abs(last[name] - size) > MEASURE_TOLERANCE * size
    ]
    if changed:
        msg = (
            "mesh.adaptive: the refined mesh does not keep the size of "
            f"{', '.join(changed)}; please report this as a bug"
        )
        raise SimulationError(msg, ("mesh", "adaptive"))


def refined_quality(meshed: MeshedGeometry) -> dict[str, Any]:
    """Quality report of the refined cells, with the measures of the first mesh (RF-04)."""
    import numpy as np

    from omphys.infrastructure.gmsh.quality import quality_report

    data = meshed.handle
    mesh = data.mesh
    owned = mesh.topology.index_map(mesh.topology.dim).size_local
    corners = mesh.geometry.x[mesh.geometry.dofmaps[0][:owned]]
    tags = np.zeros(owned, dtype=np.int64)
    mine = data.cell_tags.indices < owned
    tags[data.cell_tags.indices[mine]] = data.cell_tags.values[mine]
    gathered = mesh.comm.allgather(
        (
            *simplex_quality(corners),
            tags,
            corners.mean(axis=1),
            mesh.topology.original_cell_index[:owned],
        )
    )
    sicn, gamma, tags, centroids, numbers = (
        np.concatenate(parts) for parts in zip(*gathered, strict=True)
    )
    names = list(meshed.region_tags)
    owner = np.searchsorted(sorted(meshed.region_tags.values()), tags)
    by_tag = sorted(names, key=lambda name: meshed.region_tags[name])
    return quality_report(sicn, gamma, owner, by_tag, numbers, lambda i: centroids[i].tolist())


def simplex_quality(corners: Any) -> tuple[Any, Any]:
    """SICN and gamma, as Gmsh defines them, of triangles or tetrahedra ``(n, dim + 1, 3)``.

    The cells of a refined mesh are never inverted, so SICN is not signed.
    """
    import numpy as np

    pairs = [(i, j) for i in range(corners.shape[1]) for j in range(i)]
    squares = np.stack([((corners[:, i] - corners[:, j]) ** 2).sum(1) for i, j in pairs], axis=1)
    sides = corners[:, 1:] - corners[:, :1]
    if corners.shape[1] == 3:
        area = 0.5 * np.linalg.norm(np.cross(sides[:, 0], sides[:, 1]), axis=1)
        lengths = np.sqrt(squares)
        sicn = 4 * np.sqrt(3) * area / squares.sum(1)
        gamma = 16 * area**2 / (lengths.sum(1) * lengths.prod(1))
        return sicn, gamma
    volume = np.abs(np.linalg.det(sides)) / 6
    ideal = np.array([[1, 0, 0], [0.5, np.sqrt(3) / 2, 0], [0.5, np.sqrt(3) / 6, np.sqrt(2 / 3)]])
    jacobian = np.linalg.solve(ideal, sides)
    norms = [np.linalg.norm(m, axis=(1, 2)) for m in (jacobian, np.linalg.inv(jacobian))]
    faces = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))
    surface = sum(
        0.5
        * np.linalg.norm(
            np.cross(corners[:, b] - corners[:, a], corners[:, c] - corners[:, a]), axis=1
        )
        for a, b, c in faces
    )
    centre = np.linalg.solve(sides, 0.5 * (sides**2).sum(2)[:, :, None])[:, :, 0]
    gamma = 3 * (3 * volume / surface) / np.linalg.norm(centre, axis=1)
    return 3 / (norms[0] * norms[1]), gamma

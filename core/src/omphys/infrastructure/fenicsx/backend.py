"""``SolverBackend`` adapter for FEniCSx: assemble each physics' forms, solve and write XDMF."""

from __future__ import annotations

import time
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import (
    BoundaryQuantity,
    FieldSummary,
    MeshedGeometry,
    SimulationError,
    SolveResult,
)
from omphys.domain.expressions import Expression
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Quantity
from omphys.domain.study import LinearSolver, SolverSettings, Stationary, Step, Transient
from omphys.infrastructure.engine import engine_missing, single_threaded
from omphys.infrastructure.fenicsx.context import (
    BoundaryIntegrand,
    FenicsxContext,
    FenicsxFormulation,
    LinearForms,
)
from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options
from omphys.infrastructure.fenicsx.transient import integrate

FORMULATION_ENTRY_POINT_GROUP = "omphys.fenicsx"
"""Entry-point group where modules publish their FEniCSx formulations, by physics name."""


def load_formulation(
    physics: str, group: str = FORMULATION_ENTRY_POINT_GROUP
) -> FenicsxFormulation:
    """Load the FEniCSx formulation of a physics.

    Raises
    ------
    SimulationError
        If no installed module provides it.
    """
    matches = [ep for ep in entry_points(group=group) if ep.name == physics]
    if not matches:
        msg = f"no FEniCSx formulation is installed for physics {physics!r}"
        raise SimulationError(msg)
    formulation: FenicsxFormulation = matches[0].load()
    return formulation


def petsc_options(settings: SolverSettings) -> dict[str, Any]:
    """PETSc options for a linear solve."""
    if settings.linear_solver is LinearSolver.DIRECT:
        return {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    return {
        "ksp_type": "cg",
        "pc_type": "gamg",
        "ksp_rtol": settings.relative_tolerance,
        "ksp_atol": settings.absolute_tolerance,
    }


class FenicsxSolverBackend:
    """Solve the steps of a model with FEniCSx and write one XDMF file per physics and step.

    Physics are solved one after the other (no coupling yet). Within a study,
    each step starts from the fields of the previous steps; a transient step
    whose physics has not been solved yet starts from its initial condition.
    A formulation with nonlinear terms is solved with Newton's method (PETSc
    SNES). Coupling comes in phase 2.

    XDMF holds only fields of the mesh's geometry degree (P1 on a linear
    mesh). A field of another degree, such as P2, is interpolated into that
    space before it is written: the file keeps its values at the mesh nodes
    and loses the higher-order part between them. The field summaries
    (minimum and maximum) come from the solution itself, not from the file.

    A formulation with ``boundary_quantities`` gets them integrated over each
    named boundary of the model after the solve (at the final time of a
    transient step) and summed over the MPI processes.
    """

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        """Solve every study of the model.

        Raises
        ------
        SimulationError
            If a feature is not supported yet, or PETSc fails.
        """
        _refuse_varying_values(model)
        if model.geometry.space is Space.AXISYMMETRIC:
            for setup in model.physics:
                formulation = load_formulation(str(setup.interface.name))
                if not getattr(formulation, "supports_axisymmetric", False):
                    msg = (
                        f"physics {setup.label}: its FEniCSx formulation does not support "
                        "2d_axisymmetric models; model the part in 3d"
                    )
                    raise SimulationError(msg)
        try:
            import dolfinx
            from mpi4py import MPI
            from petsc4py import PETSc
        except ImportError as error:
            raise engine_missing(error) from error

        comm = MPI.COMM_WORLD
        output_dir.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []
        fields: list[FieldSummary] = []
        boundary: list[BoundaryQuantity] = []
        unknowns = 0
        time_steps = 0
        newton_iterations = 0
        started = time.perf_counter()
        for study in model.studies:
            states: dict[str, Any] = {}
            numbered = len(study.steps) > 1
            now = 0.0  # t of a stationary step: end of the previous step (ADR 0015, answer 6)
            for number, step in enumerate(study.steps, start=1):
                for setup in model.physics:
                    if step.physics and setup.label not in step.physics:
                        continue
                    where = f"{study.name}_step{number}" if numbered else str(study.name)
                    stem = f"{where}_{setup.label}"
                    with single_threaded():
                        path, summary, dofs, iterations, quantities = self._solve_one(
                            model, mesh, setup, step, output_dir, stem, states, now
                        )
                    boundary.extend(
                        BoundaryQuantity(
                            str(study.name), number, summary.physics, name, b, unit, value, at
                        )
                        for name, b, unit, value, at in quantities
                    )
                    newton_iterations += iterations
                    files.extend((path, path.with_suffix(".h5")))
                    fields.append(summary)
                    unknowns += dofs
                    if isinstance(step, Transient):
                        time_steps += step.span.number_of_steps
                if isinstance(step, Transient):
                    now = step.span.end.si_value
        info: dict[str, Any] = {
            "engine": "fenicsx",
            "dolfinx": dolfinx.__version__,
            "petsc": ".".join(str(v) for v in PETSc.Sys.getVersion()),
            "processes": comm.size,
            "unknowns": unknowns,
            "solve_s": round(time.perf_counter() - started, 3),
        }
        if time_steps:
            info["time_steps"] = time_steps
        if newton_iterations:
            info["newton_iterations"] = newton_iterations
        return SolveResult(tuple(files), tuple(fields), info, tuple(boundary))

    def _solve_one(
        self,
        model: SimulationModel,
        mesh: MeshedGeometry,
        setup: PhysicsSetup,
        step: Step,
        output_dir: Path,
        stem: str,
        states: dict[str, Any],
        now: float = 0.0,
    ) -> tuple[Path, FieldSummary, int, int, list[_Integral]]:
        """Solve one physics in one step.

        ``now`` (s) is the time of a stationary step; a transient step starts
        at the start of its span. Returns the file, the field summary, the
        unknowns, the Newton iterations and the boundary quantities (name,
        boundary, unit, value, time).
        """
        import ufl
        from dolfinx import fem
        from dolfinx.io import XDMFFile
        from mpi4py import MPI

        formulation = load_formulation(str(setup.interface.name))
        context = FenicsxContext(model, mesh, setup, step)
        context.time.value = step.span.start.si_value if isinstance(step, Transient) else now
        forms = formulation.stationary(context, setup)
        unknown = fem.Function(forms.space, name=forms.field_name)
        terms = formulation.nonlinear(context, setup, unknown)
        _refuse_time_in_bilinear_form(context, forms)
        label = str(setup.label)
        options = petsc_options(step.solver)
        prefix = f"omphys_{stem}_"
        previous = states.get(label)
        comm = context.mesh.comm
        path = output_dir / f"{stem}.xdmf"
        output = _output_function(forms.space, forms.field_name)
        instant: float | None = None
        iterations = 0
        with XDMFFile(comm, str(path), "w") as xdmf:
            xdmf.write_mesh(context.mesh)
            try:
                if isinstance(step, Stationary) and terms is None:
                    uh = _solve_linear(forms, options, prefix)
                elif isinstance(step, Stationary) and terms is not None:
                    uh = unknown
                    _set_start(uh, setup, previous, terms.guess)
                    residual = ufl.action(forms.a, uh) - forms.L + terms.form
                    newton = NewtonSolver(
                        residual, uh, forms.bcs, newton_options(step.solver, options), prefix
                    )
                    iterations = newton.solve()
                elif isinstance(step, Transient):
                    uh = fem.Function(forms.space, name=forms.field_name)
                    _set_start(uh, setup, previous, None)
                    mass = formulation.mass(context, setup, forms.space)

                    def write(at: float, state: Any) -> None:
                        _write_field(xdmf, state, output, at)

                    iterations = integrate(
                        context, forms, mass, uh, step, options, prefix, write, terms, unknown
                    )
                    instant = step.span.end.si_value
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}") from error
            if instant is None:
                _write_field(xdmf, uh, output)
        states[label] = uh
        local = uh.x.array[: uh.function_space.dofmap.index_map.size_local]
        low = comm.allreduce(float(local.min()), op=MPI.MIN)
        high = comm.allreduce(float(local.max()), op=MPI.MAX)
        variable = setup.interface.variable(forms.field_name)
        index_map = uh.function_space.dofmap.index_map
        dofs = index_map.size_global * uh.function_space.dofmap.index_map_bs
        summary = FieldSummary(label, forms.field_name, variable.si_unit, low, high, instant)
        report = getattr(formulation, "boundary_quantities", None)
        integrands: list[BoundaryIntegrand] = [] if report is None else report(context, setup, uh)
        quantities = [
            (item.name, name, item.unit, value, instant)
            for item in integrands
            for name, value in integrate_over_boundaries(context, item.integrand)
        ]
        return path, summary, dofs, iterations, quantities


_Integral = tuple[str, str, str, float, float | None]
"""A boundary quantity before it is labelled: name, boundary, unit, value and time."""


def integrate_over_boundaries(context: FenicsxContext, integrand: Any) -> list[tuple[str, float]]:
    """Integrate ``integrand`` over each named boundary of the model, summed over the processes.

    Uses :meth:`FenicsxContext.ds`, so axisymmetric models carry the weight
    ``2 pi r``. Each exterior facet belongs to one process, so the local
    integrals add up to the global one.

    Returns
    -------
    list of (str, float)
        Boundary name and value, in the order of the model's boundaries.
    """
    from dolfinx import fem
    from mpi4py import MPI

    comm = context.mesh.comm
    values = []
    for name in context.model.geometry.boundary_names:
        if str(name) not in context.meshed.boundary_tags:  # pragma: no cover - mesher ensures it
            continue
        local = fem.assemble_scalar(fem.form(integrand * context.ds([name])))
        values.append((str(name), float(comm.allreduce(float(local), op=MPI.SUM))))
    return values


def _refuse_varying_values(model: SimulationModel) -> None:
    """Refuse varying essential (Dirichlet) data and initial values (ADR 0015, phase 3).

    Natural conditions and sources may be expressions and tables; the values
    of essential conditions and initial values must still be constant.

    Raises
    ------
    SimulationError
        Naming the first such value that is not constant.
    """
    for setup in model.physics:
        for item in setup.varying_values:
            if item.path[0] == "initial":
                what = "an initial value"
            elif item.path[0] == "boundary_conditions":
                index = item.path[1]
                assert isinstance(index, int)
                condition = setup.boundary_conditions[index]
                kind = setup.interface.boundary_condition_type(condition.type).kind
                if not kind.is_essential:
                    continue
                what = f"the value of an essential condition ({condition.type})"
            else:
                continue
            table = isinstance(item.value, Expression) and item.value.table is not None
            form = "a table" if table else "an expression"
            msg = (
                f"physics {setup.label}, {item.owner}: {item.name} is given as {form} "
                f"({item.value}); the FEniCSx backend needs {what} to be constant for now "
                "(they come in phase 3 of ADR 0015; expressions and tables already work "
                "in natural conditions and sources, and omphys validate checks them all)"
            )
            raise SimulationError(msg)


def _refuse_time_in_bilinear_form(context: FenicsxContext, forms: LinearForms) -> None:
    """Refuse a bilinear form that uses the time: the backend assembles it once.

    Raises
    ------
    SimulationError
        Telling the module author to move such terms to ``nonlinear``.
    """
    if "time" not in vars(context):  # the time constant was never created
        return
    if any(c is context.time for c in forms.a.constants()):
        msg = (
            "the bilinear form a depends on time, but the backend assembles it once; "
            "the formulation must put time-dependent coefficients of a in its nonlinear "
            "terms"
        )
        raise SimulationError(msg)


def _solve_linear(forms: LinearForms, options: dict[str, Any], prefix: str) -> Any:
    """Solve ``a(u, v) = L(v)``; return the solution, named after the field."""
    from dolfinx.fem.petsc import LinearProblem

    problem = LinearProblem(
        forms.a, forms.L, bcs=forms.bcs, petsc_options=options, petsc_options_prefix=prefix
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    reason = problem.solver.getConvergedReason()
    if reason < 0:
        msg = f"linear solver did not converge (PETSc reason {reason})"
        raise SimulationError(msg)
    uh.name = forms.field_name
    return uh


def _output_function(space: Any, name: str) -> Any | None:
    """Return a function to write fields of ``space`` in XDMF, or ``None`` if not needed.

    XDMF needs a Lagrange field of the same degree as the mesh geometry. For
    any other space, return a function of that degree on the same mesh (and
    with the same value shape), into which the fields are interpolated.
    """
    from dolfinx import fem

    mesh = space.mesh
    geometry_degree = mesh.geometry.cmaps[0].degree
    element = space.ufl_element()
    if element.embedded_superdegree == geometry_degree and not element.discontinuous:
        return None
    shape = tuple(element.reference_value_shape)
    target = fem.functionspace(
        mesh, ("Lagrange", geometry_degree, shape) if shape else ("Lagrange", geometry_degree)
    )
    return fem.Function(target, name=name)


def _write_field(xdmf: Any, field: Any, output: Any | None, at: float = 0.0) -> None:
    """Write ``field`` at time ``at``, interpolated into ``output`` when it is given."""
    if output is not None:
        output.interpolate(field)
        field = output
    xdmf.write_function(field, at)


def _set_start(state: Any, setup: PhysicsSetup, previous: Any, guess: float | None) -> None:
    """Fill ``state`` with the start of a step.

    In order of preference: the previous step's result, the initial condition,
    then ``guess`` (the formulation's starting value for Newton's method).

    Raises
    ------
    SimulationError
        If there is none of them (the model validation prevents it for
        transient steps).
    """
    name = state.name
    if previous is not None:
        state.interpolate(previous)
        return
    for condition in setup.initial_conditions:
        if str(condition.variable) == name:
            assert isinstance(condition.value, Quantity)  # varying values refused in solve()
            state.x.array[:] = condition.value.si_value
            return
    if guess is not None:
        state.x.array[:] = guess
        return
    msg = f"no initial value for {name}"
    raise SimulationError(msg)

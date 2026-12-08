"""``SolverBackend`` adapter for FEniCSx: assemble each physics' forms, solve and write XDMF."""

from __future__ import annotations

import time
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import (
    FieldSummary,
    MeshedGeometry,
    SimulationError,
    SolveResult,
)
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.study import LinearSolver, SolverSettings, Stationary, Step, Transient
from omphys.infrastructure.engine import engine_missing
from omphys.infrastructure.fenicsx.context import FenicsxContext, FenicsxFormulation, LinearForms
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
    Nonlinear problems and coupling come in the next steps of phases 1 and 2.
    """

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        """Solve every study of the model.

        Raises
        ------
        SimulationError
            If a feature is not supported yet, or PETSc fails.
        """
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
        unknowns = 0
        time_steps = 0
        started = time.perf_counter()
        for study in model.studies:
            states: dict[str, Any] = {}
            numbered = len(study.steps) > 1
            for number, step in enumerate(study.steps, start=1):
                for setup in model.physics:
                    if step.physics and setup.label not in step.physics:
                        continue
                    where = f"{study.name}_step{number}" if numbered else str(study.name)
                    stem = f"{where}_{setup.label}"
                    path, summary, dofs = self._solve_one(
                        model, mesh, setup, step, output_dir, stem, states
                    )
                    files.extend((path, path.with_suffix(".h5")))
                    fields.append(summary)
                    unknowns += dofs
                    if isinstance(step, Transient):
                        time_steps += step.span.number_of_steps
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
        return SolveResult(tuple(files), tuple(fields), info)

    def _solve_one(
        self,
        model: SimulationModel,
        mesh: MeshedGeometry,
        setup: PhysicsSetup,
        step: Step,
        output_dir: Path,
        stem: str,
        states: dict[str, Any],
    ) -> tuple[Path, FieldSummary, int]:
        from dolfinx.io import XDMFFile
        from mpi4py import MPI

        formulation = load_formulation(str(setup.interface.name))
        context = FenicsxContext(model, mesh, setup, step)
        forms = formulation.stationary(context, setup)
        label = str(setup.label)
        options = petsc_options(step.solver)
        prefix = f"omphys_{stem}_"
        comm = context.mesh.comm
        path = output_dir / f"{stem}.xdmf"
        instant: float | None = None
        with XDMFFile(comm, str(path), "w") as xdmf:
            xdmf.write_mesh(context.mesh)
            if isinstance(step, Stationary):
                uh = _solve_stationary(forms, options, prefix, label)
                xdmf.write_function(uh)
            else:
                uh = _initial_state(forms, setup, states.get(label))
                mass = formulation.mass(context, setup, forms.space)

                def write(at: float, state: Any) -> None:
                    xdmf.write_function(state, at)

                try:
                    integrate(context, forms, mass, uh, step, options, prefix, write)
                except SimulationError as error:
                    raise SimulationError(f"physics {label}: {error}") from error
                instant = step.span.end.si_value
        states[label] = uh
        local = uh.x.array[: uh.function_space.dofmap.index_map.size_local]
        low = comm.allreduce(float(local.min()), op=MPI.MIN)
        high = comm.allreduce(float(local.max()), op=MPI.MAX)
        variable = setup.interface.variable(forms.field_name)
        index_map = uh.function_space.dofmap.index_map
        dofs = index_map.size_global * uh.function_space.dofmap.index_map_bs
        summary = FieldSummary(label, forms.field_name, variable.si_unit, low, high, instant)
        return path, summary, dofs


def _solve_stationary(forms: LinearForms, options: dict[str, Any], prefix: str, label: str) -> Any:
    """Solve ``a(u, v) = L(v)``; return the solution, named after the field."""
    from dolfinx.fem.petsc import LinearProblem

    problem = LinearProblem(
        forms.a, forms.L, bcs=forms.bcs, petsc_options=options, petsc_options_prefix=prefix
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    reason = problem.solver.getConvergedReason()
    if reason < 0:
        msg = f"physics {label}: linear solver did not converge (PETSc reason {reason})"
        raise SimulationError(msg)
    uh.name = forms.field_name
    return uh


def _initial_state(forms: LinearForms, setup: PhysicsSetup, previous: Any) -> Any:
    """Field at the start of a transient step: the previous step's result or the initial value.

    Raises
    ------
    SimulationError
        If there is neither (the model validation normally prevents it).
    """
    from dolfinx import fem

    state = fem.Function(forms.space, name=forms.field_name)
    if previous is not None:
        state.interpolate(previous)
        return state
    for condition in setup.initial_conditions:
        if str(condition.variable) == forms.field_name:
            state.x.array[:] = condition.value.si_value
            return state
    msg = f"physics {setup.label}: no initial value for {forms.field_name}"
    raise SimulationError(msg)

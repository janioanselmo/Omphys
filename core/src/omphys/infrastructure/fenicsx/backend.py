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
from omphys.domain.study import LinearSolver, SolverSettings, Stationary
from omphys.infrastructure.engine import engine_missing
from omphys.infrastructure.fenicsx.context import FenicsxContext, FenicsxFormulation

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
    """Solve the stationary steps of a model with FEniCSx and write one XDMF file per physics.

    Physics are solved one after the other (no coupling yet). Transient steps,
    coupling and nonlinear problems come in the next steps of phase 1 and 2.
    """

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        """Solve every study of the model.

        Raises
        ------
        SimulationError
            If a step type or feature is not supported yet, or PETSc fails.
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
        started = time.perf_counter()
        for study in model.studies:
            for number, step in enumerate(study.steps, start=1):
                if not isinstance(step, Stationary):
                    msg = (
                        f"study {study.name}, step {number}: only stationary steps are "
                        "supported by the FEniCSx backend for now"
                    )
                    raise SimulationError(msg)
                for setup in model.physics:
                    if step.physics and setup.label not in step.physics:
                        continue
                    stem = f"{study.name}_{setup.label}"
                    path, summary, dofs = self._solve_one(
                        model, mesh, setup, step, output_dir, stem
                    )
                    files.extend((path, path.with_suffix(".h5")))
                    fields.append(summary)
                    unknowns += dofs
        info = {
            "engine": "fenicsx",
            "dolfinx": dolfinx.__version__,
            "petsc": ".".join(str(v) for v in PETSc.Sys.getVersion()),
            "processes": comm.size,
            "unknowns": unknowns,
            "solve_s": round(time.perf_counter() - started, 3),
        }
        return SolveResult(tuple(files), tuple(fields), info)

    def _solve_one(
        self,
        model: SimulationModel,
        mesh: MeshedGeometry,
        setup: PhysicsSetup,
        step: Stationary,
        output_dir: Path,
        stem: str,
    ) -> tuple[Path, FieldSummary, int]:
        from dolfinx.fem.petsc import LinearProblem
        from dolfinx.io import XDMFFile
        from mpi4py import MPI

        formulation = load_formulation(str(setup.interface.name))
        context = FenicsxContext(model, mesh, setup, step)
        forms = formulation.stationary(context, setup)
        problem = LinearProblem(
            forms.a,
            forms.L,
            bcs=forms.bcs,
            petsc_options=petsc_options(step.solver),
            petsc_options_prefix=f"omphys_{stem}_",
        )
        solution = problem.solve()
        uh = solution[0] if isinstance(solution, tuple) else solution
        reason = problem.solver.getConvergedReason()
        if reason < 0:
            msg = f"physics {setup.label}: linear solver did not converge (PETSc reason {reason})"
            raise SimulationError(msg)
        uh.name = forms.field_name
        comm = context.mesh.comm
        local = uh.x.array[: uh.function_space.dofmap.index_map.size_local]
        low = comm.allreduce(float(local.min()), op=MPI.MIN)
        high = comm.allreduce(float(local.max()), op=MPI.MAX)
        path = output_dir / f"{stem}.xdmf"
        with XDMFFile(comm, str(path), "w") as xdmf:
            xdmf.write_mesh(context.mesh)
            xdmf.write_function(uh)
        variable = setup.interface.variable(forms.field_name)
        index_map = uh.function_space.dofmap.index_map
        dofs = index_map.size_global * uh.function_space.dofmap.index_map_bs
        summary = FieldSummary(str(setup.label), forms.field_name, variable.si_unit, low, high)
        return path, summary, dofs

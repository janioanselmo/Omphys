"""``SolverBackend`` adapter for FEniCSx: assemble each physics' forms, solve and write XDMF."""

from __future__ import annotations

import time
from contextlib import nullcontext
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import (
    BoundaryQuantity,
    FieldSummary,
    MeshedGeometry,
    ProbeSummary,
    RangeWarning,
    SimulationError,
    SolveResult,
)
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.study import (
    LinearSolver,
    SolverSettings,
    Stationary,
    Step,
    StepStatistics,
    Transient,
)
from omphys.infrastructure.engine import engine_missing, single_threaded
from omphys.infrastructure.fenicsx.blocks import (
    BrokenField,
    add_forms,
    contact_flows,
    contact_interfaces,
    split_blocks,
)
from omphys.infrastructure.fenicsx.context import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    FenicsxFormulation,
    LinearForms,
)
from omphys.infrastructure.fenicsx.derived import write_derived_fields
from omphys.infrastructure.fenicsx.nonlinear import (
    NewtonSolver,
    NewtonStatistics,
    newton_options,
)
from omphys.infrastructure.fenicsx.output import BrokenFieldOutput, FieldOutput
from omphys.infrastructure.fenicsx.probes import ProbeOutput, ProbePoints
from omphys.infrastructure.fenicsx.reaction import boundary_reactions, interface_reactions
from omphys.infrastructure.fenicsx.table_range import TableDeparture, TableRangeMonitor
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
    SNES) with a backtracking line search; if it fails, with pseudo-transient
    continuation (see :mod:`omphys.infrastructure.fenicsx.nonlinear`). The
    manifest then reports ``newton_iterations`` (failed attempts included)
    and ``newton_strategy``; if a solve needed the continuation, also
    ``newton_continued`` (solves) and ``newton_pseudo_steps``. Coupling comes
    in phase 2.

    ``time_steps`` counts the time steps of every transient solve; with
    adaptive steps (ADR 0023) these are the accepted ones, and the manifest
    adds ``time_steps_rejected`` (error above the tolerance),
    ``time_steps_failed`` (solver failures retried with a smaller step) and
    ``time_step_min_s`` / ``time_step_max_s`` (accepted steps, in s).

    A formulation with ``storage`` (ADR 0024) whose stored quantity is
    nonlinear in the field (a tabulated heat capacity) has its transient
    steps solved with Newton's method on the difference of the stored
    quantity; the manifest then lists those physics in ``nonlinear_storage``.

    XDMF holds only fields of the mesh's geometry degree (P1 on a linear
    mesh). A field of another degree, such as P2, is interpolated into that
    space before it is written: the file keeps its values at the mesh nodes
    and loses the higher-order part between them. A Lagrange field of a
    higher degree than the geometry is also written, without loss, to a VTX
    file ``<stem>.bp`` (see :class:`FieldOutput`). With ``output.formats``
    including ``vtk``, each field is also written, the same way and at the same
    instants, to ``<stem>.pvd`` (VTK; ADR 0021). The field summaries
    (minimum and maximum) come from the solution itself, not from the files.

    A formulation with ``derived_fields`` (a stress computed from a displacement)
    gets them written after the solve, each to ``<stem>_<name>`` in the model's
    formats, with its range among the field summaries (see
    :func:`~omphys.infrastructure.fenicsx.derived.write_derived_fields`).

    A formulation with ``boundary_quantities`` gets them evaluated on each
    named boundary of the model after the solve and summed over the MPI
    processes: a :class:`BoundaryIntegrand` is integrated (at the final time of
    a transient step); a :class:`BoundaryReaction` is the consistent flow of the
    field, from the residual of the last solve (see
    :func:`~omphys.infrastructure.fenicsx.reaction.boundary_reactions`; in a
    transient step, that of the last time step, at ``t_n + θ dt``).

    The model's probes (ADR 0019) are located on the mesh before anything is
    solved (:class:`~omphys.infrastructure.fenicsx.probes.ProbePoints`) and
    each field is sampled on them whenever it is written, into
    ``<stem>_probes.csv``.

    For every material property the formulation used that is tabulated in the
    solved field or has a ``valid_for`` range in it, the range of the field
    over the cells of the material's regions (nodal values; in a transient,
    the initial value and every accepted time step) is compared with the
    table's first and last points and with ``valid_for``. A field that leaves
    them gives a :class:`RangeWarning` (ADR 0024, section 5); the run goes on.

    A physics with a condition that breaks its field on an interface (kind
    ``CONTACT``, e.g. a thermal contact resistance; ADR 0020, J2) is solved with
    one space per continuity group, on sub-meshes, as a block system (see
    :mod:`~omphys.infrastructure.fenicsx.blocks`); the formulation must define
    ``contact`` (see :class:`~omphys.infrastructure.fenicsx.context.Contact`).
    Stationary linear steps only for now. Its output is written per group
    (:class:`~omphys.infrastructure.fenicsx.output.BrokenFieldOutput`); its probes,
    table checks and field summary use the field on the whole mesh as a
    discontinuous Lagrange function of the same degree; the flow through a
    contact interface is the coupling term at the solution, for each side.
    """

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        """Solve every study of the model.

        Raises
        ------
        SimulationError
            If a feature is not supported yet, or PETSc fails.
        """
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
        points = (
            ProbePoints(mesh.handle.mesh, model.probes, model.geometry.space)
            if model.probes
            else None
        )
        output_dir.mkdir(parents=True, exist_ok=True)
        files: list[Path] = []
        notes: list[str] = []
        fields: list[FieldSummary] = []
        boundary: list[BoundaryQuantity] = []
        probes: list[ProbeSummary] = []
        unknowns = 0
        time_steps = 0
        newton = NewtonStatistics()
        stepping = StepStatistics()  # adaptive transient steps
        nonlinear_storage: list[str] = []
        warnings: list[RangeWarning] = []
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
                    departures: list[TableDeparture] = []
                    with single_threaded():
                        written, summary, dofs, statistics, quantities, sampled = self._solve_one(
                            model,
                            mesh,
                            setup,
                            step,
                            output_dir,
                            stem,
                            states,
                            now,
                            points,
                            stepping,
                            nonlinear_storage,
                            departures,
                        )
                        derived = write_derived_fields(
                            model, mesh, setup, step, states, output_dir, stem, summary, now
                        )
                    warnings.extend(
                        _range_warning(str(study.name), number, summary, d) for d in departures
                    )
                    boundary.extend(
                        BoundaryQuantity(
                            str(study.name),
                            number,
                            summary.physics,
                            name,
                            b,
                            unit,
                            value,
                            at,
                            sides,
                        )
                        for name, b, unit, value, at, sides in quantities
                    )
                    if sampled is not None:
                        files.append(sampled.file)
                        probes.extend(
                            ProbeSummary(
                                str(study.name),
                                number,
                                summary.physics,
                                summary.name,
                                s.probe,
                                s.kind,
                                summary.unit,
                                s.minimum,
                                s.maximum,
                                s.points,
                                summary.time,
                                sampled.file,
                            )
                            for s in sampled.summaries()
                        )
                    newton.add(statistics)
                    files.extend(written.files)
                    if written.note is not None and written.note not in notes:
                        notes.append(written.note)
                    fields.append(summary)
                    files.extend(derived.files)
                    fields.extend(derived.summaries)
                    unknowns += dofs
                    if isinstance(step, Transient) and step.adaptive is None:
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
        time_steps += stepping.accepted
        if time_steps:
            info["time_steps"] = time_steps
        if stepping.accepted:
            info["time_steps_rejected"] = stepping.rejected
            info["time_steps_failed"] = stepping.failed
            info["time_step_min_s"] = stepping.smallest
            info["time_step_max_s"] = stepping.largest
        if newton.solves:
            info["newton_iterations"] = newton.iterations
            info["newton_strategy"] = newton.strategy
        if nonlinear_storage:
            info["nonlinear_storage"] = nonlinear_storage
        if newton.continued:
            info["newton_continued"] = newton.continued
            info["newton_pseudo_steps"] = newton.pseudo_steps
        if notes:
            info["notes"] = notes
        return SolveResult(
            tuple(files), tuple(fields), info, tuple(boundary), tuple(probes), tuple(warnings)
        )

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
        points: ProbePoints | None = None,
        stepping: StepStatistics | None = None,
        nonlinear_storage: list[str] | None = None,
        departures: list[TableDeparture] | None = None,
    ) -> tuple[
        FieldOutput | BrokenFieldOutput,
        FieldSummary,
        int,
        NewtonStatistics,
        list[_Integral],
        ProbeOutput | None,
    ]:
        """Solve one physics in one step.

        ``now`` (s) is the time of a stationary step; a transient step starts
        at the start of its span. Returns the output (files written and note),
        the field summary, the unknowns, the counts of Newton's method, the boundary
        quantities (name, boundary, unit, value, time) and the probe output (``None``
        without probes). The probes are sampled at the instants the field is written (the
        time of a stationary step is ``now``). ``stepping`` receives the counts of an
        adaptive transient step; ``nonlinear_storage`` receives the label of the
        physics if its transient step used a nonlinear stored quantity (ADR 0024);
        ``departures`` the material tables and validity ranges the field left.
        """
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        if contact_interfaces(setup):
            return self._solve_broken(
                model, mesh, setup, step, output_dir, stem, states, now, points, departures
            )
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
        instant: float | None = None
        flow_instant: float | None = None
        residual: Any = None
        statistics = NewtonStatistics()
        variable = setup.interface.variable(forms.field_name)
        sampler = (
            None
            if points is None
            else ProbeOutput(output_dir, stem, points, forms.field_name, variable.si_symbol)
        )
        monitor = TableRangeMonitor(context, forms.field_name, variable.si_unit)
        with (
            FieldOutput(
                output_dir, stem, forms.space, forms.field_name, model.output.formats
            ) as output,
            sampler if sampler is not None else nullcontext(),
        ):
            try:
                if isinstance(step, Stationary) and terms is None:
                    uh = _solve_linear(forms, options, prefix)
                    residual = ufl.action(forms.a, uh) - forms.L
                elif isinstance(step, Stationary) and terms is not None:
                    uh = unknown
                    _set_start(uh, context, previous, terms.guess)
                    for bc in forms.bcs:  # start from the prescribed values
                        bc.set(uh.x.array)
                    residual = ufl.action(forms.a, uh) - forms.L + terms.form
                    newton = NewtonSolver(
                        residual, uh, forms.bcs, newton_options(step.solver, options), prefix
                    )
                    newton.solve()
                    statistics = newton.statistics
                elif isinstance(step, Transient):
                    uh = fem.Function(forms.space, name=forms.field_name)
                    quasi_static = setup.interface.quasi_static  # no time derivative
                    start = (terms.guess if terms is not None else 0.0) if quasi_static else None
                    _set_start(uh, context, previous, start)
                    storage_of = getattr(formulation, "storage", None)
                    storage = None
                    if storage_of is not None and not quasi_static:
                        storage = storage_of(context, setup, unknown)
                    mass = None
                    if quasi_static:
                        pass  # integrate solves it at each instant of the span
                    elif storage is None:
                        mass = formulation.mass(context, setup, forms.space)
                    elif nonlinear_storage is not None and label not in nonlinear_storage:
                        nonlinear_storage.append(label)

                    def write(at: float, state: Any) -> None:
                        output.write(state, at)
                        if sampler is not None:
                            sampler.write(state, at)

                    def last_step(form: Any, at: float) -> None:
                        nonlocal residual, flow_instant
                        residual, flow_instant = form, at

                    integrate(
                        context,
                        forms,
                        mass,
                        uh,
                        step,
                        options,
                        prefix,
                        write,
                        terms,
                        unknown,
                        last_step,
                        statistics,
                        stepping,
                        storage,
                        lambda _, state: monitor.observe(state),
                    )
                    instant = step.span.end.si_value
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}") from error
            if instant is None:
                monitor.observe(uh)
                output.write(uh)
                if sampler is not None:
                    sampler.write(uh, now)
        states[label] = uh
        if departures is not None:
            departures.extend(monitor.departures())
        owned = uh.function_space.dofmap.index_map.size_local  # nodes; values are unrolled
        local = uh.x.array[: owned * uh.function_space.dofmap.index_map_bs]
        # A process may own no degree of freedom (a mesh of a few cells under MPI): the
        # identities keep the reduction collective instead of raising on that process only.
        low = comm.allreduce(float(local.min(initial=float("inf"))), op=MPI.MIN)
        high = comm.allreduce(float(local.max(initial=float("-inf"))), op=MPI.MAX)
        index_map = uh.function_space.dofmap.index_map
        dofs = index_map.size_global * uh.function_space.dofmap.index_map_bs
        summary = FieldSummary(label, forms.field_name, variable.si_symbol, low, high, instant)
        report = getattr(formulation, "boundary_quantities", None)
        items: list[BoundaryIntegrand | BoundaryReaction] = (
            [] if report is None else report(context, setup, uh)
        )
        quantities: list[_Integral] = []
        for item in items:
            if isinstance(item, BoundaryReaction):
                sign = -1.0 if item.inward else 1.0
                try:
                    flows = boundary_reactions(context, residual, forms.bcs, item.component)
                    inner = interface_reactions(context, residual, forms.bcs, item.component)
                except SimulationError as error:
                    raise SimulationError(f"physics {label}: {error}") from error
                quantities.extend(
                    (item.name, b, item.unit, sign * v + 0.0, flow_instant, None) for b, v in flows
                )
                quantities.extend(
                    (item.name, b, item.unit, sign * v + 0.0, flow_instant, (leaves, enters))
                    for b, leaves, enters, v in inner
                )
            else:
                flows = integrate_over_boundaries(context, item.integrand)
                quantities.extend((item.name, b, item.unit, v, instant, None) for b, v in flows)
        return output, summary, dofs, statistics, quantities, sampler

    def _solve_broken(
        self,
        model: SimulationModel,
        mesh: MeshedGeometry,
        setup: PhysicsSetup,
        step: Step,
        output_dir: Path,
        stem: str,
        states: dict[str, Any],
        now: float,
        points: ProbePoints | None,
        departures: list[TableDeparture] | None,
    ) -> tuple[
        BrokenFieldOutput,
        FieldSummary,
        int,
        NewtonStatistics,
        list[_Integral],
        ProbeOutput | None,
    ]:
        """Solve one physics whose field jumps across contact interfaces (ADR 0020, J2).

        Returns the same as :meth:`_solve_one`.

        Raises
        ------
        SimulationError
            For a transient step, a nonlinear problem, a formulation without
            ``contact``, or a contact interface that separates nothing.
        """
        import numpy as np
        import ufl
        from dolfinx import fem

        label = str(setup.label)
        formulation = load_formulation(str(setup.interface.name))
        if not isinstance(step, Stationary):  # pragma: no cover - run_model refuses it first
            msg = (
                f"physics {label}: a condition that breaks the field on an interface is "
                "solved in stationary steps only for now (ADR 0020)"
            )
            raise SimulationError(msg)
        coupling_of = getattr(formulation, "contact", None)
        if coupling_of is None:
            msg = (
                f"physics {label}: its FEniCSx formulation does not support conditions that "
                "break the field on an interface"
            )
            raise SimulationError(msg)
        context = FenicsxContext(model, mesh, setup, step)
        context.time.value = now
        try:
            broken = BrokenField(context, contact_interfaces(setup))
        except SimulationError as error:
            raise SimulationError(f"physics {label}: {error}") from error
        groups = broken.contexts
        forms = [formulation.stationary(group, setup) for group in groups]
        for group, part in zip(groups, forms, strict=True):
            if formulation.nonlinear(group, setup, fem.Function(part.space)) is not None:
                msg = (
                    f"physics {label}: nonlinear terms (radiation, data that depend on the "
                    "field) with a condition that breaks the field on an interface are not "
                    "solved yet (ADR 0020, PR 7)"
                )
                raise SimulationError(msg)
        spaces = {
            region: part.space
            for group, part in zip(groups, forms, strict=True)
            for region in group.regions()
        }
        coupling = coupling_of(context, setup, spaces)
        trials = [ufl.TrialFunction(part.space) for part in forms]
        tests = [ufl.TestFunction(part.space) for part in forms]
        coupled = split_blocks(coupling, trials, tests)
        size = len(forms)
        a = [
            [add_forms(forms[i].a if i == j else None, coupled[i][j]) for j in range(size)]
            for i in range(size)
        ]
        bcs = [bc for part in forms for bc in part.bcs]
        field_name = forms[0].field_name
        try:
            solutions = _solve_blocks(
                a,
                [part.L for part in forms],
                bcs,
                petsc_options(step.solver),
                f"omphys_{stem}_",
                context.entity_maps,
            )
        except SimulationError as error:
            raise SimulationError(f"physics {label}: {error}") from error
        for solution in solutions:
            solution.name = field_name
        degree = forms[0].space.ufl_element().embedded_superdegree
        field = fem.Function(fem.functionspace(context.mesh, ("DG", degree)), name=field_name)
        cells = []
        for solution, parents in zip(solutions, broken.parent_cells, strict=True):
            own = np.arange(len(parents), dtype=np.int32)
            field.interpolate(solution, cells0=own, cells1=parents)
            cells.append((own, parents))
        variable = setup.interface.variable(field_name)
        sampler = (
            None
            if points is None
            else ProbeOutput(output_dir, stem, points, field_name, variable.si_symbol)
        )
        monitor = TableRangeMonitor(context, field_name, variable.si_unit)
        output = BrokenFieldOutput(
            output_dir,
            stem,
            [part.space for part in forms],
            tuple(str(group[0]) for group in broken.groups),
            cells,
            context.mesh,
            field_name,
            model.output.formats,
        )
        with output, sampler if sampler is not None else nullcontext():
            monitor.observe(field)
            output.write(solutions)
            if sampler is not None:
                sampler.write(field, now)
        states[str(setup.label)] = field
        if departures is not None:
            departures.extend(monitor.departures())
        summary = _broken_summary(label, field_name, variable.si_symbol, solutions)
        dofs = sum(
            s.function_space.dofmap.index_map.size_global * s.function_space.dofmap.index_map_bs
            for s in solutions
        )
        report = getattr(formulation, "boundary_quantities", None)
        items: list[BoundaryIntegrand | BoundaryReaction] = (
            [] if report is None else report(context, setup, field)
        )
        quantities: list[_Integral] = []
        for item in items:
            if not isinstance(item, BoundaryReaction):
                flows = integrate_over_boundaries(context, item.integrand)
                quantities.extend((item.name, b, item.unit, v, None, None) for b, v in flows)
                continue
            try:
                quantities.extend(
                    _broken_reactions(
                        model, broken, a, forms, solutions, coupling, trials, tests, item
                    )
                )
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}") from error
        return output, summary, dofs, NewtonStatistics(), quantities, sampler


def _broken_summary(label: str, name: str, unit: str, solutions: list[Any]) -> FieldSummary:
    """Minimum and maximum of a broken field over every group, on every process."""
    from mpi4py import MPI

    comm = solutions[0].function_space.mesh.comm
    owned = [s.x.array[: s.function_space.dofmap.index_map.size_local] for s in solutions]
    low = comm.allreduce(min(float(o.min(initial=float("inf"))) for o in owned), op=MPI.MIN)
    high = comm.allreduce(max(float(o.max(initial=float("-inf"))) for o in owned), op=MPI.MAX)
    return FieldSummary(label, name, unit, low, high, None)


def _broken_reactions(
    model: SimulationModel,
    broken: BrokenField,
    a: list[list[Any]],
    forms: list[LinearForms],
    solutions: list[Any],
    coupling: Any,
    trials: list[Any],
    tests: list[Any],
    item: BoundaryReaction,
) -> list[_Integral]:
    """Consistent flows of a broken field: outer boundaries, then interfaces in model order.

    Each group's residual (its row of the block system at the solution) gives
    the flows through its outer boundaries, added over the groups, and through
    the interfaces inside it; a contact interface gets the coupling term at the
    solution, for each side (:func:`~omphys.infrastructure.fenicsx.blocks.contact_flows`).
    """
    import ufl

    outer: dict[str, float] = {}
    inner: dict[str, list[tuple[str, str, float]]] = {}
    for index, group in enumerate(broken.contexts):
        acted = add_forms(
            *(
                None if block is None else ufl.action(block, solutions[j])
                for j, block in enumerate(a[index])
            )
        )
        residual = acted - forms[index].L
        for b, v in boundary_reactions(group, residual, forms[index].bcs):
            outer[b] = outer.get(b, 0.0) + v
        for b, leaves, enters, v in interface_reactions(group, residual, forms[index].bcs):
            inner.setdefault(b, []).append((leaves, enters, v))
    for b, leaves, enters, v in contact_flows(broken, coupling, trials, tests, solutions):
        inner.setdefault(b, []).append((leaves, enters, v))
    quantities: list[_Integral] = [
        (item.name, b, item.unit, v, None, None) for b, v in outer.items()
    ]
    for name in model.geometry.interface_names:
        quantities.extend(
            (item.name, str(name), item.unit, v, None, (leaves, enters))
            for leaves, enters, v in inner.get(str(name), [])
        )
    return quantities


def _solve_blocks(
    a: list[list[Any]],
    L: list[Any],  # noqa: N803 - the usual name of the right-hand side
    bcs: list[Any],
    options: dict[str, Any],
    prefix: str,
    entity_maps: list[Any],
) -> list[Any]:
    """Solve the block system ``sum_j a[i][j](u_j, v_i) = L[i](v_i)`` as one PETSc matrix.

    ``None`` blocks are empty. Returns the solution of each block.

    Raises
    ------
    SimulationError
        If the linear solver does not converge.
    """
    from dolfinx.fem.petsc import LinearProblem

    problem = LinearProblem(
        a,
        L,
        bcs=bcs,
        petsc_options=options,
        petsc_options_prefix=prefix,
        entity_maps=entity_maps,
        kind="mpi",
    )
    solutions = problem.solve()
    reason = problem.solver.getConvergedReason()
    if reason < 0:
        msg = f"linear solver did not converge (PETSc reason {reason})"
        raise SimulationError(msg)
    return list(solutions)


_Integral = tuple[str, str, str, float, float | None, tuple[str, str] | None]
"""A boundary quantity before it is labelled: name, boundary, unit, value, time and sides."""


def _range_warning(
    study: str, step: int, summary: FieldSummary, departure: TableDeparture
) -> RangeWarning:
    """Label a departure of a field from a material table with its study, step and field."""
    return RangeWarning(
        study,
        step,
        summary.physics,
        departure.material,
        departure.property,
        departure.regions,
        summary.name,
        summary.unit,
        departure.kind,
        departure.limits,
        departure.minimum,
        departure.maximum,
    )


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


def _set_start(state: Any, context: FenicsxContext, previous: Any, guess: float | None) -> None:
    """Fill ``state`` with the start of a step.

    In order of preference: the previous step's result, the initial condition
    (a constant, or an expression or table in space interpolated at the
    context's current time), then ``guess`` (the formulation's starting value
    for Newton's method).

    Raises
    ------
    SimulationError
        If there is none of them (the model validation prevents it for
        transient steps), or an initial value depends on a solved field.
    """
    name = state.name
    if previous is not None:
        state.interpolate(previous)
        return
    for condition in context.setup.initial_conditions:
        if str(condition.variable) == name:
            context.interpolate(state, condition.value, f"the initial value of {name}")
            return
    if guess is not None:
        state.x.array[:] = guess
        return
    msg = f"no initial value for {name}"
    raise SimulationError(msg)

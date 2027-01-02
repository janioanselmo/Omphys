"""``SolverBackend`` adapter for FEniCSx: assemble each physics' forms, solve and write XDMF."""

from __future__ import annotations

import dataclasses
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import nullcontext, suppress
from functools import partial
from pathlib import Path
from typing import Any

from omphys.application.ports import simulation as ports
from omphys.application.ports.progress import ProgressReporter
from omphys.application.ports.simulation import (
    BoundaryQuantity,
    FieldSummary,
    MeshedGeometry,
    ModeSummary,
    ProbeSummary,
    PropertyWarning,
    RangeWarning,
    RegionQuantity,
    SimulationError,
    SolveResult,
)
from omphys.domain.cosimulation import IMPLICIT_EVENTS
from omphys.domain.expressions import Expression
from omphys.domain.geometry import Space
from omphys.domain.material_temperature import held_notes
from omphys.domain.model import SimulationModel, SolvePlan
from omphys.domain.physics import FieldRank, PhysicsSetup
from omphys.domain.results import OutputFormat
from omphys.domain.shared import Quantity
from omphys.domain.study import (
    EigenStep,
    LinearSolver,
    SolverSettings,
    Stationary,
    Step,
    StepStatistics,
    Transient,
)
from omphys.domain.time_data import time_findings, with_stops
from omphys.infrastructure.engine import engine_missing, single_threaded, start_engine
from omphys.infrastructure.fenicsx import progress as events
from omphys.infrastructure.fenicsx.adaptive import Estimator, TimeEstimate, solve_adaptively
from omphys.infrastructure.fenicsx.blocks import (
    BlockForms,
    BrokenField,
    add_forms,
    bcs_by_block,
    block_action,
    contact_flows,
    contact_interfaces,
    split_blocks,
)
from omphys.infrastructure.fenicsx.boundary_series import (
    BoundarySeries,
    Evaluate,
    output_instants,
)
from omphys.infrastructure.fenicsx.clocks import settled
from omphys.infrastructure.fenicsx.components import with_components
from omphys.infrastructure.fenicsx.constraints import (
    PeriodicSpace,
    constrained_linear_problem,
    periodic_space,
    refuse_constraints,
    require_constraints_support,
    tested_on,
)
from omphys.infrastructure.fenicsx.context import (
    BoundaryIntegrand,
    BoundaryReaction,
    FenicsxContext,
    FenicsxFormulation,
    LinearForms,
    NonlinearTerms,
    NonlocalTerm,
)
from omphys.infrastructure.fenicsx.cosimulation import (
    TimeWindowParticipant,
    WindowMarch,
    external_functions,
    load_participant,
)
from omphys.infrastructure.fenicsx.coupled import solve_cluster
from omphys.infrastructure.fenicsx.derived import DerivedOutput, write_derived_fields
from omphys.infrastructure.fenicsx.direct import direct_solves
from omphys.infrastructure.fenicsx.eigen import ModeResult, solve_modes
from omphys.infrastructure.fenicsx.elements import ElementRecord
from omphys.infrastructure.fenicsx.events import EventRunner, GlobalValues, event_rows
from omphys.infrastructure.fenicsx.fields import (
    FIELD_KEY,
    field_key,
    has_several_fields,
    refuse_several_fields,
    solve_fields,
)
from omphys.infrastructure.fenicsx.floating_parts import (
    FloatingParts,
    floating_parts,
    newton_system,
)
from omphys.infrastructure.fenicsx.free_level import free_constants_of, free_level
from omphys.infrastructure.fenicsx.krylov import prepare_linear_solver
from omphys.infrastructure.fenicsx.level_support import Block, require_level
from omphys.infrastructure.fenicsx.matrices import MatrixReport, matrix_entry, write_matrix
from omphys.infrastructure.fenicsx.mixed import FieldView, carry
from omphys.infrastructure.fenicsx.named_places import write_named_places
from omphys.infrastructure.fenicsx.near_nullspace import NearNullspace, near_nullspace
from omphys.infrastructure.fenicsx.nonlinear import (
    STATIONARY_ADVICE,
    NewtonFailedError,
    NewtonSolver,
    NewtonStatistics,
    newton_options,
)
from omphys.infrastructure.fenicsx.nonlocal_terms import (
    combined_update,
    refuse_nonlocal,
    solve_lagged,
)
from omphys.infrastructure.fenicsx.options import options_restored
from omphys.infrastructure.fenicsx.output import BrokenFieldOutput, FieldOutput, value_range
from omphys.infrastructure.fenicsx.probes import ProbeOutput, ProbePoints
from omphys.infrastructure.fenicsx.property_signs import PropertyDeparture
from omphys.infrastructure.fenicsx.reaction import (
    Reactions,
    boundary_reactions,
    interface_reactions,
)
from omphys.infrastructure.fenicsx.region_series import RegionSeries
from omphys.infrastructure.fenicsx.solved_field import result_notes
from omphys.infrastructure.fenicsx.state import (
    STATE_SEPARATOR,
    StateVariableOutput,
    is_state_key,
    refuse_state_variables,
    state_variables_of,
)
from omphys.infrastructure.fenicsx.state_elimination import eliminate_states, stand_in
from omphys.infrastructure.fenicsx.state_failure import with_state_faults
from omphys.infrastructure.fenicsx.submesh import (
    FACE_COUNT_UNIT,
    SubMeshView,
    check_condition_boundaries,
)
from omphys.infrastructure.fenicsx.supports import (
    Piece,
    RigidMotions,
    SupportCheck,
    supports_of_groups,
    supports_of_one,
)
from omphys.infrastructure.fenicsx.table_range import Departure, TableRangeMonitor
from omphys.infrastructure.fenicsx.transient import (
    NewtonAlphaStepper,
    SecondOrderStepper,
    energy_entry,
    energy_unit,
    integrate,
    integrate_second_order,
    viscous_form,
    work_of,
)
from omphys.infrastructure.fenicsx.user_state import (
    implicit_states,
    prepare_user_states,
    settle_steady,
    user_states,
)
from omphys.infrastructure.plugins.installed import entry_points

FORMULATION_ENTRY_POINT_GROUP = "omphys.fenicsx"

VELOCITY_KEY = ".velocity"
"""Suffix of the key, in the solved states, of the velocity of a physics solved with inertia
(ADR 0028): a later dynamic step starts from both its displacement and velocity."""

RATE_KEY = ".rate"
"""Suffix of the key, in the solved states, of the rate of change of a first-order field
over the last step of a transient step (ADR 0044): the derived fields read it
(``FenicsxContext.rate``), e.g. the displacement current."""

#: Newton iterations allowed with exact non-local terms without their own ``jacobian``,
#: per ``solver.max_iterations``: the Jacobian is then only the local one, so the
#: convergence is linear (ADR 0022 option B). With every term's ``jacobian`` (option C)
#: the convergence is quadratic and ``solver.max_iterations`` applies as it is.
NONLOCAL_ITERATION_FACTOR = 4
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
    """PETSc options for a linear solve.

    ``fieldsplit`` is for the block system of a monolithic coupled group
    (:mod:`~omphys.infrastructure.fenicsx.fieldsplit`); a physics solved on its
    own gets the iterative solver's options. Without an ``absolute_tolerance`` in the
    study, ``ksp_atol`` is zero: a Krylov solve stops by ``ksp_rtol`` alone, whatever the
    size of the field (ADR 0029).
    """
    if settings.linear_solver is LinearSolver.DIRECT:
        return {"ksp_type": "preonly", "pc_type": "lu", "pc_factor_mat_solver_type": "mumps"}
    return {
        "ksp_type": "cg",
        "pc_type": "gamg",
        "ksp_rtol": settings.relative_tolerance,
        "ksp_atol": settings.absolute_floor,
    }


class FenicsxSolverBackend:
    """Solve the steps of a model with FEniCSx and write one XDMF file per physics and step.

    Physics are solved by the coupled groups of each step (ADR 0018, see
    :meth:`~omphys.domain.model.SimulationModel.solve_plan`). A physics that
    reads no field of another physics of the step, receives no coupling term
    and is read by none is solved on its own, as below; the others are solved
    together, segregated, by
    :func:`~omphys.infrastructure.fenicsx.coupled.solve_cluster`, which iterates
    each coupled group to a fixed point at every instant; the manifest then
    gets a ``coupling`` entry per step and cluster (groups, strategy,
    settings, iterations, final residuals and changes, and the couplings'
    region quantities). A field of a physics solved earlier (an earlier group
    or step) is held at that result (``FenicsxContext.fields``). Within a study,
    each step starts from the fields of the previous steps; a transient step
    whose physics has not been solved yet starts from its initial condition.
    A formulation with nonlinear terms is solved with Newton's method (PETSc
    SNES) with a backtracking line search; if it fails, with pseudo-transient
    continuation (see :mod:`omphys.infrastructure.fenicsx.nonlinear`). The
    manifest then reports ``newton_iterations`` (failed attempts included)
    and ``newton_strategy``; if a solve needed the continuation, also
    ``newton_continued`` (solves) and ``newton_pseudo_steps``; if the step asked for them,
    ``picard_iterations`` (ADR 0033).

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

    A formulation with ``state_variables`` (ADR 0038) gets them advanced in its
    transient steps (see :mod:`~omphys.infrastructure.fenicsx.state`); a
    variable's ``region_quantities`` (a lesion volume) are recorded at the end
    of each step as :class:`RegionQuantity` entries.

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
    them gives a :class:`RangeWarning` (ADR 0024, section 5); the run goes on. A property
    given by an expression that falls below the least value its physics declares gives a
    :class:`PropertyWarning` (ADR 0090), and the run goes on too.

    A formulation with ``nonlocal_terms`` (ADR 0022, e.g. the irradiation of a
    radiation enclosure) has their coefficients updated from the field once at
    the start of a stationary nonlinear solve (where their set-up, such as view
    factors, fails with a clear message), before every residual evaluation of
    Newton's method (the exact residual; see
    :mod:`~omphys.infrastructure.fenicsx.nonlocal_terms`), or, for ``lagged``
    terms, between Newton solves until they settle, and once more at the
    solution, before the consistent boundary flows. When every such term gives
    its ``jacobian``, Newton's method uses the exact Jacobian and converges
    quadratically (ADR 0022 option C); otherwise the Jacobian leaves out the
    non-local part, Newton's method converges linearly and is allowed
    ``NONLOCAL_ITERATION_FACTOR`` times ``solver.max_iterations`` (option B). Each term's
    report goes to the manifest under ``nonlocal`` (with the study, step, physics and
    strategy: ``exact_jacobian``, ``exact_residual`` or ``lagged``).
    Such terms are solved in stationary steps of a physics on its own (not in a
    coupled group, nor with a field broken on interfaces, nor in transient
    steps yet).

    A physics on part of the regions is formulated on the sub-mesh of its
    regions (ADR 0025, :class:`_Subdomains`). When physics solved together, or
    the fields they read, live on different meshes (a sub-mesh and the whole
    mesh), they go through the coupled path, even a physics alone, and every
    form is compiled with the entity maps of the sub-meshes (ADR 0025, PR 3).

    A physics with a condition that breaks its field on an interface (kind
    ``CONTACT``, e.g. a thermal contact resistance; ADR 0020, J2) is solved with
    one space per continuity group, on sub-meshes, as a block system (see
    :mod:`~omphys.infrastructure.fenicsx.blocks`); the formulation must define
    ``contact`` (see :class:`~omphys.infrastructure.fenicsx.context.Contact`).
    Stationary and transient steps, linear or nonlinear (Newton's method and
    the θ scheme on the block system, adaptive steps included); a quasi-static
    physics (an electrical contact resistance) at each instant of the span. Its
    output is written per group
    (:class:`~omphys.infrastructure.fenicsx.output.BrokenFieldOutput`), at the
    same instants as a continuous field; its probes, table checks and field
    summary use the field on the whole mesh as a discontinuous Lagrange
    function of the same degree; the flow through a contact interface is the
    coupling term of the residual at the solution, for each side.

    A formulation may solve its field together with auxiliary unknowns in one
    mixed space (``LinearForms.primary``, ADR 0037, e.g. the pressure of an
    incompressible solid): the mixed problem is solved as any other, and the
    output, probes, field summary, table checks, initial values and reactions
    see the field's own part (:class:`~omphys.infrastructure.fenicsx.mixed.FieldView`);
    the state kept for the next step, and given to ``derived_fields``, is the
    whole mixed function. Where the auxiliary field is known only up to a constant (an
    incompressible body with its displacement prescribed on the whole boundary) it is given
    zero mean, with a note (:mod:`~omphys.infrastructure.fenicsx.free_level`). Such a physics
    is solved on its own, in stationary and quasi-static transient steps (``mixed(setup)`` on
    the formulation says which setups are mixed; coupled groups, contact interfaces and
    inertia are refused for now) and in eigenvalue steps (ADR 0051), whose modes hold the
    field's own part.

    A physics that declares several fields (the velocity and the pressure of a flow,
    ADR 0033) is solved with one block per field, in stationary steps, on its own
    (:func:`~omphys.infrastructure.fenicsx.fields.solve_fields`); each field has its
    own files (the first ``<stem>``, the others ``<stem>_<name>``), probes and summary.

    With a ``progress`` reporter (ADR 0036 §5), the solve sends ``step_start``
    and ``step_end`` for every step of every study, ``time_step`` for every
    accepted time step, ``newton_iteration`` for every iteration of Newton's
    method and ``coupling_iteration`` for every sweep of a segregated loop (see
    :mod:`omphys.infrastructure.fenicsx.progress`).

    Parameters
    ----------
    progress : ProgressReporter, optional
        Receives the events of the solve; none are made without it.
    """

    def __init__(self, progress: ProgressReporter | None = None) -> None:
        self._progress = progress

    def solve(self, model: SimulationModel, mesh: MeshedGeometry, output_dir: Path) -> SolveResult:
        """Solve every study of the model.

        Raises
        ------
        SimulationError
            If a feature is not supported yet, or PETSc fails.
        """
        with suppress(ImportError):  # said below, after what is wrong with the model
            start_engine()

        def solve() -> SolveResult:
            if model.mesh.adaptive is not None:  # ADR 0062
                return solve_adaptively(
                    self._solve_all, model, mesh, output_dir, model.mesh.adaptive
                )
            return self._solve_all(model, mesh, output_dir)

        with events.reporting(self._progress), options_restored():
            return direct_solves(solve)

    def _solve_all(
        self,
        model: SimulationModel,
        mesh: MeshedGeometry,
        output_dir: Path,
        estimator: Estimator | None = None,
    ) -> SolveResult:
        """Body of :meth:`solve`, with the progress reporter current.

        ``estimator`` is given the residual of the solution (ADR 0062), after each time step
        of a transient one (ADR 0071).
        """
        require_constraints_support(model)  # ADR 0052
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
        notes: list[str] = [finding.message for finding in time_findings(model)]
        notes.extend(finding.message for finding in held_notes(model))  # ADR 0094
        subdomains = _Subdomains(model, mesh, points, notes)
        elements = ElementRecord()
        fields: list[FieldSummary] = []
        boundary: list[BoundaryQuantity] = []
        histories: list[ports.BoundarySeries] = []  # output.boundary_series
        probes: list[ProbeSummary] = []
        unknowns = 0
        time_steps = 0
        newton = NewtonStatistics()
        stepping = StepStatistics()  # adaptive transient steps
        nonlinear_storage: list[str] = []
        warnings: list[RangeWarning | PropertyWarning] = []
        started = time.perf_counter()
        couplings: list[dict[str, Any]] = []
        nonlocal_entries: list[dict[str, Any]] = []
        dynamics_entries: list[dict[str, Any]] = []
        modes: list[ModeSummary] = []
        eigensolver: list[dict[str, Any]] = []  # settings of each eigenvalue solve (ADR 0051)
        regions: list[RegionQuantity] = []  # of the state variables (ADR 0038)
        changes: list[dict[str, Any]] = []  # of the global variables (ADR 0043)
        matrices: list[dict[str, Any]] = []  # reported by the formulations (ADR 0049)
        periodic: list[dict[str, Any]] = []  # constrained solves (ADR 0052)
        co_simulated: list[dict[str, Any]] = []  # the co-simulated step (ADR 0053)
        shared = model.co_simulation
        if shared is not None and (refusal := shared.several_physics_refusal()):
            raise SimulationError(refusal)  # the validation says it too
        participant = None if shared is None else load_participant(model)
        for study in model.studies:
            states: dict[str, Any] = {}
            global_values = GlobalValues.of(model)
            numbered = len(study.steps) > 1
            now = 0.0  # t of a stationary step: end of the previous step (ADR 0015, answer 6)
            for number, step in enumerate(study.steps, start=1):
                where = f"{study.name}_step{number}" if numbered else str(study.name)
                plan = model.solve_plan(study, step)
                first_file = len(files)
                _step_started(study.name, number, len(study.steps), step, plan.groups)
                if estimator is not None:
                    estimator.begin_step(
                        str(study.name), number, (str(n) for group in plan.groups for n in group)
                    )
                solved: list[tuple[PhysicsSetup, Any, Any, int, Any, Any, Any, Any, Any]] = []
                for cluster in _in_solve_order(model, step, plan):
                    labels = [label for group in cluster for label in group]
                    events.update(physics=labels)
                    frozen = known_fields(model, states, labels)
                    if isinstance(step, EigenStep):  # ADR 0028: each physics on its own
                        found = self._solve_modes(
                            model,
                            subdomains,
                            labels,
                            step,
                            output_dir,
                            (str(study.name), number),
                            where,
                            now,
                            frozen,
                            states.get(labels[0]),
                        )
                        files.extend(found.files)
                        modes.extend(found.modes)
                        if found.settings:
                            eigensolver.append(found.settings)
                        if found.constraint is not None:
                            periodic.append(
                                {"study": str(study.name), "step": number, **found.constraint}
                            )
                        notes.extend(note for note in found.notes if note not in notes)
                        warnings.extend(
                            d.warning(str(study.name), number, labels[0]) for d in found.departures
                        )
                        unknowns += found.dofs
                        elements.add_forms(model.physics_setup(labels[0]), found.forms)
                        continue
                    crossing = subdomains.crosses(labels)
                    coupled = model.solved_coupled(labels)
                    marched = with_stops(model, step, labels)
                    meshed = subdomains.mesh_of(labels[0])
                    sampled_on = subdomains.points_of(labels[0])
                    exchanging = (
                        shared is not None
                        and (shared.study, shared.step) == (study.name, number)
                        and str(shared.physics[0]) in labels
                    )
                    if coupled and exchanging and shared is not None:  # the validation too
                        raise SimulationError(str(shared.group_refusal(labels)))
                    if coupled:
                        for label in labels:
                            if refusal := model.coupled_fields_refusal(
                                label, step, cluster, plan.strategy
                            ):
                                raise SimulationError(refusal)
                        for refusal in model.shared_step_refusals(step, labels):
                            raise SimulationError(refusal)
                        for label in labels:
                            if refusal := model.mixed_group_refusal(
                                label, step, cluster, plan.strategy
                            ):
                                raise SimulationError(refusal)
                            if not model.physics_setup(label).mixed:  # only its formulation says
                                _refuse_mixed(model, [label], "coupled to other physics")
                        with single_threaded():
                            result = solve_cluster(
                                model,
                                {
                                    str(s.label): subdomains.mesh_of(str(s.label))
                                    for s in model.physics
                                },
                                marched,
                                cluster,
                                plan.settings,
                                plan.strategy.value,
                                output_dir,
                                {label: f"{where}_{label}" for label in labels},
                                states,
                                frozen,
                                now,
                                {label: subdomains.points_of(label) for label in labels},
                                nonlinear_storage,
                                subdomains.entity_maps if crossing else [],
                                global_values,
                                estimator,
                            )
                            for member in result.members:
                                if result.stepping is not None:  # counted per physics
                                    stepping.add(result.stepping)
                                stem = f"{where}_{member.setup.label}"
                                further = sum(f.dofs for f in member.further)
                                subdomains.solved(member.setup, member.dofs + further)
                                elements.add(member.setup, member.spaces, member.primary)
                                derived = write_derived_fields(
                                    model,
                                    subdomains.mesh_of(str(member.setup.label)),
                                    member.setup,
                                    step,
                                    states,
                                    output_dir,
                                    stem,
                                    member.summary,
                                    now,
                                    known_fields(model, states, [str(member.setup.label)]),
                                    member.store,
                                    subdomains.entity_maps,
                                    subdomains.points_of(str(member.setup.label)),
                                    solved_aggregates=False,  # RegionSeries (ADR 0041)
                                    global_values=global_values,
                                )
                                derived.extend(member.accumulated)
                                solved.append(
                                    (
                                        member.setup,
                                        member.output,
                                        member.summary,
                                        member.dofs,
                                        member.statistics,
                                        member.quantities,
                                        member.sampler,
                                        derived,
                                        member.departures,
                                    )
                                )
                                solved.extend(
                                    (
                                        member.setup,
                                        f.output,
                                        f.summary,
                                        f.dofs,
                                        f.statistics,
                                        f.quantities,
                                        f.sampler,
                                        f.derived,
                                        f.departures,
                                    )
                                    for f in member.further
                                )
                        couplings.append(
                            {"study": str(study.name), "step": number, **result.report}
                        )
                        periodic.extend(
                            {"study": str(study.name), "step": number, **entry}
                            for entry in result.constraints
                        )
                        notes.extend(note for note in result.notes if note not in notes)
                        warnings.extend(
                            _range_warning(str(study.name), number, field, left)
                            for field, left in result.departures
                        )
                        for label, report in result.matrices:
                            written_to = write_matrix(
                                report, output_dir, f"{where}_{label}", comm.rank
                            )
                            files.append(written_to)
                            matrices.append(
                                matrix_entry(report, str(study.name), number, label, written_to)
                            )
                        for entry in result.dynamics:
                            files.extend(entry.pop("files"))
                            dynamics_entries.append(
                                {"study": str(study.name), "step": number, **entry}
                            )
                        continue
                    setup = model.physics_setup(labels[0])
                    stem = f"{where}_{setup.label}"
                    if has_several_fields(setup):  # one block per field (ADR 0033)
                        if exchanging:
                            refuse_several_fields(setup, "in a co-simulation")
                        with single_threaded():
                            found_fields = solve_fields(
                                load_formulation(str(setup.interface.name)),
                                model,
                                meshed,
                                setup,
                                marched,
                                output_dir,
                                stem,
                                states,
                                now,
                                petsc_options(step.solver),
                                frozen,
                                sampled_on,
                                notes,
                                global_values,
                                stepping,
                            )
                            subdomains.solved(setup, sum(f.dofs for f in found_fields))
                            elements.add(setup, _spaces_of_fields(setup, states))
                            if found_fields[0].constraint is not None:
                                periodic.append(
                                    {
                                        "study": str(study.name),
                                        "step": number,
                                        **found_fields[0].constraint,
                                    }
                                )
                            found_fields[0].derived.extend(
                                write_derived_fields(
                                    model,
                                    meshed,
                                    setup,
                                    step,
                                    states,
                                    output_dir,
                                    stem,
                                    found_fields[0].summary,
                                    now,
                                    frozen,
                                    entity_maps=subdomains.entity_maps,
                                    points=sampled_on,
                                    solved_aggregates=False,
                                    global_values=global_values,
                                )
                            )
                        solved.extend(
                            (
                                setup,
                                f.output,
                                f.summary,
                                f.dofs,
                                f.statistics,
                                f.quantities,
                                f.sampler,
                                f.derived,
                                f.departures,
                            )
                            for f in found_fields
                        )
                        continue
                    departures: list[Departure] = []
                    reports: list[dict[str, Any]] = []
                    dynamics: list[dict[str, Any]] = []
                    accumulated = DerivedOutput()  # state variables (ADR 0038)
                    reported: list[MatrixReport] = []
                    constrained: list[dict[str, Any]] = []
                    with single_threaded():
                        written, summary, dofs, statistics, quantities, sampled = self._solve_one(
                            model,
                            meshed,
                            setup,
                            marched,
                            output_dir,
                            stem,
                            states,
                            now,
                            sampled_on,
                            stepping,
                            nonlinear_storage,
                            departures,
                            frozen,
                            reports,
                            dynamics,
                            notes,
                            accumulated,
                            global_values,
                            reported,
                            constrained,
                            participant if exchanging else None,
                            co_simulated,
                            estimator,
                            elements,
                        )
                        subdomains.solved(setup, dofs)
                        derived = write_derived_fields(
                            model,
                            meshed,
                            setup,
                            step,
                            states,
                            output_dir,
                            stem,
                            summary,
                            now,
                            frozen,
                            entity_maps=subdomains.entity_maps,
                            points=sampled_on,
                            solved_aggregates=bool(contact_interfaces(setup)),
                            global_values=global_values,
                        )
                        derived.extend(accumulated)
                    nonlocal_entries.extend(
                        {"study": str(study.name), "step": number, **entry} for entry in reports
                    )
                    periodic.extend(
                        {"study": str(study.name), "step": number, **entry}
                        for entry in constrained
                    )
                    for report in reported:
                        written_to = write_matrix(report, output_dir, stem, comm.rank)
                        files.append(written_to)
                        matrices.append(
                            matrix_entry(
                                report, str(study.name), number, str(setup.label), written_to
                            )
                        )
                    for entry in dynamics:
                        files.extend(entry.pop("files"))
                        dynamics_entries.append(
                            {"study": str(study.name), "step": number, **entry}
                        )
                    solved.append(
                        (
                            setup,
                            written,
                            summary,
                            dofs,
                            statistics,
                            quantities,
                            sampled,
                            derived,
                            departures,
                        )
                    )
                for (
                    solver,
                    written,
                    summary,
                    dofs,
                    statistics,
                    quantities,
                    sampled,
                    derived,
                    departures,
                ) in solved:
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
                    histories.extend(
                        ports.BoundarySeries(
                            str(study.name),
                            number,
                            summary.physics,
                            h.name,
                            h.boundary,
                            h.unit,
                            h.sides,
                            file,
                            tuple(h.times),
                            tuple(h.outputs),
                            tuple(h.intervals),
                            tuple(h.values),
                        )
                        for file, h in derived.histories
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
                                s.components,
                            )
                            for s in sampled.summaries()
                        )
                    newton.add(statistics)
                    files.extend(written.files)
                    placed = partial(
                        _placed, str(study.name), number, f"{where}_{summary.physics}"
                    )
                    if written.note is not None and written.note not in notes:
                        notes.append(written.note)
                    said = result_notes(
                        model,
                        subdomains.mesh_of(summary.physics),
                        solver,
                        step,
                        summary.name,
                        written.seen,
                    )
                    notes.extend(note for note in said if note not in notes)
                    fields.append(placed(written.files, summary))
                    files.extend(derived.files)
                    notes.extend(note for note in derived.notes if note not in notes)
                    fields.extend(placed(derived.files, s, s.name) for s in derived.summaries)
                    probes.extend(
                        ProbeSummary(
                            str(study.name),
                            number,
                            summary.physics,
                            name,
                            s.probe,
                            s.kind,
                            unit,
                            s.minimum,
                            s.maximum,
                            s.points,
                            summary.time,
                            file,
                            s.components,
                        )
                        for name, unit, file, values in derived.probes
                        for s in values
                    )
                    regions.extend(
                        RegionQuantity(str(study.name), number, summary.physics, *q)
                        for q in derived.quantities
                    )
                    boundary.extend(
                        BoundaryQuantity(str(study.name), number, summary.physics, *q)
                        for q in derived.faces
                    )
                    unknowns += dofs
                    if isinstance(step, Transient) and step.adaptive is None:
                        early = co_simulated[-1].get("stopped_at_s") if exchanging else None
                        time_steps += (
                            step.span.number_of_steps
                            if early is None
                            else sum(t < early for t in step.span.times)
                        )
                if isinstance(step, Transient):
                    now = step.span.end.si_value
                events.update(physics=None)
                events.emit("step_end", files=[str(f) for f in files[first_file:]])
            changes.extend({"study": str(study.name), **row} for row in event_rows(global_values))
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
            info["newton_line_search"] = newton.line_search
        if nonlinear_storage:
            info["nonlinear_storage"] = nonlinear_storage
        if couplings:
            info["coupling"] = couplings
        if nonlocal_entries:
            info["nonlocal"] = nonlocal_entries
        if dynamics_entries:
            info["dynamics"] = dynamics_entries
        if changes:
            info["events"] = changes
        if matrices:
            info["matrices"] = matrices
        if eigensolver:
            info["eigensolver"] = eigensolver
        if periodic:
            info["constraints"] = periodic
        if co_simulated:
            files.extend(co_simulated[0].pop("files", ()))  # written by the participant
            info["co_simulation"] = co_simulated[0]
        if elements.entries:
            info["elements"] = elements.entries
        if subdomains.entries:
            info["subdomains"] = subdomains.entries
        if newton.continued:
            info["newton_continued"] = newton.continued
            info["newton_pseudo_steps"] = newton.pseudo_steps
        if newton.picard_iterations:
            info["picard_iterations"] = newton.picard_iterations
        notes.extend(events.warned())
        if notes:
            info["notes"] = notes
        names: dict[str, Any] = {}
        if OutputFormat.VTK in model.output.formats:
            names = write_named_places(mesh, output_dir, str(model.name))
            if names:
                files.append(Path(names["file"]))
        return SolveResult(
            tuple(files),
            tuple(fields),
            info,
            tuple(boundary),
            tuple(probes),
            tuple(warnings),
            tuple(modes),
            tuple(regions),
            tuple(histories),
            names=names,
        )

    def _solve_modes(
        self,
        model: SimulationModel,
        subdomains: _Subdomains,
        labels: list[str],
        step: EigenStep,
        output_dir: Path,
        place: tuple[str, int],
        where: str,
        now: float,
        frozen: dict[str, Any],
        state: Any = None,
    ) -> ModeResult:
        """Solve one physics in an eigenvalue step (see :mod:`.eigen`) and write its modes.

        ``state`` is the physics' own solution of an earlier step, the reference
        load of a buckling step (ADR 0051).

        Raises
        ------
        SimulationError
            For physics the step cannot solve yet (coupled, broken by contact
            interfaces, nonlinear) or a failed solve.
        """
        if len(labels) > 1 or model.couplings_into(labels[0]):  # the model refuses it too
            msg = f"physics {', '.join(labels)}: coupled physics in an eigenvalue step (ADR 0028)"
            raise SimulationError(msg)
        setup = model.physics_setup(labels[0])
        refuse_several_fields(setup, "in an eigenvalue step")
        if refusal := setup.broken_refusal("in an eigenvalue step"):  # the validation too
            raise SimulationError(refusal)
        if subdomains.crosses(labels):
            raise SimulationError("; ".join(model.eigen_read_refusals(labels[0])))
        meshed = subdomains.mesh_of(labels[0])
        with single_threaded():
            found = solve_modes(
                load_formulation(str(setup.interface.name)),
                model,
                meshed,
                setup,
                step,
                output_dir,
                f"{where}_{setup.label}",
                place,
                now,
                frozen,
                state=state,
            )
        subdomains.solved(setup, found.dofs)
        return found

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
        departures: list[Departure] | None = None,
        fields: Mapping[str, Any] | None = None,
        nonlocal_reports: list[dict[str, Any]] | None = None,
        dynamics_reports: list[dict[str, Any]] | None = None,
        notes: list[str] | None = None,
        accumulated: DerivedOutput | None = None,
        global_values: GlobalValues | None = None,
        matrices: list[MatrixReport] | None = None,
        constrained: list[dict[str, Any]] | None = None,
        participant: TimeWindowParticipant | None = None,
        co_simulated: list[dict[str, Any]] | None = None,
        estimator: Estimator | None = None,
        elements: ElementRecord | None = None,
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
        ``fields`` are the fields of physics solved before, by name, which the
        forms may read (``FenicsxContext.fields``, ADR 0018); they are held fixed.
        ``nonlocal_reports`` receives the report of each non-local term (ADR 0022).
        ``dynamics_reports`` receives, for a physics solved with inertia (ADR 0028), its
        scheme, spectral radius, Rayleigh coefficients, whether it is nonlinear and whether
        the scheme conserves the energy (``energy_conserving``: rho_inf = 1, and a discrete
        gradient for a nonlinear physics), energies at the output instants
        and (key ``files``) the velocity and acceleration files written. ``notes``
        receives the notes the formulation leaves in :attr:`FenicsxContext.notes`.
        ``accumulated`` receives the files and ranges of the formulation's state
        variables in a transient step (ADR 0038). ``global_values`` are the study's
        global variables, which events of the physics set (ADR 0043). ``matrices``
        receives the matrices the formulation leaves in :attr:`FenicsxContext.matrices`.
        ``constrained`` receives the record of the physics' periodic constraints
        (ADR 0052). ``participant`` is the other side of a co-simulated step (ADR 0053),
        whose record goes to ``co_simulated``. ``estimator`` is given the residual at
        the solution (ADR 0062). ``elements`` receives the finite elements of the field.
        """
        import ufl
        from dolfinx import fem

        own = str(setup.interface.variables[0].name)
        reads = {name: f for name, f in (fields or {}).items() if name != own}
        if participant is not None and (refusal := setup.broken_refusal("in a co-simulation")):
            raise SimulationError(refusal)  # the validation says it too
        if contact_interfaces(setup):
            refuse_constraints(model, [str(setup.label)], "a field broken on contact interfaces")
            if refusal := model.broken_reads_refusal(setup.label):  # the validation too
                raise SimulationError(refusal)
            if refusal := model.broken_integrals_refusal(setup.label):  # the validation too
                raise SimulationError(refusal)
            refuse_several_fields(setup, "with contact interfaces")
            _refuse_mixed(model, [str(setup.label)], "with contact interfaces")
            skipped = [
                str(item.name)
                for item in model.output.region_integrals
                if model.integral_physics(item).label == setup.label
            ]
            if skipped and notes is not None:
                notes.append(
                    f"physics {setup.label}: region integrals ({', '.join(skipped)}) are not "
                    "evaluated on a field broken on contact interfaces yet (ADR 0041)"
                )
            return self._solve_broken(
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
                accumulated,
                notes,
                matrices,
                elements,
            )
        formulation = load_formulation(str(setup.interface.name))
        context = FenicsxContext(model, mesh, setup, step)
        context.fields = reads
        context.output_dir = output_dir
        context.time.value = step.span.start.si_value if isinstance(step, Transient) else now
        label = str(setup.label)
        if global_values is not None:
            context.global_fields = global_values.fields_for(context.mesh)
        if participant is not None:
            external_functions(model, context)  # ADR 0053: before the forms, which read them
        prepare_user_states(
            model, context, setup, states, step if isinstance(step, Transient) else None
        )  # ADR 0042: before the forms, which may read them
        solved = setup.interface.variables[0]
        elimination = eliminate_states(
            [context],
            lambda: {str(solved.name): stand_in(context.mesh, solved.rank is FieldRank.VECTOR)},
        )
        forms = formulation.stationary(context, setup)
        if elements is not None:
            elements.add_forms(setup, forms)
        context.refresh_conditions()  # the fields read are final: solved before
        if notes is not None:
            notes.extend(note for note in context.notes if note not in notes)
        if matrices is not None:
            matrices.extend(context.matrices)
        periodic = periodic_space(model, context, setup, forms)  # None without constraints
        constraint = periodic
        unknown = fem.Function(
            forms.space if periodic is None else periodic.space, name=forms.field_name
        )
        if elimination is not None:
            field = unknown if forms.primary is None else ufl.split(unknown)[forms.primary]
            elimination.bind({str(solved.name): field})
            forms.L = elimination.replace(forms.L)
        terms = formulation.nonlinear(context, setup, unknown)
        if periodic is not None and terms is not None:  # one test function (ADR 0052)
            loads = None if terms.loads is None else tested_on(terms.loads, forms.space)
            terms = dataclasses.replace(
                terms, form=tested_on(terms.form, forms.space), loads=loads
            )
        try:
            extra = _nonlocal_terms(formulation, context, setup, unknown, terms)
        except SimulationError as error:
            raise SimulationError(f"physics {label}: {error}", error.location) from error
        if periodic is not None and extra:
            refuse_constraints(model, [label], "a physics with non-local terms")
        if periodic is not None and constrained is not None:
            constrained.append(periodic.entry)
        if periodic is not None and notes is not None:  # incoherent corner values (ADR 0052)
            notes.extend(note for note in periodic.notes if note not in notes)
        _refuse_time_in_bilinear_form(context, forms)
        constants = free_constants_of(context, forms, terms, unknown)  # a mixed form's auxiliary
        if constants is not None:
            try:
                constants.decide()  # the fields read are final
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}") from error
        level = free_level(context, forms, terms, unknown, constants)
        if level is not None and notes is not None:
            notes.extend(note for note in context.notes if note not in notes)
        if _at_rest(step, setup) and forms.primary is None:
            equation = ufl.action(forms.a, unknown) - forms.L
            if terms is not None:
                equation += terms.form
            _require_level(context, [Block(equation, unknown, forms.space, forms.bcs)])
        options = petsc_options(step.solver)
        prefix = f"omphys_{stem}_"
        nearly_null = near_nullspace(
            formulation, context, setup, unknown.function_space, options
        )  # for multigrid only
        previous = states.get(label)
        comm = context.mesh.comm
        instant: float | None = None
        flow_instant: float | None = None
        residual: Any = None
        statistics = NewtonStatistics()
        variable = setup.interface.variable(forms.field_name)
        view = FieldView(forms.space, forms.primary, forms.field_name)  # ADR 0037
        if not (isinstance(step, Transient) and _dynamic(setup)):  # inertia holds any motion
            motions = _rigid_motions(formulation, context, setup)
            try:
                check = supports_of_one(context, motions, forms, periodic)
                warning = None if check is None else check()
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}") from error
            if warning is not None and notes is not None and warning not in "".join(notes):
                notes.append(f"physics {label}: {warning}")
        sampler = (
            None
            if points is None
            else ProbeOutput(output_dir, stem, points, forms.field_name, variable.si_symbol)
        )
        monitor = TableRangeMonitor(context, forms.field_name, variable.si_unit)
        series = RegionSeries(
            model, context, setup, forms.field_name, variable.si_symbol, output_dir, stem
        )  # ADR 0041
        # a reaction has no meaning where the degrees of freedom were eliminated (ADR 0052)
        periodic_sides = {str(b) for c in model.constraints_of(label) for b in c.boundaries}

        reactions: list[tuple[Any, Reactions]] = []  # of the last residual, compiled once

        def boundary_values(
            residual: Any, flow_at: float | None, at: float | None
        ) -> list[_Integral]:
            """Return the boundary quantities of the state ``uh``; flows from ``residual``."""
            report = getattr(formulation, "boundary_quantities", None)
            items: list[BoundaryIntegrand | BoundaryReaction] = (
                [] if report is None else report(context, setup, uh)
            )
            if residual is not None and (not reactions or reactions[0][0] is not residual):
                tested, fixed = view.residual(residual), view.conditions(forms.bcs)
                reactions[:] = [(residual, Reactions(context, tested, fixed))]
            quantities: list[_Integral] = []
            for item in items:
                if not isinstance(item, BoundaryReaction):
                    found = integrate_over_boundaries(context, item.integrand)
                    quantities.extend((item.name, b, item.unit, v, at, None) for b, v in found)
                    continue
                sign = -1.0 if item.inward else 1.0
                try:
                    flows, inner = reactions[0][1](item.component)
                except SimulationError as error:
                    raise SimulationError(f"physics {label}: {error}", error.location) from error
                quantities.extend(
                    (item.name, b, item.unit, sign * v + 0.0, flow_at, None)
                    for b, v in flows
                    if b not in periodic_sides
                )
                quantities.extend(
                    (item.name, b, item.unit, sign * v + 0.0, flow_at, (leaves, enters))
                    for b, leaves, enters, v in inner
                )
            return quantities

        history = _boundary_series(model, step, output_dir, stem, boundary_values, comm.rank)
        with (
            FieldOutput(
                output_dir, stem, view.space, forms.field_name, model.output.formats
            ) as output,
            sampler if sampler is not None else nullcontext(),
            series,
            history if history is not None else nullcontext(),
        ):
            try:
                if isinstance(step, Stationary) and terms is None:
                    if level is not None:
                        level.balance()
                    uh = _solve_linear(forms, options, prefix, periodic, nearly_null, context)
                    if level is not None:
                        level.settle(uh)
                    residual = ufl.action(forms.a, uh) - forms.L
                elif isinstance(step, Stationary) and terms is not None:
                    uh = unknown
                    _set_start(uh, context, previous, terms.guess, view)
                    if level is not None:
                        level.balance()
                        level.hold(uh)
                    for bc in forms.bcs:  # start from the prescribed values
                        bc.set(uh.x.array)
                    residual = ufl.action(forms.a, uh) - forms.L + terms.form
                    update = combined_update(extra)
                    update(uh)  # the set-up of the non-local terms fails here, if it does
                    lagged = any(term.lagged for term in extra)
                    settings = newton_options(step.solver, options)
                    jacobians = [t.jacobian for t in extra if t.jacobian is not None]
                    exact = bool(extra) and not lagged and len(jacobians) == len(extra)
                    if extra and not lagged and not exact:  # quasi-Newton: linear
                        settings["snes_max_it"] *= NONLOCAL_ITERATION_FACTOR
                    newton = NewtonSolver(
                        residual,
                        uh,
                        forms.bcs,
                        settings,
                        prefix,
                        update=update if extra and not lagged else None,
                        jacobians=jacobians if exact else (),
                        entity_maps=context.entity_maps,
                        preconditioner=nearly_null,
                        constraint=constraint,
                        match_quadrature=context.axisymmetric,
                    )
                    newton.advice = STATIONARY_ADVICE
                    newton.tells = True
                    parts = None
                    if not extra:
                        parts = floating_parts(
                            context,
                            residual,
                            [uh],
                            options,
                            constraint,
                            correct=False,
                            primary=forms.primary,
                        )
                    outer = None
                    try:
                        if lagged:
                            outer = solve_lagged(
                                newton.solve,
                                extra,
                                uh,
                                step.solver.relative_tolerance,
                                step.solver.max_iterations,
                                comm,
                            )
                        else:
                            newton.solve()
                        if parts is not None:
                            parts.settle(*newton_system(newton))
                    except NewtonFailedError as error:
                        raise _with_parts(error, parts, newton) from error
                    finally:
                        newton.close()  # the exact Jacobian's PETSc objects, on every process
                    if level is not None:
                        level.settle(uh)
                    update(uh)  # consistent with the solution, for the boundary flows
                    statistics = newton.statistics
                    if periodic is not None:  # on the formulation's own space (ADR 0052)
                        uh = periodic.restore(uh)
                    if nonlocal_reports is not None:
                        nonlocal_reports.extend(
                            _nonlocal_report(label, term, outer, exact) for term in extra
                        )
                elif isinstance(step, Transient) and _dynamic(setup):
                    refuse_state_variables(formulation, context, setup, unknown, "with inertia")
                    for refusal in model.transient_refusals(label):  # the validation says it too
                        raise SimulationError(refusal)
                    if extra:
                        msg = (
                            "non-local terms are not solved with inertia yet (ADR 0022, ADR 0028)"
                        )
                        raise SimulationError(msg)
                    # Newton's method on the generalized-alpha step needs the function the
                    # nonlinear terms are built on (ADR 0028, note of 2026-12-11); with a
                    # periodic constraint that function is on the constrained space and the
                    # state on the formulation's (ADR 0052)
                    if terms is None or periodic is not None:
                        uh = fem.Function(forms.space, name=forms.field_name)
                    else:
                        uh = unknown
                    _set_start(uh, context, previous, 0.0, view)  # at rest unless given (ADR 0028)
                    energy_of = getattr(formulation, "stored_energy", None)
                    gradient_of = getattr(formulation, "discrete_gradient", None)
                    energy = None
                    conserving: Callable[[Any], Any] | None = None
                    if terms is not None and energy_of is not None:
                        energy = energy_of(context, setup, unknown)
                    if terms is not None and gradient_of is not None:
                        conserving = partial(gradient_of, context, setup, unknown)
                        if periodic is not None:
                            conserving = partial(_tested_gradient, conserving, forms.space)
                    velocity = fem.Function(forms.space, name="velocity")
                    previous_velocity = states.get(label + VELOCITY_KEY)
                    if previous is not None and previous_velocity is not None:
                        carry(previous_velocity, velocity)
                    elif previous is None:  # the initial velocity, else at rest
                        set_rate(velocity, context, view)
                    rates = {
                        kind: FieldView(forms.space, forms.primary, kind)
                        for kind in ("velocity", "acceleration")
                    }
                    energies: list[dict[str, float]] = []
                    rayleigh = (0.0, 0.0) if setup.damping is None else setup.damping.coefficients
                    windows = None
                    if participant is not None:  # ADR 0053: it sees only the accepted windows
                        windows = WindowMarch(
                            participant, context, lambda _, state: monitor.observe(state)
                        )
                        windows.start(uh, step.span.start.si_value)

                    used: list[SecondOrderStepper] = []  # the stepper, once it is built
                    energy_in = energy_unit(context, setup)

                    with (
                        FieldOutput(
                            output_dir, f"{stem}_velocity", rates["velocity"].space, "velocity",
                            model.output.formats,
                        ) as speed,
                        FieldOutput(
                            output_dir, f"{stem}_acceleration", rates["acceleration"].space,
                            "acceleration", model.output.formats,
                        ) if model.output.acceleration else nullcontext() as rate,
                    ):  # fmt: skip

                        def write_dynamic(at: float, stepper: SecondOrderStepper) -> None:
                            used[:] = [stepper]
                            shown = view.of(stepper.state)
                            output.write(shown, at)
                            speed.write(rates["velocity"].of(stepper.velocity), at)
                            if rate is not None:
                                rate.write(rates["acceleration"].of(stepper.acceleration), at)
                            if sampler is not None:
                                sampler.write(shown, at)
                            series.write(at, shown)
                            if history is not None:
                                history.record(at)
                            energies.append(
                                energy_entry(at, stepper, energy_in, stepper.energies())
                            )

                        def observe_dynamic(at: float, state: Any) -> None:
                            if history is not None and at > step.span.start.si_value:
                                solved = used[0]
                                loads_at = float(solved.load_time.value)
                                history.measure(at, solved.step_residual, loads_at, None)
                            if windows is None:
                                monitor.observe(view.of(state))

                        stepper = integrate_second_order(
                            context,
                            forms,
                            formulation.mass(context, setup, forms.space),
                            uh,
                            velocity,
                            step,
                            options,
                            prefix,
                            write_dynamic,
                            rayleigh,
                            observe=observe_dynamic,
                            steps=stepping,
                            nonlinear=terms,
                            energy=energy,
                            conserving=conserving,
                            unknown=unknown
                            if terms is not None and periodic is not None
                            else None,
                            constraint=constraint,
                            nearly_null=nearly_null,
                            window=windows,
                            viscous=viscous_form(formulation, context, setup, forms.space),
                            level=level,
                        )
                    if notes is not None:
                        notes.extend(note for note in context.notes if note not in notes)
                    if windows is not None:
                        _report_windows(windows, context, model, label, notes, co_simulated)
                    conserved = step.spectral_radius == 1  # linear: exact with rho_inf = 1
                    if isinstance(stepper, NewtonAlphaStepper):
                        statistics = stepper.statistics
                        conserved = stepper.conserving
                    conserves = getattr(formulation, "conserves_energy", None)
                    conserved = conserved and (conserves is None or conserves(setup))
                    states[label + VELOCITY_KEY] = velocity
                    if dynamics_reports is not None:
                        dynamics_reports.append(
                            {
                                "physics": label,
                                "scheme": "generalized_alpha",
                                "spectral_radius": step.spectral_radius,
                                "rayleigh": {"mass_1/s": rayleigh[0], "stiffness_s": rayleigh[1]},
                                "nonlinear": terms is not None,
                                "energy_conserving": conserved,
                                "work_of": work_of(terms),
                                **({} if energy_in is None else {"energy_unit": energy_in}),
                                "energies": energies,
                                "files": [
                                    *speed.files,
                                    *(rate.files if rate is not None else ()),
                                ],
                            }
                        )
                    residual = stepper.step_residual
                    flow_instant = float(stepper.load_time.value)
                    instant = step.span.end.si_value
                elif isinstance(step, Transient):
                    uh = fem.Function(forms.space, name=forms.field_name)
                    quasi_static = setup.quasi_static  # no time derivative
                    start = (terms.guess if terms is not None else 0.0) if quasi_static else None
                    _set_start(uh, context, previous, start, view)
                    storage_of = getattr(formulation, "storage", None)
                    storage = None
                    if storage_of is not None and not quasi_static:
                        if elimination is not None:  # one value of them at both levels
                            elimination.show(on_stand_ins=True)
                        storage = storage_of(context, setup, unknown)
                        if elimination is not None:
                            elimination.show(on_stand_ins=False)
                    if storage is not None and periodic is not None:  # ADR 0052
                        storage = tested_on(storage, forms.space)
                    mass = None
                    if quasi_static:
                        pass  # integrate solves it at each instant of the span
                    elif storage is None:
                        mass = formulation.mass(context, setup, forms.space)
                    elif nonlinear_storage is not None and label not in nonlinear_storage:
                        nonlinear_storage.append(label)

                    variables = state_variables_of(formulation, context, setup, view.of(uh))
                    tracked = StateVariableOutput(
                        variables,
                        label,
                        output_dir,
                        stem,
                        model.output.formats,
                        states,
                        points,
                        partial(_state_series, model, context, setup, output_dir),
                    )  # ADR 0038, ADR 0042

                    def write(at: float, state: Any) -> None:
                        shown = view.of(state)
                        output.write(shown, at)
                        if sampler is not None:
                            sampler.write(shown, at)
                        series.write(at, shown)
                        tracked.write(at)
                        if history is not None:
                            history.record(at)

                    runner = EventRunner(
                        model, setup, context, global_values or GlobalValues.of(model), points
                    )  # ADR 0043
                    span = step.span
                    instants = (
                        runner.instants(span.times[0], span.times[-1], span.step.si_value)
                        if runner
                        else []
                    )

                    window = (
                        None
                        if participant is None
                        else WindowMarch(
                            participant,
                            context,
                            lambda _, state: monitor.observe(view.of(state)),
                            variables,
                        )
                    )  # ADR 0053: the monitor sees only the accepted windows

                    def observe(at: float, state: Any) -> None:
                        shown = view.of(state)
                        if window is None:
                            monitor.observe(shown)
                        tracked.advance(at, shown)
                        if runner:
                            runner.apply(at, shown, span.step.si_value, user_states(context))

                    def last_step(form: Any, at: float) -> None:
                        nonlocal residual, flow_instant
                        residual, flow_instant = form, at

                    def measure(at: float, form: Any, flows: float, dt: float | None) -> None:
                        assert history is not None
                        last = window is not None and window.may_end_at(at)
                        history.measure(at, form, flows, dt, always=last)

                    rate = None if quasi_static else fem.Function(forms.space)  # ADR 0044

                    on_step: Callable[[float, Any, float, float | None], None] | None = (
                        None if history is None else measure
                    )
                    if estimator is not None:  # ADR 0071
                        _refuse_nonlocal_estimate(label, extra)
                        spatial = ufl.action(forms.a, uh) - forms.L
                        if terms is not None:
                            assert unknown is not None
                            spatial = ufl.action(forms.a, unknown) - forms.L + terms.form
                        content = storage  # of a quasi-static physics: nothing
                        if mass is not None:
                            content = ufl.action(mass, uh)
                        estimate = estimator.over_time(
                            context,
                            forms,
                            spatial,
                            None if quasi_static else content,
                            setup,
                            uh if terms is None else unknown,
                            step.span.start.si_value,
                        )
                        on_step = _estimated(estimate, on_step)

                    coupled_states = implicit_states([(context, partial(view.of, uh))])
                    with tracked:
                        tracked.start(step.span.start.si_value, view.of(uh))
                        if window is not None and participant is not None:
                            window.start(uh, step.span.start.si_value)
                            if runner and participant.implicit:
                                raise SimulationError(IMPLICIT_EVENTS)
                        if elimination is not None:
                            elimination.show_stored()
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
                            observe,
                            extra,
                            rate,
                            instants,
                            coupled_states,
                            constraint,
                            window=window,
                            nearly_null=nearly_null,
                            solved=on_step,
                            elimination=elimination,
                            level=level,
                        )
                        instant = step.span.end.si_value if window is None else window.end
                        if window is not None:
                            _report_windows(window, context, model, label, notes, co_simulated)
                        if coupled_states and notes is not None:
                            notes.append(coupled_states.note((span.times[0], instant)))
                        if elimination is not None and notes is not None:
                            notes.extend(elimination.notes((span.times[0], instant)))
                        if rate is not None:
                            states[label + RATE_KEY] = rate
                        kept = tracked.keep(instant)
                        if notes is not None:  # an exchange not conserved (ADR 0042)
                            notes.extend(note for note in context.notes if note not in notes)
                    if accumulated is not None:
                        accumulated.extend(kept)
                    if extra and nonlocal_reports is not None:
                        exact = all(term.jacobian is not None for term in extra)
                        nonlocal_reports.extend(
                            _nonlocal_report(label, term, None, exact) for term in extra
                        )
            except SimulationError as error:
                said = with_state_faults(error, [context])
                raise SimulationError(f"physics {label}: {said}", error.location) from error
            if estimator is not None and instant is None:
                _refuse_nonlocal_estimate(label, extra)
                estimator(context, forms, residual, setup, uh)
            if instant is None:
                shown = view.of(uh)
                monitor.observe(shown)
                output.write(shown)
                if sampler is not None:
                    sampler.write(shown, now)
                try:
                    settled = settle_steady(context, shown, [residual])  # ADR 0061
                except SimulationError as error:
                    raise SimulationError(f"physics {label}: {error}", error.location) from error
                if accumulated is not None:
                    accumulated.extend(
                        StateVariableOutput(
                            settled,
                            label,
                            output_dir,
                            stem,
                            model.output.formats,
                            states,
                            points,
                            partial(_state_series, model, context, setup, output_dir),
                        ).once(now)
                    )
                if notes is not None:
                    notes.extend(note for note in context.notes if note not in notes)
                series.write(now, shown)
        if accumulated is not None and series:
            accumulated.files.extend(series.files)
            accumulated.quantities.extend(series.keep(instant))
            accumulated.faces.extend(series.faces.keep(instant))
        if accumulated is not None and history is not None:
            accumulated.files.append(history.file)
            accumulated.histories.extend((history.file, h) for h in history.histories)
        states[label] = uh
        if not (isinstance(step, Transient) and _dynamic(setup)):
            states.pop(label + VELOCITY_KEY, None)  # a static result: the next start is at rest
        if not isinstance(step, Transient) or setup.quasi_static or _dynamic(setup):
            states.pop(label + RATE_KEY, None)  # no first-order rate of change in this step
        if departures is not None:
            departures.extend(monitor.departures())
        # The field, without the auxiliary unknowns of a mixed space.
        low, high = value_range(view.of(uh))
        index_map = uh.function_space.dofmap.index_map
        dofs = index_map.size_global * uh.function_space.dofmap.index_map_bs
        summary = FieldSummary(label, forms.field_name, variable.si_symbol, low, high, instant)
        quantities = boundary_values(residual, flow_instant, instant)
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
        stepping: StepStatistics | None,
        nonlinear_storage: list[str] | None,
        departures: list[Departure] | None,
        accumulated: DerivedOutput | None = None,
        notes: list[str] | None = None,
        matrices: list[MatrixReport] | None = None,
        elements: ElementRecord | None = None,
    ) -> tuple[
        BrokenFieldOutput,
        FieldSummary,
        int,
        NewtonStatistics,
        list[_Integral],
        ProbeOutput | None,
    ]:
        """Solve one physics whose field jumps across contact interfaces (ADR 0020, J2).

        Takes and returns the same as :meth:`_solve_one`. A vector field is solved
        without inertia and linear, in stationary steps and at every instant of transient ones
        (:meth:`~omphys.domain.model.SimulationModel.broken_vector_refusals`), a scalar one
        in all of these. Stationary and
        transient steps, linear or with nonlinear terms (Newton's method on the
        block system, with the same settings and continuation as a continuous
        field) and nonlinear storage; a quasi-static physics is solved at each
        instant of a transient step. A contact term that depends on time goes
        into the residual of Newton's method in a transient step (the matrix of
        the linear scheme is assembled once).

        Raises
        ------
        SimulationError
            For a formulation without ``contact``, a contact interface that separates
            nothing, or a failed solve.
        """
        import numpy as np
        import ufl
        from dolfinx import fem

        label = str(setup.label)
        if refusal := model.broken_states_refusal(label):  # the validation too
            raise SimulationError(refusal)
        formulation = load_formulation(str(setup.interface.name))
        coupling_of = getattr(formulation, "contact", None)
        if coupling_of is None:
            msg = (
                f"physics {label}: its FEniCSx formulation does not support conditions that "
                "break the field on an interface"
            )
            raise SimulationError(msg)
        for reason in model.broken_vector_refusals(setup, step):  # the validation's rule
            raise SimulationError(reason)
        transient = isinstance(step, Transient)
        context = FenicsxContext(model, mesh, setup, step)
        context.time.value = step.span.start.si_value if isinstance(step, Transient) else now
        try:
            broken = BrokenField(context, contact_interfaces(setup))
        except SimulationError as error:
            raise SimulationError(f"physics {label}: {error}", error.location) from error
        groups = broken.contexts
        forms = [formulation.stationary(group, setup) for group in groups]
        field_name = forms[0].field_name
        if elements is not None:  # the same in every group
            elements.add_forms(setup, forms[0])
        for part in forms:
            _refuse_time_in_bilinear_form(context, part)
        unknowns = [fem.Function(part.space, name=field_name) for part in forms]
        terms = [
            formulation.nonlinear(group, setup, u)
            for group, u in zip(groups, unknowns, strict=True)
        ]
        for group, u in zip(groups, unknowns, strict=True):
            refuse_nonlocal(
                formulation,
                group,
                setup,
                u,
                "with a condition that breaks the field on an interface (ADR 0020)",
            )
            if transient:
                try:
                    refuse_state_variables(
                        formulation, group, setup, u, "with a field broken on an interface"
                    )
                except SimulationError as error:
                    raise SimulationError(f"physics {label}: {error}", error.location) from error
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
        whole_a = [
            [add_forms(forms[i].a if i == j else None, coupled[i][j]) for j in range(size)]
            for i in range(size)
        ]
        a = whole_a
        rows: list[Any] = [None if t is None else t.form for t in terms]
        if transient and coupling is not None and _uses_time(context, coupling):
            # The linear scheme assembles its matrix once: a coupling that varies in time
            # (R_c(t)) goes into the residual of Newton's method instead.
            acted = block_action(coupled, unknowns)
            rows = [add_forms(rows[i], acted[i]) for i in range(size)]
            a = [[forms[i].a if i == j else None for j in range(size)] for i in range(size)]
        bcs = [bc for part in forms for bc in part.bcs]
        system = BlockForms(
            field_name,
            [part.space for part in forms],
            a,
            [part.L for part in forms],
            bcs,
            context.entity_maps,
            context.mesh,
            [group.dx() for group in groups],
        )
        motions = _rigid_motions(formulation, context, setup)
        check: SupportCheck | None = None
        before: Callable[[float], None] | None = None
        if motions is not None and not (transient and _dynamic(setup)):
            pieces = [
                Piece(part.space, part.bcs, part.primary, cells=parents)
                for part, parents in zip(forms, broken.parent_cells, strict=True)
            ]

            def held() -> None:
                """Check the supports; keep a warning once."""
                warning = None if check is None else check()
                note = f"physics {label}: {warning}"
                if warning and accumulated is not None and note not in accumulated.notes:
                    accumulated.notes.append(note)

            check = supports_of_groups(context, motions, pieces, whole_a)
            if transient and check is not None and check.varies:  # springs k(t): at every solve

                def before(at: float) -> None:
                    try:
                        held()
                    except SimulationError as error:
                        raise SimulationError(f"at t = {at:g} s: {error}") from error

            else:
                try:
                    held()
                except SimulationError as error:
                    raise SimulationError(f"physics {label}: {error}") from error
        if _at_rest(step, setup):  # the contacts join the groups: nothing of them here
            _require_level(
                context,
                [
                    Block(
                        add_forms(ufl.action(part.a, u) - part.L, None if t is None else t.form),
                        u,
                        part.space,
                        part.bcs,
                        parents,
                    )
                    for part, u, t, parents in zip(
                        forms, unknowns, terms, broken.parent_cells, strict=True
                    )
                ],
            )
        guesses = [t.guess for t in terms if t is not None]
        nonlinear = (
            None
            if all(row is None for row in rows)
            else NonlinearTerms(rows, max(guesses, default=0.0))
        )
        options = petsc_options(step.solver)
        prefix = f"omphys_{stem}_"
        previous = states.get(label)
        statistics = NewtonStatistics()
        instant: float | None = None
        flow_instant: float | None = None
        residuals: list[Any] = []
        element = forms[0].space.ufl_element()
        whole = ("DG", element.embedded_superdegree, tuple(element.reference_value_shape))
        field = fem.Function(fem.functionspace(context.mesh, whole), name=field_name)
        cells = [
            (np.arange(len(parents), dtype=np.int32), parents) for parents in broken.parent_cells
        ]

        def gather(solutions: list[Any]) -> Any:
            """Return the broken field on the whole mesh (discontinuous Lagrange, lossless)."""
            return broken.gather(solutions, field)

        def boundary_values(
            residuals: Any, flow_at: float | None, at: float | None
        ) -> list[_Integral]:
            """Return the boundary quantities of ``field``; flows from the groups' residuals."""
            try:
                return broken_quantities(
                    context,
                    setup,
                    formulation,
                    broken,
                    residuals,
                    [part.bcs for part in forms],
                    tests,
                    field,
                    at,
                    flow_at,
                )
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}", error.location) from error

        history = _boundary_series(
            model, step, output_dir, stem, boundary_values, context.mesh.comm.rank
        )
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
        with (
            output,
            sampler if sampler is not None else nullcontext(),
            history if history is not None else nullcontext(),
        ):
            try:
                if not transient and nonlinear is None:
                    solutions = _solve_blocks(
                        a,
                        system.L,
                        bcs,
                        options,
                        prefix,
                        context.entity_maps,
                        context,
                        broken.parent_cells,
                    )
                    residuals = [
                        r - load
                        for r, load in zip(block_action(a, solutions), system.L, strict=True)
                    ]
                elif not transient:
                    assert nonlinear is not None
                    solutions = unknowns
                    _start_broken(solutions, broken, previous, nonlinear.guess)
                    by_block = bcs_by_block(system.spaces, bcs)
                    for function, fixed in zip(solutions, by_block, strict=True):
                        for bc in fixed:  # start from the prescribed values
                            bc.set(function.x.array)
                    residuals = [
                        r - load if n is None else r - load + n
                        for r, load, n in zip(
                            block_action(a, solutions), system.L, rows, strict=True
                        )
                    ]
                    newton = NewtonSolver(
                        residuals,
                        solutions,
                        bcs,
                        newton_options(step.solver, options),
                        prefix,
                        context.entity_maps,
                        system.measures,
                        context.mesh,
                        match_quadrature=context.axisymmetric,
                    )
                    newton.advice = STATIONARY_ADVICE
                    newton.tells = True
                    parts = floating_parts(
                        context,
                        residuals,
                        solutions,
                        options,
                        parents=broken.parent_cells,
                        correct=False,
                    )
                    try:
                        newton.solve()
                    except NewtonFailedError as error:
                        raise _with_parts(error, parts, newton) from error
                    if parts is not None:
                        parts.settle(*newton_system(newton))
                    statistics = newton.statistics
                else:
                    assert isinstance(step, Transient)
                    solutions = [fem.Function(part.space, name=field_name) for part in forms]
                    quasi_static = setup.quasi_static  # no time derivative
                    guess = 0.0 if nonlinear is None else nonlinear.guess
                    _start_broken(solutions, broken, previous, guess if quasi_static else None)
                    storage_of = None if quasi_static else getattr(formulation, "storage", None)
                    stores = [
                        None if storage_of is None else storage_of(group, setup, u)
                        for group, u in zip(groups, unknowns, strict=True)
                    ]
                    # without one, integrate solves the blocks at each instant of the span
                    masses = (
                        None
                        if quasi_static
                        else [
                            formulation.mass(group, setup, part.space) if store is None else None
                            for group, part, store in zip(groups, forms, stores, strict=True)
                        ]
                    )
                    storage = None if all(s is None for s in stores) else stores
                    keep = storage is not None and nonlinear_storage is not None
                    if keep and nonlinear_storage is not None and label not in nonlinear_storage:
                        nonlinear_storage.append(label)

                    def write(at: float, state: Any) -> None:
                        output.write(state, at)
                        if sampler is not None:
                            sampler.write(gather(state), at)
                        if history is not None:
                            history.record(at)

                    def solved(at: float, form: Any, flow_at: float, dt: float | None) -> None:
                        if history is not None:
                            gather(solutions)
                            history.measure(at, form, flow_at, dt)

                    def last_step(form: Any, at: float) -> None:
                        nonlocal flow_instant
                        residuals[:] = form
                        flow_instant = at

                    integrate(
                        context,
                        system,
                        masses,
                        solutions,
                        step,
                        options,
                        prefix,
                        write,
                        nonlinear,
                        unknowns,
                        last_step,
                        statistics,
                        stepping,
                        storage,
                        lambda _, state: monitor.observe(gather(state)),
                        solved=None if history is None else solved,
                        before=before,
                        parents=broken.parent_cells,
                    )
                    instant = step.span.end.si_value
            except SimulationError as error:
                raise SimulationError(f"physics {label}: {error}", error.location) from error
            for solution in solutions:
                solution.name = field_name
            gather(solutions)
            if instant is None:
                monitor.observe(field)
                output.write(solutions)
                if sampler is not None:
                    sampler.write(field, now)
        states[label] = field
        if departures is not None:
            departures.extend(monitor.departures())
        summary = _broken_summary(label, field_name, variable.si_symbol, solutions, instant)
        dofs = sum(
            s.function_space.dofmap.index_map.size_global * s.function_space.dofmap.index_map_bs
            for s in solutions
        )
        quantities = boundary_values(residuals, flow_instant, instant)
        for left in (context, *groups):  # by the formulation, on the physics or on a group
            if notes is not None:
                notes.extend(note for note in left.notes if note not in notes)
            if matrices is not None:
                matrices.extend(left.matrices)
        if accumulated is not None and history is not None:
            accumulated.files.append(history.file)
            accumulated.histories.extend((history.file, h) for h in history.histories)
        return output, summary, dofs, statistics, quantities, sampler


def _boundary_series(
    model: SimulationModel,
    step: Step,
    output_dir: Path,
    stem: str,
    evaluate: Evaluate,
    rank: int,
) -> BoundarySeries | None:
    """Return the boundary series of a transient step, if the model asks for it."""
    if not model.output.boundary_series or not isinstance(step, Transient):
        return None
    return BoundarySeries(output_dir, stem, output_instants(step), evaluate, root=rank == 0)


class _Subdomains:
    """The sub-meshes of the physics on part of the regions, in one run (ADR 0025).

    Built right after meshing: one :class:`SubMeshView` per distinct set of
    regions that is not the whole domain, the outer boundaries named by each
    such physics checked against its regions (rule V1), and, with probes, the
    probe points located on each sub-mesh, with one note per probe and field
    for the points outside it (answer 5).

    Parameters
    ----------
    model : SimulationModel
        The validated model.
    mesh : MeshedGeometry
        The whole mesh.
    points : ProbePoints or None
        The model's probes on the whole mesh.
    notes : list of str
        The run's notes, to which the views' lines are added.

    Raises
    ------
    SimulationError
        For regions without a cell, or a boundary named by a condition that
        does not lie (all of it) on the physics' regions.
    """

    def __init__(
        self,
        model: SimulationModel,
        mesh: MeshedGeometry,
        points: ProbePoints | None,
        notes: list[str],
    ) -> None:
        self.model = model
        self.mesh = mesh
        self.points = points
        self.notes = notes
        self.views: dict[frozenset[str], SubMeshView] = {}
        self.sampled: dict[frozenset[str], ProbePoints] = {}
        self.entries: list[dict[str, Any]] = []
        """Manifest entries: one per physics on part of the regions, at its first solve."""
        for setup in model.physics:
            if model.is_whole_domain(setup):
                continue
            try:
                view = self._view(setup)
                check_condition_boundaries(model, setup, view)
            except SimulationError as error:
                if str(error).startswith("physics "):
                    raise
                raise SimulationError(f"physics {setup.label}: {error}", error.location) from error

    def _view(self, setup: PhysicsSetup) -> SubMeshView:
        """Return the view of a physics' regions (built once per set of regions)."""
        key = frozenset(str(r) for r in self.model.regions_of(setup))
        if key not in self.views:
            self.views[key] = SubMeshView(self.model, self.mesh, self.model.regions_of(setup))
        return self.views[key]

    @property
    def unit(self) -> str:
        """Unit of the reported areas: m^2 (3D, axisymmetric), m (2D, per depth), faces (1D)."""
        space = self.model.geometry.space
        if space is Space.AXISYMMETRIC or space.dimension == 3:
            return "m^2"
        return "m" if space.dimension == 2 else FACE_COUNT_UNIT

    def _key(self, label: str) -> frozenset[str] | None:
        """Return the set of regions of a physics' mesh: ``None`` for the whole mesh."""
        setup = self.model.physics_setup(label)
        if self.model.is_whole_domain(setup):
            return None
        return frozenset(str(r) for r in self.model.regions_of(setup))

    def mesh_of(self, label: str) -> MeshedGeometry:
        """Return the mesh a physics is formulated on: the whole mesh or its regions' view."""
        setup = self.model.physics_setup(label)
        return self.mesh if self.model.is_whole_domain(setup) else self._view(setup).meshed

    def points_of(self, label: str) -> ProbePoints | None:
        """Return the probe points located on a physics' mesh (``None`` without probes)."""
        setup = self.model.physics_setup(label)
        if self.model.is_whole_domain(setup):
            return self.points
        return self._points(self._view(setup), [setup])

    @property
    def entity_maps(self) -> list[Any]:
        """Cell entity maps of every view built: forms that mix meshes compile with them."""
        return [view.cell_map for view in self.views.values()]

    def crosses(self, labels: list[str]) -> bool:
        """Whether physics solved together, or the fields they read, live on different meshes.

        The pairs that meet in a form are a physics and the solver of a field it
        reads (coupling terms, tables, expressions; ADR 0018). Each pair must be
        on the same mesh or one of them on the whole mesh: dolfinx relates a
        sub-mesh to its parent, not two sub-meshes to each other (ADR 0025,
        PR 3).

        Raises
        ------
        SimulationError
            When a physics reads the field of a physics on another part of the
            regions, neither of them on every region.
        """
        reads = self.model.reads_across_meshes(labels)
        for refusal, _ in self.model.reads_across_parts(labels):  # the validation says it too
            raise SimulationError(refusal)
        return bool(reads) or len({self._key(label) for label in labels}) > 1

    def _points(self, view: SubMeshView, setups: list[PhysicsSetup]) -> ProbePoints | None:
        """Locate the probe points on a view, with a note per probe outside it and field."""
        if self.points is None:
            return None
        key = frozenset(str(r) for r in view.regions)
        if key not in self.sampled:
            self.sampled[key] = ProbePoints(
                view.submesh, self.model.probes, self.model.geometry.space, strict=False
            )
        located = self.sampled[key]
        regions = ", ".join(map(str, view.regions))
        for setup in setups:
            for variable in setup.interface.variables:
                for name, outside, count in located.outside_counts():
                    note = (
                        f"probe {name}: {outside} of {count} point(s) outside the regions of "
                        f"physics {setup.label} ({regions}); {variable.name} is left empty there"
                    )
                    if note not in self.notes:
                        self.notes.append(note)
        return located

    def solved(self, setup: PhysicsSetup, unknowns: int) -> None:
        """Record a physics on part of the regions in the manifest, once (its first solve)."""
        if self.model.is_whole_domain(setup) or any(
            entry["physics"] == str(setup.label) for entry in self.entries
        ):
            return
        view = self._view(setup)
        self.entries.append(view.report(setup, unknowns, self.unit))
        self.notes.append(view.summary(setup, self.unit))


def _spaces_of_fields(setup: PhysicsSetup, states: Mapping[str, Any]) -> dict[str, Any]:
    """Space of each field of a physics with several, from their solutions in ``states``."""
    first, *others = (str(v.name) for v in setup.interface.variables)
    label = str(setup.label)
    solutions = {first: states[label], **{n: states[field_key(label, n)] for n in others}}
    return {name: solution.function_space for name, solution in solutions.items()}


def _step_started(study: object, number: int, steps: int, step: object, groups: Any) -> None:
    """Send ``step_start`` and make the study and step the fields of the next events."""
    events.update(study=str(study), step=number, physics=None)
    if not events.active():
        return
    labels = [str(label) for group in groups for label in group]
    extra: dict[str, Any] = {}
    if isinstance(step, EigenStep):
        kind = "eigen"
    elif isinstance(step, Transient):
        kind = "transient"
        extra = {
            "t_start": step.span.start.si_value,
            "t_end": step.span.end.si_value,
            "time_steps": None if step.adaptive is not None else step.span.number_of_steps,
        }
    else:
        kind = "stationary"
    events.emit("step_start", steps=steps, kind=kind, physics=labels, **extra)


def _nonlocal_terms(
    formulation: FenicsxFormulation,
    context: FenicsxContext,
    setup: PhysicsSetup,
    u: Any,
    terms: NonlinearTerms | None,
) -> list[NonlocalTerm]:
    """Return the formulation's non-local terms for this setup (ADR 0022); none without the hook.

    Raises
    ------
    SimulationError
        If there are some but no nonlinear terms (whose forms must use them).
    """
    terms_of = getattr(formulation, "nonlocal_terms", None)
    extra: list[NonlocalTerm] = [] if terms_of is None else list(terms_of(context, setup, u))
    if extra and terms is None:
        msg = "the formulation returned non-local terms without nonlinear forms that use them"
        raise SimulationError(msg)
    return extra


def _nonlocal_report(
    label: str, term: NonlocalTerm, lagged: tuple[int, float] | None, exact: bool
) -> dict[str, Any]:
    """Manifest entry of a non-local term: physics, name, strategy and the term's own report."""
    entry: dict[str, Any] = {
        "physics": label,
        "name": term.name,
        "strategy": "lagged" if term.lagged else ("exact_jacobian" if exact else "exact_residual"),
    }
    if lagged is not None:
        entry["lagged_iterations"], entry["lagged_change"] = lagged
    if term.report is not None:
        entry.update(term.report())
    return entry


def known_fields(
    model: SimulationModel, states: Mapping[str, Any], exclude: list[str]
) -> dict[str, Any]:
    """Fields of the physics solved so far, by field name, but those of ``exclude``.

    What a physics solved now may read of the others (``FenicsxContext.fields``):
    results of earlier groups of the step and of earlier steps, held fixed. A
    name solved by two physics is left out (the model refuses to read it). The
    components of a vector field are there too (``velocity_x``, ADR 0063).
    """
    found: dict[str, Any] = {}
    repeated: set[str] = set()
    for label, function in states.items():
        if is_state_key(label):  # a user's state variable is read by its name (ADR 0042)
            carrier, name = label.split(STATE_SEPARATOR, 1)
            if carrier not in exclude and any(
                str(s.name) == name for s in model.state_variables_of(carrier)
            ):
                found[name] = function
            continue
        if label in exclude or label.endswith((VELOCITY_KEY, RATE_KEY)):
            continue
        if FIELD_KEY in label:  # a field of a physics after its first (ADR 0033)
            solver, name = label.split(FIELD_KEY, 1)
            if solver in exclude:
                continue
        else:
            solving = model.physics_setup(label)
            name = str(solving.interface.variables[0].name)
            if solving.mixed:  # the field alone, the first of its space (ADR 0037)
                function = function.sub(0).collapse()
        if name in found:
            repeated.add(name)
        found[name] = function
    for name in repeated:
        del found[name]
    return with_components(found, model.geometry.space.coordinates)


def _in_solve_order(
    model: SimulationModel, step: Step, plan: SolvePlan
) -> list[list[tuple[str, ...]]]:
    """Return :meth:`~omphys.domain.model.SimulationModel.solve_order`, with labels as text."""
    return [
        [tuple(str(label) for label in group) for group in cluster]
        for cluster in model.solve_order(step, plan)
    ]


def _state_series(
    model: SimulationModel,
    context: FenicsxContext,
    setup: PhysicsSetup,
    output_dir: Path,
    name: str,
    unit: str,
    regions: tuple[Any, ...],
    stem: str,
) -> RegionSeries | None:
    """Region aggregates of a user's state variable, if asked for (ADR 0041, ADR 0042)."""
    if not model.output.aggregates(name):
        return None
    return RegionSeries(
        model, context, setup, name, unit, output_dir, stem, regions=regions, integrals=False
    )


def _uses_time(context: FenicsxContext, form: Any) -> bool:
    """Whether a UFL form uses the context's time constant."""
    if "time" not in vars(context):  # the time constant was never created
        return False
    return any(c is context.time for c in form.constants())


def _start_broken(
    states: list[Any], broken: BrokenField, previous: Any, guess: float | None
) -> None:
    """Fill each group's function with the start of a step (see :func:`_set_start`).

    The previous step's result is the broken field on the whole mesh
    (discontinuous Lagrange), restricted to each group's cells; otherwise the
    initial condition or the guess, on each group.
    """
    import numpy as np

    for state, group, parents in zip(states, broken.contexts, broken.parent_cells, strict=True):
        if previous is not None:
            own = np.arange(len(parents), dtype=np.int32)
            state.interpolate(previous, cells0=parents, cells1=own)
            state.x.scatter_forward()
            continue
        _set_start(state, group, None, guess)


def _placed(
    study: str,
    step: int,
    stem: str,
    files: Iterable[Path],
    summary: FieldSummary,
    name: str | None = None,
) -> FieldSummary:
    """Return a field's summary with its study, its step and the files to open for it.

    ``stem`` is that of the physics' files in the step. ``name`` is the field's for a derived
    field or a state variable, written to ``<stem>_<name>`` among the ``files`` of the others;
    without it all the ``files`` are the field's own.
    """
    opened = tuple(
        f
        for f in files
        if f.suffix in (".xdmf", ".bp", ".pvd")
        and (name is None or f.name == f"{stem}_{name}{f.suffix}")
    )
    return dataclasses.replace(summary, study=study, step=step, files=opened)


def _broken_summary(
    label: str, name: str, unit: str, solutions: list[Any], instant: float | None
) -> FieldSummary:
    """Minimum and maximum of a broken field over every group, on every process."""
    from mpi4py import MPI

    comm = solutions[0].function_space.mesh.comm
    maps = [s.function_space.dofmap for s in solutions]
    owned = [
        s.x.array[: m.index_map.size_local * m.index_map_bs]
        for s, m in zip(solutions, maps, strict=True)
    ]
    low = comm.allreduce(min(float(o.min(initial=float("inf"))) for o in owned), op=MPI.MIN)
    high = comm.allreduce(max(float(o.max(initial=float("-inf"))) for o in owned), op=MPI.MAX)
    return FieldSummary(label, name, unit, low, high, instant)


def broken_quantities(
    context: FenicsxContext,
    setup: PhysicsSetup,
    formulation: Any,
    broken: BrokenField,
    residuals: list[Any],
    bcs: list[list[Any]],
    tests: list[Any],
    field: Any,
    instant: float | None,
    flow_instant: float | None,
) -> list[_Integral]:
    """Return the boundary and interface quantities of a field broken on contact interfaces.

    ``field`` is the broken field on the whole mesh; ``residuals``, ``bcs`` and
    ``tests`` are the groups' (see :func:`_broken_reactions`). ``instant`` is the time of
    the solution and ``flow_instant`` that of the consistent flows (``None`` in a
    stationary step).
    """
    report = getattr(formulation, "boundary_quantities", None)
    items: list[BoundaryIntegrand | BoundaryReaction] = (
        [] if report is None else report(context, setup, field)
    )
    quantities: list[_Integral] = []
    for item in items:
        if isinstance(item, BoundaryReaction):
            quantities.extend(
                _broken_reactions(context.model, broken, residuals, bcs, tests, item, flow_instant)
            )
            continue
        flows = integrate_over_boundaries(context, item.integrand)
        quantities.extend((item.name, b, item.unit, v, instant, None) for b, v in flows)
        quantities.extend(
            (item.name, b, item.unit, v, instant, sides)
            for b, sides, v in integrate_over_interfaces(context, item.integrand)
        )
    return quantities


def _broken_reactions(
    model: SimulationModel,
    broken: BrokenField,
    residuals: list[Any],
    bcs: list[list[Any]],
    tests: list[Any],
    item: BoundaryReaction,
    instant: float | None,
) -> list[_Integral]:
    """Consistent flows of a broken field: outer boundaries, then interfaces in model order.

    Each group's residual (its row of the block system at the solution; in a
    transient step, that of the last time step) gives the flows through its
    outer boundaries, added over the groups, and through the interfaces inside
    it; a contact interface gets the coupling terms of the residual, for each
    side (:func:`~omphys.infrastructure.fenicsx.blocks.contact_flows`).
    ``instant`` is the time the flows refer to (``None`` in a stationary step).
    The item's ``component`` and ``inward`` apply as for a continuous field.
    """
    sign = -1.0 if item.inward else 1.0
    outer: dict[str, float] = {}
    inner: dict[str, list[tuple[str, str, float]]] = {}
    for index, group in enumerate(broken.contexts):
        residual = residuals[index]
        for b, v in boundary_reactions(group, residual, bcs[index], item.component):
            outer[b] = outer.get(b, 0.0) + sign * v
        for b, leaves, enters, v in interface_reactions(
            group, residual, bcs[index], item.component
        ):
            inner.setdefault(b, []).append((leaves, enters, sign * v))
    for b, leaves, enters, v in contact_flows(broken, residuals, tests, item.component):
        inner.setdefault(b, []).append((leaves, enters, sign * v))
    quantities: list[_Integral] = [
        (item.name, b, item.unit, v, instant, None) for b, v in outer.items()
    ]
    for name in model.geometry.interface_names:
        quantities.extend(
            (item.name, str(name), item.unit, v, instant, (leaves, enters))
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
    context: FenicsxContext | None = None,
    parents: Sequence[Any] = (),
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
        settled(a),
        settled(L),
        bcs=bcs,
        petsc_options=options,
        petsc_options_prefix=prefix,
        entity_maps=entity_maps,
        kind="mpi",
    )
    prepare_linear_solver(problem.solver)
    solutions = problem.solve()
    reason = problem.solver.getConvergedReason()
    if reason < 0:
        msg = f"linear solver did not converge (PETSc reason {reason})"
        raise SimulationError(msg)
    if context is not None:
        acted = block_action(a, list(solutions))
        residual = [r - load for r, load in zip(acted, L, strict=True)]
        parts = floating_parts(context, residual, list(solutions), options, parents=parents)
        if parts is not None:
            parts.settle(problem.A, problem.solver)
    return list(solutions)


_Integral = tuple[str, str, str, float, float | None, tuple[str, str] | None]
"""A boundary quantity before it is labelled: name, boundary, unit, value, time and sides."""


def _range_warning(
    study: str, step: int, summary: FieldSummary, departure: Departure
) -> RangeWarning | PropertyWarning:
    """Label a departure of a field from a table with its study, step and field.

    ``summary`` is that of the physics that reads the table; the field may be another's.
    """
    if isinstance(departure, PropertyDeparture):  # ADR 0090
        return departure.warning(study, step, summary.physics)
    return RangeWarning(
        study,
        step,
        summary.physics,
        departure.material,
        departure.property,
        departure.regions,
        departure.field or summary.name,
        departure.unit or summary.unit,
        departure.kind,
        departure.limits,
        departure.minimum,
        departure.maximum,
        departure.coupling,
    )


def integrate_over_boundaries(context: FenicsxContext, integrand: Any) -> list[tuple[str, float]]:
    """Integrate ``integrand`` over each named boundary of the model, summed over the processes.

    A mapping of boundary names to integrands is integrated on those boundaries only.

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
    for name in context.outer_faces():
        if isinstance(integrand, Mapping):  # one integrand per boundary, on those only
            if str(name) not in integrand:
                continue
            local = fem.assemble_scalar(context.form(integrand[str(name)] * context.ds([name])))
            values.append((str(name), float(comm.allreduce(float(local), op=MPI.SUM))))
            continue
        local = fem.assemble_scalar(context.form(integrand * context.ds([name])))
        values.append((str(name), float(comm.allreduce(float(local), op=MPI.SUM))))
    return values


def integrate_over_interfaces(
    context: FenicsxContext, integrand: Any
) -> list[tuple[str, tuple[str, str], float]]:
    """Integrate the interface entries of a mapping of integrands, summed over the processes.

    ``integrand`` is a :class:`BoundaryIntegrand` value; only a mapping whose
    keys name interfaces gives anything (each integrand restricted by the module,
    integrated with :meth:`FenicsxContext.dS`, so with ``'+'`` on the first region
    of ``between``). Each interior facet is owned by one process.

    Returns
    -------
    list of (str, (str, str), float)
        Interface name, its (first, second) regions and value, in model order.
    """
    from dolfinx import fem
    from mpi4py import MPI

    if not isinstance(integrand, Mapping):
        return []
    comm = context.mesh.comm
    values = []
    for name in context.model.geometry.interface_names:
        if str(name) not in integrand:
            continue
        local = fem.assemble_scalar(context.form(integrand[str(name)] * context.dS([name])))
        first, second = context.interface_sides(name)
        total = float(comm.allreduce(float(local), op=MPI.SUM))
        values.append((str(name), (str(first), str(second)), total))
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


def _at_rest(step: Step, setup: PhysicsSetup) -> bool:
    """Whether the step solves the physics without storage: no old value fixes its field."""
    return isinstance(step, Stationary) or (isinstance(step, Transient) and setup.quasi_static)


def _require_level(context: FenicsxContext, blocks: Sequence[Block]) -> None:
    """Raise, naming the physics, if nothing fixes the value of a part of its field."""
    try:
        require_level(context, blocks)
    except SimulationError as error:
        raise SimulationError(f"physics {context.setup.label}: {error}") from error


def _rigid_motions(formulation: Any, context: Any, setup: PhysicsSetup) -> RigidMotions | None:
    """Return the motions the formulation's supports must stop, if it says any."""
    hook = getattr(formulation, "rigid_motions", None)
    return None if hook is None else hook(context, setup)


def _with_parts(
    error: SimulationError, parts: FloatingParts | None, newton: NewtonSolver
) -> SimulationError:
    """Return the error of Newton's method, with the region whose level round-off may spoil."""
    matrix = newton.problem.solver.getJacobian()[1]
    if parts is None or not parts.explain(matrix):
        return error
    return SimulationError(f"{error}; {parts.explain(matrix)}", error.location)


def _solve_linear(
    forms: LinearForms,
    options: dict[str, Any],
    prefix: str,
    periodic: PeriodicSpace | None = None,
    nearly_null: NearNullspace | None = None,
    context: FenicsxContext | None = None,
) -> Any:
    """Solve ``a(u, v) = L(v)``; return the solution, named after the field.

    With ``periodic`` (ADR 0052) the constrained system is solved and the
    solution, slaves set from their masters, is returned on the formulation's
    own space. ``nearly_null`` is attached to the matrix, for multigrid. With ``context``, the
    levels that round-off spoils are corrected (:mod:`.floating_parts`).
    """
    import ufl

    if periodic is None:
        from dolfinx.fem.petsc import LinearProblem

        problem = LinearProblem(
            settled(forms.a),
            settled(forms.L),
            bcs=forms.bcs,
            petsc_options=options,
            petsc_options_prefix=prefix,
        )
    else:
        problem = constrained_linear_problem(forms, periodic, options, prefix)
    if nearly_null is not None:
        nearly_null.configure(problem)
    prepare_linear_solver(problem.solver)
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    reason = problem.solver.getConvergedReason()
    if reason < 0:
        msg = f"linear solver did not converge (PETSc reason {reason})"
        raise SimulationError(msg)
    if periodic is not None:
        periodic.complete(uh)
        uh = periodic.restore(uh)
    uh.name = forms.field_name
    if context is not None:
        residual = ufl.action(forms.a, uh) - forms.L
        parts = floating_parts(context, residual, [uh], options, periodic, primary=forms.primary)
        if parts is not None:
            parts.settle(problem.A, problem.solver)
    return uh


def _tested_gradient(gradient: Callable[[Any], Any], space: Any, previous: Any) -> Any:
    """Return the discrete gradient ``gradient(previous)`` with its test function on ``space``.

    With a periodic constraint (ADR 0052) the formulation builds it on the
    unknown of the constrained space; the residual's test function is the
    formulation's.
    """
    form = gradient(previous)
    return None if form is None else tested_on(form, space)


def _refuse_nonlocal_estimate(label: str, extra: Sequence[Any]) -> None:
    if extra:
        msg = f"physics {label}: mesh.adaptive does not support non-local terms yet"
        raise SimulationError(msg, ("mesh", "adaptive"))


def _estimated(
    estimate: TimeEstimate, then: Callable[[float, Any, float, float | None], None] | None
) -> Callable[[float, Any, float, float | None], None]:
    """Return the ``solved`` of ``integrate`` that estimates the error of the mesh (ADR 0071)."""

    def both(at: float, form: Any, flows: float, dt: float | None) -> None:
        estimate.add(at, form, dt)
        if then is not None:
            then(at, form, flows, dt)

    return both


def _refuse_mixed(model: SimulationModel, labels: list[str], where: str) -> None:
    """Refuse physics solved with a mixed element (ADR 0037) where only one field is handled.

    The physics says so in its options (:attr:`PhysicsOption.mixed
    <omphys.domain.physics.PhysicsOption.mixed>`, which the validation reads too), or its
    formulation with an optional method ``mixed(setup) -> bool``.

    Raises
    ------
    SimulationError
        If a physics of ``labels`` is mixed.
    """
    for label in labels:
        setup = model.physics_setup(label)
        if refusal := setup.mixed_refusal(where):
            raise SimulationError(refusal)
        mixed = getattr(load_formulation(str(setup.interface.name)), "mixed", None)
        if mixed is not None and mixed(setup):
            msg = (
                f"physics {label}: a mixed formulation (ADR 0037) is not solved {where} yet; "
                "solve it on its own, without couplings"
            )
            raise SimulationError(msg)


def _report_windows(
    window: WindowMarch,
    context: FenicsxContext,
    model: SimulationModel,
    label: str,
    notes: list[str] | None,
    entries: list[dict[str, Any]] | None,
) -> None:
    """Keep the notes and the manifest entry of a co-simulated step (ADR 0053)."""
    assert model.co_simulation is not None
    if notes is not None:
        found = [*window.notes, *context.notes]  # the participant's own are in the context
        notes.extend(note for note in found if note not in notes)
    if entries is not None:
        entries.append(
            {
                "type": model.co_simulation.type,
                "study": str(model.co_simulation.study),
                "step": model.co_simulation.step,
                "physics": label,
                **window.report(),
            }
        )


def _dynamic(setup: PhysicsSetup) -> bool:
    """Whether a transient step solves the physics with inertia (generalized-alpha, ADR 0028)."""
    return setup.inertial


def _set_start(
    state: Any,
    context: FenicsxContext,
    previous: Any,
    guess: float | None,
    view: FieldView | None = None,
) -> None:
    """Fill ``state`` with the start of a step.

    In order of preference: the previous step's result, the initial values of
    the field (see :func:`_apply_initial`), then ``guess`` (the formulation's
    starting value for Newton's method). For a mixed space (``view``, ADR 0037)
    the initial values fill the field's part and the auxiliary unknowns start
    at ``guess`` (zero without one).

    Raises
    ------
    SimulationError
        If there is none of them (the model validation prevents it for
        transient steps), or an initial value depends on a solved field.
    """
    name = state.name
    if previous is not None:
        carry(previous, state)
        return
    if view is not None and view.mixed:
        from dolfinx import fem

        field = fem.Function(view.space, name=name)
        if _apply_initial(field, context, name):
            state.x.array[:] = 0.0 if guess is None else guess
            view.put(field, state)
            state.x.scatter_forward()
            return
    elif _apply_initial(state, context, name):
        return
    if guess is not None:
        state.x.array[:] = guess
        return
    msg = f"no initial value for {name}"
    raise SimulationError(msg)


def _apply_initial(state: Any, context: FenicsxContext, field: str, rate: bool = False) -> bool:
    """Fill ``state`` with the initial values the setup gives for ``field`` (or its rate).

    A value given for the whole field fills it (a constant every component of a
    vector, an expression or table each component); ``<field>_<axis>`` (or the
    rate's ``velocity_<axis>``, ADR 0028) fills one component, and components
    no value names start at zero. Expressions and tables are interpolated at the
    context's current time. Returns whether any value was given.

    Raises
    ------
    SimulationError
        If an initial value depends on a solved field.
    """
    setup = context.setup
    given = [
        (target, condition)
        for condition in setup.initial_conditions
        if str((target := setup.interface.initial_target(condition.variable)).variable.name)
        == field
        and target.rate == rate
    ]
    if not given:
        return False
    state.x.array[:] = 0.0
    axes = context.model.geometry.space.coordinates
    components = state.function_space.num_sub_spaces
    for target, condition in given:
        what = f"the initial value {target.name}"
        if target.component is not None:
            _fill_component(state, axes.index(target.component), condition.value, context, what)
        elif components == 0 or isinstance(condition.value, Quantity):
            context.interpolate(state, condition.value, what)
        else:
            for index in range(components):
                _fill_component(state, index, condition.value, context, what)
    state.x.scatter_forward()
    return True


def set_rate(velocity: Any, context: FenicsxContext, view: FieldView) -> None:
    """Fill ``velocity`` with the initial rate of the field, zero where none is given."""
    from dolfinx import fem

    if not view.mixed:
        _apply_initial(velocity, context, view.name, rate=True)
        return
    rate = fem.Function(view.space, name=view.name)
    if _apply_initial(rate, context, view.name, rate=True):
        view.put(rate, velocity)
        velocity.x.scatter_forward()


def _fill_component(
    state: Any, index: int, value: Quantity | Expression, context: FenicsxContext, what: str
) -> None:
    """Fill component ``index`` of a vector function with a value (see ``context.interpolate``)."""
    from dolfinx import fem

    space, dofs = state.function_space.sub(index).collapse()
    part = fem.Function(space)
    context.interpolate(part, value, what)
    state.x.array[dofs] = part.x.array

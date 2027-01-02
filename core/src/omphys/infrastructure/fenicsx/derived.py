r"""Write the fields a formulation derives from its solution (a stress from a displacement).

A formulation that defines ``derived_fields`` (see
:class:`~omphys.infrastructure.fenicsx.context.DerivedFields`) gets each of
them written after the solve to ``<stem>_<name>``, in the model's output
formats, the way the solved field is written
(:class:`~omphys.infrastructure.fenicsx.output.FieldOutput`), and its range
added to the field summaries of the run. In a transient step they are
evaluated once, at the final time. With probes they are sampled too, to
``<stem>_<name>_probes.csv`` (ADR 0040). After a transient step that integrated
the field in time, the context's ``rate`` holds the field's rate of change over
the last step (ADR 0044).

A derived field computed from several fields where it is read (``DerivedField.combination``, ADR
0079) gives its own value at each place: the nodes for the files and the range, the point for a
probe, the quadrature points for a mean.

Region aggregates (``output.region_aggregates``, ADR 0040): for each scalar
field asked for, the solved one or a derived one, the minimum and maximum of
its values at the degrees of freedom of the cells of each region of the physics
(the exact extremes for P1 and DG0 fields; at the nodes otherwise) and its mean
:math:`\int_R f \, dx / \int_R dx` (with the weight :math:`2 \pi r` on
axisymmetric models), and the same over all the regions (``region: None``), as
``<field>_min``, ``<field>_max`` and ``<field>_mean`` region quantities, at the
final time of the step. Those of the solved field come from
:class:`~omphys.infrastructure.fenicsx.region_series.RegionSeries`, at every
instant written (ADR 0041), except where the backend does not run it (a field
broken on contact interfaces).

Region quantities of a formulation (ADR 0049): a formulation that defines
``region_quantities(context, setup, u)``, returning a list of
:class:`~omphys.infrastructure.fenicsx.coupling.RegionIntegrand`, gets each
integrand integrated over every region of the physics and over all of them
(``region: None``), with the context's measure, at the final time of the step
(e.g. the electric energy of electrostatics).

Scalars of a formulation (ADR 0049): a formulation that defines
``scalar_quantities(context, setup, u)``, returning a list of
:class:`~omphys.infrastructure.fenicsx.context.StateQuantity`, computes numbers from the
solution that are not one integral over one region (the force on a body, from an auxiliary
solve). They are recorded with the region quantities, at the final time of the step, as
given: no total is added. The lines it appends to ``FenicsxContext.notes`` go to the run's
notes. dolfinx is imported lazily.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import FieldSummary, MeshedGeometry, SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Step
from omphys.infrastructure.fenicsx.boundary_series import BoundaryHistory
from omphys.infrastructure.fenicsx.combination import Combination
from omphys.infrastructure.fenicsx.context import DerivedField, FenicsxContext
from omphys.infrastructure.fenicsx.coupling import RegionIntegrand
from omphys.infrastructure.fenicsx.output import FieldOutput, value_range
from omphys.infrastructure.fenicsx.probes import ProbeOutput, ProbePoints, ProbeSummaryValues

RegionEntry = tuple[str, str | None, str, float, float | None]
"""A region quantity before it is labelled: name, region (``None``: total), unit, value, time."""
ProbeEntry = tuple[str, str, Path, list[ProbeSummaryValues]]
"""A derived field sampled on the probes: name, unit, CSV file and the last values."""


@dataclass(slots=True)
class DerivedOutput:
    """What :func:`write_derived_fields` wrote: files and one summary per field.

    ``quantities`` holds the region quantities of the state variables (ADR 0038)
    and the region aggregates (ADR 0040): name, region (``None`` for the total),
    unit, value and time. ``probes`` holds the derived fields sampled on the
    probes.
    """

    files: list[Path] = field(default_factory=list)
    summaries: list[FieldSummary] = field(default_factory=list)
    quantities: list[RegionEntry] = field(default_factory=list)
    probes: list[ProbeEntry] = field(default_factory=list)
    faces: list[RegionEntry] = field(default_factory=list)
    """Boundary integrals (ADR 0093): as ``quantities``, with the boundary for the region."""
    histories: list[tuple[Path, BoundaryHistory]] = field(default_factory=list)
    """Boundary quantities at every output instant, each with its file."""
    notes: list[str] = field(default_factory=list)
    """Lines for the run's notes, from ``derived_fields`` and ``scalar_quantities``."""

    def extend(self, other: DerivedOutput) -> None:
        """Add everything another output holds."""
        self.files.extend(other.files)
        self.summaries.extend(other.summaries)
        self.quantities.extend(other.quantities)
        self.faces.extend(other.faces)
        self.probes.extend(other.probes)
        self.histories.extend(other.histories)
        self.notes.extend(other.notes)


def write_derived_fields(
    model: SimulationModel,
    mesh: MeshedGeometry,
    setup: PhysicsSetup,
    step: Step,
    states: dict[str, Any],
    output_dir: Path,
    stem: str,
    summary: FieldSummary,
    now: float,
    fields: Mapping[str, Any] | None = None,
    store: Mapping[str, Any] | None = None,
    entity_maps: list[Any] | None = None,
    points: ProbePoints | None = None,
    solved_aggregates: bool = True,
    global_values: Any = None,
) -> DerivedOutput:
    """Write the derived fields of one physics in one step, and its region aggregates.

    Parameters
    ----------
    model, mesh, setup, step
        The model, its mesh, the physics and the step just solved.
    states : dict
        Solutions by physics label; the physics' entry is the solution.
    output_dir : Path
        Results folder.
    stem : str
        Stem of the solved field's files; each derived field goes to
        ``<stem>_<name>``.
    summary : FieldSummary
        Summary of the solved field (its time is that of the derived fields).
    now : float
        Time of a stationary step, in s.
    fields : mapping of str to Any, optional
        Fields of the other physics the formulation may read
        (``FenicsxContext.fields``, ADR 0018).
    store : mapping of str to Any, optional
        The ``store`` of the context the physics was solved with (a coupled
        member's), copied into the derived fields' context: what couplings
        left there for the formulation, e.g. a solid's eigenstrains.
    entity_maps : list, optional
        Cell entity maps of the sub-meshes (ADR 0025): a derived field that reads
        a field on another mesh (sigma(T) with the temperature on a sub-mesh)
        compiles its forms with them (``FenicsxContext.entity_maps``).
    points : ProbePoints, optional
        The model's probes located on the physics' mesh; each derived field is
        sampled on them.
    solved_aggregates : bool, optional
        Whether to evaluate the region aggregates of the solved field here;
        ``False`` where a :class:`RegionSeries` already did (ADR 0041).
    global_values : GlobalValues, optional
        The study's global variables (ADR 0043), which the formulation's
        material expressions may read (ADR 0045); the user state variables the
        physics carries are read from ``states`` (their values at the end of
        the step).

    Raises
    ------
    SimulationError
        If the formulation fails to derive a field.
    """
    from omphys.infrastructure.fenicsx.backend import RATE_KEY, load_formulation
    from omphys.infrastructure.fenicsx.fields import field_key  # fields imports this module
    from omphys.infrastructure.fenicsx.state import state_key  # and so does state

    formulation = load_formulation(str(setup.interface.name))
    derive = getattr(formulation, "derived_fields", None)
    integrands_of = getattr(formulation, "region_quantities", None)  # ADR 0049
    scalars_of = getattr(formulation, "scalar_quantities", None)  # ADR 0049
    result = DerivedOutput()
    wanted = model.output.region_aggregates
    if derive is None and integrands_of is None and scalars_of is None and not wanted:
        return result
    context = FenicsxContext(model, mesh, setup, step)
    context.fields = dict(fields or {})
    context.store.update(store or {})
    context.entity_maps = list(entity_maps or [])
    context.time.value = summary.time if summary.time is not None else now
    for spec in model.state_variables_of(setup.label):  # ADR 0042, read by ADR 0045
        stored = states.get(state_key(str(setup.label), str(spec.name)))
        if stored is not None:
            context.state_fields[str(spec.name)] = stored
    if global_values is not None:  # ADR 0043
        context.global_fields = global_values.fields_for(context.mesh)
    solution = states[str(setup.label)]
    first, *others = (str(v.name) for v in setup.interface.variables)
    context.solved = {first: solution}
    context.solved.update(
        (n, states[k]) for n in others if (k := field_key(str(setup.label), n)) in states
    )
    context.rate = states.get(str(setup.label) + RATE_KEY)  # ADR 0044
    items: list[DerivedField] = []
    if derive is not None:
        try:
            items = derive(context, setup, solution)
        except SimulationError as error:
            raise SimulationError(f"physics {setup.label}: {error}", error.location) from error
    if integrands_of is not None:
        result.quantities.extend(
            region_integrals(context, integrands_of(context, setup, solution), summary.time)
        )
    if scalars_of is not None:
        try:
            found = scalars_of(context, setup, solution)
        except SimulationError as error:
            raise SimulationError(f"physics {setup.label}: {error}", error.location) from error
        result.quantities.extend((q.name, q.region, q.unit, q.value, summary.time) for q in found)
    result.notes.extend(context.notes)
    at = summary.time if summary.time is not None else 0.0
    for item in items:
        function = item.function
        function.name = item.name
        with FieldOutput(
            output_dir,
            f"{stem}_{item.name}",
            function.function_space,
            item.name,
            model.output.formats,
        ) as output:
            if item.combination is None:
                output.write(function, at)
            else:
                output.write(function, at, item.combination)
        result.files.extend(output.files)
        if points is not None:
            with ProbeOutput(
                output_dir, f"{stem}_{item.name}", points, item.name, item.unit
            ) as sampler:
                if item.combination is None:
                    sampler.write(function, at)
                else:
                    values = item.combination.at_points(points.evaluate)
                    sampler.write_values(values, at)
            result.files.append(sampler.file)
            result.probes.append((item.name, item.unit, sampler.file, sampler.summaries()))
        if output.note is not None:
            result.notes.append(output.note)
        low, high = value_range(function)
        result.summaries.append(
            FieldSummary(summary.physics, item.name, item.unit, low, high, summary.time)
        )
    if wanted:
        candidates: list[tuple[str, str, Any, Combination | None]] = []
        if solved_aggregates:
            candidates.append((summary.name, summary.unit, solution, None))
        candidates += [(item.name, item.unit, item.function, item.combination) for item in items]
        for name, unit, function, combination in candidates:
            if model.output.aggregates(name) and _is_scalar(function):
                result.quantities.extend(
                    region_aggregates(context, name, unit, function, summary.time, combination)
                )
    return result


def region_integrals(
    context: FenicsxContext, integrands: list[RegionIntegrand], time: float | None
) -> list[RegionEntry]:
    """Integral of each integrand over each region of the physics, and over all of them.

    With the context's measure (weighted by ``2 pi r`` on axisymmetric models),
    summed over the processes; the total has the region ``None``.
    """
    from dolfinx import fem
    from mpi4py import MPI

    comm = context.mesh.comm
    regions = context.regions()
    groups: list[tuple[str | None, tuple[Identifier, ...]]] = [(str(r), (r,)) for r in regions]
    groups.append((None, tuple(regions)))
    entries: list[RegionEntry] = []
    for item in integrands:
        for label, members in groups:
            form = context.form(item.integrand * context.dx(members))
            value = comm.allreduce(float(fem.assemble_scalar(form)), op=MPI.SUM)
            entries.append((item.name, label, item.unit, value, time))
    return entries


def _is_scalar(function: Any) -> bool:
    """Whether a dolfinx function holds a scalar field (not a vector or a mixed one)."""
    return getattr(function, "ufl_shape", None) == ()


def region_aggregates(
    context: FenicsxContext,
    name: str,
    unit: str,
    function: Any,
    time: float | None,
    combination: Combination | None = None,
) -> list[RegionEntry]:
    """Minimum, maximum and mean of a scalar field over each region of the physics, and in total.

    The extremes are over the degrees of freedom of the cells of the region
    (owned and ghost cells, reduced over the processes); the mean is the
    integral over the region divided by its measure, both with the context's
    measure (weighted by ``2 pi r`` on axisymmetric models). See the module's
    docstring. With a ``combination``, whose values at the nodes ``function`` holds, the mean
    integrates the combined value at the quadrature points (ADR 0079).
    """
    import numpy as np
    from dolfinx import fem
    from mpi4py import MPI

    space = function.function_space
    comm = space.mesh.comm
    dofmap = space.dofmap.list
    values = function.x.array
    integrand = function if combination is None else combination.expression()
    one = context.constant(Quantity.dimensionless(1))
    entries: list[RegionEntry] = []
    regions = context.regions()
    groups: list[tuple[str | None, tuple[Identifier, ...]]] = [(str(r), (r,)) for r in regions]
    groups.append((None, tuple(regions)))
    for label, members in groups:
        found = [context.cell_tags.find(context.region_tag(r)) for r in members]
        cells = np.concatenate(found).astype(np.int32) if found else np.empty(0, np.int32)
        local = values[np.unique(dofmap[cells].ravel())] if len(cells) else np.empty(0)
        low = comm.allreduce(float(local.min(initial=np.inf)), op=MPI.MIN)
        high = comm.allreduce(float(local.max(initial=-np.inf)), op=MPI.MAX)
        dx = context.dx(members)
        total = comm.allreduce(fem.assemble_scalar(context.form(integrand * dx)), op=MPI.SUM)
        measure = comm.allreduce(fem.assemble_scalar(context.form(one * dx)), op=MPI.SUM)
        mean = float(total / measure) if measure > 0 else float("nan")
        for suffix, value in (("min", low), ("max", high), ("mean", mean)):
            entries.append((f"{name}_{suffix}", label, unit, value, time))
    return entries

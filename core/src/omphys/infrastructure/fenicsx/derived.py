"""Write the fields a formulation derives from its solution (a stress from a displacement).

A formulation that defines ``derived_fields`` (see
:class:`~omphys.infrastructure.fenicsx.context.DerivedFields`) gets each of
them written after the solve to ``<stem>_<name>``, in the model's output
formats, the way the solved field is written
(:class:`~omphys.infrastructure.fenicsx.output.FieldOutput`), and its range
added to the field summaries of the run. In a transient step they are
evaluated once, at the final time. dolfinx is imported lazily.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from omphys.application.ports.simulation import FieldSummary, MeshedGeometry, SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import PhysicsSetup
from omphys.domain.study import Step
from omphys.infrastructure.fenicsx.context import DerivedField, FenicsxContext
from omphys.infrastructure.fenicsx.output import FieldOutput

RegionEntry = tuple[str, str | None, str, float, float | None]
"""A region quantity before it is labelled: name, region (``None``: total), unit, value, time."""


@dataclass(slots=True)
class DerivedOutput:
    """What :func:`write_derived_fields` wrote: files and one summary per field.

    ``quantities`` holds the region quantities of the state variables (ADR 0038):
    name, region (``None`` for the total), unit, value and time.
    """

    files: list[Path] = field(default_factory=list)
    summaries: list[FieldSummary] = field(default_factory=list)
    quantities: list[RegionEntry] = field(default_factory=list)

    def extend(self, other: DerivedOutput) -> None:
        """Add the files, summaries and quantities of another output."""
        self.files.extend(other.files)
        self.summaries.extend(other.summaries)
        self.quantities.extend(other.quantities)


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
) -> DerivedOutput:
    """Write the derived fields of one physics in one step, if its formulation has any.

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

    Raises
    ------
    SimulationError
        If the formulation fails to derive a field.
    """
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import load_formulation

    formulation = load_formulation(str(setup.interface.name))
    derive = getattr(formulation, "derived_fields", None)
    result = DerivedOutput()
    if derive is None:
        return result
    context = FenicsxContext(model, mesh, setup, step)
    context.fields = dict(fields or {})
    context.store.update(store or {})
    context.entity_maps = list(entity_maps or [])
    context.time.value = summary.time if summary.time is not None else now
    try:
        items: list[DerivedField] = derive(context, setup, states[str(setup.label)])
    except SimulationError as error:
        raise SimulationError(f"physics {setup.label}: {error}") from error
    for item in items:
        function = item.function
        function.name = item.name
        at = summary.time if summary.time is not None else 0.0
        with FieldOutput(
            output_dir,
            f"{stem}_{item.name}",
            function.function_space,
            item.name,
            model.output.formats,
        ) as output:
            output.write(function, at)
        result.files.extend(output.files)
        space = function.function_space
        local = function.x.array[: space.dofmap.index_map.size_local * space.dofmap.index_map_bs]
        comm = space.mesh.comm
        low = comm.allreduce(float(local.min(initial=float("inf"))), op=MPI.MIN)
        high = comm.allreduce(float(local.max(initial=float("-inf"))), op=MPI.MAX)
        result.summaries.append(
            FieldSummary(summary.physics, item.name, item.unit, low, high, summary.time)
        )
    return result

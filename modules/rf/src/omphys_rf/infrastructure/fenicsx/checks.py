"""What every physics of the module refuses when it is solved (ADR 0072)."""

from __future__ import annotations

from omphys.application.ports.simulation import SimulationError
from omphys.domain.physics import PhysicsSetup, Severity
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys_rf.domain.electromagnetic_waves import open_boundary_refusal


def check(context: FenicsxContext, setup: PhysicsSetup) -> None:
    """Refuse what the validation refuses, and an outer facet without a condition. Collective.

    Raises
    ------
    SimulationError
        For an error of the rules of the physics, or a bare outer facet.
    """
    import numpy as np
    from dolfinx import mesh
    from mpi4py import MPI

    interface = setup.interface
    found = [f for r in interface.rules for f in r(setup, context.model.geometry.space)]
    found += [f for r in interface.step_rules for f in r(setup, context.step)]
    found += [f for r in interface.model_rules for f in r(context.model, setup, context.step)]
    for finding in found:
        if finding.severity is Severity.ERROR:
            raise SimulationError(f"physics {setup.label}: {finding.message}", finding.path)

    faces = context.mesh.topology.dim - 1
    context.mesh.topology.create_connectivity(faces, faces + 1)
    outer = mesh.exterior_facet_indices(context.mesh.topology)
    given = [context.boundary_facets(c.boundaries) for c in setup.boundary_conditions]
    bare = np.setdiff1d(outer, np.concatenate([np.empty(0, np.int32), *given]))
    comm = context.mesh.comm
    if comm.allreduce(len(bare), op=MPI.SUM):
        names = [
            str(name)
            for name in context.outer_faces()
            if comm.allreduce(
                len(np.intersect1d(bare, context.boundary_facets([name]))), op=MPI.SUM
            )
        ]
        refusal = open_boundary_refusal(
            names or ["outer faces that no boundary or interface names"], setup
        )
        raise SimulationError(f"physics {setup.label}: {refusal}")

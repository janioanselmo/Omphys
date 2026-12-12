"""Supports of the mixed u-p form located again and again under MPI (a flaky CI failure).

The supports of the mixed form (ADR 0037) are located with dolfinx's
``locate_dofs_topological`` on two spaces (a sub-space of the mixed space and
its collapsed copy), which exchanges the degrees of freedom found on the other
processes (``remote=True``): a collective call, with neighbourhood
communication. Once in CI (PR #224, 11/12/2026, ``mpirun -n 2``) that call
failed on both processes, inside dolfinx, with ``ValueError: cannot create
std::vector larger than max_size()`` in
``test_mixed_l2_convergence_rates[axisymmetric-linear_elastic-0.4999]``: the
number of degrees of freedom received from the other process was garbage. It
passed on the rerun and did not come back in (11/12/2026, WSL2, MPICH 5.0.1,
dolfinx 0.11.0, ``mpirun -n 2``): 40 runs of that case alone, 6 runs of the
eight MMS cases with both processes pinned to one core, 5000 repetitions of
the same call on a mixed P2-P1 space, 2000 with communicators freed at
different moments on the two processes and 3000 back-to-back NBX consensus
rounds (``IndexMap``) pinned to one core. The rates of that test are the same
with 1 and 2 processes (u 2.97, p 2.10 against ``3 +- 0.25`` and ``> 1.8``),
so the failure was not a tolerance. Upstream, dolfinx hardened its NBX
consensus after 0.11.0 (FEniCS/dolfinx#4333), a suspect that this test cannot
prove.

This test runs the production supports (``_fixed_bc``, ``_component_bc``) many
times on one mesh and checks each result against an independent count made
without communication (the owned degrees of freedom of the collapsed space on
the held side, by coordinates): if the exchange goes wrong again it fails here,
with the repetition number, rather than inside an MMS study.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier, Quantity
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_solid.infrastructure.fenicsx import SolidFenicsxFormulation
from omphys_solid.infrastructure.fenicsx.formulation import _component_bc, _fixed_bc

pytestmark = pytest.mark.integration

REPETITIONS = 200

MODEL = """\
schema_version: 1
name: mixed_bc_mpi
geometry:
  space: 2d_axisymmetric
  regions: [body]
  boundaries: [fixed, fed]
  source:
    primitive: rectangle
    origin: [0.5 m, 0 m]
    size: [1 m, 1 m]
    sides: {fixed: xmin, fed: xmax}
mesh: {max_size: 0.0625 m}
materials:
  m: {regions: body, properties: {youngs_modulus: 10 Pa, poissons_ratio: 0.4999}}
physics:
  solid:
    type: solid_mechanics
    options: {formulation: mixed}
    discretization: {degree: 2}
    boundary_conditions:
      - {type: fixed, boundaries: fixed}
studies:
  main: {steps: [{type: stationary}]}
"""


def _owned_on_side(space: object, x0: float) -> int:
    """Owned degrees of freedom of a collapsed space at ``x = x0``, over all processes."""
    import numpy as np
    from mpi4py import MPI

    index_map = space.dofmap.index_map  # type: ignore[attr-defined]
    block = space.dofmap.index_map_bs  # type: ignore[attr-defined]
    points = space.tabulate_dof_coordinates()[: index_map.size_local]  # type: ignore[attr-defined]
    nodes = int(np.count_nonzero(np.isclose(points[:, 0], x0)))
    total: int = MPI.COMM_WORLD.allreduce(nodes * block, op=MPI.SUM)
    return total


def _owned(dofs: object, size_local: int) -> int:
    """Located degrees of freedom owned by this process, over all processes."""
    import numpy as np
    from mpi4py import MPI

    column = np.asarray(dofs[1])  # type: ignore[index]
    total: int = MPI.COMM_WORLD.allreduce(int(np.count_nonzero(column < size_local)))
    return total


def test_mixed_supports_are_located_consistently_again_and_again(
    write_model: Callable[[str, str], Path],
) -> None:
    from dolfinx import fem

    path = write_model("mixed_bc_mpi", MODEL)
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    mesh = GmshPrimitiveMesher().mesh(report.model, report.document.geometry.source, path.parent)
    setup = report.model.physics[0]
    step = report.model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(report.model, mesh, setup, step)
    space = SolidFenicsxFormulation().stationary(context, setup).space
    displacements = space.sub(0)
    collapsed, _ = displacements.collapse()
    expected = _owned_on_side(collapsed, 0.5)  # u_r and u_z on the held side
    radial, _ = displacements.sub(0).collapse()
    expected_radial = _owned_on_side(radial, 0.5)
    assert expected == 2 * expected_radial > 0
    fixed = (Identifier("fixed"),)
    size_local = collapsed.dofmap.index_map.size_local * collapsed.dofmap.index_map_bs
    radial_local = radial.dofmap.index_map.size_local * radial.dofmap.index_map_bs
    facets = context.facet_tags.find(context.facet_tag(Identifier("fixed")))
    for k in range(REPETITIONS):
        whole = fem.locate_dofs_topological(
            (displacements, collapsed), context.dimension - 1, facets
        )
        assert _owned(whole, size_local) == expected, k
        part = fem.locate_dofs_topological(
            (displacements.sub(0), radial), context.dimension - 1, facets
        )
        assert _owned(part, radial_local) == expected_radial, k
        _fixed_bc(context, displacements, fixed)
        _component_bc(context, displacements, 0, fixed, Quantity.of(0, "m"))

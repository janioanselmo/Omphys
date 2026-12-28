r"""Method of manufactured solutions for electromagnetic waves (CLAUDE.md, rule 6; ADR 0072).

The blocks come from the formulation itself, with every material property varying in space;
the test adds the manufactured source and, on the magnetic conductor, the tangential magnetic
field of the exact solution. That solution has no tangential part on the electric conductors.
Expected rate of the Nédélec elements of the first kind of degree k: k, for the field and for
its curl.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.backend import petsc_options
from omphys.infrastructure.fenicsx.complex_forms import ComplexPair
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.fields import solve_forms
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_rf.infrastructure.fenicsx import WAVES_FENICSX
from omphys_rf.infrastructure.fenicsx.medium import LIGHT_SPEED, MU_0

pytestmark = pytest.mark.integration

FREQUENCY = 1.0e8  # k0 = 2.1 rad/m on a cube of 1 m

MODEL = """\
schema_version: 1
name: mms
geometry:
  space: 3d
  regions: [box]
  boundaries: [metal, open]
  source:
    primitive: box
    size: [1 m, 1 m, 1 m]
    sides: {metal: [xmin, ymin, ymax, zmin, zmax], open: xmax}
mesh: {max_size: MAX_SIZE m}
materials:
  m:
    regions: box
    properties:
      relative_permittivity: {expression: "2 + x/1[m]"}
      dielectric_loss: {expression: "0.5 + 0.3*y/1[m]"}
      electrical_conductivity: {expression: "0.01[S/m]*(1 + z/1[m])"}
      relative_permeability: {expression: "1.5 + 0.5*z/1[m]"}
physics:
  waves:
    type: electromagnetic_waves
    discretization: {degree: DEGREE}
    parameters: {frequency: 100 MHz}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
      - {type: perfect_magnetic_conductor, boundaries: open}
    sources:  # a model needs one; the test puts the manufactured load in its place
      - {type: current_density, regions: box, current_density_real_x: 1 A/m^2}
studies:
  main: {steps: [{type: stationary}]}
"""


def _exact(x: Any) -> ComplexPair:
    """Peak electric field, in V/m: normal to the faces, but for the open one."""
    import ufl

    sx, sy, sz = (ufl.sin(ufl.pi * x[i]) for i in range(3))
    cx, half = ufl.cos(ufl.pi * x[0]), ufl.sin(ufl.pi * x[0] / 2)
    return ComplexPair(
        ufl.as_vector([sy * sz, half * sz, sx * sy]),
        ufl.as_vector([cx * sy * sz, half * sz * x[1], half * sy * (1 + x[1])]),
    )


def _errors(path: Path) -> tuple[float, list[float]]:
    """Solve on the mesh of ``path``; return its size and the L2 errors of the field and its curl.

    The size is that of the mean cell: Gmsh does not halve the cells when ``max_size`` is halved.
    """
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup, step = model.physics[0], model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    forms = WAVES_FENICSX.fields(context, setup)

    x = ufl.SpatialCoordinate(context.mesh)
    exact = _exact(x)
    omega = 2 * math.pi * FREQUENCY
    permittivity = ComplexPair(
        2 + x[0], -(0.5 + 0.3 * x[1]) - 0.01 * (1 + x[2]) * MU_0 * LIGHT_SPEED**2 / omega
    )
    turned = exact.map(lambda part: ufl.curl(part) / (1.5 + 0.5 * x[2]))
    source = turned.map(ufl.curl) - (omega / LIGHT_SPEED) ** 2 * permittivity * exact
    n = ufl.FacetNormal(context.mesh)
    for i, (part, tangential, sign) in enumerate(
        ((source.real, turned.real, 1), (source.imag, turned.imag, -1))
    ):
        v = ufl.TestFunction(forms.spaces[i])
        forms.L[i] = sign * (
            ufl.inner(part, v) * context.dx()
            - ufl.inner(ufl.cross(n, tangential), v) * context.ds(["open"])
        )
    u, _, _ = solve_forms(context, forms, step.solver, petsc_options(step.solver), "mms_")

    def norm(pairs: Any) -> float:
        total = sum(ufl.inner(a - b, a - b) for a, b in pairs)
        value = fem.assemble_scalar(context.form(total * context.dx()))
        return math.sqrt(context.mesh.comm.allreduce(value, op=MPI.SUM))

    parts = list(zip(u, (exact.real, exact.imag), strict=True))
    cells = context.mesh.topology.index_map(3).size_global
    size = float(cells ** (-1 / 3))
    return size, [norm(parts), norm([(ufl.curl(a), ufl.curl(b)) for a, b in parts])]


@pytest.mark.parametrize(("degree", "sizes"), [(1, (0.25, 0.125)), (2, (0.25, 0.18))])
def test_the_rates(
    degree: int, sizes: tuple[float, float], write_model: Callable[[str, str], Path]
) -> None:
    (h, coarse), (finer, fine) = (
        _errors(
            write_model(
                f"mms{size}",
                MODEL.replace("MAX_SIZE", str(size)).replace("DEGREE", str(degree)),
            )
        )
        for size in sizes
    )
    rates = [math.log(a / b) / math.log(h / finer) for a, b in zip(coarse, fine, strict=True)]
    print(f"waves MMS, degree {degree}: errors {coarse}, {fine}, rates {rates}")
    assert min(rates) > degree - 0.1
    assert max(rates) < degree + 0.4  # more would say that the coarse mesh is too coarse

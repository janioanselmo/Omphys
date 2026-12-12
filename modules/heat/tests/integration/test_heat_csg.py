"""Steady conduction in a hollow sphere built from shapes (ADR 0046), against the radial solution.

The wall between r_i = 1 cm (400 K) and r_o = 2 cm (300 K) is built in 3d as a
difference of two spheres (boundaries named ``hole.outer`` and
``ball.outer``) and in 2d_axisymmetric as an annulus centred on the axis.
The exact temperature is T(r) = T_o + (T_i - T_o) (1/r - 1/r_o) / (1/r_i - 1/r_o),
and the heat flow Q = 4 pi k (T_i - T_o) / (1/r_i - 1/r_o).

- ``omphys run`` end to end: the run manifest carries the mapping of the
  shapes (expression, sides, exact volume and areas).
- P2 on two meshes: the weighted L2 error falls by about 4 as h halves (the
  straight facets cut the spheres short by O(h^2), which bounds the order):
  3d 4.2e-2 -> 1.0e-2 (h = 4, 2 mm), 2d_axisymmetric 7.1e-3 -> 1.8e-3
  (h = 2, 1 mm). The flow from the gradient on the inner sphere converges
  more slowly: 3d 216 -> 241 W, 2d_axisymmetric 244 -> 249 W (exact 251 W).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

R_I, R_O, T_I, T_O, K = 0.01, 0.02, 400.0, 300.0, 10.0

SOURCES = {
    "3d": """\
    shapes:
      ball: {primitive: sphere, radius: 2 cm}
      hole: {primitive: sphere, radius: 1 cm}
    regions: {wall: {difference: [ball, hole]}}
    boundaries: {inside: hole.outer, outside: ball.outer}""",
    "2d_axisymmetric": """\
    primitive: annulus
    inner_radius: 1 cm
    outer_radius: 2 cm
    sides: {inside: inner, outside: outer}""",
}

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [wall]
  boundaries: [inside, outside]
  source:
{source}
mesh: {{max_size: {max_size} m}}
materials:
  steel: {{regions: wall, properties: {{thermal_conductivity: 10 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: inside, temperature: 400 K}}
      - {{type: temperature, boundaries: outside, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _write(write_model: Callable[[str, str], Path], space: str, max_size: float) -> Path:
    name = f"hollow_{space}_{round(1e5 * max_size)}"
    text = MODEL.format(name=name, space=space, source=SOURCES[space], max_size=max_size)
    return write_model(name, text)


def _error(path: Path) -> tuple[float, float]:
    """Relative weighted L2 error of T - T_o and the heat flow through ``inside`` (W)."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    forms = HeatFenicsxFormulation(2).stationary(context, setup)
    problem = LinearProblem(
        forms.a,
        forms.L,
        bcs=forms.bcs,
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"{model.name}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    r = ufl.sqrt(ufl.dot(x, x))
    exact = T_O + (T_I - T_O) * (1 / r - 1 / R_O) / (1 / R_I - 1 / R_O)
    weight = 2 * math.pi * x[0] if context.axisymmetric else 1.0
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 8})
    comm = domain.comm

    def total(form: object) -> float:
        value: float = comm.allreduce(fem.assemble_scalar(fem.form(form)), op=MPI.SUM)
        return value

    error = np.sqrt(total((uh - exact) ** 2 * weight * dx))
    scale = np.sqrt(total((exact - T_O) ** 2 * weight * dx))
    n = ufl.FacetNormal(domain)
    # Into the wall through the inner sphere (n points to the centre); ds is weighted.
    flow = total(K * ufl.dot(ufl.grad(uh), n) * context.ds([Identifier("inside")]))
    return float(error / scale), flow


@pytest.mark.parametrize(
    ("space", "sizes", "bound", "flow_rel"),
    [("3d", (0.004, 0.002), 1.5e-2, 6e-2), ("2d_axisymmetric", (0.002, 0.001), 2e-3, 2e-2)],
)
def test_hollow_sphere_converges_to_the_radial_solution(
    space: str,
    sizes: tuple[float, float],
    bound: float,
    flow_rel: float,
    write_model: Callable[[str, str], Path],
) -> None:
    coarse, q_coarse = _error(_write(write_model, space, sizes[0]))
    fine, q_fine = _error(_write(write_model, space, sizes[1]))
    flow = 4 * math.pi * K * (T_I - T_O) / (1 / R_I - 1 / R_O)
    assert fine < bound, (coarse, fine)
    assert coarse / fine > 3.0, (coarse, fine)
    # The flow from the gradient on the boundary converges more slowly.
    assert abs(q_fine - flow) < abs(q_coarse - flow), (q_coarse, q_fine, flow)
    assert q_fine == pytest.approx(flow, rel=flow_rel), (q_coarse, q_fine, flow)


def test_hollow_sphere_runs_end_to_end(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    path = _write(write_model, "3d", 0.004)
    report = run(path, shared_dir / "hollow")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(T_O, abs=1e-6)
    assert field.maximum == pytest.approx(T_I, abs=1e-6)
    geometry = report.manifest["geometry"]
    assert geometry["source"] == "csg"
    assert geometry["regions"]["wall"]["expression"] == {"difference": ["ball", "hole"]}
    assert geometry["regions"]["wall"]["volume_m3"] == pytest.approx(
        4 / 3 * math.pi * (R_O**3 - R_I**3), rel=1e-6
    )
    assert geometry["boundaries"]["inside"] == {
        "sides": ["hole.outer"],
        "faces": 1,
        "area_m2": pytest.approx(4 * math.pi * R_I**2, rel=1e-6),
    }

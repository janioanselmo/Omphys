"""Element degree chosen in the model file (``discretization: {degree: p}``, ADR 0017).

The backend loads the published formulation, which builds the temperature's
space with the model's degree; nothing is monkeypatched here.

- MMS in 2D with the source and the fixed temperatures written as expressions
  in the model file, solved with the published formulation: L2 rates
  P1 -> 2, P2 -> 3, P3 -> 4.
- ``omphys run`` end to end: a quadratic temperature in 2D is reproduced by P2
  at every node, and a cubic one by P3 (and not by P2);
  the lossless VTX file is read back at the field's own degree, and the run
  manifest records the degree.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.backend import _solve_linear
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HEAT_FENICSX

pytestmark = pytest.mark.integration

ReadVtx = Callable[[Path, str], list[dict[str, Any]]]

# -- MMS: T = 300 + 50 sin(pi x) sin(pi y) + 30 x^2 (K, x and y in m) on the unit square, k = 2.

SX, SY = "sin(pi*x/1[m])", "sin(pi*y/1[m])"
EXACT = f"300[K] + 50[K]*{SX}*{SY} + 30[K]*(x/1[m])^2"

MMS = f"""\
schema_version: 1
name: mms_degree
geometry:
  space: 2d
  regions: [square]
  boundaries: [sides]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{{{sides: [xmin, xmax, ymin, ymax]}}}}
mesh: {{{{max_size: {{max_size}} m}}}}
materials:
  m: {{{{regions: square, properties: {{{{thermal_conductivity: 2 W/(m*K)}}}}}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{{{degree: {{degree}}}}}}
    boundary_conditions:
      - {{{{type: temperature, boundaries: sides, temperature: {{{{expression: "{EXACT}"}}}}}}}}
    sources:
      - type: heat_source
        regions: square
        power_density:
          expression: "2[W/(m*K)] * (100[K/m^2]*pi^2*{SX}*{SY} - 60[K/m^2])"
studies:
  main: {{{{steps: [{{{{type: stationary}}}}]}}}}
"""


def _mms_error(path: Path, degree: int) -> tuple[float, int]:
    """Solve with the published formulation; return the L2 error and the unknowns."""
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
    assert context.degree == degree
    forms = HEAT_FENICSX.stationary(context, setup)
    assert forms.space.ufl_element().embedded_superdegree == degree
    uh = _solve_linear(forms, {"ksp_type": "preonly", "pc_type": "lu"}, f"mms_deg{degree}_")
    x = ufl.SpatialCoordinate(context.mesh)
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + 30 * x[0] ** 2
    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0), (3, 4.0)])
def test_convergence_rate_follows_the_degree_in_the_model_file(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    errors, unknowns = [], []
    for divisions in (8, 16, 32):
        text = MMS.format(max_size=1 / divisions, degree=degree)
        error, dofs = _mms_error(write_model(f"mms_deg{degree}_{divisions}", text), degree)
        errors.append(error)
        unknowns.append(dofs)
    # h ~ N^(-1/2) in 2D, so error ~ N^(-rate/2).
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    print(f"MMS P{degree} from the model file: rate {rate:.3f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)


# -- quadratic in 2D: T = 300 + 10 (x^2 + x y) K, -k lap T = -40 W/m^3 with k = 2 W/(m*K).

QUADRATIC = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [square]
  boundaries: [sides]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{sides: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: 0.25 m}}
materials:
  m: {{regions: square, properties: {{thermal_conductivity: 2 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - type: temperature
        boundaries: sides
        temperature: {{expression: "300[K] + 10[K/m^2]*(x^2 + x*y)"}}
    sources:
      - {{type: heat_source, regions: square, power_density: -40 W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def quadratic(points: np.ndarray) -> np.ndarray:
    x, y = points[:, 0], points[:, 1]
    return 300 + 10 * (x**2 + x * y)


def test_p2_from_the_model_file_reproduces_a_quadratic_temperature(
    write_model: Callable[[str, str], Path], shared_dir: Path, vtx_steps: ReadVtx
) -> None:
    out = shared_dir / "p2"
    report = run(write_model("quadratic_p2", QUADRATIC.format(name="q2", degree=2)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["physics"]["heat"]["discretization"] == {"degree": 2}
    [field] = report.result.fields
    assert field.minimum == pytest.approx(300.0, rel=1e-13)
    assert field.maximum == pytest.approx(320.0, rel=1e-13)

    [step] = vtx_steps(out / "main_heat.bp", "temperature")
    np.testing.assert_allclose(step["temperature"], quadratic(step["geometry"]), rtol=1e-12)


def test_p1_from_the_model_file_has_one_unknown_per_vertex(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    out = shared_dir / "p1"
    report = run(write_model("quadratic_p1", QUADRATIC.format(name="q1", degree=1)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None and report.mesh is not None
    assert report.result.info["unknowns"] == report.mesh.vertices
    assert not (out / "main_heat.bp").exists()  # P1 is the geometry's degree: XDMF only
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["physics"]["heat"]["discretization"] == {"degree": 1}


# -- cubic in 2D: T = 300 + 10 (x^2 y + y^3) K, lap T = 8 y * 10 K/m^3, so with k = 2 W/(m*K)
#    the source is -160 y W/m^4. (In 1D, Galerkin solutions of -k T'' = Q are exact at the
#    Lobatto nodes, so a 1D wall would not tell P2 from P3.)

CUBIC = QUADRATIC.replace(
    '"300[K] + 10[K/m^2]*(x^2 + x*y)"', '"300[K] + 10[K/m^3]*(x^2*y + y^3)"'
).replace("power_density: -40 W/m^3", 'power_density: {{expression: "-160[W/m^4]*y"}}')


def cubic(points: np.ndarray) -> np.ndarray:
    x, y = points[:, 0], points[:, 1]
    return 300 + 10 * (x**2 * y + y**3)


@pytest.mark.parametrize(("degree", "exact"), [(2, False), (3, True)])
def test_p3_from_the_model_file_reproduces_a_cubic_temperature(
    degree: int,
    exact: bool,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    vtx_steps: ReadVtx,
) -> None:
    assert CUBIC != QUADRATIC
    out = shared_dir / f"cubic{degree}"
    path = write_model(f"cubic{degree}", CUBIC.format(name=f"cubic{degree}", degree=degree))
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    assert report.manifest["physics"]["heat"]["discretization"] == {"degree": degree}

    [step] = vtx_steps(out / "main_heat.bp", "temperature")
    error = np.max(np.abs(step["temperature"] - cubic(step["geometry"])))
    print(f"cubic, P{degree}: largest nodal error {error:.3g} K")
    if exact:
        assert error < 1e-10, error
    else:
        assert error > 1e-5, error  # the cubic is not in the P2 space

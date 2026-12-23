"""Eigenvalues of the Laplacian through a generic ``pde`` (ADR 0051, verification item 1).

The pure eigenproblem ``-div(grad u) = lambda u`` with ``u = 0`` on the boundary is
an ``eigenvalue`` step of a ``pde`` with ``d_a = 1 s/m^2`` and ``c = 1`` (source
unit 1/m^2): its decay rate in 1/s is numerically the eigenvalue of the operator.

- Unit square: ``lambda = pi^2 (m^2 + n^2)``; the first four (2, 5, 5, 8 times
  ``pi^2``) converge as ``h^(2p)`` (P1 -> 2, P2 -> 4) on three meshes.
- The double eigenvalue (1, 2)/(2, 1) is checked as an eigenspace: both exact
  modes lie in the span of the two computed ones (an M-orthogonal projection),
  while the first exact mode does not.
- Unit cube: ``lambda_1 = 3 pi^2`` (P2).
- Solver settings (``solver.tolerance``, ``max_iterations``, ``options``) reach
  SLEPc (a target and shift given as raw options move the modes found) and are
  copied to the manifest's ``engine.eigensolver``; the modes go to
  ``<name>_eigenvalues.csv``.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [edge]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{edge: {sides}}}
mesh: {{max_size: {h} m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients: {{damping: 1 s/m^2, diffusion: 1}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: edge, u: 0}}
studies:
  modes: {{steps: [{{type: eigenvalue, modes: {modes}{extra}}}]}}
"""

SQUARE = {
    "space": "2d",
    "primitive": "rectangle",
    "size": "[1 m, 1 m]",
    "sides": "[xmin, xmax, ymin, ymax]",
}
CUBE = {
    "space": "3d",
    "primitive": "box",
    "size": "[1 m, 1 m, 1 m]",
    "sides": "[xmin, xmax, ymin, ymax, zmin, zmax]",
}
SQUARE_EXACT = [math.pi**2 * k for k in (2, 5, 5, 8)]


def _text(
    name: str, geometry: dict[str, str], h: float, degree: int, modes: int, extra: str = ""
) -> str:
    return MODEL.format(name=name, h=h, degree=degree, modes=modes, extra=extra, **geometry)


def _run(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report


@pytest.mark.parametrize(
    ("degree", "sizes", "rate"), [(1, (0.1, 0.05, 0.025), 2.0), (2, (0.2, 0.1, 0.05), 4.0)]
)
def test_square_eigenvalues_converge_at_h_to_the_2p(
    degree: int,
    sizes: tuple[float, ...],
    rate: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    errors = []
    for h in sizes:
        name = f"square_p{degree}_{round(1 / h)}"
        report = _run(write_model(name, _text(name, SQUARE, h, degree, 4)), shared_dir / name)
        values = [m.eigenvalue for m in report.result.modes]
        assert all(m.residual < 1e-8 and m.kind == "eigenvalue" for m in report.result.modes)
        errors.append([abs(v - e) / e for v, e in zip(values, SQUARE_EXACT, strict=True)])
    observed = [[math.log2(errors[i][j] / errors[i + 1][j]) for j in range(4)] for i in range(2)]
    print(f"Laplacian square P{degree}: errors {errors}, rates {observed}")
    assert min(min(row) for row in observed) > rate - 0.3
    assert errors[-1][0] < (1e-3 if degree == 1 else 5e-6)


def test_cube_first_eigenvalue(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    exact = 3 * math.pi**2
    errors = []
    for h in (0.25, 0.125):
        name = f"cube_{round(1 / h)}"
        report = _run(write_model(name, _text(name, CUBE, h, 2, 1)), shared_dir / name)
        errors.append(abs(report.result.modes[0].eigenvalue - exact) / exact)
    print(f"Laplacian cube P2: errors {errors}, rate {math.log2(errors[0] / errors[1]):.2f}")
    assert errors[1] < 1e-3
    assert math.log2(errors[0] / errors[1]) > 3.5


def test_double_eigenvalue_as_an_eigenspace(write_model: Callable[[str, str], Path]) -> None:
    import numpy as np
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix

    from omphys.application.ports.eigen import EigenRequest
    from omphys.domain.study import Eigenvalue, Normalization
    from omphys.infrastructure.fenicsx import FenicsxContext
    from omphys.infrastructure.fenicsx.eigen import SlepcEigenSolver, normalise_mode
    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
    from omphys.interfaces.api import validate
    from omphys_pde.infrastructure.fenicsx import PDE_FENICSX

    path = write_model("square_space", _text("square_space", SQUARE, 0.1, 2, 3))
    report = validate(path)
    assert report.model is not None and report.document is not None
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    step = model.studies[0].steps[0]
    assert isinstance(step, Eigenvalue)
    setup = model.physics[0]
    context = FenicsxContext(model, mesh, setup, step)
    formulation = PDE_FENICSX
    forms = formulation.stationary(context, setup)
    k = assemble_matrix(fem.form(forms.a), bcs=forms.bcs, diag=1.0)
    k.assemble()
    m = assemble_matrix(
        fem.form(formulation.mass(context, setup, forms.space)), bcs=forms.bcs, diag=0.0
    )
    m.assemble()
    pairs = SlepcEigenSolver().solve(k, m, EigenRequest(3, -1e-3, prefix="space_"))
    assert pairs.values[1] == pytest.approx(5 * math.pi**2, rel=1e-3)
    assert pairs.values[2] == pytest.approx(5 * math.pi**2, rel=1e-3)
    basis = list(pairs.vectors[1:])
    for vector in basis:
        normalise_mode(vector, m, Normalization.MASS)

    def outside(expression: Callable[[Any], Any]) -> float:
        """M-norm of what is left of an exact mode after projecting it on the basis."""
        exact = fem.Function(forms.space)
        exact.interpolate(lambda x: expression(x))
        e = m.createVecRight()  # not exact.x.petsc_vec, which waits for the cyclic collector
        e.array[:] = exact.x.array[: e.getLocalSize()]
        me = m.createVecLeft()
        m.mult(e, me)
        size = math.sqrt(e.dot(me))
        rest = e.copy()
        for phi in basis:
            rest.axpy(-phi.dot(me), phi)
        m.mult(rest, me)
        return math.sqrt(max(rest.dot(me), 0.0)) / size

    first = outside(lambda x: np.sin(np.pi * x[0]) * np.sin(2 * np.pi * x[1]))
    second = outside(lambda x: np.sin(2 * np.pi * x[0]) * np.sin(np.pi * x[1]))
    mixed = outside(
        lambda x: (
            np.sin(np.pi * x[0]) * np.sin(2 * np.pi * x[1])
            + np.sin(2 * np.pi * x[0]) * np.sin(np.pi * x[1])
        )
    )
    lowest = outside(lambda x: np.sin(np.pi * x[0]) * np.sin(np.pi * x[1]))
    print(f"eigenspace (1,2)/(2,1): left outside {first:.2e}, {second:.2e}, {mixed:.2e}")
    assert max(first, second, mixed) < 1e-2
    assert lowest > 0.99  # orthogonal to the eigenspace


def _rows(folder: Path, name: str) -> list[dict[str, str]]:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with (folder / f"{name}_eigenvalues.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result


def test_solver_settings_reach_the_eigensolver_and_the_manifest(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    extra = (
        ", solver: {tolerance: 1e-12, max_iterations: 300,"
        " options: {eps_target: 45, st_shift: 45, eps_ncv: 20}}"
    )
    name = "square_options"
    report = _run(write_model(name, _text(name, SQUARE, 0.1, 2, 2, extra)), shared_dir / name)
    values = [m.eigenvalue for m in report.result.modes]
    print(f"modes around 45 1/s: {values}")
    assert values == pytest.approx([5 * math.pi**2] * 2, rel=1e-3)  # not 2 pi^2: moved
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["tolerance"] == 1e-12 and settings["max_iterations"] == 300
    assert settings["options"] == {"eps_target": "45", "st_shift": "45", "eps_ncv": "20"}
    assert (settings["study"], settings["step"], settings["physics"]) == ("modes", 1, "eq")
    assert settings["problem"] == "symmetric_definite"
    rows = _rows(shared_dir / name, name)
    assert [r["mode"] for r in rows] == ["1", "2"]
    assert rows[0]["kind"] == "eigenvalue" and rows[0]["eigenvalue_unit"] == "1/s"
    assert float(rows[0]["eigenvalue"]) == values[0]
    assert float(rows[0]["time_constant_s"]) == pytest.approx(1 / values[0])
    assert rows[0]["frequency_Hz"] == "" and rows[0]["flag"] == ""
    assert str(shared_dir / name / f"{name}_eigenvalues.csv") in report.manifest["files"]


def test_default_settings_find_the_lowest_modes(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "square_defaults"
    report = _run(write_model(name, _text(name, SQUARE, 0.1, 2, 1)), shared_dir / name)
    [settings] = report.manifest["engine"]["eigensolver"]
    assert (settings["tolerance"], settings["max_iterations"], settings["options"]) == (
        1e-10,
        1000,
        {},
    )
    assert report.result.modes[0].eigenvalue == pytest.approx(2 * math.pi**2, rel=1e-3)

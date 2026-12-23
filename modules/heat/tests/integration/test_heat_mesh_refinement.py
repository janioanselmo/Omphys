"""Local mesh refinement at a re-entrant corner (RF-05), against the singular solution.

The L-shaped plate of ``examples/thermal/reentrant_corner``: with ``phi`` the angle
from the diagonal opposite to the notch, ``T = 300 K + 100 K r^(2/3) cos(2 phi/3)``
is harmonic, 300 K on the faces of the notch, and its gradient grows as
``r^(-1/3)`` at the corner. On uniform meshes the H1 error of P1 elements falls
only as N^(-1/3) (N unknowns); on meshes graded towards the corner, as the
refinement makes, N^(-1/2) is recovered. Relative errors measured:

- uniform, 399 -> 1482 -> 5706 unknowns: H1 6.7e-2 -> 4.4e-2 -> 2.8e-2 (N^-0.34),
  L2 3.8e-3 -> 1.6e-3 -> 6.4e-4;
- graded, 261 -> 1034 -> 4433 unknowns: H1 4.2e-2 -> 2.1e-2 -> 1.0e-2 (N^-0.49),
  L2 1.3e-3 -> 3.1e-4 -> 7.7e-5.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest
import yaml

from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

EXAMPLE = Path(__file__).parents[4] / "examples" / "thermal" / "reentrant_corner" / "model.yaml"


def _errors(path: Path) -> tuple[int, float, float]:
    """Unknowns, relative L2 error and relative H1-seminorm error."""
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
    forms = HeatFenicsxFormulation(1).stationary(context, setup)
    problem = LinearProblem(
        forms.a,
        forms.L,
        bcs=forms.bcs,
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix="corner_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    x = ufl.SpatialCoordinate(context.mesh)
    r2 = x[0] ** 2 + x[1] ** 2
    rise = 100 * r2 ** (1 / 3) * ufl.cos(2 / 3 * ufl.atan2(x[1] - x[0], x[0] + x[1]))
    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})

    def norm(value: object) -> float:
        local = fem.assemble_scalar(fem.form(ufl.inner(value, value) * dx))
        return math.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM))

    difference = uh - 300 - rise
    dofs = uh.function_space.dofmap.index_map.size_global
    return (
        dofs,
        norm(difference) / norm(rise),
        norm(ufl.grad(difference)) / norm(ufl.grad(rise)),
    )


def _study(
    write_model: Callable[[str, str], Path], meshes: list[dict[str, object]], name: str
) -> list[tuple[int, float, float]]:
    found = []
    for level, mesh in enumerate(meshes):
        data = yaml.safe_load(EXAMPLE.read_text(encoding="utf-8"))
        data["mesh"] = mesh
        found.append(_errors(write_model(f"{name}_{level}", yaml.safe_dump(data))))
        print(name, mesh, *found[-1])
    return found


def _order(study: list[tuple[int, float, float]]) -> float:
    """Exponent p of the H1 error ~ N^(-p) between the first and the last mesh."""
    (first, _, coarse), (last, _, fine) = study[0], study[-1]
    return math.log(coarse / fine) / math.log(last / first)


def test_refining_the_corner_beats_uniform_refinement(
    write_model: Callable[[str, str], Path],
) -> None:
    def corner(max_size: float) -> dict[str, object]:
        size = max_size**2 / 10  # towards the corner twice as fast as max_size
        box = [[f"{-size} m", f"{-size} m"], [f"{size} m", f"{size} m"]]
        zone = {"box": box, "size": f"{size} m", "transition": "1 m"}
        return {"max_size": f"{max_size} m", "refinements": {"corner": zone}}

    uniform = _study(write_model, [{"max_size": f"{h} m"} for h in (0.1, 0.05, 0.025)], "uniform")
    graded = _study(write_model, [corner(h) for h in (0.3, 0.15, 0.075)], "graded")
    # The finest graded mesh has fewer unknowns than the finest uniform one, and less error.
    assert graded[-1][0] < uniform[-1][0]
    assert graded[-1][1] < 0.5 * uniform[-1][1]
    assert graded[-1][2] < 0.5 * uniform[-1][2]
    assert _order(uniform) == pytest.approx(1 / 3, abs=0.06)
    assert _order(graded) > 0.43


def test_the_example_runs(shared_dir: Path) -> None:
    report = run(EXAMPLE, shared_dir / "corner")
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest["geometry"]["refinements"]["corner"]["size_m"] == 0.001
    assert report.result is not None
    [probe] = report.result.probes
    assert probe.minimum == pytest.approx(300 + 100 * (0.01 * math.sqrt(2)) ** (2 / 3), abs=0.03)
    [energy] = [q for q in report.result.region_quantities if q.region is None]
    assert energy.value == pytest.approx(18362.27, rel=1e-3)  # 1e4 K^2 4/9 int r^(-2/3) dA

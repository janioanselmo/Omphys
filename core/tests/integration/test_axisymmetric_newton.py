"""Newton's method of one physics about an axis, with a term in 1/r (ADR 0018).

A source that varies in space raises the quadrature degree that UFL estimates for the residual
(12) above that of its derivative (9), and w / r^2 differs between the two rules. With its own
degree the Jacobian is not the derivative, and Newton's method converges linearly.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytest.importorskip("dolfinx")
pytest.importorskip("omphys_pde")
pytestmark = pytest.mark.integration

SOURCE = "30*(r/1[m])^3*(1 + sin(pi*z/1[m]))*(1 + (r/1[m])^3)*1[K/m^2]"
MODEL = f"""\
schema_version: 1
name: round
geometry:
  space: 2d_axisymmetric
  regions: [body]
  boundaries: [side]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{side: xmax}}}}
mesh: {{max_size: 0.25 m}}
materials: {{}}
physics:
  wave:
    type: pde
    discretization: {{degree: 2}}
    equation:
      field: w
      unit: K
      source_unit: K/m^2
      form: weak
      weak:
        - {{expression: "-inner(grad(w), grad(test(w)))"}}
        - {{expression: "-w*test(w)/r^2 - 0.1[1/(K^2*m^2)]*w^3*test(w)"}}
        - {{expression: "{SOURCE}*test(w)"}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: side, w: 0 K}}
studies:
  main: {{steps: [{{type: stationary, solver: {{relative_tolerance: 1e-10}}}}]}}
"""


def test_a_term_in_the_inverse_of_the_radius_keeps_quadratic_convergence(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver

    counts: list[int] = []
    solve = NewtonSolver.solve

    def counted(newton: NewtonSolver) -> int:
        counts.append(solve(newton))
        return counts[-1]

    monkeypatch.setattr(NewtonSolver, "solve", counted)
    comm = MPI.COMM_WORLD
    folder = Path(comm.bcast(str(tmp_path_factory.mktemp("round")) if comm.rank == 0 else None))
    if comm.rank == 0:
        (folder / "model.yaml").write_text(MODEL, encoding="utf-8")
    comm.barrier()
    report = run(folder / "model.yaml", folder / "out")
    assert report.ok, [str(p) for p in report.problems]
    print(counts)
    assert max(counts) <= 4  # 6 with its own degree

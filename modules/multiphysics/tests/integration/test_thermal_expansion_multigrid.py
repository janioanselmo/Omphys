"""An elastic member of a coupled group solved by CG and GAMG (ADR 0018).

A clamped bar heated by a source that grows with time, and pulled across at its end. The
solid gets the rigid-body motions as near-null space, and, its residual being
affine in the displacement, also keeps its matrix from step to step: the two are
checked together, since the multigrid is kept with the matrix. Iterations are
bounded under refinement and below those without the motions; the fields are
those of the direct solver and those with the matrix assembled at every solve.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.near_nullspace import NearNullspace
from omphys.interfaces.api import run
from omphys_solid.infrastructure.fenicsx.formulation import SolidFenicsxFormulation

pytestmark = pytest.mark.integration

STEPS = 5

MODEL = """\
schema_version: 1
name: bar
geometry:
  space: 2d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: rectangle, size: [4 m, 1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: bar
    properties:
      youngs_modulus: 200 MPa
      poissons_ratio: 0.3
      density: 1000 kg/m^3
      thermal_expansion_coefficient: 1.0e-4 1/K
      thermal_conductivity: 50 W/(m*K)
      heat_capacity: 100 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
    sources:
      - {{type: heat_source, power_density: {{expression: "1e7[W/m^3]*t/1[s]*x/1[m]"}}}}
  solid:
    type: solid_mechanics
    discretization: {{degree: 1}}
{dynamics}    boundary_conditions:
      - type: prescribed_displacement
        boundaries: left
        displacement_x: 0 m
        displacement_y: 0 m
      - {{type: traction, boundaries: right, traction_y: 10 kPa}}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: 300 K
studies:
  main:
    steps:
      - type: transient
        span: {{end: 0.05 s, step: 0.01 s}}
        coupling: {{tolerance: 1e-9, max_iterations: 30}}
        solver: {{linear_solver: {solver}, relative_tolerance: 1e-10}}
probes:
  end: {{point: [4 m, 0.5 m]}}
  middle: {{point: [2 m, 0.9 m]}}
"""


@pytest.mark.parametrize("dynamic", [False, True], ids=["quasi-static", "dynamic"])
def test_an_affine_solid_keeps_its_matrix_with_the_rigid_body_motions(
    dynamic: bool,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from omphys.infrastructure.fenicsx import coupled

    members: dict[str, Any] = {}
    build = coupled._Member.compile

    def compiled(self: Any, *args: Any) -> None:
        build(self, *args)
        members[self.label] = self

    monkeypatch.setattr(coupled._Member, "compile", compiled)

    def solve(name: str, h: float, solver: str) -> tuple[list[float], float, Any]:
        """Displacements at the probes, CG iterations per solve of the solid, its reuse."""
        dynamics = "    dynamics: dynamic\n" if dynamic else ""
        text = MODEL.format(h=h, solver=solver, dynamics=dynamics)
        out = shared_dir / name
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        [entry] = report.result.info["coupling"]
        rows = probe_rows(out / "main_solid_probes.csv")
        values = [float(r[f"displacement[{i}] [m]"]) for r in rows for i in (0, 1)]
        solid = members["solid"]
        attached = isinstance(solid.newton.preconditioner, NearNullspace)
        modes = solid.newton.problem.A.getNearNullSpace()
        assert attached == (len(modes.getVecs() if modes else []) == 3)
        assert attached == name.startswith(("kept", "fresh"))
        counts = solid.newton.statistics
        return values, counts.linear_iterations / counts.iterations, entry.get("affine", {})

    most = []
    for h in (0.2, 0.1, 0.05):
        direct, _, _ = solve(f"direct_{h}", h, "direct")
        kept, iterations, reuse = solve(f"kept_{h}", h, "iterative")
        size = max(map(abs, direct))
        assert size > 1e-4
        assert kept == pytest.approx(direct, abs=1e-6 * size)
        assert reuse["solid"]["jacobian_assemblies"] == 1  # and one multigrid
        assert reuse["solid"]["jacobian_evaluations"] >= STEPS
        most.append(iterations)
    with monkeypatch.context() as patch:
        patch.setattr(coupled, "keep_affine", lambda *_: None)
        fresh, again, none = solve("fresh", h, "iterative")
    assert none == {}
    assert again == pytest.approx(iterations, rel=0.1)
    assert kept == pytest.approx(fresh, abs=1e-7 * size)
    monkeypatch.setattr(SolidFenicsxFormulation, "near_nullspace", lambda *_: None)
    _, without, _ = solve("plain", h, "iterative")
    print(f"dynamic {dynamic}: {most} CG iterations per solve, {without} without the motions")
    assert max(most) <= 20
    assert most[-1] < without


def test_a_run_leaves_no_solver_option_to_the_next_one(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The solid alone, under the same names, would be solved to the group's residual norm."""
    from petsc4py import PETSc

    given = "omphys_test_given_by_the_user"
    PETSc.Options().setValue(given, "1")
    try:
        before = PETSc.Options().getAll()
        text = MODEL.format(h=0.2, solver="iterative", dynamics="")
        report = run(write_model("options", text), shared_dir / "options")
        assert report.ok, [str(p) for p in report.problems]
        assert PETSc.Options().getAll() == before
        assert before[given] == "1"
    finally:
        PETSc.Options().delValue(given)

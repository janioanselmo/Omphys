"""Newton's method of a linear solid about an axis in a segregated group (ADR 0018).

A body force that varies in space raises the quadrature degree that UFL estimates for the residual
(12) above that of its derivative (7), and the hoop terms in 1/r differ between the two rules. The
Jacobian takes the degree of the residual:

- a solid with a periodic condition, or with an elastic interface, takes the iterations of a linear
  problem (14 and 12 on this mesh with its own degree);
- a solid whose matrix is kept (ADR 0018, affine members) satisfies the residual that is reported,
  so the segregated loop gives the fields of the monolithic group.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytest.importorskip("omphys_heat")
pytest.importorskip("omphys_multiphysics")
pytestmark = pytest.mark.integration

PERIODIC = """\
constraints:
  repeated: {type: periodic, source: bottom, target: top, translation: [0 m, 1 m]}
"""
JOINT = """
      - type: elastic_interface
        boundaries: joint
        normal_stiffness: 10 N/m^3
        tangential_stiffness: 4 N/m^3"""
READS = """
    sources:
      - type: heat_source
        regions: [lower, upper]
        power_density: {expression: "10[W/m^4]*displacement_r"}"""
FORCE = "0.3*(r/1[m])^3*sin(2*pi*z/1[m])*(1 + (r/1[m])^3)*1[N/m^3]"
MODEL = f"""\
schema_version: 1
name: round
geometry:
  space: 2d_axisymmetric
  regions: [lower, upper]
  boundaries: [bottom, top, side]
  interfaces: {{joint: {{between: [lower, upper]}}}}
  source:
    shapes:
      low: {{primitive: rectangle, size: [1 m, 0.5 m]}}
      high: {{primitive: rectangle, origin: [0 m, 0.5 m], size: [1 m, 0.5 m]}}
    regions: {{lower: low, upper: high}}
    boundaries: {{bottom: low.ymin, top: high.ymax, side: [low.xmax, high.xmax]}}
mesh: {{max_size: 0.25 m}}
@CONSTRAINT@materials:
  m:
    regions: [lower, upper]
    properties:
      youngs_modulus: 2.6 Pa
      poissons_ratio: 0.3
      thermal_expansion_coefficient: 1e-3 1/K
      thermal_conductivity: 1 W/(m*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}@SOURCE@
    boundary_conditions:
      - {{type: temperature, boundaries: side, temperature: 300 K}}
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
    sources:
      - type: body_force
        regions: [lower, upper]
        force_density_r: {{expression: "{FORCE}"}}
        force_density_z: {{expression: "0.1*{FORCE}"}}
    boundary_conditions:
      - {{type: fixed, boundaries: side}}@CONDITION@
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: 293.15 K
studies:
  main:
    steps:
      - {{type: stationary, solver: {{relative_tolerance: 1e-10}}, coupling_strategy: @STRATEGY@}}
"""


@pytest.fixture
def solve(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., tuple[list[int], Any]]:
    """Run the model; return the iterations of each solve with the solid, and its field."""
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, parts

    found: list[tuple[int, Any]] = []
    original = NewtonSolver.solve

    def spy(newton: NewtonSolver) -> int:
        iterations = original(newton)
        if "solid" in newton.prefix:
            found.append((iterations, parts(newton.u)[-1].x.array.copy()))
        return iterations

    monkeypatch.setattr(NewtonSolver, "solve", spy)

    def solved(name: str, strategy: str = "segregated", **given: str) -> tuple[list[int], Any]:
        found.clear()
        text = MODEL.replace("@STRATEGY@", strategy)
        for key in ("constraint", "condition", "source"):
            text = text.replace(f"@{key.upper()}@", given.get(key, ""))
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert found
        return [iterations for iterations, _ in found], found[-1][1]

    return solved


@pytest.mark.parametrize(
    "given", [{"constraint": PERIODIC}, {"condition": JOINT}], ids=["periodic", "joint"]
)
def test_a_linear_solid_takes_the_iterations_of_a_linear_problem(
    given: dict[str, str], solve: Callable[..., tuple[list[int], Any]]
) -> None:
    iterations, _ = solve("counted", **given)
    print(iterations)
    assert max(iterations) <= 2


def test_the_loop_gives_the_fields_of_the_monolithic_group(
    solve: Callable[..., tuple[list[int], Any]],
) -> None:
    """With its own degree the kept matrix left the two 1e-4 apart, whatever the tolerance."""
    import numpy as np
    from mpi4py import MPI

    _, loop = solve("loop", "segregated, coupling: {tolerance: 1e-11}", source=READS)
    _, together = solve("together", "monolithic", source=READS)
    comm = MPI.COMM_WORLD
    apart = comm.allreduce(float(np.abs(loop - together).max(initial=0)), op=MPI.MAX)
    size = comm.allreduce(float(np.abs(together).max(initial=0)), op=MPI.MAX)
    print(f"apart {apart / size:.2e}")
    assert apart < 1e-9 * size

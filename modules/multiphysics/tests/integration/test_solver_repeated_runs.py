"""Repeated runs in one Python process give back their MPI communicators, whatever solves them.

As ``test_flow_repeated_runs.py`` of the flow, for ``mpirun -n 2``: MPICH has 2048 in all, and a
PETSc object that is left to Python under MPI keeps the one it was made with. Each affine member
of a coupled group left one a run, the multigrid of a solid one, GMRES for a matrix that is not
symmetric two and an eigenvalue step three.
"""

from __future__ import annotations

import gc
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

ENOUGH = 5000
"""More communicators than MPICH has; an MPI that gives this many has no such limit."""

HEAD = """\
schema_version: 1
name: repeated
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {left: xmin, right: xmax}}
mesh: {max_size: 0.25 m}
materials:
  m:
    regions: body
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
      electrical_conductivity: {expression: "1[S/m]*(1 + (temperature - 300[K])/50[K])"}
      youngs_modulus: 1 MPa
      poissons_ratio: 0.3
physics:
"""
TAIL = """\
studies: {main: {steps: [{STEP}]}}
output: {formats: []}
"""
JOULE = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: left, electric_potential: 1 V}
      - {type: ground, boundaries: right}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: [left, right], temperature: 300 K}
couplings: {joule: {type: joule_heating, physics: {electric: electric, heat: heat}}}
"""
CARRIED = """\
  heat:
    type: heat_transfer
    sources:
      - {type: advection, velocity_x: 1 m/s, velocity_y: 0 m/s}
      - {type: heat_source, power_density: 1 W/m^3}
    boundary_conditions: [{type: temperature, boundaries: left, temperature: 300 K}]
"""
SOLID = """\
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m, displacement_y: 0 m}
      - {type: traction, boundaries: right, traction_x: 10 Pa}
"""
MODES = """\
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left, displacement_x: 0 m, displacement_y: 0 m}
"""
MONOLITHIC = "type: stationary, coupling_strategy: monolithic, solver: {linear_solver: %s}"
ITERATIVE = "type: stationary, solver: {linear_solver: iterative}"


def _free_communicators() -> int:
    """How many communicators this process can still make (local: no other process waits)."""
    from mpi4py import MPI

    gc.collect()
    held = []
    handler = MPI.COMM_SELF.Get_errhandler()
    MPI.COMM_SELF.Set_errhandler(MPI.ERRORS_RETURN)
    try:
        while len(held) < ENOUGH:
            held.append(MPI.COMM_SELF.Dup())
    except MPI.Exception:
        pass
    finally:
        MPI.COMM_SELF.Set_errhandler(handler)
    for one in held:
        one.Free()
    return len(held)


@pytest.mark.parametrize(
    ("physics", "step"),
    [
        (JOULE, "type: stationary, coupling_strategy: segregated"),
        (JOULE, MONOLITHIC % "direct"),
        (JOULE, MONOLITHIC % "iterative"),
        (JOULE, MONOLITHIC % "fieldsplit"),
        (CARRIED, ITERATIVE),
        (SOLID, ITERATIVE),
        (MODES, "type: eigenfrequency, modes: 2"),
    ],
    ids=[
        "segregated",
        "monolithic",
        "iterative",
        "fieldsplit",
        "nonsymmetric",
        "multigrid",
        "modes",
    ],
)
def test_runs_give_back_their_communicators(
    physics: str, step: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    path = write_model("repeated", HEAD + physics + TAIL.replace("STEP", step))
    free = []
    for _ in range(4):
        report = run(path, shared_dir / "repeated")
        assert report.ok, [str(p) for p in report.problems]
        del report
        free.append(_free_communicators())
    print(free)
    assert free[3] == free[1]  # the first run makes some that stay, once

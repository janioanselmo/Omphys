"""A sphere with two concentric shells in a uniform field, on a Gmsh mesh (2d_axisymmetric).

Stage 2b of ``benchmarks/validation/pef_flow_chamber_reference`` with generic values:
the case's own scripts build the mesh (``build_micro_mesh.py``: structured layers
in the shells, read through the mesh-file source with ``unit: um``) and give the
exact solution (``compare_micro.LayeredSphere``: potential (A_k r + B_k / r^2) cos
theta in each layer). The cell sits in a box 20 times its radius, which changes
its field by about (R / L)^3 ~ 1e-4. Checked, P2: the jump of the potential
across each shell and |E| d on its mid-line, every 3 degrees, against the exact
solution; the terminal current against the dilute limit; the mean of |grad V| d
over the membrane (a region integral, ADR 0041) between the extremes of the
profile. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import numpy as np
import pytest
import yaml

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

CASE = Path(__file__).parents[4] / "benchmarks" / "validation" / "pef_flow_chamber_reference"
# Generic cell (micrometres) and conductivities (S/m): not the benchmark's values.
RADIUS, WALL, MEMBRANE, BOX = 10.0, 1.0, 0.2, 20.0
SIGMAS = (1.0, 0.1, 1e-4, 0.5)  # medium, wall, membrane, core
VOLTAGE = 4.0  # V on top, over a box 2 * BOX * RADIUS um high

MODEL = """\
schema_version: 1
name: layered_sphere
geometry:
  space: 2d_axisymmetric
  regions: [medium, wall, membrane, cytoplasm]
  boundaries: [top, bottom, outer, axis]
  source: {{mesh: layered_sphere.msh, unit: um}}
materials:
  medium: {{regions: medium, properties: {{electrical_conductivity: {s0} S/m}}}}
  wall: {{regions: wall, properties: {{electrical_conductivity: {s1} S/m}}}}
  membrane: {{regions: membrane, properties: {{electrical_conductivity: {s2} S/m}}}}
  cytoplasm: {{regions: cytoplasm, properties: {{electrical_conductivity: {s3} S/m}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: top, electric_potential: {voltage} V}}
      - {{type: ground, boundaries: bottom}}
studies:
  micro: {{steps: [{{type: stationary}}]}}
output:
  formats: [xdmf]
  region_integrals:
    membrane_mean_vm:
      expression: "norm(grad(electric_potential))*{membrane}[um]"
      regions: membrane
      operation: mean
"""


def _script(name: str) -> ModuleType:
    """Import one of the case's scripts (not a package)."""
    spec = importlib.util.spec_from_file_location(f"pef_{name}", CASE / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def test_layered_sphere_in_a_uniform_field(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    mesh_script, models, compare = (
        _script(n) for n in ("build_micro_mesh", "build_models", "compare_micro")
    )
    height = 2 * BOX * RADIUS
    if MPI.COMM_WORLD.rank == 0:
        geometry = mesh_script.CellGeometry(RADIUS, WALL, MEMBRANE, BOX * RADIUS, height)
        mesh_script.build(
            shared_dir / "layered_sphere.msh", geometry, mesh_script.MeshLevel.of(1, height / 15)
        )
    MPI.COMM_WORLD.barrier()
    lengths = {"R_cell": RADIUS, "d_wall": WALL, "d_membrane": MEMBRANE}
    probes = yaml.safe_dump({"probes": models.micro_probes(lengths)}, default_flow_style=None)
    text = MODEL.format(
        s0=SIGMAS[0], s1=SIGMAS[1], s2=SIGMAS[2], s3=SIGMAS[3], voltage=VOLTAGE, membrane=MEMBRANE
    )
    out = shared_dir / "layered_sphere"
    report = run(write_model("layered_sphere", text + probes), out)
    assert report.ok, [str(p) for p in report.problems]
    MPI.COMM_WORLD.barrier()

    um = 1e-6
    radii = (RADIUS * um, (RADIUS - WALL) * um, (RADIUS - WALL - MEMBRANE) * um)
    sphere = compare.LayeredSphere(radii, SIGMAS, VOLTAGE / (height * um))
    result = compare.read_run(out, MEMBRANE * um, WALL * um)
    errors = compare.verification_errors(result, sphere)
    print(f"layered sphere: {errors}")
    assert errors["vm_jump"] < 1e-3
    assert errors["vm_field"] < 2e-3
    assert errors["vw_jump"] < 2e-3
    assert errors["vw_field"] < 1e-2
    assert abs(errors["vm_jump_pole"]) < 1e-3
    assert abs(errors["vm_pole_probe"]) < 2e-3
    current = compare.effective_current(sphere, BOX * RADIUS * um, height * um)
    assert result.current == pytest.approx(current, rel=1e-4)
    assert abs(result.current_balance) < 1e-9
    assert 0 < result.mean_vm < np.max(result.vm_field)

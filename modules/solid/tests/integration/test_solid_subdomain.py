"""Solid mechanics on part of the regions, on a sub-mesh (ADR 0025); serial and ``mpirun -n 2``.

Two rectangles side by side (a Gmsh mesh file); the solid is the left one only
(the right one is, say, a fluid with no elastic properties). The left one is
held by rollers on its left end and its bottom and pulled by a traction on the
interface with the right one, a one-sided interface for the physics (an outer
face for it): uniaxial plane stress, ``u_x = s x / E`` and
``u_y = -nu s y / E``, exact with P1, and the reaction of the left end is the
pull, ``-s H`` per metre of depth.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E, NU, S, W, H = 200e9, 0.3, 100e6, 0.75, 0.2  # Pa, -, Pa, m, m

MODEL = """\
schema_version: 1
name: solid_sub
geometry:
  space: 2d
  regions: [plate, fluid]
  boundaries: [left_end, plate_bottom]
  interfaces:
    wall: {between: [plate, fluid]}
  source: {mesh: plate.msh}
materials:
  steel: {regions: plate, properties: {youngs_modulus: 200e9 Pa, poissons_ratio: 0.3}}
  water: {regions: fluid, properties: {thermal_conductivity: 0.6 W/(m*K)}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    regions: [plate]
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: left_end, displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: plate_bottom, displacement_y: 0 m}
      - {type: traction, boundaries: wall, traction_x: 100 MPa, traction_y: 0 Pa}
studies:
  main: {steps: [{type: stationary}]}
probes:
  corner: {point: [0.75 m, 0.2 m]}
  fluid: {point: [0.9 m, 0.1 m]}
"""


def _plate(path: Path) -> None:
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        a = occ.addRectangle(0, 0, 0, W, H)
        b = occ.addRectangle(W, 0, 0, 1 - W, H)
        occ.fragment([(2, a)], [(2, b)])
        occ.synchronize()
        lines = {t: occ.getCenterOfMass(1, t) for _, t in gmsh.model.getEntities(1)}
        gmsh.model.addPhysicalGroup(2, [a], name="plate")
        gmsh.model.addPhysicalGroup(2, [b], name="fluid")
        end = [t for t, c in lines.items() if abs(c[0]) < 1e-9]
        bottom = [t for t, c in lines.items() if abs(c[1]) < 1e-9 and c[0] < W]
        gmsh.model.addPhysicalGroup(1, end, name="left_end")
        gmsh.model.addPhysicalGroup(1, bottom, name="plate_bottom")
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.05)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_plate_pulled_through_a_one_sided_interface(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        _plate(shared_dir / "plate.msh")
    MPI.COMM_WORLD.barrier()
    report = run(write_model("solid_sub", MODEL), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}
    assert forces[("reaction_force_x", "left_end")] == pytest.approx(-S * H, rel=1e-9)
    assert ("reaction_force_x", "wall") in forces  # an outer face of the solid
    rows = {r["probe"]: r for r in probe_rows(shared_dir / "out" / "main_solid_probes.csv")}
    corner = rows["corner"]
    assert float(corner["displacement[0] [m]"]) == pytest.approx(S * W / E, rel=1e-9)
    assert float(corner["displacement[1] [m]"]) == pytest.approx(-NU * S * H / E, rel=1e-9)
    assert rows["fluid"]["displacement[0] [m]"] == ""
    # The point in the fluid has no value; derived fields are sampled too (ADR 0040).
    [summary] = [p for p in report.result.probes if p.field == "displacement"]
    assert [name for name, _, _ in summary.components] == ["x", "y"]
    assert summary.components[0][1] == pytest.approx(S * W / E, rel=1e-9)
    assert summary.components[1][1] == pytest.approx(-NU * S * H / E, rel=1e-9)
    [probe] = [p for p in report.manifest["probes"] if p["field"] == "displacement"]
    assert probe["components"] == ["x", "y"]
    assert probe["value"] == [
        pytest.approx(S * W / E, rel=1e-9),
        pytest.approx(-NU * S * H / E, rel=1e-9),
    ]
    [entry] = report.manifest["engine"]["subdomains"]
    assert entry["regions"] == ["plate"]
    assert entry["one_sided_interfaces"]["wall"]["side"] == "plate"

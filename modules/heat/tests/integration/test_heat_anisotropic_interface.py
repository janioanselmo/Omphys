r"""A scalar and a tensor conductivity in one model (ADR 0048, RF-08): layers in series.

Two squares side by side, ``iso`` (:math:`0 < x < 1` m, scalar
:math:`k_A`) and ``ply`` (:math:`1 < x < 2` m, principal values 10 and 1
W/(m K) rotated by 30 deg, so :math:`K_{xx} = 7.75` and
:math:`K_{yx} = 9 \cos 30^\circ \sin 30^\circ` W/(m K)). The temperature of the
layered wall depends on :math:`x` only and is piecewise linear,

.. math::

    T = T_0 + G_A x \ (x < 1), \qquad T = T_0 + G_A + G_B (x - 1) \ (x > 1),

with the normal flux continuous across the interface,
:math:`k_A G_A = K_{xx} G_B`; inside ``ply`` the flux :math:`-K \nabla T` has
the transverse component :math:`-K_{yx} G_B`, given on the y faces of ``ply``
as the inward flux :math:`\pm K_{yx} G_B` (zero on those of ``iso``).

Through ``omphys run``, P1 and P2: the temperature is exact (the interface is a
line of the mesh), the heat flows through the outer faces are :math:`\pm k_A
G_A H` and :math:`\pm K_{yx} G_B W`, and the flows leaving each side of the
interface are equal and opposite (:math:`\mp k_A G_A H`): the normal flux is
continuous although one side reads ``material_tensor_field`` as :math:`k_A I`
and the other a rotated tensor.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K_A = 2.0  # W/(m*K)
COS, SIN = math.cos(math.radians(30)), math.sin(math.radians(30))
K_XX, K_YX = 10 * COS**2 + SIN**2, 9 * COS * SIN  # W/(m*K)
G_B = 20.0  # K/m in ply
G_A = K_XX * G_B / K_A  # K/m in iso
T_0 = 300.0  # K

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [iso, ply]
  boundaries: [west, east, south, north]
  interfaces:
    joint: {{between: [iso, ply]}}
  source: {{mesh: {mesh}}}
materials:
  iso: {{regions: iso, properties: {{thermal_conductivity: {k_a!r} W/(m*K)}}}}
  ply:
    regions: ply
    orientation: {{angle: 30 deg}}
    properties:
      thermal_conductivity: {{principal: ["10 W/(m*K)", "1 W/(m*K)"]}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: west, temperature: {t_west!r} K}}
      - {{type: temperature, boundaries: east, temperature: {t_east!r} K}}
      - type: heat_flux
        boundaries: north
        heat_flux: {{expression: "if(x < 1[m], 0, {flux!r})*1[W/m^2]"}}
      - type: heat_flux
        boundaries: south
        heat_flux: {{expression: "if(x < 1[m], 0, {minus!r})*1[W/m^2]"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  across: {{line: {{from: [0.05 m, 0.3 m], to: [1.95 m, 0.7 m], points: 39}}}}
"""


def _squares(path: Path, size: float) -> None:
    """Squares ``iso`` [0, 1] x [0, 1] and ``ply`` [1, 2] x [0, 1] (m), meshed at ``size``."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("layers")
        a = gmsh.model.occ.addRectangle(0, 0, 0, 1.0, 1.0)
        b = gmsh.model.occ.addRectangle(1.0, 0, 0, 1.0, 1.0)
        gmsh.model.occ.fragment([(2, a)], [(2, b)])
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [a], name="iso")
        gmsh.model.addPhysicalGroup(2, [b], name="ply")
        centres = {
            tag: gmsh.model.occ.getCenterOfMass(1, tag) for _, tag in gmsh.model.getEntities(1)
        }
        groups = {
            "west": lambda c: abs(c[0]) < 1e-9,
            "east": lambda c: abs(c[0] - 2.0) < 1e-9,
            "south": lambda c: abs(c[1]) < 1e-9,
            "north": lambda c: abs(c[1] - 1.0) < 1e-9,
        }
        for name, where in groups.items():
            gmsh.model.addPhysicalGroup(1, [t for t, c in centres.items() if where(c)], name=name)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _exact(x: float) -> float:
    """Temperature of the layered wall, in K."""
    return T_0 + G_A * x if x <= 1.0 else T_0 + G_A + G_B * (x - 1.0)


@pytest.mark.parametrize("degree", [1, 2])
def test_scalar_and_tensor_layers_keep_the_normal_flux(
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import csv

    from mpi4py import MPI

    name = f"layers_p{degree}"
    mesh = shared_dir / f"{name}.msh"
    if MPI.COMM_WORLD.rank == 0:
        _squares(mesh, 0.25)
    MPI.COMM_WORLD.barrier()
    text = MODEL.format(
        name=name,
        mesh=mesh.name,
        k_a=K_A,
        degree=degree,
        t_west=_exact(0.0),
        t_east=_exact(2.0),
        flux=K_YX * G_B,
        minus=-K_YX * G_B,
    )
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]

    rows = None
    if MPI.COMM_WORLD.rank == 0:
        with (out / "main_heat_probes.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    rows = MPI.COMM_WORLD.bcast(rows, root=0)
    assert len(rows) == 39
    for row in rows:
        assert float(row["temperature [K]"]) == pytest.approx(
            _exact(float(row["x [m]"])), abs=1e-9
        )

    entries = report.manifest["boundary_quantities"]
    outer = {
        e["boundary"]: e["value"] for e in entries if e["name"] == "heat_flow" and "from" not in e
    }
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    flow = K_A * G_A * 1.0  # W/m through a 1 m high section
    assert outer["west"] == pytest.approx(flow, rel=1e-9)
    assert outer["east"] == pytest.approx(-flow, rel=1e-9)
    assert outer["south"] == pytest.approx(K_YX * G_B * 1.0, rel=1e-9)
    assert outer["north"] == pytest.approx(-K_YX * G_B * 1.0, rel=1e-9)
    assert sides[("iso", "ply")] == pytest.approx(-flow, rel=1e-9)
    assert sides[("ply", "iso")] == pytest.approx(flow, rel=1e-9)

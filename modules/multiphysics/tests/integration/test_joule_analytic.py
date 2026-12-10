"""Closed-form Joule heating through ``omphys run`` (ADR 0018, verification plan).

- Wire of radius R and length L (2d_axisymmetric), a voltage U between its ends,
  its surface held at T_s and its ends insulated: the current is axial and
  uniform, the Joule source q = sigma (U/L)^2 uniform, and
  T(r) = T_s + q (R^2 - r^2) / (4 k). The Joule power equals U I.
- Conductivity tabulated in the temperature, linear: sigma(T) = sigma0 (1 + beta
  (T - T0)) (a two-point table, exact), k constant, between two electrodes that
  are equipotential and held at T0, every other side insulated (1D bar and 3D
  block): the Kohlrausch relation, the integral of k / sigma dT from T0 to T
  equals (V - V1)(V2 - V)/2, gives T(V) = T0 + (exp(sigma0 beta V (U - V) /
  (2 k)) - 1) / beta, checked at the probes against the computed V. Electric
  and heat form one coupled group solved by the segregated fixed point.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA, K = 1.0e6, 50.0  # S/m, W/(m K)
R, L, U, TS = 1.0e-3, 0.05, 0.05, 300.0  # m, m, V, K

WIRE = """\
schema_version: 1
name: wire
geometry:
  space: 2d_axisymmetric
  regions: [wire]
  boundaries: [terminal, ground_end, surface]
  source:
    primitive: rectangle
    size: [1 mm, 5 cm]
    sides: {{terminal: ymin, ground_end: ymax, surface: xmax}}
mesh: {{max_size: {max_size} mm}}
materials:
  m:
    regions: wire
    properties: {{electrical_conductivity: 1e6 S/m, thermal_conductivity: 50 W/(m*K)}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 0.05 V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: surface, temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  axis: {{point: [0 mm, 2.5 cm]}}
  half: {{point: [0.5 mm, 2.5 cm]}}
"""


def _wire_temperature(r: float) -> float:
    q = SIGMA * (U / L) ** 2
    return TS + q * (R**2 - r**2) / (4 * K)


def test_wire_heated_by_its_current(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    out = shared_dir / "wire"
    report = run(write_model("wire", WIRE.format(max_size=0.25)), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    axis = float(rows["axis"]["temperature [K]"])
    half = float(rows["half"]["temperature [K]"])
    print(f"wire: T(0) {axis:.9f} K (exact {_wire_temperature(0):.9f}), T(R/2) {half:.9f} K")
    # q R^2 / (4 k) = 5 mK; P2 holds the parabola exactly.
    assert axis == pytest.approx(_wire_temperature(0.0), abs=1e-9)
    assert half == pytest.approx(_wire_temperature(R / 2), abs=1e-9)
    coupling = report.result.info["coupling"]
    assert len(coupling) == 1
    entry = coupling[0]
    print(f"wire: coupling report {entry}")
    # One-way: electric first, then heat; no fixed point to iterate.
    current = U * SIGMA * math.pi * R**2 / L
    power = {q["region"]: q["value"] for q in entry["quantities"] if q["name"] == "joule_power"}
    assert power[None] == pytest.approx(U * current, rel=1e-9)


WIRE_3D = """\
schema_version: 1
name: wire_3d
geometry:
  space: 3d
  regions: [wire]
  boundaries: [terminal, ground_end, surface]
  source: {{mesh: {mesh}}}
materials:
  m:
    regions: wire
    properties: {{electrical_conductivity: 1e6 S/m, thermal_conductivity: 50 W/(m*K)}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: {u} V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: surface, temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  axis: {{point: [0 mm, 0 mm, {middle} mm]}}
  half: {{point: [0.5 mm, 0 mm, {middle} mm]}}
"""

LENGTH_3D = 4e-3  # m; the field U / L is that of the axisymmetric wire
SEGMENTS = 64  # edges around the circle


def _write_cylinder(path: Path, size: float) -> None:
    """Mesh a cylinder of radius R along z (Gmsh), with named physical groups."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("wire")
        volume = gmsh.model.occ.addCylinder(0, 0, 0, 0, 0, LENGTH_3D, R)
        gmsh.model.occ.synchronize()
        faces = {}
        for _, tag in gmsh.model.getBoundary([(3, volume)], oriented=False):
            z = gmsh.model.occ.getCenterOfMass(2, tag)[2]
            name = "terminal" if z < 1e-9 else "ground_end" if z > LENGTH_3D - 1e-9 else "surface"
            faces[name] = tag
        for name, tag in faces.items():
            gmsh.model.addPhysicalGroup(2, [tag], name=name)
        gmsh.model.addPhysicalGroup(3, [volume], name="wire")
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", SEGMENTS)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_wire_3d_heated_by_its_current(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """The same wire in 3D, on a Gmsh mesh of a cylinder: T(r) and U I.

    The first-order mesh makes the section a polygon of SEGMENTS sides, whose
    area is short of pi R^2 by about 0.1 % (0.12 % measured); the current tells the
    meshed area exactly (the potential is linear in z, which P2 holds), and the
    temperature is checked to 0.5 % of q R^2 / (4 k).
    """
    from mpi4py import MPI

    mesh = shared_dir / "wire.msh"
    if MPI.COMM_WORLD.rank == 0:
        _write_cylinder(mesh, 0.25e-3)
    MPI.COMM_WORLD.barrier()
    u = U * LENGTH_3D / L  # same field as the axisymmetric wire
    text = WIRE_3D.format(mesh=mesh.name, u=u, middle=LENGTH_3D / 2 * 1e3)
    out = shared_dir / "wire_3d"
    report = run(write_model("wire_3d", text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    rows = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    axis = float(rows["axis"]["temperature [K]"])
    half = float(rows["half"]["temperature [K]"])
    rise = _wire_temperature(0.0) - TS
    print(
        f"wire 3d: T(0) - Ts {axis - TS:.6e} K (exact {rise:.6e}), "
        f"T(R/2) - Ts {half - TS:.6e} K (exact {_wire_temperature(R / 2) - TS:.6e})"
    )
    assert axis - TS == pytest.approx(rise, rel=5e-3)
    assert half - TS == pytest.approx(_wire_temperature(R / 2) - TS, rel=5e-3)
    currents = [
        q.value
        for q in report.result.boundary_quantities
        if q.physics == "electric" and q.name == "current" and q.boundary == "terminal"
    ]
    assert len(currents) == 1
    current = abs(currents[0])
    area = current * LENGTH_3D / (SIGMA * u)
    print(f"wire 3d: I {current:.9e} A; meshed area / pi R^2 = {area / (math.pi * R**2):.6f}")
    assert area == pytest.approx(math.pi * R**2, rel=3e-3)
    entry = report.result.info["coupling"][0]
    power = {q["region"]: q["value"] for q in entry["quantities"] if q["name"] == "joule_power"}
    print(f"wire 3d: Joule power {power[None]:.9e} W, U I {u * current:.9e} W")
    assert power[None] == pytest.approx(u * current, rel=1e-8)


SIGMA0, BETA, K_BAR, U_BAR, T0 = 1.0e6, -0.004, 50.0, 0.15, 300.0  # S/m, 1/K, W/(m K), V, K

BAR = """\
schema_version: 1
name: kohlrausch
geometry:
  space: {space}
  regions: [bar]
  boundaries: [terminal, ground_end]
  source: {{primitive: {primitive}, size: {size}, sides: {{terminal: xmin, ground_end: xmax}}}}
mesh: {{max_size: {max_size} mm}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity:
        table: {{temperature: [300 K, 400 K], value: [1e6 S/m, 6e5 S/m]}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 0.15 V}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [terminal, ground_end], temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: stationary
        coupling: {{tolerance: 1e-10, max_iterations: 60}}
probes:
  quarter: {{point: [2.5 cm{rest}]}}
  middle: {{point: [5 cm{rest}]}}
"""

KOHLRAUSCH = {  # primitive, size, mesh size (mm), rest of a probe point, relative tolerance
    "1d": ("interval", "[10 cm]", 1, "", 1e-6),
    "3d": ("box", "[10 cm, 1 cm, 1 cm]", 2.5, ", 5 mm, 5 mm", 1e-4),
}


def _kohlrausch_temperature(potential: float) -> float:
    """T where the potential is V: k/(sigma0 beta) ln(1 + beta theta) = V (U - V) / 2."""
    s = SIGMA0 * BETA * potential * (U_BAR - potential) / (2 * K_BAR)
    return T0 + math.expm1(s) / BETA


@pytest.mark.parametrize("space", sorted(KOHLRAUSCH))
def test_kohlrausch_relation_with_conductivity_in_temperature(
    space: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    primitive, size, max_size, rest, tolerance = KOHLRAUSCH[space]
    text = BAR.format(space=space, primitive=primitive, size=size, max_size=max_size, rest=rest)
    out = shared_dir / f"kohlrausch_{space}"
    report = run(write_model(f"kohlrausch_{space}", text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    potentials = {r["probe"]: r for r in probe_rows(out / "main_electric_probes.csv")}
    temperatures = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    for probe in ("quarter", "middle"):
        v = float(potentials[probe]["electric_potential [V]"])
        t = float(temperatures[probe]["temperature [K]"])
        exact = _kohlrausch_temperature(v)
        print(f"kohlrausch {space} {probe}: V {v:.9f} V, T {t:.9f} K, exact {exact:.9f} K")
        assert t - T0 == pytest.approx(exact - T0, rel=tolerance)
    # The current density J = -sigma(T) grad V (derived field): uniform along the bar in
    # 1D, where it equals the consistent current through either end.
    fields = {f.name: f for f in report.result.fields if f.physics == "electric"}
    density = fields["current_density"]
    assert density.unit == "A/m^2"
    if space == "1d":
        [current] = [
            q.value
            for q in report.result.boundary_quantities
            if (q.physics, q.name, q.boundary) == ("electric", "current", "ground_end")
        ]
        print(f"kohlrausch 1d: J {density.minimum!r} to {density.maximum!r}, I {current!r}")
        assert density.minimum == pytest.approx(current, rel=1e-9)
        assert density.maximum == pytest.approx(current, rel=1e-9)
    entry = report.result.info["coupling"][0]
    print(f"kohlrausch {space}: coupling report {entry}")
    assert entry["groups"] == [["electric", "heat"]]
    assert 2 < entry["iterations"] <= 60
    assert entry["residuals"]

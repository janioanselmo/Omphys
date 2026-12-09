"""Closed-form linear elasticity through ``omphys run`` (verification plan of the module).

- Bar under a uniform tension, on rollers (3D, plane stress, plane strain): the
  displacement field is linear, so P1 is exact: u_x(L) = s L / E (times 1 - nu^2
  in plane strain), the lateral contraction, the von Mises stress (s, or
  s sqrt(1 - nu + nu^2) in plane strain), and the consistent reaction force
  -s A on the supported end, by traction or by a (negative) pressure.
- Block under its own weight, and the same weight as a body force: the reaction
  on the support is rho g V, exactly (consistent forces balance the body force).
- Cantilever (plane stress) with a shear load P at the tip, against
  Euler-Bernoulli, delta = P L^3 / (3 E I): P1 locks and converges with the mesh,
  P2 is within 1 % (the shear deflection of Timoshenko's beam is 0.2 % here).
- Thick-walled cylinder under internal pressure (Lamé), in plane strain, in
  2d_axisymmetric and in 3D (a quarter of a ring, from a Gmsh mesh file): the
  radial displacement of the bore, the von Mises stress there and the radial
  force p 2 pi r1 H.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import BoundaryQuantity, FieldSummary
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E = 200e9  # Pa
NU = 0.3
S = 100e6  # Pa, tension of the bar


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], BoundaryQuantity], dict[str, FieldSummary]]:
    """Run a model; return its boundary quantities by (name, boundary) and fields by name."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q for q in report.result.boundary_quantities}
    fields = {f.name: f for f in report.result.fields}
    return forces, fields


BAR = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [bar]
  boundaries: {boundaries}
  source:
    primitive: {primitive}
    size: {size}
    sides: {sides}
mesh: {{max_size: 5 cm}}
materials:
  steel: {{regions: bar, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: {physics}
    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

BARS = {  # space, physics, primitive, size, area of an end (per metre of depth in 2D), unit
    "3d": ("3d", "solid_mechanics", "box", "[1 m, 20 cm, 10 cm]", 0.02, "N"),
    "plane_stress": (
        "2d", "solid_mechanics_plane_stress", "rectangle", "[1 m, 20 cm]", 0.2, "N/m"
    ),
    "plane_strain": ("2d", "solid_mechanics", "rectangle", "[1 m, 20 cm]", 0.2, "N/m"),
}  # fmt: skip


def _bar(name: str, case: str, load: str) -> str:
    space, physics, primitive, size, _, _ = BARS[case]
    three = space == "3d"
    boundaries = "[left, right, front, bottom]" if three else "[left, right, front]"
    sides = (
        "{left: xmin, right: xmax, front: ymin, bottom: zmin}"
        if three
        else "{left: xmin, right: xmax, front: ymin}"
    )
    conditions = [
        "{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}",
        "{type: prescribed_displacement, boundaries: front, displacement_y: 0 m}",
        load,
    ]
    if three:
        conditions.append(
            "{type: prescribed_displacement, boundaries: bottom, displacement_z: 0 m}"
        )
    return BAR.format(
        name=name,
        space=space,
        physics=physics,
        primitive=primitive,
        size=size,
        boundaries=boundaries,
        sides=sides,
        e=E,
        nu=NU,
        conditions="\n".join(f"      - {c}" for c in conditions),
    )


@pytest.mark.parametrize("case", ["3d", "plane_stress", "plane_strain"])
@pytest.mark.parametrize("load", ["traction", "pressure"])
def test_bar_in_tension_is_exact(
    case: str, load: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = (
        f"{{type: traction, boundaries: right, traction_x: {S} Pa}}"
        if load == "traction"
        else f"{{type: pressure, boundaries: right, pressure: {-S} Pa}}"
    )
    name = f"bar_{case}_{load}"
    forces, fields = _run(write_model(name, _bar(name, case, text)), shared_dir / name)
    *_, area, unit = BARS[case]
    width = 0.2
    if case == "plane_strain":
        stretch, contraction = (1 - NU**2) * S / E, -NU * (1 + NU) * S / E
        von_mises = S * math.sqrt(1 - NU + NU**2)
    else:
        stretch, contraction, von_mises = S / E, -NU * S / E, S
    displacement = fields["displacement"]
    print(f"bar {case} {load}: u {displacement.minimum!r} {displacement.maximum!r}")
    assert displacement.maximum == pytest.approx(stretch * 1.0, rel=1e-9)
    assert displacement.minimum == pytest.approx(contraction * width, rel=1e-9)
    stress = fields["von_mises_stress"]
    assert (stress.minimum, stress.maximum) == pytest.approx((von_mises, von_mises), rel=1e-8)
    reaction = forces[("reaction_force_x", "left")]
    assert reaction.unit == unit
    assert reaction.value == pytest.approx(-S * area, rel=1e-10)
    assert forces[("reaction_force_x", "right")].value == pytest.approx(S * area, rel=1e-10)
    assert forces[("reaction_force_y", "front")].value == pytest.approx(0, abs=1e-6 * S * area)


BLOCK = """\
schema_version: 1
name: {name}
geometry:
  space: 3d
  regions: [block]
  boundaries: [base]
  source: {{primitive: box, size: [1 m, 50 cm, 2 m], sides: {{base: zmin}}}}
mesh: {{max_size: 25 cm}}
materials:
  concrete:
    regions: block
    properties: {{youngs_modulus: 30 GPa, poissons_ratio: 0.2, density: 2400 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {{type: fixed, boundaries: base}}
    sources:
      - {source}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize(
    "source",
    [
        "{type: gravity, acceleration_z: -9.81 m/s^2}",
        "{type: body_force, force_density_z: -23544 N/m^3}",  # 2400 kg/m^3 x 9.81 m/s^2
    ],
)
def test_weight_is_carried_by_the_support(
    source: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "block_" + source.split(",")[0].removeprefix("{type: ")
    path = write_model(name, BLOCK.format(name=name, source=source))
    forces, _ = _run(path, shared_dir / name)
    weight = 2400 * 9.81 * (1.0 * 0.5 * 2.0)
    assert forces[("reaction_force_z", "base")].value == pytest.approx(weight, rel=1e-10)
    assert forces[("reaction_force_x", "base")].value == pytest.approx(0, abs=1e-8 * weight)


BEAM = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [beam]
  boundaries: [clamped, tip]
  source:
    primitive: rectangle
    size: [{length} m, {height} m]
    sides: {{clamped: xmin, tip: xmax}}
mesh: {{max_size: {size} m}}
materials:
  steel: {{regions: beam, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: fixed, boundaries: clamped}}
      - {{type: traction, boundaries: tip, traction_y: {traction} Pa}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_cantilever_against_euler_bernoulli(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    length, height, load = 2.0, 0.1, 1000.0  # m, m, N per metre of depth
    inertia = height**3 / 12
    euler_bernoulli = load * length**3 / (3 * E * inertia)
    shear = load * length / (5 / 6 * E / (2 * (1 + NU)) * height)  # Timoshenko's addition
    results = {}
    for degree, divisions in ((1, 2), (1, 4), (1, 8), (2, 2), (2, 4)):
        name = f"beam_p{degree}_{divisions}"
        text = BEAM.format(
            name=name,
            length=length,
            height=height,
            size=height / divisions,
            e=E,
            nu=NU,
            degree=degree,
            traction=-load / height,
        )
        forces, fields = _run(write_model(name, text), shared_dir / name)
        tip = -fields["displacement"].minimum
        results[(degree, divisions)] = tip / euler_bernoulli - 1
        reaction = forces[("reaction_force_y", "clamped")]
        assert reaction.value == pytest.approx(load, rel=1e-9)
        assert reaction.unit == "N/m"
    print(
        f"cantilever: deflection / Euler-Bernoulli - 1 = {results}; "
        f"shear {shear / euler_bernoulli}"
    )
    p1 = [abs(results[(1, d)]) for d in (2, 4, 8)]
    assert p1[0] > p1[1] > p1[2]  # P1 locks in bending and converges with the mesh
    assert abs(results[(2, 4)]) < 0.01
    assert results[(2, 4)] == pytest.approx(shear / euler_bernoulli, abs=0.003)


R1, R2, H, P = 0.1, 0.2, 0.02, 10e6  # m, m, m, Pa


def _lame() -> tuple[float, float]:
    """Radial displacement (m) and von Mises stress (Pa) of the bore, in plane strain."""
    c = P * R1**2 / (R2**2 - R1**2)
    d = c * R2**2
    u = (1 + NU) / E * ((1 - 2 * NU) * c * R1 + d / R1)
    radial, hoop = -P, c * (1 + R2**2 / R1**2)
    axial = NU * (radial + hoop)
    von_mises = math.sqrt(((radial - hoop) ** 2 + (hoop - axial) ** 2 + (axial - radial) ** 2) / 2)
    return u, von_mises


RING = """\
schema_version: 1
name: ring
geometry:
  space: 2d_axisymmetric
  regions: [wall]
  boundaries: [bore, outside, bottom, top]
  source:
    primitive: rectangle
    origin: [{r1} m, 0 m]
    size: [{t} m, {h} m]
    sides: {{bore: xmin, outside: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: {size} m}}
materials:
  steel: {{regions: wall, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: pressure, boundaries: bore, pressure: {p} Pa}}
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_z: 0 m}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize("degree", [1, 2])
def test_lame_cylinder_axisymmetric(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = RING.format(r1=R1, t=R2 - R1, h=H, size=0.005, e=E, nu=NU, degree=degree, p=P)
    name = f"ring_p{degree}"
    forces, fields = _run(write_model(name, text), shared_dir / name)
    u, von_mises = _lame()
    bore = fields["displacement"].maximum
    stress = fields["von_mises_stress"].maximum
    print(
        f"Lame axisymmetric P{degree}: u {bore / u - 1:.2e}, "
        f"von Mises {stress / von_mises - 1:.2e}"
    )
    assert bore == pytest.approx(u, rel=1e-3 if degree == 1 else 1e-5)
    assert stress == pytest.approx(von_mises, rel=0.03 if degree == 1 else 0.005)
    radial = forces[("reaction_force_r", "bore")]
    assert radial.unit == "N"
    assert radial.value == pytest.approx(P * 2 * math.pi * R1 * H, rel=1e-10)
    assert forces[("reaction_force_z", "bore")].value == pytest.approx(0, abs=1e-6 * P * R1 * H)


QUARTER = """\
schema_version: 1
name: quarter
geometry:
  space: 3d
  regions: [wall]
  boundaries: [bore, sym_x, sym_y, ends]
  source:
    mesh: quarter.msh
    boundaries: {{bore: bore, sym_x: sym_x, sym_y: sym_y, ends: [bottom, top]}}
materials:
  steel: {{regions: wall, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: pressure, boundaries: bore, pressure: {p} Pa}}
      - {{type: prescribed_displacement, boundaries: sym_x, displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: sym_y, displacement_y: 0 m}}
      - {{type: prescribed_displacement, boundaries: ends, displacement_z: 0 m}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _quarter_mesh(path: Path, size: float) -> None:
    """Write a quarter of the ring (x, y >= 0) as a first-order Gmsh mesh with named groups."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        outer = occ.addCylinder(0, 0, 0, 0, 0, H, R2)
        inner = occ.addCylinder(0, 0, 0, 0, 0, H, R1)
        ring, _ = occ.cut([(3, outer)], [(3, inner)])
        box = occ.addBox(0, 0, 0, R2, R2, H)
        [(_, solid)], _ = occ.intersect(ring, [(3, box)])
        occ.synchronize()
        groups: dict[str, list[int]] = {}
        for _, tag in gmsh.model.getBoundary([(3, solid)], oriented=False):
            x0, y0, z0, x1, y1, z1 = gmsh.model.getBoundingBox(2, tag)
            if abs(z1 - z0) < 1e-5:
                name = "bottom" if z0 < H / 2 else "top"
            elif abs(x1 - x0) < 1e-5:
                name = "sym_x"
            elif abs(y1 - y0) < 1e-5:
                name = "sym_y"
            else:
                name = "bore" if max(x1, y1) < (R1 + R2) / 2 else "outside"
            groups.setdefault(name, []).append(tag)
        gmsh.model.addPhysicalGroup(3, [solid], name="wall")
        for name, tags in groups.items():
            gmsh.model.addPhysicalGroup(2, tags, name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_lame_cylinder_3d(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        _quarter_mesh(shared_dir / "quarter.msh", 0.008)
    MPI.COMM_WORLD.barrier()
    text = QUARTER.format(e=E, nu=NU, p=P)
    forces, fields = _run(write_model("quarter", text), shared_dir / "quarter")
    u, von_mises = _lame()
    bore = fields["displacement"].maximum  # u_x at (r1, 0) and u_y at (0, r1)
    stress = fields["von_mises_stress"].maximum
    print(f"Lame 3d P2: u {bore / u - 1:.2e}, von Mises {stress / von_mises - 1:.2e}")
    assert bore == pytest.approx(u, rel=0.01)
    assert stress == pytest.approx(von_mises, rel=0.03)
    # The bore's pressure resultant on a quarter: p r1 H along x and along y (exact for the
    # faceted bore too: the integral of -p n over a polygon depends only on its end points).
    for axis in ("x", "y"):
        resultant = forces[(f"reaction_force_{axis}", "bore")].value
        assert resultant == pytest.approx(P * R1 * H, rel=1e-9)

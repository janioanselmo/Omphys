"""Closed-form electrostatics through ``omphys run`` (ADR 0049, verification 2-6).

- Parallel plates in 1D, 2D and 3D: V linear, the consistent ``charge`` on the
  electrodes ``Q = eps0 eps_r A U / d`` (C/m^2, C/m, C by dimension), the energy
  ``W = Q U / 2``, ``|E| = U / d`` and ``D = eps0 eps_r U / d`` everywhere, P1
  and P2 to round-off.
- Two dielectric layers in series (1D): the interface potential and the series
  capacitance exact, ``D`` continuous across the interface, the energy of each
  layer; the same with a surface charge on the interface (jump of ``D``) between
  two grounded ends, which share the opposite charge (Gauss).
- A uniform space charge between grounded plates: ``rho L / 2`` on each plate.
- Coaxial cylinders (2d_axisymmetric): ``C = 2 pi eps H / ln(b / a)``,
  ``V(r)`` at a probe, ``W = C U^2 / 2``.
- Concentric spheres (2d_axisymmetric, Gmsh mesh of the shell):
  ``C = 4 pi eps a b / (b - a)``.
- Floating conductors: an uncharged and a charged floating plate between two
  electrodes (1D, the plate left out of the physics' regions), exact potential
  from the series capacitances; a charged floating inner sphere inside a
  grounded one, ``V_f = Q / C``.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
EPS_R = 4.0
D = 0.01  # m, gap of the plates

PLATES = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [gap]
  boundaries: [terminal, ground_plate]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{terminal: xmin, ground_plate: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  m: {{regions: gap, properties: {{relative_permittivity: {eps_r}}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
{sources}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

GEOMETRIES = {  # primitive, size, max_size, area (1 in 1D, depth 1 m in 2D)
    "1d": ("interval", "[1 cm]", "1 mm", 1.0),
    "2d": ("rectangle", "[1 cm, 4 cm]", "2 mm", 0.04),
    "3d": ("box", "[1 cm, 4 cm, 2 cm]", "4 mm", 0.04 * 0.02),
}
CHARGE = {"1d": "C/m^2", "2d": "C/m", "3d": "C"}
ENERGY = {"1d": "J/m^2", "2d": "J/m", "3d": "J"}


def _plates(
    name: str,
    space: str,
    conditions: list[str],
    degree: int = 1,
    sources: str = "",
) -> str:
    primitive, size, max_size, _ = GEOMETRIES[space]
    return PLATES.format(
        name=name,
        space=space,
        primitive=primitive,
        size=size,
        max_size=max_size,
        eps_r=EPS_R,
        degree=degree,
        conditions="\n".join(f"      - {c}" for c in conditions),
        sources=sources,
    )


def _solve(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _charges(result: Any) -> dict[str, Any]:
    found = {}
    for q in result.boundary_quantities:
        assert (q.physics, q.name) == ("es", "charge")
        found[q.boundary] = q
    return found


def _energy(result: Any) -> dict[str | None, Any]:
    return {q.region: q for q in result.region_quantities if q.name == "electric_energy"}


def _field(result: Any, name: str) -> Any:
    [field] = [f for f in result.fields if f.name == name]
    return field


def _floating(result: Any) -> list[float]:
    """Potentials of the floating conductors, from the run's notes, in V."""
    notes = result.info.get("notes", ())
    pattern = re.compile(r"floating conductor \(.*\) at (\S+) V")
    return [float(m.group(1)) for n in notes if (m := pattern.search(n))]


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
@pytest.mark.parametrize("degree", [1, 2])
def test_parallel_plates(
    space: str, degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    voltage = 100.0
    conditions = [
        f"{{type: electric_potential, boundaries: terminal, electric_potential: {voltage} V}}",
        "{type: ground, boundaries: ground_plate}",
    ]
    name = f"plates_{space}_{degree}"
    path = write_model(name, _plates(name, space, conditions, degree))
    result = _solve(path, shared_dir / name)
    area = GEOMETRIES[space][3]
    charge = EPS0 * EPS_R * area * voltage / D
    charges = _charges(result)
    print(f"plates {space} P{degree}: Q {charges['terminal'].value!r}, exact {charge!r}")
    assert charges["terminal"].value == pytest.approx(charge, rel=1e-10)
    assert charges["ground_plate"].value == pytest.approx(-charge, rel=1e-10)
    assert charges["terminal"].unit == CHARGE[space]
    energy = _energy(result)
    assert energy[None].value == pytest.approx(charge * voltage / 2, rel=1e-10)
    assert energy["gap"].value == pytest.approx(energy[None].value, rel=1e-14)
    assert energy[None].unit == ENERGY[space]
    potential = _field(result, "electric_potential")
    assert (potential.minimum, potential.maximum) == pytest.approx((0.0, voltage), abs=1e-10)
    norm = _field(result, "electric_field_norm")
    assert (norm.minimum, norm.maximum) == pytest.approx((voltage / D, voltage / D), rel=1e-9)
    density = _field(result, "electric_energy_density")
    w = EPS0 * EPS_R * (voltage / D) ** 2 / 2
    assert (density.minimum, density.maximum) == pytest.approx((w, w), rel=1e-8)
    if space == "1d":
        displacement = _field(result, "electric_displacement")
        expected = EPS0 * EPS_R * voltage / D
        assert (displacement.minimum, displacement.maximum) == pytest.approx(
            (expected, expected), rel=1e-9
        )
        assert displacement.unit == "C/m^2"


def test_parallel_plates_with_a_rotated_permittivity(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Principal permittivities turned by 90 deg: the plates see the second one (ADR 0048).

    The energy integrand is ``(1/2) grad V . eps grad V`` with a tensor ``eps``; it
    used to be written for a scalar and failed on an anisotropic material.
    """
    voltage = 100.0
    conditions = [
        f"{{type: electric_potential, boundaries: terminal, electric_potential: {voltage} V}}",
        "{type: ground, boundaries: ground_plate}",
    ]
    text = _plates("plates_rotated", "2d", conditions).replace(
        f"properties: {{relative_permittivity: {EPS_R}}}",
        "orientation: {angle: 90 deg}, "
        f"properties: {{relative_permittivity: {{principal: [1.0, {EPS_R}]}}}}",
    )
    assert "principal" in text
    result = _solve(write_model("plates_rotated", text), shared_dir / "plates_rotated")
    charge = EPS0 * EPS_R * GEOMETRIES["2d"][3] * voltage / D  # eps_xx = second principal
    charges = _charges(result)
    assert charges["terminal"].value == pytest.approx(charge, rel=1e-10)
    energy = _energy(result)
    assert energy[None].value == pytest.approx(charge * voltage / 2, rel=1e-10)
    density = _field(result, "electric_energy_density")
    w = EPS0 * EPS_R * (voltage / D) ** 2 / 2
    assert (density.minimum, density.maximum) == pytest.approx((w, w), rel=1e-8)


LAYERS = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [left, right]
  interfaces:
    joint: {{between: [first, second]}}
  source:
    primitive: interval
    layers: {{first: 1 mm, second: 3 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  a: {{regions: first, properties: {{relative_permittivity: 2}}}}
  b: {{regions: second, properties: {{relative_permittivity: 5}}}}
physics:
  es:
    type: electrostatics
    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  joint: {{point: [1 mm]}}
"""
D1, D2, E1, E2 = 1e-3, 3e-3, 2.0, 5.0


def test_two_layers_in_series(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    voltage = 10.0
    conditions = "\n".join(
        f"      - {c}"
        for c in (
            f"{{type: electric_potential, boundaries: left, electric_potential: {voltage} V}}",
            "{type: ground, boundaries: right}",
        )
    )
    out = shared_dir / "layers"
    result = _solve(
        write_model("layers", LAYERS.format(name="layers", conditions=conditions)), out
    )
    c1, c2 = EPS0 * E1 / D1, EPS0 * E2 / D2  # F/m^2
    series = 1 / (1 / c1 + 1 / c2)
    charge = series * voltage
    charges = _charges(result)
    assert charges["left"].value == pytest.approx(charge, rel=1e-10)
    assert charges["right"].value == pytest.approx(-charge, rel=1e-10)
    [row] = probe_rows(out / "main_es_probes.csv")
    joint = voltage * (1 / c2) / (1 / c1 + 1 / c2)
    print(f"layers: joint {float(row['electric_potential [V]'])!r} V, exact {joint!r}")
    assert float(row["electric_potential [V]"]) == pytest.approx(joint, rel=1e-10)
    displacement = _field(result, "electric_displacement")  # continuous: n . D has no jump
    assert (displacement.minimum, displacement.maximum) == pytest.approx(
        (charge, charge), rel=1e-9
    )
    energy = _energy(result)
    assert energy["first"].value == pytest.approx(charge**2 / (2 * c1), rel=1e-10)
    assert energy["second"].value == pytest.approx(charge**2 / (2 * c2), rel=1e-10)
    assert energy[None].value == pytest.approx(series * voltage**2 / 2, rel=1e-10)


def test_surface_charge_on_the_interface(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    rho_s = 2e-6  # C/m^2
    conditions = "\n".join(
        f"      - {c}"
        for c in (
            "{type: ground, boundaries: [left, right]}",
            f"{{type: surface_charge_density, boundaries: joint, surface_charge_density: "
            f"{rho_s} C/m^2}}",
        )
    )
    out = shared_dir / "sheet"
    result = _solve(write_model("sheet", LAYERS.format(name="sheet", conditions=conditions)), out)
    c1, c2 = EPS0 * E1 / D1, EPS0 * E2 / D2
    joint = rho_s / (c1 + c2)  # both layers in parallel from the sheet to ground
    [row] = probe_rows(out / "main_es_probes.csv")
    assert float(row["electric_potential [V]"]) == pytest.approx(joint, rel=1e-10)
    charges = _charges(result)
    assert charges["left"].value == pytest.approx(-c1 * joint, rel=1e-10)
    assert charges["right"].value == pytest.approx(-c2 * joint, rel=1e-10)
    assert charges["left"].value + charges["right"].value == pytest.approx(-rho_s, rel=1e-12)
    displacement = _field(result, "electric_displacement")  # jumps by rho_s at the sheet
    assert displacement.maximum - displacement.minimum == pytest.approx(rho_s, rel=1e-9)


def test_space_charge_between_grounded_plates(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    rho = 1e-4  # C/m^3
    sources = (
        "    sources:\n"
        f"      - {{type: space_charge_density, regions: gap, space_charge_density: {rho} C/m^3}}"
    )
    conditions = ["{type: ground, boundaries: [terminal, ground_plate]}"]
    text = _plates("charged", "1d", conditions, degree=2, sources=sources)
    result = _solve(write_model("charged", text), shared_dir / "charged")
    charges = _charges(result)
    assert charges["terminal"].value == pytest.approx(-rho * D / 2, rel=1e-10)
    assert charges["ground_plate"].value == pytest.approx(-rho * D / 2, rel=1e-10)
    peak = rho * D**2 / (8 * EPS0 * EPS_R)  # P2 is exact for the parabola
    assert _field(result, "electric_potential").maximum == pytest.approx(peak, rel=1e-10)


COAX = """\
schema_version: 1
name: coax{degree}
geometry:
  space: 2d_axisymmetric
  regions: [dielectric]
  boundaries: [inner, outer, ends]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [4 mm, 2 mm]
    sides: {{inner: xmin, outer: xmax, ends: [ymin, ymax]}}
mesh: {{max_size: {max_size}}}
materials:
  m: {{regions: dielectric, properties: {{relative_permittivity: {eps_r}}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: inner, electric_potential: 5 V}}
      - {{type: ground, boundaries: outer}}
      - {{type: zero_charge, boundaries: ends}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  middle: {{point: [3 mm, 1 mm]}}
"""


@pytest.mark.parametrize(("degree", "rel"), [(1, 2e-3), (2, 5e-6)])
def test_coaxial_cylinders(
    degree: int,
    rel: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    a, b, height, voltage = 1e-3, 5e-3, 2e-3, 5.0
    out = shared_dir / f"coax{degree}"
    text = COAX.format(degree=degree, max_size="0.25 mm", eps_r=EPS_R)
    result = _solve(write_model(f"coax{degree}", text), out)
    capacitance = 2 * math.pi * EPS0 * EPS_R * height / math.log(b / a)
    charges = _charges(result)
    print(
        f"coax P{degree}: Q {charges['inner'].value!r}, exact {capacitance * voltage!r}, "
        f"rel {charges['inner'].value / (capacitance * voltage) - 1:.2e}"
    )
    assert charges["inner"].value == pytest.approx(capacitance * voltage, rel=rel)
    assert charges["outer"].value == pytest.approx(-capacitance * voltage, rel=rel)
    assert charges["ends"].value == pytest.approx(0.0, abs=1e-12 * capacitance * voltage)
    assert _energy(result)[None].value == pytest.approx(capacitance * voltage**2 / 2, rel=rel)
    [row] = probe_rows(out / "main_es_probes.csv")
    exact = voltage * math.log(b / 3e-3) / math.log(b / a)
    assert float(row["electric_potential [V]"]) == pytest.approx(exact, rel=rel)


SPHERES = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [shell]
  boundaries: [inner, outer, axis]
  source: {{mesh: spheres.msh, unit: mm}}
materials:
  m: {{regions: shell, properties: {{relative_permittivity: {eps_r}}}}}
physics:
  es:
    type: electrostatics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {inner}
      - {{type: ground, boundaries: outer}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
RADII = (1.0, 2.0)  # mm


def _sphere_mesh(path: Path, size: float) -> None:
    """Half an annulus in (r, z) between the radii, meshed with Gmsh (lengths in mm)."""
    import gmsh

    a, b = RADII
    initialised = gmsh.isInitialized()
    if not initialised:
        gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.clear()
        gmsh.model.add("spheres")
        geo = gmsh.model.geo
        centre = geo.addPoint(0, 0, 0, size)
        points = {
            name: geo.addPoint(r * math.cos(t), r * math.sin(t), 0, size)
            for name, r, t in (
                ("a_south", a, -math.pi / 2),
                ("a_east", a, 0.0),
                ("a_north", a, math.pi / 2),
                ("b_south", b, -math.pi / 2),
                ("b_east", b, 0.0),
                ("b_north", b, math.pi / 2),
            )
        }
        inner = [
            geo.addCircleArc(points["a_south"], centre, points["a_east"]),
            geo.addCircleArc(points["a_east"], centre, points["a_north"]),
        ]
        outer = [
            geo.addCircleArc(points["b_south"], centre, points["b_east"]),
            geo.addCircleArc(points["b_east"], centre, points["b_north"]),
        ]
        top = geo.addLine(points["a_north"], points["b_north"])
        bottom = geo.addLine(points["b_south"], points["a_south"])
        loop = geo.addCurveLoop([bottom, inner[0], inner[1], top, -outer[1], -outer[0]])
        surface = geo.addPlaneSurface([loop])
        geo.synchronize()
        model = gmsh.model
        model.addPhysicalGroup(2, [surface], name="shell")
        model.addPhysicalGroup(1, inner, name="inner")
        model.addPhysicalGroup(1, outer, name="outer")
        model.addPhysicalGroup(1, [top, bottom], name="axis")
        model.mesh.generate(2)
        gmsh.option.setNumber("Mesh.MshFileVersion", 4.1)
        gmsh.write(str(path))
    finally:
        gmsh.clear()
        if not initialised:
            gmsh.finalize()


@pytest.fixture
def spheres(shared_dir: Path) -> Path:
    """The Gmsh mesh of the shell between the spheres, written once (rank 0)."""
    from mpi4py import MPI

    path = shared_dir / "spheres.msh"
    if MPI.COMM_WORLD.rank == 0:
        _sphere_mesh(path, 0.05)
    MPI.COMM_WORLD.barrier()
    return path


def test_concentric_spheres(
    spheres: Path, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    a, b = (r * 1e-3 for r in RADII)
    voltage = 3.0
    inner = f"{{type: electric_potential, boundaries: inner, electric_potential: {voltage} V}}"
    text = SPHERES.format(name="spheres", eps_r=EPS_R, inner=inner)
    result = _solve(write_model("spheres", text), shared_dir / "spheres")
    capacitance = 4 * math.pi * EPS0 * EPS_R * a * b / (b - a)
    charges = _charges(result)
    error = charges["inner"].value / (capacitance * voltage) - 1
    print(
        f"spheres P2: Q {charges['inner'].value!r}, exact {capacitance * voltage!r}, {error:.2e}"
    )
    assert charges["inner"].value == pytest.approx(capacitance * voltage, rel=1e-3)
    assert charges["outer"].value == pytest.approx(-charges["inner"].value, rel=1e-9)
    assert _energy(result)[None].value == pytest.approx(capacitance * voltage**2 / 2, rel=1e-3)


def test_charged_floating_sphere(
    spheres: Path, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    a, b = (r * 1e-3 for r in RADII)
    charge = 2e-12  # C
    inner = f"{{type: floating_potential, boundaries: inner, charge: {charge} C}}"
    text = SPHERES.format(name="floating_sphere", eps_r=EPS_R, inner=inner)
    result = _solve(write_model("floating_sphere", text), shared_dir / "floating_sphere")
    capacitance = 4 * math.pi * EPS0 * EPS_R * a * b / (b - a)
    [potential] = _floating(result)
    print(f"floating sphere: V_f {potential!r} V, exact {charge / capacitance!r}")
    assert potential == pytest.approx(charge / capacitance, rel=1e-3)
    charges = _charges(result)
    assert charges["inner"].value == pytest.approx(charge, rel=1e-9)
    assert charges["outer"].value == pytest.approx(-charge, rel=1e-9)
    assert _field(result, "electric_potential").maximum == pytest.approx(potential, rel=1e-12)


FLOATING_PLATE = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [first, plate, second]
  boundaries: [left, right]
  interfaces:
    face_1: {{between: [first, plate]}}
    face_2: {{between: [plate, second]}}
  source:
    primitive: interval
    layers: {{first: 1 mm, plate: 0.5 mm, second: 3 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  a: {{regions: first, properties: {{relative_permittivity: 2}}}}
  metal: {{regions: plate, properties: {{electrical_conductivity: 5.8e7 S/m}}}}
  b: {{regions: second, properties: {{relative_permittivity: 5}}}}
physics:
  es:
    type: electrostatics
    regions: [first, second]
    boundary_conditions:
      - {{type: electric_potential, boundaries: left, electric_potential: 10 V}}
      - {{type: ground, boundaries: right}}
      - {{type: floating_potential, boundaries: [face_1, face_2]{charge}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize("charge", [0.0, 3e-8])
def test_floating_plate_between_electrodes(
    charge: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    voltage = 10.0
    given = f", charge: {charge} C" if charge else ""  # 0 C by default
    name = f"floating_plate_{charge:g}".replace(".", "_").replace("-", "_")
    text = FLOATING_PLATE.format(name=name, charge=given)
    result = _solve(write_model(name, text), shared_dir / name)
    c1, c2 = EPS0 * E1 / D1, EPS0 * E2 / D2  # F/m^2
    exact = (charge + c1 * voltage) / (c1 + c2)  # Q = c1 (V_f - U) + c2 V_f
    [potential] = _floating(result)
    print(f"floating plate Q={charge}: V_f {potential!r} V, exact {exact!r}")
    assert potential == pytest.approx(exact, rel=1e-10)
    charges = _charges(result)
    assert charges["face_1"].value == pytest.approx(c1 * (exact - voltage), rel=1e-9)
    assert charges["face_2"].value == pytest.approx(c2 * exact, rel=1e-9)
    assert charges["face_1"].value + charges["face_2"].value == pytest.approx(
        charge, abs=1e-12 * c1 * voltage
    )
    assert charges["left"].value == pytest.approx(c1 * (voltage - exact), rel=1e-9)

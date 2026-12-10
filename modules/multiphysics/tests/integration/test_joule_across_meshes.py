"""Joule heating with the electric physics on part of the regions (ADR 0025, PR 3).

The potential lives on the sub-mesh of its regions, the temperature on the
whole mesh; the Joule source and the conductivity's dependence on the
temperature cross between the two meshes through dolfinx's entity maps.

- **Test 5 of ADR 0025, wire in an insulating sleeve.** A wire of radius R1
  (electric and heat) inside a sleeve R1 < r < R2 (heat only), a voltage U over
  the length L, the outer surface at T_s, the ends insulated: q = sigma (U/L)^2,
  in the wire T = T_s + q R1^2/(2 k2) ln(R2/R1) + q (R1^2 - r^2)/(4 k1), in the
  sleeve T = T_s + q R1^2/(2 k2) ln(R2/r); 2d_axisymmetric and 3D; the Joule
  power equals U I with I the electrode current, the consistent reaction on
  the sub-mesh.
- **Test 6, sigma(T) two-way, equivalence with the low-conductivity
  workaround (S1).** A square of two halves, the electric physics on the left
  half (electrodes on its bottom and top), heat on both, sigma tabulated in T:
  the same model with the electric physics on both halves and sigma = eps
  sigma0 in the right half tends to it like eps; segregated and monolithic give
  the same answer on the sub-mesh.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA, K1, K2, TS = 1.0e6, 50.0, 0.5, 300.0  # S/m, W/(m K), W/(m K), K
R1, R2 = 1.0e-3, 2.0e-3  # m
FIELD = 1.0  # V/m, the axial field U / L


def _side_by_side(
    path: Path,
    widths: tuple[float, float],
    height: float,
    size: float,
    names: dict[str, str],
) -> None:
    """Mesh two rectangles side by side in x (Gmsh), with the named physical groups.

    ``names`` maps the roles ``first``, ``second`` (the rectangles),
    ``first_bottom``, ``first_top`` (the first's ends), ``right`` (x = w1 + w2)
    and ``left`` (x = 0) to group names; roles left out get no group.
    """
    import gmsh

    w1, w2 = widths
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("side_by_side")
        occ = gmsh.model.occ
        first = occ.addRectangle(0, 0, 0, w1, height)
        second = occ.addRectangle(w1, 0, 0, w2, height)
        occ.fragment([(2, first)], [(2, second)])
        occ.synchronize()
        surfaces = {t: occ.getCenterOfMass(2, t) for _, t in gmsh.model.getEntities(2)}
        a = next(t for t, c in surfaces.items() if c[0] < w1)
        b = next(t for t, c in surfaces.items() if c[0] > w1)
        lines = {t: occ.getCenterOfMass(1, t) for _, t in gmsh.model.getEntities(1)}
        tiny = 1e-9 * (w1 + w2 + height)
        found = {
            "first": (2, [a]),
            "second": (2, [b]),
            "first_bottom": (1, [t for t, c in lines.items() if c[1] < tiny and c[0] < w1]),
            "first_top": (
                1,
                [t for t, c in lines.items() if c[1] > height - tiny and c[0] < w1],
            ),
            "left": (1, [t for t, c in lines.items() if c[0] < tiny]),
            "right": (1, [t for t, c in lines.items() if c[0] > w1 + w2 - tiny]),
        }
        for role, name in names.items():
            dim, tags = found[role]
            gmsh.model.addPhysicalGroup(dim, tags, name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _write_once(path: Path, writer: Callable[[Path], None]) -> None:
    """Write a mesh file on rank 0 and wait for it on every process."""
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        writer(path)
    MPI.COMM_WORLD.barrier()


SLEEVE = """\
schema_version: 1
name: sleeve
geometry:
  space: {space}
  regions: [wire, sleeve]
  boundaries: [terminal, ground_end, surface]
  source: {{mesh: {mesh}}}
materials:
  metal:
    regions: wire
    properties: {{electrical_conductivity: 1e6 S/m, thermal_conductivity: 50 W/(m*K)}}
  plastic: {{regions: sleeve, properties: {{thermal_conductivity: 0.5 W/(m*K)}}}}
physics:
  electric:
    type: electric_currents
    regions: [wire]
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
  axis: {{point: [{axis}]}}
  wire_half: {{point: [{wire_half}]}}
  sleeve_mid: {{point: [{sleeve_mid}]}}
"""


def _sleeve_temperature(r: float) -> float:
    q = SIGMA * FIELD**2
    if r >= R1:
        return TS + q * R1**2 / (2 * K2) * math.log(R2 / r)
    return TS + q * R1**2 / (2 * K2) * math.log(R2 / R1) + q * (R1**2 - r**2) / (4 * K1)


def _write_cylinders(path: Path, length: float, size: float) -> None:
    """Mesh a cylinder of radius R1 in a sleeve to R2 along z (Gmsh/OCC)."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("sleeve")
        occ = gmsh.model.occ
        inner = occ.addCylinder(0, 0, 0, 0, 0, length, R1)
        outer = occ.addCylinder(0, 0, 0, 0, 0, length, R2)
        occ.fragment([(3, outer)], [(3, inner)])
        occ.synchronize()
        volumes = [t for _, t in gmsh.model.getEntities(3)]
        wire = min(volumes, key=lambda t: occ.getMass(3, t))
        sleeve = max(volumes, key=lambda t: occ.getMass(3, t))
        faces: dict[str, list[int]] = {"terminal": [], "ground_end": [], "surface": []}
        for _, tag in gmsh.model.getBoundary([(3, wire)], oriented=False):
            z = occ.getCenterOfMass(2, tag)[2]
            if z < 1e-9:
                faces["terminal"].append(tag)
            elif z > length - 1e-9:
                faces["ground_end"].append(tag)
        for _, tag in gmsh.model.getBoundary([(3, sleeve)], oriented=False):
            z = occ.getCenterOfMass(2, tag)[2]
            if 1e-9 < z < length - 1e-9 and occ.getMass(2, tag) > 2 * math.pi * R1 * length:
                faces["surface"].append(tag)
        for name, tags in faces.items():
            gmsh.model.addPhysicalGroup(2, tags, name=name)
        gmsh.model.addPhysicalGroup(3, [wire], name="wire")
        gmsh.model.addPhysicalGroup(3, [sleeve], name="sleeve")
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 48)
        gmsh.model.mesh.generate(3)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _current(report: object, boundary: str) -> float:
    currents = [
        q.value
        for q in report.result.boundary_quantities  # type: ignore[attr-defined]
        if q.physics == "electric" and q.name == "current" and q.boundary == boundary
    ]
    assert len(currents) == 1
    return abs(float(currents[0]))


def _joule_power(report: object) -> float:
    entry = report.result.info["coupling"][0]  # type: ignore[attr-defined]
    [power] = [
        q["value"]
        for q in entry["quantities"]
        if q["name"] == "joule_power" and q["region"] is None
    ]
    return float(power)


def test_wire_in_an_insulating_sleeve_axisymmetric(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """Test 5, 2d_axisymmetric: T in the wire and the sleeve, and P = U I."""
    length = 4e-3
    mesh = shared_dir / "sleeve_axi.msh"
    names = {
        "first": "wire",
        "second": "sleeve",
        "first_bottom": "terminal",
        "first_top": "ground_end",
        "right": "surface",
    }
    _write_once(mesh, lambda p: _side_by_side(p, (R1, R2 - R1), length, 0.1e-3, names))
    u = FIELD * length
    text = SLEEVE.format(
        space="2d_axisymmetric",
        mesh=mesh.name,
        u=u,
        axis="0 mm, 2 mm",
        wire_half="0.5 mm, 2 mm",
        sleeve_mid="1.5 mm, 2 mm",
    )
    out = shared_dir / "sleeve_axi"
    report = run(write_model("sleeve_axi", text), out)
    assert report.ok, [str(p) for p in report.problems]
    rows = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    for probe, r in (("axis", 0.0), ("wire_half", R1 / 2), ("sleeve_mid", 1.5 * R1)):
        t = float(rows[probe]["temperature [K]"])
        exact = _sleeve_temperature(r)
        print(f"sleeve axi {probe}: T - Ts {t - TS:.9e} K, exact {exact - TS:.9e} K")
        # P2 holds the wire's parabola; the sleeve's logarithm costs 1e-7 relative on the
        # axis and 1.1e-5 at a point between the nodes in the sleeve (0.1 mm mesh).
        assert t - TS == pytest.approx(exact - TS, rel=3e-5)
    current = _current(report, "terminal")
    exact_current = SIGMA * FIELD * math.pi * R1**2
    power = _joule_power(report)
    print(f"sleeve axi: I {current:.12e} A (exact {exact_current:.12e}), P {power:.12e} W")
    assert current == pytest.approx(exact_current, rel=1e-9)
    assert power == pytest.approx(u * current, rel=1e-9)
    [entry] = report.manifest["engine"]["subdomains"]
    assert entry["physics"] == "electric"
    assert entry["regions"] == ["wire"]
    # The cut is the wire's side, 2 pi R1 L.
    assert entry["cut_area"] == pytest.approx(2 * math.pi * R1 * length, rel=1e-9)


def test_wire_in_an_insulating_sleeve_3d(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """Test 5, 3D on a Gmsh mesh: the facetted sections leave ~0.1 % in area and in T."""
    length = 1e-3
    mesh = shared_dir / "sleeve_3d.msh"
    _write_once(mesh, lambda p: _write_cylinders(p, length, 0.3e-3))
    u = FIELD * length
    middle = length / 2 * 1e3
    text = SLEEVE.format(
        space="3d",
        mesh=mesh.name,
        u=u,
        axis=f"0 mm, 0 mm, {middle} mm",
        wire_half=f"0.5 mm, 0 mm, {middle} mm",
        sleeve_mid=f"1.5 mm, 0 mm, {middle} mm",
    )
    out = shared_dir / "sleeve_3d"
    report = run(write_model("sleeve_3d", text), out)
    assert report.ok, [str(p) for p in report.problems]
    current = _current(report, "terminal")
    area = current / (SIGMA * FIELD)
    power = _joule_power(report)
    print(f"sleeve 3d: meshed area / pi R1^2 {area / (math.pi * R1**2):.6f}, P {power:.9e} W")
    assert area == pytest.approx(math.pi * R1**2, rel=5e-3)
    assert power == pytest.approx(u * current, rel=1e-8)
    rows = {r["probe"]: r for r in probe_rows(out / "main_heat_probes.csv")}
    for probe, r in (("axis", 0.0), ("wire_half", R1 / 2), ("sleeve_mid", 1.5 * R1)):
        t = float(rows[probe]["temperature [K]"])
        exact = _sleeve_temperature(r)
        print(f"sleeve 3d {probe}: T - Ts {t - TS:.6e} K, exact {exact - TS:.6e} K")
        assert t - TS == pytest.approx(exact - TS, rel=1e-2)


HALVES = """\
schema_version: 1
name: halves
geometry:
  space: 2d
  regions: [a, b]
  boundaries: [bottom_a, top_a, left, right]
  source: {{mesh: {mesh}}}
materials:
  m:
    regions: a
    properties:
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity:
        table: {{temperature: [300 K, 400 K], value: [1e6 S/m, 6e5 S/m]}}
  n:
    regions: b
    properties: {{thermal_conductivity: 50 W/(m*K){leak}}}
physics:
  electric:
    type: electric_currents
    regions: {electric_regions}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: top_a, electric_potential: 0.05 V}}
      - {{type: ground, boundaries: bottom_a}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, regions: [a], physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: stationary
        coupling_strategy: {strategy}
        coupling: {{tolerance: 1e-12, max_iterations: 80}}
        solver: {{relative_tolerance: 1e-13}}
probes:
  across: {{line: {{from: [0.5 mm, 3 mm], to: [9.5 mm, 3 mm], points: 10}}}}
  in_a: {{line: {{from: [1 mm, 1 mm], to: [4 mm, 9 mm], points: 5}}}}
"""


def _write_halves(path: Path) -> None:
    names = {
        "first": "a",
        "second": "b",
        "first_bottom": "bottom_a",
        "first_top": "top_a",
        "left": "left",
        "right": "right",
    }
    _side_by_side(path, (5e-3, 5e-3), 10e-3, 0.5e-3, names)


def _halves(
    shared_dir: Path, write_model: Callable[[str, str], Path], name: str, **values: str
) -> tuple[object, Path]:
    mesh = shared_dir / "halves.msh"
    out = shared_dir / name
    report = run(write_model(name, HALVES.format(mesh=mesh.name, **values)), out)
    assert report.ok, [str(p) for p in report.problems]
    return report, out


def _probe_values(
    probe_rows: Callable[[Path], list[dict[str, str]]], path: Path, column: str, probe: str
) -> list[float]:
    return [float(r[column]) for r in probe_rows(path) if r["probe"] == probe and r[column]]


def test_conductivity_in_temperature_equals_the_low_conductivity_limit(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """Test 6: sigma(T) with V on the left half; the S1 workaround converges to it like eps."""
    _write_once(shared_dir / "halves.msh", _write_halves)
    temperatures: dict[str, list[float]] = {}
    potentials: dict[str, list[float]] = {}
    iterations: dict[str, int] = {}
    densities: dict[str, tuple[float, float]] = {}
    for strategy in ("segregated", "monolithic"):
        report, out = _halves(
            shared_dir,
            write_model,
            f"halves_{strategy}",
            leak="",
            electric_regions="[a]",
            strategy=strategy,
        )
        temperatures[strategy] = _probe_values(
            probe_rows, out / "main_heat_probes.csv", "temperature [K]", "across"
        )
        potentials[strategy] = _probe_values(
            probe_rows, out / "main_electric_probes.csv", "electric_potential [V]", "in_a"
        )
        iterations[strategy] = report.result.info["coupling"][0]["iterations"]  # type: ignore[attr-defined]
        # sigma(T) on the electric sub-mesh with T on the whole mesh (entity maps).
        [density] = [
            f
            for f in report.result.fields  # type: ignore[attr-defined]
            if f.name == "current_density"
        ]
        densities[strategy] = (density.minimum, density.maximum)
    rise = max(temperatures["segregated"]) - TS
    print(f"halves: max rise {rise:.6f} K; iterations {iterations}")
    assert rise > 1.0
    assert len(temperatures["segregated"]) == 10
    for one, other in zip(temperatures["segregated"], temperatures["monolithic"], strict=True):
        assert one == pytest.approx(other, abs=1e-9 * rise)
    for one, other in zip(potentials["segregated"], potentials["monolithic"], strict=True):
        assert one == pytest.approx(other, abs=1e-11)
    assert iterations["monolithic"] <= iterations["segregated"]
    print(f"halves: current density ranges {densities}")
    scale = abs(densities["segregated"][0])
    assert densities["monolithic"] == pytest.approx(densities["segregated"], abs=1e-8 * scale)
    # From top_a (0.05 V) down to bottom_a over 10 mm: J_y = -sigma(T) dV/dy < 0, at most
    # sigma(300 K) U / H in size, where the temperature is lowest (1 % for the projection).
    low = densities["segregated"][0]
    assert -1.01e6 * 0.05 / 10e-3 < low < -0.5e6 * 0.05 / 10e-3
    differences = []
    for eps in (1e-2, 1e-4, 1e-6):
        _, out = _halves(
            shared_dir,
            write_model,
            f"halves_s1_{eps:g}",
            leak=f", electrical_conductivity: {1e6 * eps:g} S/m",
            electric_regions="[a, b]",
            strategy="monolithic",
        )
        leaky = _probe_values(
            probe_rows, out / "main_heat_probes.csv", "temperature [K]", "across"
        )
        differences.append(
            max(abs(x - y) for x, y in zip(leaky, temperatures["monolithic"], strict=True))
        )
    print(f"halves: S1 - sub-domain, max |dT| for eps 1e-2, 1e-4, 1e-6: {differences}")
    for coarse, fine in itertools.pairwise(differences):
        assert 50 < coarse / fine < 200  # like eps

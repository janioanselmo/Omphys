"""Thermal contact resistance: a temperature that jumps across an interface (ADR 0020, PR 6).

- 1D wall, copper 10 mm and steel 20 mm between 400 K and 300 K, with
  ``R_c = 2e-4 m^2 K/W`` at the junction: the heat flux is
  ``q = (T_hot - T_cold) / (L1/k1 + R_c + L2/k2)``, each layer is linear and the
  temperature jumps by ``q R_c`` (P1 is exact): probes on both sides of the
  junction, the jump, and the flows (outer and through the contact, each side)
  to round-off, for both orders of ``between``.
- Three layers with a contact on one interface and perfect contact on the
  other: two continuity groups, one with an interface inside it. With a contact on both and
  radiation (Newton's method), three groups, the outer two without a common interface.
- MMS, 2D: squares [0, 1] x [0, 1] (k = 1) and [1, 2] x [0, 1] (k = 3 W/(m K)),
  ``R_c = 0.5 m^2 K/W`` at x = 1 m:
  ``T_a = 300 K + 10 K x sin(pi y)``, ``T_b = 300 K + sin(pi y) (15 + 10/3 (x - 1)) K``
  (flux continuous, ``T_a - T_b = R_c q_n``). L2 error rates p + 1 (P1 2, P2 3);
  the flow through the contact converges to -20/pi W/m.
- Thin-layer cross-check (J1): the same squares with a meshed layer of
  thickness d and ``k = d / R_c`` between them; its flows converge to the jump
  solution's at order 1 in d.
- Output: one XDMF file per continuity group, one VTK file with the jump.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K_COPPER, K_STEEL = 400.0, 16.0  # W/(m*K)
L_COPPER, L_STEEL = 0.010, 0.020  # m
T_HOT, T_COLD = 400.0, 300.0  # K
R_C = 2.0e-4  # m^2*K/W

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [copper, steel]
  boundaries: [hot, cold]
  interfaces:
    joint: {{between: [{between}]}}
  source:
    primitive: interval
    layers: {{copper: 10 mm, steel: 20 mm}}
    sides: {{hot: xmin, cold: xmax}}
mesh: {{max_size: 2.5 mm}}
materials:
  copper: {{regions: copper, properties: {{thermal_conductivity: 400 W/(m*K)}}}}
  steel: {{regions: steel, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 2 K*cm^2/W}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: [xdmf, vtk]}}
probes:
  before: {{point: [9.999 mm]}}
  after: {{point: [10.001 mm]}}
  copper: {{line: {{from: [0 mm], to: [9.5 mm], points: 20}}}}
  steel: {{line: {{from: [10.5 mm], to: [30 mm], points: 40}}}}
"""


def _rows(path: Path) -> list[dict[str, str]]:
    """Read a probe CSV file on rank 0 and give its rows to every process."""
    import csv

    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result


def _flux() -> float:
    """Heat flux through the wall, in W/m^2."""
    return (T_HOT - T_COLD) / (L_COPPER / K_COPPER + R_C + L_STEEL / K_STEEL)


def _wall(x: float) -> float:
    """Exact temperature of the wall, in K, at x in m (the copper side at the junction)."""
    q = _flux()
    if x <= L_COPPER:
        return T_HOT - q * x / K_COPPER
    return T_COLD + q * (L_COPPER + L_STEEL - x) / K_STEEL


@pytest.mark.parametrize(("between", "degree"), [("copper, steel", 1), ("steel, copper", 2)])
def test_wall_with_contact_resistance_is_exact(
    between: str, degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = f"contact_wall_{between.split(',')[0]}_p{degree}"
    out = shared_dir / name
    text = WALL.format(name=name, between=between, degree=degree)
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    q = _flux()
    rows = _rows(out / "main_heat_probes.csv")
    for row in rows:
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(_wall(x), abs=1e-9), row
    values = {r["probe"]: float(r["temperature [K]"]) for r in rows}
    # Extrapolate both sides to the junction with the exact slopes: the jump is q R_c.
    left = values["before"] - q / K_COPPER * 1e-6
    right = values["after"] + q / K_STEEL * 1e-6
    assert left - right == pytest.approx(q * R_C, rel=1e-9)
    entries = report.manifest["boundary_quantities"]
    outer = {e["boundary"]: e["value"] for e in entries if "from" not in e}
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    assert outer["hot"] == pytest.approx(-q, rel=1e-9)
    assert outer["cold"] == pytest.approx(q, rel=1e-9)
    assert sides[("copper", "steel")] == pytest.approx(q, rel=1e-9)
    assert sides[("steel", "copper")] == pytest.approx(-q, rel=1e-9)
    assert next(iter(sides))[0] == between.split(",")[0].strip()
    [field] = report.manifest["fields"]
    assert field["max"] == pytest.approx(T_HOT, abs=1e-9)
    assert field["min"] == pytest.approx(T_COLD, abs=1e-9)
    files = {Path(f).name for f in report.manifest["files"]}
    assert {"main_heat_copper.xdmf", "main_heat_steel.xdmf", "main_heat.pvd"} <= files
    for written in report.manifest["files"]:
        assert Path(written).exists(), written


LAYERS = """\
schema_version: 1
name: three_layers
geometry:
  space: 1d
  regions: [a, b, c]
  boundaries: [hot, cold]
  interfaces:
    ab: {between: [a, b]}
    bc: {between: [b, c]}
  source:
    primitive: interval
    layers: {a: 10 mm, b: 10 mm, c: 10 mm}
    sides: {hot: xmin, cold: xmax}
mesh: {max_size: 2.5 mm}
materials:
  m1: {regions: [a, c], properties: {thermal_conductivity: 50 W/(m*K)}}
  m2: {regions: b, properties: {thermal_conductivity: 20 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: hot, temperature: 400 K}
      - {type: convection, boundaries: cold, heat_transfer_coefficient: 1000 W/(m^2*K),
         external_temperature: 300 K}
      - {type: thermal_contact, boundaries: ab, contact_resistance: 1e-3 m^2*K/W}
studies:
  main: {steps: [{type: stationary}]}
probes:
  inside: {line: {from: [0.5 mm], to: [9.5 mm], points: 10}}
  beyond: {line: {from: [10.5 mm], to: [29.5 mm], points: 20}}
"""


def test_contact_on_one_interface_of_three_layers(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    out = shared_dir / "three_layers"
    report = run(write_model("three_layers", LAYERS), out)
    assert report.ok, [str(p) for p in report.problems]
    resistance = 0.01 / 50 + 1e-3 + 0.01 / 20 + 0.01 / 50 + 1 / 1000
    q = 100.0 / resistance
    t_a = 400.0 - q * 0.01 / 50  # copper side of ab
    t_b = t_a - q * 1e-3  # b side of ab
    t_bc = t_b - q * 0.01 / 20

    def exact(x: float) -> float:
        if x < 0.01:
            return 400.0 - q * x / 50
        if x < 0.02:
            return t_b - q * (x - 0.01) / 20
        return t_bc - q * (x - 0.02) / 50

    for row in _rows(out / "main_heat_probes.csv"):
        x = float(row["x [m]"])
        assert float(row["temperature [K]"]) == pytest.approx(exact(x), abs=1e-9), row
    entries = report.manifest["boundary_quantities"]
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    assert sides == pytest.approx(
        {("a", "b"): q, ("b", "a"): -q, ("b", "c"): q, ("c", "b"): -q}, rel=1e-9
    )
    outer = {e["boundary"]: e["value"] for e in entries if "from" not in e}
    assert outer["hot"] == pytest.approx(-q, rel=1e-9)
    assert outer["cold"] == pytest.approx(q, rel=1e-9)
    files = {Path(f).name for f in report.manifest["files"]}
    assert {"main_heat_a.xdmf", "main_heat_b.xdmf"} <= files  # groups {a} and {b, c}


def test_contacts_on_both_interfaces_with_radiation(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = LAYERS
    for old, new in (
        ("name: three_layers", "name: two_contacts"),
        (
            "{type: convection, boundaries: cold, heat_transfer_coefficient: 1000 W/(m^2*K),\n"
            "         external_temperature: 300 K}",
            "{type: radiation, boundaries: cold, emissivity: 0.8, ambient_temperature: 300 K}\n"
            "      - {type: thermal_contact, boundaries: bc, contact_resistance: 2e-3 m^2*K/W}",
        ),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    out = shared_dir / "two_contacts"
    report = run(write_model("two_contacts", text), out)
    assert report.ok, [str(p) for p in report.problems]
    entries = report.manifest["boundary_quantities"]
    q = -next(e["value"] for e in entries if e["boundary"] == "hot" and e["name"] == "heat_flow")
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    assert sides == pytest.approx(
        {("a", "b"): q, ("b", "a"): -q, ("b", "c"): q, ("c", "b"): -q}, rel=1e-8
    )
    cold = 400.0 - q * (0.01 / 50 + 1e-3 + 0.01 / 20 + 2e-3 + 0.01 / 50)
    assert q == pytest.approx(0.8 * 5.670374419e-8 * (cold**4 - 300.0**4), rel=1e-8)
    for row in _rows(out / "main_heat_probes.csv"):
        x = float(row["x [m]"])
        if x < 0.01:
            exact = 400.0 - q * x / 50
        elif x < 0.02:
            exact = 400.0 - q * (0.01 / 50 + 1e-3 + (x - 0.01) / 20)
        else:
            exact = cold + q * (0.03 - x) / 50
        assert float(row["temperature [K]"]) == pytest.approx(exact, abs=1e-7), row


# ----------------------------------------------------------------------------- 2D


def _rectangles(path: Path, size: float, widths: list[float], names: list[str]) -> None:
    """Rectangles side by side along x, each 1 m high, meshed at ``size``.

    Groups: one per rectangle, and ``west``, ``east``, ``south``, ``north``.
    """
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("rectangles")
        tags, x = [], 0.0
        for width in widths:
            tags.append(gmsh.model.occ.addRectangle(x, 0, 0, width, 1.0))
            x += width
        gmsh.model.occ.fragment([(2, tags[0])], [(2, t) for t in tags[1:]])
        gmsh.model.occ.synchronize()
        for tag, name in zip(tags, names, strict=True):
            gmsh.model.addPhysicalGroup(2, [tag], name=name)
        centres = {
            tag: gmsh.model.occ.getCenterOfMass(1, tag) for _, tag in gmsh.model.getEntities(1)
        }
        groups = {
            "west": lambda c: abs(c[0]) < 1e-9,
            "east": lambda c: abs(c[0] - x) < 1e-9,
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


def _mesh_file(
    shared_dir: Path, name: str, size: float, widths: list[float], names: list[str]
) -> Path:
    from mpi4py import MPI

    path = shared_dir / f"{name}.msh"
    if MPI.COMM_WORLD.rank == 0:
        _rectangles(path, size, widths, names)
    MPI.COMM_WORLD.barrier()
    return path


MMS = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [west, east, south, north]
  interfaces:
    joint: {{between: [left, right]}}
  source: {{mesh: {mesh}}}
materials:
  a: {{regions: left, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
  b: {{regions: right, properties: {{thermal_conductivity: 3 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - type: temperature
        boundaries: [west, east, south, north]
        temperature: {{expression: "{exact}"}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 0.5 m^2*K/W}}
    sources:
      - type: heat_source
        regions: left
        power_density: {{expression: "10*pi^2*x/1[m]*sin(pi*y/1[m])*1[W/m^3]"}}
      - type: heat_source
        regions: right
        power_density: {{expression: "{right_source}"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
EXACT = "300[K] + sin(pi*y/1[m])*if(x < 1[m], 10[K]*x/1[m], 15[K] + 10/3*(x/1[m] - 1)*1[K])"
RIGHT_SOURCE = "3*pi^2*(15 + 10/3*(x/1[m] - 1))*sin(pi*y/1[m])*1[W/m^3]"


def _solve(path: Path) -> tuple[Any, Any]:
    """Run the backend on a model; return the solved field (on the whole mesh) and the result."""
    import yaml

    from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
    from omphys.infrastructure.gmsh.mesher import GmshMesher
    from omphys.interfaces.api import validate

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    states: dict[str, Any] = {}
    result = FenicsxSolverBackend()._solve_one(
        model,
        meshed,
        model.physics[0],
        model.studies[0].steps[0],
        path.parent / f"{path.stem}_out",
        "main_heat",
        states,
    )
    return states["heat"], result


def _mms_error(field: Any, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = field.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    right = 15.0 + 10.0 / 3.0 * (x[0] - 1.0)
    exact = 300.0 + ufl.sin(ufl.pi * x[1]) * ufl.conditional(ufl.lt(x[0], 1.0), 10 * x[0], right)
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((field - exact) ** 2 * dx))
    return float(np.sqrt(mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 3.0)])
def test_mms_with_a_jump_converges(
    degree: int, rate: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors, flows = [], []
    for cells in (4, 8, 16):
        name = f"contact_mms_p{degree}_{cells}"
        mesh = _mesh_file(shared_dir, name, 1.0 / cells, [1.0, 1.0], ["left", "right"])
        text = MMS.format(
            name=name, mesh=mesh.name, degree=degree, exact=EXACT, right_source=RIGHT_SOURCE
        )
        field, result = _solve(write_model(name, text))
        errors.append(_mms_error(field, degree))
        quantities = result[4]
        flows.append(next(v for _, b, _, v, _, s in quantities if s == ("left", "right")))
    rates = [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]
    assert rates[-1] == pytest.approx(rate, abs=0.2), (errors, rates)
    exact_flow = -20 / math.pi  # -k1 dT_a/dx through x = 1, per metre of depth
    flow_errors = [abs(f - exact_flow) for f in flows]
    assert flow_errors[-1] < flow_errors[0] / 4, (flows, exact_flow)
    assert flow_errors[-1] < 1e-2 * abs(exact_flow)


THIN = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [{regions}]
  boundaries: [west, east, south, north]
{interfaces}  source: {{mesh: {mesh}}}
materials:
  a: {{regions: left, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
  b: {{regions: right, properties: {{thermal_conductivity: 3 W/(m*K)}}}}
{layer}physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - type: temperature
        boundaries: west
        temperature: {{expression: "300[K] + 50[K]*cos(pi*y/1[m])"}}
      - {{type: temperature, boundaries: east, temperature: 280 K}}
{contact}studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  near: {{point: [0.9 m, 0.1 m]}}
  far: {{point: [{far} m, 0.1 m]}}
"""


def _probes(path: Path) -> dict[str, float]:
    """Run a model; return its probe values by probe name, in K."""
    out = path.parent / f"{path.stem}_out"
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    rows = _rows(out / "main_heat_probes.csv")
    return {r["probe"]: float(r["temperature [K]"]) for r in rows}


def test_thin_layer_converges_to_the_jump(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """J1: a layer of thickness d with k = d / R_c tends to the contact resistance.

    The temperatures 0.1 m from the joint on each side (the right block moves
    by d with the layer) converge to those of the jump solution; the net flow
    is the same for every d (the mean field is 1D), so it is not compared.
    """
    size, r_c = 0.05, 0.5
    mesh = _mesh_file(shared_dir, "thin_jump", size, [1.0, 1.0], ["left", "right"])
    text = THIN.format(
        name="thin_jump",
        regions="left, right",
        interfaces="  interfaces:\n    joint: {between: [left, right]}\n",
        mesh=mesh.name,
        layer="",
        contact=f"      - {{type: thermal_contact, boundaries: joint, "
        f"contact_resistance: {r_c} m^2*K/W}}\n",
        far=1.1,
    )
    jump = _probes(write_model("thin_jump", text))
    differences = []
    for d in (0.04, 0.02, 0.01):
        name = f"thin_{int(d * 1000)}"
        mesh = _mesh_file(shared_dir, name, size, [1.0, d, 1.0], ["left", "film", "right"])
        k = d / r_c
        layer = f"  film: {{regions: film, properties: {{thermal_conductivity: {k} W/(m*K)}}}}\n"
        text = THIN.format(
            name=name,
            regions="left, film, right",
            interfaces="",
            mesh=mesh.name,
            layer=layer,
            contact="",
            far=1.1 + d,
        )
        layered = _probes(write_model(name, text))
        differences.append(max(abs(layered[k] - jump[k]) for k in jump))
    rates = [math.log(differences[i] / differences[i + 1], 2) for i in range(len(differences) - 1)]
    assert all(r > 1.8 for r in rates), (jump, differences, rates)  # order 2 (in-plane: d^2)
    assert differences[-1] < 1e-2, (jump, differences, rates)

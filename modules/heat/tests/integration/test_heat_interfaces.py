"""Heat on interfaces between regions (ADR 0020, PR 3): ``dS``, surface sources, fixed values.

- 1D wall, copper 10 mm and steel 20 mm between 400 K and 300 K, with a
  surface source ``q_s`` on the junction: the temperature is piecewise linear
  with T_j = (q_s + k1 T_hot / L1 + k2 T_cold / L2) / (k1 / L1 + k2 / L2), so
  P1 is exact at every point; the source does not depend on the order of
  ``between``.
- The same wall with the junction held at 350 K: each layer is linear.
- Orientation: ``∫ n('+') . e_x dS`` over the interface between two
  rectangles is +L with ``between: [left, right]`` and -L reversed (UFL's own
  side is arbitrary); on an axisymmetric model ``∫ 1 dS`` is 2 pi r h.
- Interface flows (PR 4): on the wall, the heat leaving copper into the
  junction and leaving steel into it equal the analytic values and add up to
  -q_s; the outer flows add up to q_s. On the MMS, the flows leaving each side
  converge to -20/pi and -30/pi W/m.
- MMS, 2D: T = 300 K + 10 K sin(pi y) phi(x), phi = x on the left square,
  1.5 - 0.5 x on the right one (k = 1 and 3 W/(m K)): the flux jumps by
  q_s = 25 sin(pi y) W/m^2 at x = 1 m. The largest error on a line converges
  at order p + 1 (P1 2, P2 3).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

K_COPPER, K_STEEL = 400.0, 16.0  # W/(m*K)
L_COPPER, L_STEEL = 0.010, 0.020  # m
T_HOT, T_COLD = 400.0, 300.0  # K
Q_S = 5.0e4  # W/m^2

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
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 400 K}}
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - {joint}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  junction: {{point: [10 mm]}}
  across: {{line: {{from: [0 mm], to: [30 mm], points: 31}}}}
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


def _line(out: Path, probe: str, column: str = "x [m]") -> list[tuple[float, float]]:
    rows = [r for r in _rows(out / "main_heat_probes.csv") if r["probe"] == probe]
    return [(float(r[column]), float(r["temperature [K]"])) for r in rows]


def _wall(t_joint: float) -> Callable[[float], float]:
    def exact(x: float) -> float:
        if x <= L_COPPER:
            return T_HOT + (t_joint - T_HOT) * x / L_COPPER
        return t_joint + (T_COLD - t_joint) * (x - L_COPPER) / L_STEEL

    return exact


@pytest.mark.parametrize("between", ["copper, steel", "steel, copper"])
def test_surface_source_on_a_wall_junction(
    between: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    joint = "{type: surface_heat_source, boundaries: joint, heat_flux: 50 kW/m^2}"
    name = f"source_{between.split(',')[0]}"
    out = shared_dir / name
    report = run(write_model(name, WALL.format(name=name, between=between, joint=joint)), out)
    assert report.ok, [str(p) for p in report.problems]
    g1, g2 = K_COPPER / L_COPPER, K_STEEL / L_STEEL
    t_joint = (Q_S + g1 * T_HOT + g2 * T_COLD) / (g1 + g2)
    probes = {entry["probe"]: entry for entry in report.manifest["probes"]}
    assert probes["junction"]["value"] == pytest.approx(t_joint, abs=1e-8)
    exact = _wall(t_joint)
    line = _line(out, "across")
    assert len(line) == 31
    for x, value in line:
        assert value == pytest.approx(exact(x), abs=1e-8)


@pytest.mark.parametrize("between", ["copper, steel", "steel, copper"])
def test_interface_flows_close_the_balance(
    between: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    joint = "{type: surface_heat_source, boundaries: joint, heat_flux: 50 kW/m^2}"
    name = f"flow_{between.split(',')[0]}"
    report = run(
        write_model(name, WALL.format(name=name, between=between, joint=joint)),
        shared_dir / name,
    )
    assert report.ok, [str(p) for p in report.problems]
    g1, g2 = K_COPPER / L_COPPER, K_STEEL / L_STEEL
    t_joint = (Q_S + g1 * T_HOT + g2 * T_COLD) / (g1 + g2)
    entries = report.manifest["boundary_quantities"]
    outer = {e["boundary"]: e["value"] for e in entries if "from" not in e}
    sides = {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}
    first = between.split(",")[0].strip()
    assert next(iter(sides))[0] == first  # the first region of between comes first
    assert all(e["boundary"] == "joint" for e in entries if "from" in e)
    # Leaving copper towards steel: the heat conducted from the hot end, minus nothing.
    assert sides[("copper", "steel")] == pytest.approx(-g1 * (t_joint - T_HOT), rel=1e-9)
    assert sides[("steel", "copper")] == pytest.approx(-g2 * (t_joint - T_COLD), rel=1e-9)
    assert sum(sides.values()) == pytest.approx(-Q_S, rel=1e-9)
    assert outer["hot"] + outer["cold"] == pytest.approx(Q_S, rel=1e-9)


def test_fixed_temperature_on_an_interface(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    joint = "{type: temperature, boundaries: joint, temperature: 350 K}"
    out = shared_dir / "fixed_joint"
    model = WALL.format(name="fixed_joint", between="copper, steel", joint=joint)
    report = run(write_model("fixed_joint", model), out)
    assert report.ok, [str(p) for p in report.problems]
    exact = _wall(350.0)
    for x, value in _line(out, "across"):
        assert value == pytest.approx(exact(x), abs=1e-9)


# ----------------------------------------------------------------------------- 2D


def _two_squares(path: Path, size: float, width: float = 1.0) -> None:
    """Squares [0, w] x [0, 1] and [w, 2w] x [0, 1] (m), meshed at ``size``.

    Groups: ``left``, ``right``, ``west`` (x = 0), ``east`` (x = 2w), ``south``, ``north``.
    """
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("squares")
        a = gmsh.model.occ.addRectangle(0, 0, 0, width, 1.0)
        b = gmsh.model.occ.addRectangle(width, 0, 0, width, 1.0)
        gmsh.model.occ.fragment([(2, a)], [(2, b)])
        gmsh.model.occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [a], name="left")
        gmsh.model.addPhysicalGroup(2, [b], name="right")
        centres = {
            tag: gmsh.model.occ.getCenterOfMass(1, tag) for _, tag in gmsh.model.getEntities(1)
        }
        groups = {
            "west": lambda c: abs(c[0]) < 1e-9,
            "east": lambda c: abs(c[0] - 2 * width) < 1e-9,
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


def _squares_file(shared_dir: Path, name: str, size: float, width: float = 1.0) -> Path:
    from mpi4py import MPI

    path = shared_dir / f"{name}.msh"
    if MPI.COMM_WORLD.rank == 0:
        _two_squares(path, size, width)
    MPI.COMM_WORLD.barrier()
    return path


CONTEXT_MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [left, right]
  boundaries: [west]
  interfaces:
    joint: {{between: [{between}]}}
  source: {{mesh: {mesh}, unit: {unit}}}
materials:
  m: {{regions: [left, right], properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: west, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _context(path: Path) -> Any:
    from omphys.infrastructure.fenicsx.context import FenicsxContext
    from omphys.infrastructure.gmsh.mesher import GmshMesher

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    setup = model.physics[0]
    return FenicsxContext(model, meshed, setup, model.studies[0].steps[0])


def _assemble(context: Any, integrand: Any) -> float:
    from dolfinx import fem
    from mpi4py import MPI

    local = fem.assemble_scalar(fem.form(integrand * context.dS(["joint"])))
    return float(context.mesh.comm.allreduce(local, op=MPI.SUM))


@pytest.mark.parametrize(("between", "sign"), [("left, right", 1.0), ("right, left", -1.0)])
def test_interface_normal_points_from_the_first_region(
    between: str, sign: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import ufl
    from dolfinx import fem

    from omphys.domain.shared import Identifier

    mesh = _squares_file(shared_dir, "orient", 0.1)
    name = f"orient_{int(sign > 0)}"
    text = CONTEXT_MODEL.format(name=name, space="2d", between=between, mesh=mesh.name, unit="m")
    context = _context(write_model(name, text))
    n = context.interface_normal(Identifier("joint"))
    e_x = ufl.as_vector((1.0, 0.0))
    assert _assemble(context, ufl.dot(n, e_x)) == pytest.approx(sign, abs=1e-12)
    one = fem.Constant(context.mesh, 1.0)
    assert _assemble(context, one("+")) == pytest.approx(1.0, abs=1e-12)
    # '+' is the first region: a region indicator restricted to '+' is 1 on every facet.
    first = Identifier(between.split(",")[0].strip())
    indicator = fem.Function(fem.functionspace(context.mesh, ("DG", 0)))
    indicator.x.array[context.cell_tags.find(context.region_tag(first))] = 1.0
    indicator.x.scatter_forward()
    assert _assemble(context, indicator("+")) == pytest.approx(1.0, abs=1e-12)


def test_axisymmetric_interface_carries_the_weight(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from dolfinx import fem

    mesh = _squares_file(shared_dir, "axi", 0.1, width=0.5)
    text = CONTEXT_MODEL.format(
        name="axi", space="2d_axisymmetric", between="left, right", mesh=mesh.name, unit="m"
    )
    context = _context(write_model("axi", text))
    one = fem.Constant(context.mesh, 1.0)
    # The interface is the cylinder r = 0.5 m, 1 m high.
    assert _assemble(context, one("+")) == pytest.approx(2 * math.pi * 0.5, rel=1e-12)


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
      - type: surface_heat_source
        boundaries: joint
        heat_flux: {{expression: "25[W/m^2]*sin(pi*y/1[m])"}}
    sources:
      - type: heat_source
        regions: left
        power_density: {{expression: "10*pi^2*x/1[m]*sin(pi*y/1[m])*1[W/m^3]"}}
      - type: heat_source
        regions: right
        power_density: {{expression: "30*pi^2*(1.5 - 0.5*x/1[m])*sin(pi*y/1[m])*1[W/m^3]"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
EXACT = "300[K] + 10[K]*sin(pi*y/1[m])*if(x < 1[m], x/1[m], 1.5 - 0.5*x/1[m])"


def _l2_error(path: Path) -> float:
    """Solve the model's forms (surface source included) and return the L2 error (K m)."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    from omphys_heat.infrastructure.fenicsx.formulation import HeatFenicsxFormulation

    context = _context(path)
    setup = context.setup
    forms = HeatFenicsxFormulation(setup.discretization.degree).stationary(context, setup)
    problem = LinearProblem(
        forms.a,
        forms.L,
        bcs=forms.bcs,
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"{path.stem}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    x = ufl.SpatialCoordinate(context.mesh)
    phi = ufl.conditional(ufl.lt(x[0], 1.0), x[0], 1.5 - 0.5 * x[0])
    exact = 300.0 + 10.0 * ufl.sin(ufl.pi * x[1]) * phi
    degree = 2 * setup.discretization.degree + 4
    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": degree})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 3.0)])
def test_mms_with_a_surface_source_converges(
    degree: int, rate: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors = []
    for cells in (4, 8, 16):
        name = f"mms_p{degree}_{cells}"
        mesh = _squares_file(shared_dir, name, 1.0 / cells)
        text = MMS.format(name=name, mesh=mesh.name, degree=degree, exact=EXACT)
        errors.append(_l2_error(write_model(name, text)))
    rates = [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]
    assert rates[-1] == pytest.approx(rate, abs=0.2), (errors, rates)


def test_mms_runs_end_to_end(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    """``omphys run`` on the MMS model: the solution is within the P1 error of the exact one."""
    mesh = _squares_file(shared_dir, "mms_run", 1.0 / 16)
    probes = "probes:\n  centre: {point: [1 m, 0.5 m]}\n"
    text = MMS.format(name="mms_run", mesh=mesh.name, degree=1, exact=EXACT) + probes
    report = run(write_model("mms_run", text), shared_dir / "mms_run")
    assert report.ok, [str(p) for p in report.problems]
    probes = {entry["probe"]: entry for entry in report.manifest["probes"]}
    assert probes["centre"]["value"] == pytest.approx(310.0, abs=0.05)


def _interface_flows(report: Any) -> dict[tuple[str, str], float]:
    entries = report.manifest["boundary_quantities"]
    return {(e["from"], e["to"]): e["value"] for e in entries if "from" in e}


@pytest.mark.parametrize("degree", [1, 2])
def test_interface_flows_converge(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """-k dT/dn leaving each side: -20/pi (left, k = 1) and -30/pi W/m (right, k = 3)."""
    exact = {("left", "right"): -20 / math.pi, ("right", "left"): -30 / math.pi}
    errors = []
    for cells in (8, 16):
        name = f"flow_p{degree}_{cells}"
        mesh = _squares_file(shared_dir, name, 1.0 / cells)
        text = MMS.format(name=name, mesh=mesh.name, degree=degree, exact=EXACT)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        flows = _interface_flows(report)
        assert sum(flows.values()) == pytest.approx(-50 / math.pi, rel=0.05)
        errors.append(max(abs(flows[k] - v) for k, v in exact.items()))
    assert errors[-1] < errors[0] / 2 ** (degree + 0.5), errors
    assert errors[-1] < (0.1 if degree == 1 else 1e-3), errors

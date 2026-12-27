"""Electrical contact resistance: a potential that jumps across an interface (ADR 0020, PR 8).

- 1D, two conductors in series (5000 S/m over 10 mm, 1000 S/m over 20 mm) between
  1 V and ground, with ``R_c = 1e-5 ohm m^2`` at the junction, given as
  ``electrical_contact`` or as a ``thin_resistive_layer`` (10 um at 1 S/m): the
  current density is ``J = U / (L1/sigma1 + R_c + L2/sigma2)``, each conductor is
  linear and the potential jumps by ``J R_c`` (P1 is exact): probes on both sides,
  the jump, the currents (outer and through the contact, each side) and the power
  dissipated in the contact ``J^2 R_c`` to round-off, for both orders of ``between``.
- The same series with sigma(V) tabulated (Newton's method on the block system):
  the current from the Kirchhoff transform on each side of the contact, to 1e-9.
- 2D, the same series in two rectangles 1 m high (``sigma`` 2 and 1 S/m, 1 m each,
  ``R_c = 0.5 ohm m^2``), insulated above and below: the current per metre of depth
  is ``U / R`` with ``R = L1/(sigma1 A) + R_c/A + L2/(sigma2 A)``; the currents in
  and out and through the contact agree (current conservation).
- MMS, 2D: squares [0, 1] x [0, 1] (sigma = 1) and [1, 2] x [0, 1] (sigma = 3 S/m),
  ``R_c = 0.5 ohm m^2`` at x = 1 m: ``V_a = 10 V x sin(pi y)``,
  ``V_b = sin(pi y) (15 + 10/3 (x - 1)) V`` (current density continuous,
  ``V_a - V_b = R_c J_n``). L2 error rates p + 1 (P1 2, P2 3); the current through
  the contact converges to -20/pi A/m and the contact power to 25 W/m.
- 3D, the example ``examples/electric/busbar_joint`` (two copper bars from a STEP
  file): the currents and the contact power against resistances in series.
- The derived field ``current_density`` (J = -sigma grad V on the broken potential,
  discontinuous Lagrange): uniform ``J`` through the 1D series (to round-off); in
  the 2D series, with and without the contact, ``(J_x, J_y) = (I/A, 0)`` in every
  cell of the VTK file; two conductors side by side carrying current along y keep
  their own ``J_y = sigma_i U / H`` up to the interface (the jump of the tangential
  current, which a continuous field would smear); in the MMS, L2 rates p (P1 1, P2 2).
- Transient steps (quasi-static): the series is solved at each instant with the data of
  that instant, so ``J(t) = U(t) / (L1/sigma1 + R_c(t) + L2/sigma2)``: probes, currents and
  contact power at every output instant, the first included, in 1D (each scheme, adaptive
  steps, a thin layer, ``R_c`` that varies in time, sigma(V) tabulated) and in 2D, and
  a second step that goes on from the first.

The contact's heat in ``joule_heating`` is in ``test_joule_contact.py`` (multiphysics).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA_1, SIGMA_2 = 5000.0, 1000.0  # S/m
L_1, L_2 = 0.010, 0.020  # m
U = 1.0  # V
R_C = 1.0e-5  # ohm*m^2

WALL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [terminal, earth]
  interfaces:
    joint: {{between: [{between}]}}
  source:
    primitive: interval
    layers: {{first: 10 mm, second: 20 mm}}
    sides: {{terminal: xmin, earth: xmax}}
mesh: {{max_size: 2.5 mm}}
materials:
  m1: {{regions: first, properties: {{electrical_conductivity: 5000 S/m}}}}
  m2: {{regions: second, properties: {{electrical_conductivity: 1000 S/m}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 1 V}}
      - {{type: ground, boundaries: earth}}
      - {contact}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: [xdmf, vtk]}}
probes:
  before: {{point: [9.999 mm]}}
  after: {{point: [10.001 mm]}}
  first: {{line: {{from: [0 mm], to: [9.5 mm], points: 20}}}}
  second: {{line: {{from: [10.5 mm], to: [30 mm], points: 40}}}}
"""
CONTACT = "{type: electrical_contact, boundaries: joint, contact_resistance: 0.1 ohm*cm^2}"
LAYER = (
    "{type: thin_resistive_layer, boundaries: joint, thickness: 10 um, "
    "electrical_conductivity: 1 S/m}"
)


def _density() -> float:
    """Current density through the series, in A/m^2."""
    return U / (L_1 / SIGMA_1 + R_C + L_2 / SIGMA_2)


def _potential(x: float) -> float:
    """Exact potential, in V, at x in m (the first conductor's side at the junction)."""
    j = _density()
    if x <= L_1:
        return U - j * x / SIGMA_1
    return j * (L_1 + L_2 - x) / SIGMA_2


@pytest.mark.parametrize(
    ("between", "degree", "contact"),
    [
        ("first, second", 1, CONTACT),
        ("second, first", 2, CONTACT),
        ("first, second", 1, LAYER),
    ],
)
def test_conductors_in_series_with_a_contact_are_exact(
    between: str,
    degree: int,
    contact: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    kind = contact.split(",")[0].split(": ")[1]
    name = f"econtact_{between.split(',')[0]}_p{degree}_{kind}"
    out = shared_dir / name
    text = WALL.format(name=name, between=between, degree=degree, contact=contact)
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    j = _density()
    rows = probe_rows(out / "main_electric_probes.csv")
    for row in rows:
        x = float(row["x [m]"])
        assert float(row["electric_potential [V]"]) == pytest.approx(_potential(x), abs=1e-12)
    values = {r["probe"]: float(r["electric_potential [V]"]) for r in rows}
    left = values["before"] - j / SIGMA_1 * 1e-6  # extrapolated to the junction
    right = values["after"] + j / SIGMA_2 * 1e-6
    assert left - right == pytest.approx(j * R_C, rel=1e-9)
    entries = report.manifest["boundary_quantities"]
    currents = [e for e in entries if e["name"] == "current"]
    outer = {e["boundary"]: e["value"] for e in currents if "from" not in e}
    sides = {(e["from"], e["to"]): e["value"] for e in currents if "from" in e}
    assert outer["terminal"] == pytest.approx(-j, rel=1e-10)
    assert outer["earth"] == pytest.approx(j, rel=1e-10)
    assert sides[("first", "second")] == pytest.approx(j, rel=1e-10)
    assert sides[("second", "first")] == pytest.approx(-j, rel=1e-10)
    assert {e["unit"] for e in currents} == {"A/m^2"}
    [power] = [e for e in entries if e["name"] == "contact_power"]
    assert power["boundary"] == "joint" and power["unit"] == "W/m^2"
    assert power["from"] == between.split(",")[0].strip()
    assert power["value"] == pytest.approx(j**2 * R_C, rel=1e-9)
    fields = {f["name"]: f for f in report.manifest["fields"]}
    assert fields["electric_potential"]["max"] == pytest.approx(U, abs=1e-12)
    assert fields["electric_potential"]["min"] == pytest.approx(0.0, abs=1e-12)
    density = fields["current_density"]
    print(f"{name}: J {density['min']!r} to {density['max']!r}, exact {j!r}")
    assert density["unit"] == "A/m^2"
    assert (density["min"], density["max"]) == pytest.approx((j, j), rel=1e-12)
    files = {Path(f).name for f in report.manifest["files"]}
    assert {"main_electric_first.xdmf", "main_electric_second.xdmf"} <= files
    assert "main_electric.pvd" in files
    assert {"main_electric_current_density.xdmf", "main_electric_current_density.pvd"} <= files


def _tabulated(u: float) -> tuple[float, float, float]:
    """``J`` (A/m^2), ``V1`` and ``V2`` (V) of the series with sigma(V) linear, at ``u`` V."""

    def phi(v: float) -> float:
        return 1000.0 * v + 1000.0 * v * v

    def sides(j: float) -> tuple[float, float]:
        v2 = (-1000.0 + math.sqrt(1.0e6 + 4000.0 * j * L_2)) / 2000.0
        return v2 + j * R_C, v2

    low, high = 0.0, phi(u) / L_1
    for _ in range(200):  # bisection on J: Phi(U) - Phi(V1(J)) - J L1 decreases with J
        j = 0.5 * (low + high)
        low, high = (j, high) if phi(u) - phi(sides(j)[0]) - j * L_1 > 0 else (low, j)
    j = 0.5 * (low + high)
    return j, *sides(j)


def _with_table(text: str) -> str:
    """Give both conductors sigma(V) from 1000 to 3000 S/m over 0 to 1 V."""
    table = "{table: {electric_potential: [0 V, 1 V], value: [1000 S/m, 3000 S/m]}}"
    for value in ("5000 S/m", "1000 S/m"):
        text = text.replace(
            f"electrical_conductivity: {value}", f"electrical_conductivity: {table}"
        )
    return text


@pytest.mark.parametrize("degree", [1, 2])
def test_conductivity_tabulated_in_the_potential_with_a_contact(
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """sigma(V) linear, 1000 to 3000 S/m over 0 to 1 V, in both conductors (Newton on blocks).

    With ``Phi(V) = 1000 V + 1000 V^2`` (A/m, the integral of sigma), the current
    density J and the potentials V1, V2 on each side of the contact solve
    ``Phi(U) - Phi(V1) = J L1``, ``V1 - V2 = J R_c``, ``Phi(V2) = J L2``; the
    Kirchhoff transform makes the nodal values exact in 1D.
    """
    j, v1, v2 = _tabulated(U)
    name = f"econtact_table_p{degree}"
    text = _with_table(
        WALL.format(name=name, between="first, second", degree=degree, contact=CONTACT)
    ).replace("{type: stationary}", "{type: stationary, solver: {relative_tolerance: 1e-12}}")
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    entries = report.manifest["boundary_quantities"]
    currents = {
        (e["boundary"], e.get("from")): e["value"] for e in entries if e["name"] == "current"
    }
    assert currents[("terminal", None)] == pytest.approx(-j, rel=1e-9)
    assert currents[("earth", None)] == pytest.approx(j, rel=1e-9)
    assert currents[("joint", "first")] == pytest.approx(j, rel=1e-9)
    rows = probe_rows(out / "main_electric_probes.csv")
    values = {r["probe"]: float(r["electric_potential [V]"]) for r in rows}
    # 1 um from the joint: extrapolate with the slope J / sigma(V) there (the field is
    # exact at the nodes; 1 um inside an element P1 is off by h * 1 um * |V''| / 2, 3e-7 V).
    left = values["before"] - j / (1000.0 + 2000.0 * v1) * 1e-6
    right = values["after"] + j / (1000.0 + 2000.0 * v2) * 1e-6
    assert left == pytest.approx(v1, abs=1e-6)
    assert right == pytest.approx(v2, abs=1e-6)
    assert left - right == pytest.approx(j * R_C, rel=1e-6)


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


def _mesh_file(shared_dir: Path, name: str, size: float) -> Path:
    from mpi4py import MPI

    path = shared_dir / f"{name}.msh"
    if MPI.COMM_WORLD.rank == 0:
        _rectangles(path, size, [1.0, 1.0], ["left", "right"])
    MPI.COMM_WORLD.barrier()
    return path


SERIES = """\
schema_version: 1
name: series_2d
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [west, east, south, north]
  interfaces:
    joint: {between: [left, right]}
  source: {mesh: series_2d.msh}
materials:
  a: {regions: left, properties: {electrical_conductivity: 2 S/m}}
  b: {regions: right, properties: {electrical_conductivity: 1 S/m}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: west, electric_potential: 2 V}
      - {type: ground, boundaries: east}
      - {type: electrical_contact, boundaries: joint, contact_resistance: 0.5 ohm*m^2}
studies:
  main: {steps: [{type: stationary}]}
output: {formats: [xdmf, vtk]}
"""


def _vtk_cells(path: Path, name: str) -> tuple[Any, Any]:
    """Cell centres and cell values (mean of each cell's own nodes) of a VTK collection.

    Read on every process with PyVista, as ParaView and FreeCAD read it: the
    last instant, every piece. A discontinuous field has its own values at each
    cell's nodes, so the cell means are the cell's values.
    """
    pv = pytest.importorskip("pyvista")
    from mpi4py import MPI

    MPI.COMM_WORLD.barrier()
    reader = pv.get_reader(str(path))
    reader.set_active_time_value(reader.time_values[-1])
    grid = reader.read()[0].point_data_to_cell_data()
    return grid.cell_centers().points, grid.cell_data[name]


def test_two_conductors_in_series_2d(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    _mesh_file(shared_dir, "series_2d", 0.1)
    out = shared_dir / "series_out"
    report = run(write_model("series_2d", SERIES), out)
    assert report.ok, [str(p) for p in report.problems]
    area = 1.0  # m^2 per metre of depth
    resistance = 1.0 / (2.0 * area) + 0.5 / area + 1.0 / (1.0 * area)  # ohm*m
    current = 2.0 / resistance  # A/m
    # The current density crosses the contact unchanged: (I/A, 0) in every cell.
    _, values = _vtk_cells(out / "main_electric_current_density.pvd", "current_density")
    assert values[:, 0] == pytest.approx(current / area, rel=1e-12)
    assert values[:, 1] == pytest.approx(0.0, abs=1e-12 * current)
    entries = report.manifest["boundary_quantities"]
    currents = [e for e in entries if e["name"] == "current"]
    outer = {e["boundary"]: e["value"] for e in currents if "from" not in e}
    sides = {(e["from"], e["to"]): e["value"] for e in currents if "from" in e}
    assert outer["west"] == pytest.approx(-current, rel=1e-10)
    assert outer["east"] == pytest.approx(current, rel=1e-10)
    assert outer["south"] == pytest.approx(0.0, abs=1e-10)
    assert outer["north"] == pytest.approx(0.0, abs=1e-10)
    assert sides[("left", "right")] == pytest.approx(current, rel=1e-10)
    assert sides[("right", "left")] == pytest.approx(-current, rel=1e-10)
    [power] = [e for e in entries if e["name"] == "contact_power"]
    assert power["unit"] == "W/m"
    assert power["value"] == pytest.approx(current**2 * 0.5 / area, rel=1e-9)


def test_current_density_of_conductors_in_series_without_contact_2d(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The same series joined perfectly: J_x continuous across materials, U / (L1/s1 + L2/s2)."""
    _mesh_file(shared_dir, "series_2d", 0.1)
    text = SERIES.replace(
        "      - {type: electrical_contact, boundaries: joint, contact_resistance: 0.5 ohm*m^2}\n",
        "",
    )
    out = shared_dir / "series_perfect_out"
    report = run(write_model("series_2d_perfect", text), out)
    assert report.ok, [str(p) for p in report.problems]
    density = 2.0 / (1.0 / 2.0 + 1.0 / 1.0)  # A/m^2
    _, values = _vtk_cells(out / "main_electric_current_density.pvd", "current_density")
    assert values[:, 0] == pytest.approx(density, rel=1e-12)
    assert values[:, 1] == pytest.approx(0.0, abs=1e-12 * density)
    [field] = [f for f in report.manifest["fields"] if f["name"] == "current_density"]
    assert field["max"] == pytest.approx(density, rel=1e-12)


SIDE_BY_SIDE = """\
schema_version: 1
name: side_by_side
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [west, east, south, north]
  source: {mesh: side_by_side.msh}
materials:
  a: {regions: left, properties: {electrical_conductivity: 2 S/m}}
  b: {regions: right, properties: {electrical_conductivity: 1 S/m}}
physics:
  electric:
    type: electric_currents
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: electric_potential, boundaries: north, electric_potential: 3 V}
      - {type: ground, boundaries: south}
studies:
  main: {steps: [{type: stationary}]}
output: {formats: [xdmf, vtk]}
"""


@pytest.mark.parametrize("degree", [1, 2])
def test_current_density_jumps_between_conductors_side_by_side(
    degree: int, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Current along y in both conductors: J_y = sigma_i U / H on each side of x = 1 m."""
    import numpy as np

    _mesh_file(shared_dir, "side_by_side", 0.1)
    name = f"side_by_side_p{degree}"
    text = SIDE_BY_SIDE.replace("DEGREE", str(degree))
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    centres, values = _vtk_cells(out / "main_electric_current_density.pvd", "current_density")
    expected = np.where(centres[:, 0] < 1.0, -2.0 * 3.0, -1.0 * 3.0)  # from north to south
    np.testing.assert_allclose(values[:, 1], expected, rtol=1e-12)
    np.testing.assert_allclose(values[:, 0], 0.0, atol=1e-12)
    [field] = [f for f in report.manifest["fields"] if f["name"] == "current_density"]
    assert (field["min"], field["max"]) == pytest.approx((-6.0, 0.0), abs=1e-12)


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
  a: {{regions: left, properties: {{electrical_conductivity: 1 S/m}}}}
  b: {{regions: right, properties: {{electrical_conductivity: 3 S/m}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - type: electric_potential
        boundaries: [west, east, south, north]
        electric_potential: {{expression: "{exact}"}}
      - {{type: electrical_contact, boundaries: joint, contact_resistance: 0.5 ohm*m^2}}
    sources:
      - type: current_source
        regions: left
        current_source: {{expression: "10*pi^2*x/1[m]*sin(pi*y/1[m])*1[A/m^3]"}}
      - type: current_source
        regions: right
        current_source: {{expression: "{right_source}"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
EXACT = "sin(pi*y/1[m])*if(x < 1[m], 10[V]*x/1[m], 15[V] + 10/3*(x/1[m] - 1)*1[V])"
RIGHT_SOURCE = "3*pi^2*(15 + 10/3*(x/1[m] - 1))*sin(pi*y/1[m])*1[A/m^3]"


def _solve(path: Path) -> tuple[Any, Any, Any]:
    """Run the backend on a model; return the solved field (on the whole mesh), the result
    and the derived ``current_density`` (a dolfinx function on the whole mesh)."""
    import yaml

    from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
    from omphys.infrastructure.fenicsx.context import FenicsxContext
    from omphys.infrastructure.gmsh.mesher import GmshMesher
    from omphys.interfaces.api import validate
    from omphys_electric.infrastructure.fenicsx import ElectricFenicsxFormulation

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
        "main_electric",
        states,
    )
    setup, step = model.physics[0], model.studies[0].steps[0]
    context = FenicsxContext(model, meshed, setup, step)
    density, *_ = ElectricFenicsxFormulation().derived_fields(context, setup, states["electric"])
    return states["electric"], result, density.function


def _mms_error(field: Any, degree: int, density: Any = None) -> float:
    """L2 error of the broken potential or, given the derived ``density``, of J = -sigma grad V."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = field.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    left = ufl.lt(x[0], 1.0)
    right = 15.0 + 10.0 / 3.0 * (x[0] - 1.0)
    exact = ufl.sin(ufl.pi * x[1]) * ufl.conditional(left, 10 * x[0], right)
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 2 * degree + 4})
    if density is None:
        difference: Any = field - exact
    else:  # sigma 1 on the left, 3 S/m on the right; exact is smooth inside each cell
        sigma = ufl.conditional(left, 1.0, 3.0)
        difference = density + sigma * ufl.grad(exact)
    local = fem.assemble_scalar(fem.form(ufl.inner(difference, difference) * dx))
    return float(np.sqrt(mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 3.0)])
def test_mms_with_a_jump_in_potential_converges(
    degree: int, rate: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors, j_errors, currents, powers = [], [], [], []
    for cells in (4, 8, 16):
        name = f"econtact_mms_p{degree}_{cells}"
        mesh = _mesh_file(shared_dir, name, 1.0 / cells)
        text = MMS.format(
            name=name, mesh=mesh.name, degree=degree, exact=EXACT, right_source=RIGHT_SOURCE
        )
        field, result, density = _solve(write_model(name, text))
        errors.append(_mms_error(field, degree))
        j_errors.append(_mms_error(field, degree, density))
        quantities = result[4]
        currents.append(
            next(v for n, _, _, v, _, s in quantities if n == "current" and s == ("left", "right"))
        )
        powers.append(next(v for n, _, _, v, _, _ in quantities if n == "contact_power"))
    rates = [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]
    assert rates[-1] == pytest.approx(rate, abs=0.2), (errors, rates)
    j_rates = [math.log(j_errors[i] / j_errors[i + 1], 2) for i in range(len(j_errors) - 1)]
    print(f"contact MMS P{degree}: J L2 errors {j_errors}, rates {j_rates}")
    assert j_rates[-1] == pytest.approx(rate - 1, abs=0.2), (j_errors, j_rates)
    exact_current = -20 / math.pi  # -sigma_a dV_a/dx through x = 1, per metre of depth
    current_errors = [abs(c - exact_current) for c in currents]
    assert current_errors[-1] < current_errors[0] / 4, (currents, exact_current)
    assert current_errors[-1] < 1e-2 * abs(exact_current)
    power_errors = [abs(p - 25.0) for p in powers]  # g_c (V_a - V_b)^2 = 2 * 25 sin^2
    assert power_errors[-1] < power_errors[0] / 4, powers
    assert power_errors[-1] < 1e-2 * 25.0


# --------------------------------------------------------------- transient steps

TIMES = (0.0, 0.25, 0.5, 0.75, 1.0)  # s
RAMP = '{expression: "0.2[V] + 0.8[V/s]*t"}'
GROWING = CONTACT.replace("0.1 ohm*cm^2", '{expression: "1e-5[ohm*m^2]*(1 + 2*t/1[s])"}')


def _ramp(t: float) -> float:
    """Potential of the terminal, in V, at t in s."""
    return 0.2 + 0.8 * t


def _transient(text: str, more: str = "") -> str:
    """Ramp the terminal over one transient step of 1 s, with the boundary series."""
    stepped = f"{{type: transient, span: {{end: 1 s, step: 0.25 s}}{more}}}"
    changed = (
        text.replace("electric_potential: 1 V}", f"electric_potential: {RAMP}}}")
        .replace("{type: stationary}", stepped)
        .replace("formats: [xdmf, vtk]", "formats: [xdmf, vtk], boundary_series: true")
    )
    assert RAMP in changed and stepped in changed and "boundary_series" in changed
    return changed


def _series(path: Path) -> dict[tuple[str, str, str], dict[float, float]]:
    """Boundary series of a run: values by instant, for each quantity, boundary and ``from``."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    found: dict[tuple[str, str, str], dict[float, float]] = {}
    for row in comm.bcast(rows, root=0):
        assert row["interval [s]"] == ""  # no time step to balance
        assert row["time [s]"] == row["output [s]"]
        key = (row["quantity"], row["boundary"], row["from"])
        found.setdefault(key, {})[float(row["time [s]"])] = float(row["value"])
    return found


def _check_series(
    found: dict[tuple[str, str, str], dict[float, float]],
    names: tuple[str, str, str, str],
    current: Callable[[float], float],
    power: Callable[[float], float],
    rel: float,
) -> None:
    """Check every current and the contact power at every instant."""
    inlet, outlet, first, second = names
    expected: dict[tuple[str, str, str], Callable[[float], float]] = {
        ("current", inlet, ""): lambda t: -current(t),
        ("current", outlet, ""): current,
        ("current", "joint", first): current,
        ("current", "joint", second): lambda t: -current(t),
        ("contact_power", "joint", first): power,
    }
    worst = 0.0
    for key, exact in expected.items():
        assert sorted(found[key]) == pytest.approx(TIMES)
        for t, value in found[key].items():
            worst = max(worst, abs(value / exact(t) - 1))
    print(f"largest relative error of the currents and the contact power: {worst:.2e}")
    assert worst < rel


@pytest.mark.parametrize(
    ("contact", "more"),
    [
        (CONTACT, ", scheme: backward_euler"),
        (CONTACT, ", scheme: crank_nicolson"),
        (CONTACT, ", adaptive: {tolerance: 0.001}"),
        (LAYER, ""),
        (GROWING, ", solver: {relative_tolerance: 1e-12}"),
    ],
    ids=["backward_euler", "crank_nicolson", "adaptive", "layer", "growing"],
)
def test_a_transient_step_follows_the_series_at_every_instant(
    contact: str,
    more: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """No initial value is given: the first instant is solved too, as without a contact."""
    text = WALL.format(name="ramped", between="first, second", degree=1, contact=contact)
    out = shared_dir / "ramped_out"
    report = run(write_model("ramped", _transient(text, more)), out)
    assert report.ok, [str(p) for p in report.problems]

    def resistance(t: float) -> float:
        return R_C * (1 + 2 * t) if contact == GROWING else R_C

    def density(t: float) -> float:
        return _ramp(t) / (L_1 / SIGMA_1 + resistance(t) + L_2 / SIGMA_2)

    _check_series(
        _series(out / "main_electric_boundaries.csv"),
        ("terminal", "earth", "first", "second"),
        density,
        lambda t: density(t) ** 2 * resistance(t),
        1e-9,
    )
    rows = probe_rows(out / "main_electric_probes.csv")
    assert {float(r["time [s]"]) for r in rows} == set(TIMES)
    for row in rows:
        x, t = float(row["x [m]"]), float(row["time [s]"])
        in_first = x <= L_1
        j = density(t)
        exact = _ramp(t) - j * x / SIGMA_1 if in_first else j * (L_1 + L_2 - x) / SIGMA_2
        assert float(row["electric_potential [V]"]) == pytest.approx(exact, abs=1e-11)
    [field] = [f for f in report.manifest["fields"] if f["name"] == "electric_potential"]
    assert field["max"] == pytest.approx(_ramp(1.0), rel=1e-12)


def test_a_transient_step_with_a_contact_and_a_tabulated_conductivity(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Newton's method on the blocks at each instant, against the Kirchhoff transform."""
    text = WALL.format(name="table", between="first, second", degree=2, contact=CONTACT)
    text = _with_table(_transient(text, ", solver: {relative_tolerance: 1e-12}"))
    out = shared_dir / "table_out"
    report = run(write_model("table", text), out)
    assert report.ok, [str(p) for p in report.problems]
    _check_series(
        _series(out / "main_electric_boundaries.csv"),
        ("terminal", "earth", "first", "second"),
        lambda t: _tabulated(_ramp(t))[0],
        lambda t: _tabulated(_ramp(t))[0] ** 2 * R_C,
        1e-8,
    )


def test_a_second_transient_step_goes_on_with_the_contact(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The broken result of the first step is the start of Newton's method in the second."""
    text = _with_table(
        WALL.format(name="twice", between="first, second", degree=1, contact=CONTACT)
    )
    solver = "solver: {relative_tolerance: 1e-12}"
    text = _transient(text, f", {solver}").replace(
        "{steps: [", f"{{steps: [{{type: stationary, {solver}}}, "
    )
    out = shared_dir / "twice_out"
    report = run(write_model("twice", text), out)
    assert report.ok, [str(p) for p in report.problems]
    [last] = [
        e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "current" and e["boundary"] == "earth" and e["step"] == 2
    ]
    assert last == pytest.approx(_tabulated(_ramp(1.0))[0], rel=1e-8)


def test_a_transient_step_in_2d_follows_the_series(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """``I(t) = U(t) / (L1/(sigma1 A) + R_c/A + L2/(sigma2 A))`` on every cut."""
    _mesh_file(shared_dir, "series_2d", 0.1)
    out = shared_dir / "series_transient_out"
    text = _transient(SERIES.replace("electric_potential: 2 V}", "electric_potential: 1 V}"))
    report = run(write_model("series_2d_transient", text), out)
    assert report.ok, [str(p) for p in report.problems]

    def current(t: float) -> float:
        return _ramp(t) / (1.0 / 2.0 + 0.5 + 1.0 / 1.0)

    found = _series(out / "main_electric_boundaries.csv")
    _check_series(
        found, ("west", "east", "left", "right"), current, lambda t: current(t) ** 2 * 0.5, 1e-9
    )
    for side in ("south", "north"):
        assert max(abs(v) for v in found["current", side, ""].values()) < 1e-10
    _, values = _vtk_cells(out / "main_electric_current_density.pvd", "current_density")
    assert values[:, 0] == pytest.approx(current(1.0), rel=1e-11)
    assert values[:, 1] == pytest.approx(0.0, abs=1e-11)


EXAMPLE = Path(__file__).parents[4] / "examples" / "electric" / "busbar_joint" / "model.yaml"


def test_busbar_joint_example_matches_resistances_in_series(shared_dir: Path) -> None:
    """3D, from a STEP file: I = U / (L1/(sigma A) + R_c/A + L2/(sigma A)), I^2 R_c/A."""
    report = run(EXAMPLE, shared_dir / "busbar_joint")
    assert report.ok, [str(p) for p in report.problems]
    area, sigma = 5e-5, 5.96e7
    resistance = 0.05 / (sigma * area) + 1e-9 / area + 0.05 / (sigma * area)
    current = 0.01 / resistance
    entries = report.manifest["boundary_quantities"]
    values = {(e["name"], e["boundary"], e.get("from")): e["value"] for e in entries}
    assert values == pytest.approx(
        {
            ("current", "terminal", None): -current,
            ("current", "ground_end", None): current,
            ("current", "joint", "left_bar"): current,
            ("current", "joint", "right_bar"): -current,
            ("contact_power", "joint", "left_bar"): current**2 * 1e-9 / area,
        },
        rel=1e-9,
    )

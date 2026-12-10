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
- Refused with a message, for now: a transient step with a contact (quasi-static
  physics) and a ``joule_heating`` coupling with a contact.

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
    [field] = report.manifest["fields"]
    assert field["max"] == pytest.approx(U, abs=1e-12)
    assert field["min"] == pytest.approx(0.0, abs=1e-12)
    files = {Path(f).name for f in report.manifest["files"]}
    assert {"main_electric_first.xdmf", "main_electric_second.xdmf"} <= files
    assert "main_electric.pvd" in files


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

    def phi(v: float) -> float:
        return 1000.0 * v + 1000.0 * v * v

    def sides(j: float) -> tuple[float, float]:
        v2 = (-1000.0 + math.sqrt(1.0e6 + 4000.0 * j * L_2)) / 2000.0
        return v2 + j * R_C, v2

    low, high = 0.0, phi(U) / L_1
    for _ in range(200):  # bisection on J: Phi(U) - Phi(V1(J)) - J L1 decreases with J
        j = 0.5 * (low + high)
        low, high = (j, high) if phi(U) - phi(sides(j)[0]) - j * L_1 > 0 else (low, j)
    j = 0.5 * (low + high)
    v1, v2 = sides(j)
    name = f"econtact_table_p{degree}"
    table = "{table: {electric_potential: [0 V, 1 V], value: [1000 S/m, 3000 S/m]}}"
    text = (
        WALL.format(name=name, between="first, second", degree=degree, contact=CONTACT)
        .replace("electrical_conductivity: 5000 S/m", f"electrical_conductivity: {table}")
        .replace("electrical_conductivity: 1000 S/m", f"electrical_conductivity: {table}")
        .replace("{type: stationary}", "{type: stationary, solver: {relative_tolerance: 1e-12}}")
    )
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
"""


def test_two_conductors_in_series_2d(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    _mesh_file(shared_dir, "series_2d", 0.1)
    report = run(write_model("series_2d", SERIES), shared_dir / "series_out")
    assert report.ok, [str(p) for p in report.problems]
    area = 1.0  # m^2 per metre of depth
    resistance = 1.0 / (2.0 * area) + 0.5 / area + 1.0 / (1.0 * area)  # ohm*m
    current = 2.0 / resistance  # A/m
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
        "main_electric",
        states,
    )
    return states["electric"], result


def _mms_error(field: Any, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = field.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    right = 15.0 + 10.0 / 3.0 * (x[0] - 1.0)
    exact = ufl.sin(ufl.pi * x[1]) * ufl.conditional(ufl.lt(x[0], 1.0), 10 * x[0], right)
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((field - exact) ** 2 * dx))
    return float(np.sqrt(mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 3.0)])
def test_mms_with_a_jump_in_potential_converges(
    degree: int, rate: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors, currents, powers = [], [], []
    for cells in (4, 8, 16):
        name = f"econtact_mms_p{degree}_{cells}"
        mesh = _mesh_file(shared_dir, name, 1.0 / cells)
        text = MMS.format(
            name=name, mesh=mesh.name, degree=degree, exact=EXACT, right_source=RIGHT_SOURCE
        )
        field, result = _solve(write_model(name, text))
        errors.append(_mms_error(field, degree))
        quantities = result[4]
        currents.append(
            next(v for n, _, _, v, _, s in quantities if n == "current" and s == ("left", "right"))
        )
        powers.append(next(v for n, _, _, v, _, _ in quantities if n == "contact_power"))
    rates = [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]
    assert rates[-1] == pytest.approx(rate, abs=0.2), (errors, rates)
    exact_current = -20 / math.pi  # -sigma_a dV_a/dx through x = 1, per metre of depth
    current_errors = [abs(c - exact_current) for c in currents]
    assert current_errors[-1] < current_errors[0] / 4, (currents, exact_current)
    assert current_errors[-1] < 1e-2 * abs(exact_current)
    power_errors = [abs(p - 25.0) for p in powers]  # g_c (V_a - V_b)^2 = 2 * 25 sin^2
    assert power_errors[-1] < power_errors[0] / 4, powers
    assert power_errors[-1] < 1e-2 * 25.0


def test_transient_step_with_a_contact_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = WALL.format(
        name="econtact_transient", between="first, second", degree=1, contact=CONTACT
    )
    text = text.replace("{type: stationary}", "{type: transient, span: {end: 1 s, step: 0.5 s}}")
    report = run(write_model("econtact_transient", text), shared_dir / "transient_out")
    assert not report.ok
    assert "quasi-static" in " ".join(str(p) for p in report.problems)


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


def test_joule_heating_with_a_contact_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = WALL.format(name="econtact_joule", between="first, second", degree=1, contact=CONTACT)
    text = text.replace(
        "electrical_conductivity: 5000 S/m",
        "electrical_conductivity: 5000 S/m, thermal_conductivity: 10 W/(m*K)",
    ).replace(
        "electrical_conductivity: 1000 S/m",
        "electrical_conductivity: 1000 S/m, thermal_conductivity: 10 W/(m*K)",
    )
    heat = (
        "  heat:\n    type: heat_transfer\n    boundary_conditions:\n"
        "      - {type: temperature, boundaries: [terminal, earth], temperature: 300 K}\n"
        "couplings:\n  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}\n"
    )
    text = text.replace("studies:", heat + "studies:")
    report = run(write_model("econtact_joule", text), shared_dir / "joule_out")
    assert not report.ok
    assert "cannot be coupled to other physics yet" in " ".join(str(p) for p in report.problems)

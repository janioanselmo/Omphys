"""Heat on part of the regions, solved on a sub-mesh (ADR 0025, PR 2); serial and ``mpirun -n 2``.

The verification plan of ADR 0025, for one physics alone:

1. **Cropped mesh, exact.** Heat on region ``left`` of a two-region mesh
   (Dirichlet on its outer faces, a source, a flux through the one-sided
   interface ``seam``) equals heat on a model whose mesh is ``left`` alone, with
   the same cells (the same Gmsh mesh, written without the other region): the
   same values at the probes and the same boundary flows, to round-off.
2. **Low conductivity (S1).** The whole mesh with ``k_right = ε k_left`` and the
   right region held at a temperature: in ``left`` the difference from the
   sub-domain solution decreases like ``ε`` (ε = 1e-2 … 1e-6).
3. **MMS restricted to a sub-domain**, 2D and 3D: a manufactured temperature on
   ``left``, its flux prescribed on the one-sided interface (which checks C1) and
   its value on the outer faces; L2 rates P1 → 2, P2 → 3 on the sub-mesh. Under
   MPI the sub-domain is cut by the partition (both processes own cells of it).
4. **1D layers, analytic:** a source in the middle layer only, solved on it, with
   a temperature on one interface and the other end cut (insulated): the
   linear-quadratic profile, exact with P2; heat flow, cut area and one-sided
   interface in the manifest; the XDMF file holds the middle layer's cells only;
   probes outside it have empty values and one note each.
5. **Run-time checks and refusals:** a condition on a boundary partly or wholly
   off the regions (with the fraction found); contact resistance inside a
   physics on part of the regions (PR 3: groups of the sub-mesh), exact.
"""

from __future__ import annotations

import csv
import itertools
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import MeshedGeometry
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

WIDTH = 0.75  # m, of the region left in a unit square (cube): the partition cuts it
K, Q, Q_SEAM = 2.0, 1000.0, 500.0  # W/(m*K), W/m^3, W/m^2


# ----------------------------------------------------------------------------- meshes


def _two_regions(gmsh: Any, dim: int, size: float, *, crop: bool = False) -> None:
    """``left`` (x < WIDTH) and ``right`` of a unit square or cube, with faces grouped.

    Groups: ``left_outer`` and ``right_outer`` (outer faces of each region),
    ``edge`` (x = 0), ``far`` (x = 1), ``top`` (y = 1, across both regions) and,
    with ``crop``, only ``left``, ``left_outer`` and ``seam`` (x = WIDTH): the
    same mesh without the right region.
    """
    occ = gmsh.model.occ
    if dim == 2:
        a = occ.addRectangle(0, 0, 0, WIDTH, 1)
        b = occ.addRectangle(WIDTH, 0, 0, 1 - WIDTH, 1)
    else:
        a = occ.addBox(0, 0, 0, WIDTH, 1, 1)
        b = occ.addBox(WIDTH, 0, 0, 1 - WIDTH, 1, 1)
    occ.fragment([(dim, a)], [(dim, b)])
    occ.synchronize()
    faces = {t: occ.getCenterOfMass(dim - 1, t) for _, t in gmsh.model.getEntities(dim - 1)}
    seam = [t for t, c in faces.items() if abs(c[0] - WIDTH) < 1e-9]
    left = [t for t, c in faces.items() if c[0] < WIDTH - 1e-9]
    right = [t for t, c in faces.items() if c[0] > WIDTH + 1e-9]
    gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
    gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
    gmsh.option.setNumber("Mesh.MeshSizeMin", size)
    gmsh.option.setNumber("Mesh.MeshSizeMax", size)
    gmsh.model.mesh.generate(dim)
    if crop:  # the same cells of left, without right (its own faces and nodes go too)
        gmsh.model.removeEntities([(dim, b)], recursive=True)
        gmsh.model.mesh.renumberNodes()
        gmsh.model.mesh.renumberElements()
    gmsh.model.addPhysicalGroup(dim, [a], name="left")
    gmsh.model.addPhysicalGroup(dim - 1, left, name="left_outer")
    if crop:
        gmsh.model.addPhysicalGroup(dim - 1, seam, name="seam")
        return
    gmsh.model.addPhysicalGroup(dim, [b], name="right")
    gmsh.model.addPhysicalGroup(dim - 1, right, name="right_outer")


def _crossing(gmsh: Any) -> None:
    """The 2D squares with ``edge`` (x = 0), ``top`` (y = 1, both regions) and ``far`` (x = 1)."""
    occ = gmsh.model.occ
    a = occ.addRectangle(0, 0, 0, WIDTH, 1)
    b = occ.addRectangle(WIDTH, 0, 0, 1 - WIDTH, 1)
    occ.fragment([(2, a)], [(2, b)])
    occ.synchronize()
    lines = {t: occ.getCenterOfMass(1, t) for _, t in gmsh.model.getEntities(1)}
    gmsh.model.addPhysicalGroup(2, [a], name="left")
    gmsh.model.addPhysicalGroup(2, [b], name="right")
    gmsh.model.addPhysicalGroup(1, [t for t, c in lines.items() if abs(c[0]) < 1e-9], name="edge")
    gmsh.model.addPhysicalGroup(
        1, [t for t, c in lines.items() if abs(c[1] - 1) < 1e-9], name="top"
    )
    gmsh.model.addPhysicalGroup(
        1, [t for t, c in lines.items() if abs(c[0] - 1) < 1e-9], name="far"
    )
    gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.25)
    gmsh.model.mesh.generate(2)


@pytest.fixture
def msh(shared_dir: Path) -> Callable[..., Path]:
    """Write a .msh file once (rank 0) with a builder of this module; its path on every rank."""
    from mpi4py import MPI

    def write(name: str, build: Callable[..., None], *args: Any, **kwargs: Any) -> Path:
        path = shared_dir / f"{name}.msh"
        if MPI.COMM_WORLD.rank == 0:
            import gmsh

            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                gmsh.model.add(name)
                build(gmsh, *args, **kwargs)
                gmsh.write(str(path))
            finally:
                gmsh.finalize()
        MPI.COMM_WORLD.barrier()
        return path

    return write


def _rows(path: Path) -> list[dict[str, str]]:
    """Read a probe CSV file on rank 0 and give its rows to every process."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    result: list[dict[str, str]] = comm.bcast(rows, root=0)
    return result


def _flows(report: Any) -> dict[str, float]:
    assert report.result is not None
    return {q.boundary: q.value for q in report.result.boundary_quantities}


# ----------------------------------------------------------------------------- 1. cropped mesh

TWO = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [left_outer, right_outer]
  interfaces:
    seam: {{between: [left, right]}}
  source: {{mesh: {mesh}}}
materials:
  a: {{regions: left, properties: {{thermal_conductivity: {k} W/(m*K)}}}}
  b: {{regions: right, properties: {{thermal_conductivity: {k_right} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
{regions}    discretization: {{degree: 2}}
    boundary_conditions:
{conditions}
    sources:
      - {{type: heat_source, regions: left, power_density: {q} W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  grid: {{line: {{from: [0.05 m, 0.1 m], to: [0.7 m, 0.9 m], points: 27}}}}
"""

CROPPED = """\
schema_version: 1
name: cropped
geometry:
  space: 2d
  regions: [left]
  boundaries: [left_outer, seam]
  source: {{mesh: {mesh}}}
materials:
  a: {{regions: left, properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: left_outer, temperature: 300 K}}
      - {{type: heat_flux, boundaries: seam, heat_flux: {q_seam} W/m^2}}
    sources:
      - {{type: heat_source, regions: left, power_density: {q} W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  grid: {{line: {{from: [0.05 m, 0.1 m], to: [0.7 m, 0.9 m], points: 27}}}}
"""

ON_LEFT = "    regions: [left]\n"
CONDITIONS = (
    "      - {type: temperature, boundaries: left_outer, temperature: 300 K}\n"
    f"      - {{type: heat_flux, boundaries: seam, heat_flux: {Q_SEAM} W/m^2}}"
)


def test_sub_domain_equals_the_cropped_mesh(
    msh: Callable[..., Path], write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    two = msh("two_regions", _two_regions, 2, 0.08)
    alone = msh("left_alone", _two_regions, 2, 0.08, crop=True)
    text = TWO.format(
        name="sub",
        mesh=two.name,
        k=K,
        k_right=1.0,
        regions=ON_LEFT,
        conditions=CONDITIONS,
        q=Q,
    )
    sub = run(write_model("sub", text), shared_dir / "sub")
    cropped = run(
        write_model("cropped", CROPPED.format(mesh=alone.name, k=K, q=Q, q_seam=Q_SEAM)),
        shared_dir / "cropped",
    )
    assert sub.ok, [str(p) for p in sub.problems]
    assert cropped.ok, [str(p) for p in cropped.problems]
    a = [float(r["temperature [K]"]) for r in _rows(shared_dir / "sub" / "main_heat_probes.csv")]
    b = [
        float(r["temperature [K]"]) for r in _rows(shared_dir / "cropped" / "main_heat_probes.csv")
    ]
    assert len(a) == len(b) == 27
    gap = max(abs(x - y) for x, y in zip(a, b, strict=True))
    print(f"cropped mesh: max |T_sub - T_cropped| = {gap:.2e} K")
    assert gap < 1e-9
    assert sub.result is not None and cropped.result is not None
    assert sub.result.fields[0].maximum == pytest.approx(cropped.result.fields[0].maximum)
    flows, expected = _flows(sub), _flows(cropped)
    assert set(flows) == {"left_outer", "seam"}  # right_outer does not touch the physics
    assert flows["left_outer"] == pytest.approx(expected["left_outer"], rel=1e-9)
    assert flows["seam"] == pytest.approx(expected["seam"], rel=1e-9)
    assert flows["seam"] == pytest.approx(-Q_SEAM * 1.0, rel=1e-9)  # inflow through the seam
    # Balance: what leaves through left_outer is the source plus the seam inflow.
    assert flows["left_outer"] == pytest.approx(Q * WIDTH + Q_SEAM, rel=1e-9)
    [entry] = sub.manifest["engine"]["subdomains"]
    assert entry["regions"] == ["left"]
    assert entry["cut_area"] == pytest.approx(0.0, abs=1e-12)  # the seam is declared
    assert entry["one_sided_interfaces"] == {"seam": {"side": "left", "area": pytest.approx(1.0)}}
    assert entry["unknowns"] == cropped.manifest["engine"]["unknowns"]


# ----------------------------------------------------------------------------- 2. S1


def test_low_conductivity_converges_to_the_sub_domain(
    msh: Callable[..., Path], write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import numpy as np

    mesh = msh("two_s1", _two_regions, 2, 0.1).name
    fixed = "      - {type: temperature, boundaries: left_outer, temperature: 300 K}"
    held = "      - {type: temperature, boundaries: [left_outer, right_outer], temperature: 300 K}"
    sub = run(
        write_model(
            "s1_sub",
            TWO.format(
                name="s1_sub", mesh=mesh, k=K, k_right=K, regions=ON_LEFT, conditions=fixed, q=Q
            ),
        ),
        shared_dir / "s1_sub",
    )
    assert sub.ok, [str(p) for p in sub.problems]
    reference = np.array(
        [
            float(r["temperature [K]"])
            for r in _rows(shared_dir / "s1_sub" / "main_heat_probes.csv")
        ]
    )
    differences = []
    for exponent in (2, 4, 6):
        name = f"s1_{exponent}"
        text = TWO.format(
            name=name, mesh=mesh, k=K, k_right=K * 10**-exponent, regions="", conditions=held, q=Q
        )
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        values = np.array(
            [
                float(r["temperature [K]"])
                for r in _rows(shared_dir / name / "main_heat_probes.csv")
            ]
        )
        differences.append(float(np.abs(values - reference).max()))
    print(f"low conductivity, k_right/k = 1e-2, 1e-4, 1e-6: max |dT| = {differences} K")
    assert differences[0] > 1e-3  # the workaround leaks through the cut
    for coarse, fine in itertools.pairwise(differences):
        assert fine / coarse == pytest.approx(1e-2, rel=0.05), differences


# ----------------------------------------------------------------------------- 3. MMS

MMS = """\
schema_version: 1
name: mms
geometry:
  space: {space}
  regions: [left, right]
  boundaries: [left_outer, right_outer]
  interfaces:
    seam: {{between: [left, right]}}
  source: {{mesh: {mesh}}}
materials:
  m: {{regions: [left, right], properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    regions: [left]
    boundary_conditions:
      - {{type: temperature, boundaries: left_outer, temperature: 300 K}}
      - {{type: heat_flux, boundaries: seam, heat_flux: 0 W/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _mms_error(path: Path, degree: int) -> tuple[float, int, list[int]]:
    """Solve the manufactured problem on the sub-mesh of left; L2 error, unknowns, owned cells."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    from omphys.domain.shared import Identifier
    from omphys.domain.study import Stationary
    from omphys.infrastructure.fenicsx.context import FenicsxContext
    from omphys.infrastructure.fenicsx.submesh import SubMeshView
    from omphys.infrastructure.gmsh.mesher import GmshMesher
    from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    meshed: MeshedGeometry = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    view = SubMeshView(model, meshed, setup.regions)
    context = FenicsxContext(model, view.meshed, setup, step)
    assert context.mesh is view.submesh
    forms = HeatFenicsxFormulation(degree).stationary(context, setup)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    dim = domain.topology.dim
    exact = 300 + 40 * ufl.sin(2 * x[0]) * ufl.cos(1.5 * x[1]) + 20 * x[0] ** 2
    if dim == 3:
        exact = exact + 10 * ufl.sin(x[2] + 0.3)
    n = ufl.FacetNormal(domain)  # out of the sub-mesh: +x on the seam
    v = ufl.TestFunction(forms.space)
    source = -ufl.div(K * ufl.grad(exact))
    flux = K * ufl.dot(ufl.grad(exact), n)  # inflow q = k grad(T) . n_out
    rhs = forms.L + source * v * context.dx() + flux * v * context.ds([Identifier("seam")])
    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("left_outer")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[fem.dirichletbc(boundary, dofs)],
        petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
        petsc_options_prefix=f"sub_mms_{dim}_{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((uh - exact) ** 2 * dx))
    error = float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))
    owned = domain.comm.allgather(int(domain.topology.index_map(dim).size_local))
    return error, forms.space.dofmap.index_map.size_global, owned


@pytest.mark.parametrize(
    ("dim", "degree", "sizes", "expected"),
    [
        (2, 1, (0.1, 0.05, 0.025), 2.0),
        (2, 2, (0.1, 0.05, 0.025), 3.0),
        (3, 1, (0.1, 0.07, 0.05), 2.0),
        (3, 2, (0.2, 0.14, 0.1), 3.0),
    ],
)
def test_mms_on_a_sub_domain(
    msh: Callable[..., Path],
    write_model: Callable[[str, str], Path],
    dim: int,
    degree: int,
    sizes: tuple[float, ...],
    expected: float,
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for size in sizes:
        name = f"sub_mms_{dim}d_p{degree}_{size}"
        mesh = msh(name, _two_regions, dim, size)
        path = write_model(name, MMS.format(space=f"{dim}d", mesh=mesh.name, k=K))
        error, dofs, owned = _mms_error(path, degree)
        errors.append(error)
        unknowns.append(dofs)
        assert all(cells > 0 for cells in owned), owned  # the partition cuts the sub-domain
    # The mesh size h is Gmsh's (MeshSizeMin = MeshSizeMax); error ~ h^rate.
    rate = np.polyfit(np.log(sizes), np.log(errors), 1)[0]
    print(f"MMS {dim}D P{degree} on a sub-domain: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(expected, abs=0.2), (rate, errors, unknowns)
    assert unknowns[0] < unknowns[1] < unknowns[2]


# ----------------------------------------------------------------------------- 4. 1D layers

LAYERS = """\
schema_version: 1
name: layers_sub
geometry:
  space: 1d
  regions: [a, b, c]
  boundaries: [start, end]
  interfaces:
    ab: {{between: [a, b]}}
  source:
    primitive: interval
    layers: {{a: 10 mm, b: 20 mm, c: 30 mm}}
    sides: {{start: xmin, end: xmax}}
mesh: {{max_size: 2 mm}}
materials:
  m: {{regions: [a, b, c], properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    regions: [b]
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: ab, temperature: 300 K}}
    sources:
      - {{type: heat_source, power_density: {q} W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  across: {{line: {{from: [0 mm], to: [60 mm], points: 61}}}}
  in_c: {{point: [45 mm]}}
"""
K_1D, Q_1D, START, LENGTH = 10.0, 1e6, 0.010, 0.020  # W/(m*K), W/m^3, m, m


def _layer(x: float) -> float:
    """T (K) in layer b: T(START) = 300 K, insulated at START + LENGTH, uniform source."""
    s = x - START
    return 300 + Q_1D / K_1D * (LENGTH * s - s * s / 2)


def test_source_in_the_middle_layer_only(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from dolfinx.io import XDMFFile
    from mpi4py import MPI

    report = run(write_model("layers_sub", LAYERS.format(k=K_1D, q=Q_1D)), shared_dir / "lay")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [field] = report.result.fields
    assert field.minimum == pytest.approx(300.0, abs=1e-9)
    assert field.maximum == pytest.approx(_layer(START + LENGTH), rel=1e-12)  # 320 K
    rows = [
        r for r in _rows(shared_dir / "lay" / "main_heat_probes.csv") if r["probe"] == "across"
    ]
    for row in rows:
        x = float(row["x [m]"])
        value = row["temperature [K]"]
        if START - 1e-12 <= x <= START + LENGTH + 1e-12:  # closed: the ends of b have values
            assert float(value) == pytest.approx(_layer(x), abs=1e-8), x
        else:
            assert value == "", x
    assert _flows(report) == {"ab": pytest.approx(Q_1D * LENGTH, rel=1e-9)}
    engine = report.manifest["engine"]
    [entry] = engine["subdomains"]
    assert entry["cells"] == 10
    assert entry["cut_area"] == pytest.approx(1.0)  # the point between b and c, undeclared
    assert entry["area_unit"] == "faces"
    assert entry["one_sided_interfaces"] == {"ab": {"side": "b", "area": pytest.approx(1.0)}}
    notes = engine["notes"]
    assert (
        "probe in_c: 1 of 1 point(s) outside the regions of physics heat (b); temperature is "
        "left empty there"
    ) in notes
    assert any("probe across: 40 of 61 point(s) outside" in note for note in notes)
    assert any(
        "physics heat on regions b only (10 cells); cut faces 1 face, insulated; "
        "one-sided interfaces ab 1 face (side b)" in n
        for n in notes
    )
    assert [p.probe for p in report.result.probes] == ["across"]  # in_c has no value
    with XDMFFile(MPI.COMM_WORLD, str(shared_dir / "lay" / "main_heat.xdmf"), "r") as xdmf:
        written = xdmf.read_mesh(name="mesh")
    assert written.topology.index_map(1).size_global == 10  # the sub-mesh only


# ----------------------------------------------------------------------------- 5. checks

CROSSING = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [edge, top, far]
  source: {{mesh: {mesh}}}
materials:
  m: {{regions: [left, right], properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    regions: [left]
    boundary_conditions:
      - {{type: temperature, boundaries: edge, temperature: 300 K}}
      - {{type: {kind}, boundaries: {boundary}, {value}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize(
    ("boundary", "message"),
    [
        (
            "top",
            "physics heat: boundary top touches its regions (left) on only 75 % of its area; "
            "a condition or an integral applies to a whole boundary",
        ),
        ("far", "physics heat: boundary far does not touch its regions (left)"),
    ],
)
def test_a_boundary_off_the_regions_is_refused(
    msh: Callable[..., Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    boundary: str,
    message: str,
) -> None:
    mesh = msh("crossing", _crossing)
    text = CROSSING.format(
        name=f"off_{boundary}",
        mesh=mesh.name,
        kind="heat_flux",
        boundary=boundary,
        value="heat_flux: 10 W/m^2",
    )
    report = run(write_model(f"off_{boundary}", text), shared_dir / f"off_{boundary}")
    assert not report.ok
    assert any(message in str(p) for p in report.problems), [str(p) for p in report.problems]


STRIPS = """\
schema_version: 1
name: strips_sub
geometry:
  space: 2d
  regions: [low, high, spare]
  boundaries: [face1, face2]
  source: {mesh: strips_sub.msh}
materials:
  metal: {regions: [low, high, spare], properties: {thermal_conductivity: 50 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    regions: [low, high]
    discretization: {surface_to_surface: {patches: boundaries}}
    boundary_conditions:
      - {type: temperature, boundaries: face1, temperature: 800 K}
      - {type: temperature, boundaries: face2, temperature: 400 K}
      - {type: surface_to_surface, boundaries: face1, emissivity: 0.8, ambient_temperature: 0 K}
      - {type: surface_to_surface, boundaries: face2, emissivity: 0.5, ambient_temperature: 0 K}
studies:
  main: {steps: [{type: stationary}]}
"""
SIGMA_SB = 5.670374419e-8  # W/(m^2*K^4)


def _strips(gmsh: Any) -> None:
    """Two parallel strips 1 m wide, 0.1 m apart (faces face1, face2), a spare block above."""
    occ = gmsh.model.occ
    low = occ.addRectangle(0, -0.05, 0, 1, 0.05)
    high = occ.addRectangle(0, 0.1, 0, 1, 0.05)
    spare = occ.addRectangle(0.25, 0.5, 0, 0.5, 0.2)  # behind the high strip: never seen
    occ.synchronize()
    for surface, name in ((low, "low"), (high, "high"), (spare, "spare")):
        gmsh.model.addPhysicalGroup(2, [surface], name=name)
    for surface, y, name in ((low, 0.0, "face1"), (high, 0.1, "face2")):
        [line] = [
            c
            for _, c in gmsh.model.getBoundary([(2, surface)], oriented=False)
            if abs(gmsh.model.getBoundingBox(1, c)[1] - y) < 1e-6
            and abs(gmsh.model.getBoundingBox(1, c)[4] - y) < 1e-6
        ]
        gmsh.model.addPhysicalGroup(1, [line], name=name)
    gmsh.option.setNumber("Mesh.MeshSizeMax", 0.05)
    gmsh.model.mesh.generate(2)


def test_surface_to_surface_radiation_on_a_sub_domain(
    msh: Callable[..., Path], write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import math

    import numpy as np

    msh("strips_sub", _strips)
    report = run(write_model("strips_sub", STRIPS), shared_dir / "strips_sub")
    assert report.ok, [str(p) for p in report.problems]
    # Net radiation of two fixed strips open to a 0 K ambient, Hottel's crossed strings.
    f12 = math.sqrt(1 + 0.1**2) - 0.1
    eps, t = np.array([0.8, 0.5]), np.array([800.0, 400.0])
    a = np.array([[1.0, -f12], [-f12, 1.0]]) + np.diag(eps / (1 - eps))
    j = np.linalg.solve(a, eps / (1 - eps) * SIGMA_SB * t**4)
    net = j - f12 * j[::-1]
    assert report.result is not None
    found = {
        q.boundary: q.value for q in report.result.boundary_quantities if q.name == "net_radiation"
    }
    assert found["face1"] == pytest.approx(net[0], rel=1e-10)
    assert found["face2"] == pytest.approx(net[1], rel=1e-10)


CONTACT = """\
schema_version: 1
name: contact_sub
geometry:
  space: 1d
  regions: [a, b, c]
  boundaries: [start, end]
  interfaces:
    ab: {between: [a, b]}
    bc: {between: [b, c]}
  source:
    primitive: interval
    layers: {a: 10 mm, b: 20 mm, c: 30 mm}
    sides: {start: xmin, end: xmax}
mesh: {max_size: 2 mm}
materials:
  m: {regions: [a, b, c], properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    regions: [a, b]
    boundary_conditions:
      - {type: temperature, boundaries: start, temperature: 300 K}
      - {type: temperature, boundaries: bc, temperature: 310 K}
      - {type: thermal_contact, boundaries: ab, contact_resistance: 1e-3 m^2*K/W}
studies:
  main: {steps: [{type: stationary}]}
probes:
  in_a: {point: [5 mm]}
  in_b: {point: [20 mm]}
  in_c: {point: [45 mm]}
"""


def test_contact_on_a_sub_domain(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Contact resistance inside a physics on part of the regions (ADR 0025, PR 3).

    Layers a | b | c, heat on a and b only, a contact resistance R on ``ab`` and
    the temperature on the one-sided interface ``bc``: the flux is
    ``q = (310 - 300) / (L_a / k + R + L_b / k)``, linear in each layer, with the
    jump ``q R`` on ``ab``; exact with P1. The continuity groups are sub-meshes
    of the physics' own sub-mesh.
    """
    out = shared_dir / "contact_sub"
    report = run(write_model("contact_sub", CONTACT), out)
    assert report.ok, [str(p) for p in report.problems]
    q = 10.0 / (0.010 + 1e-3 + 0.020)
    rows = {r["probe"]: r for r in _rows(out / "main_heat_probes.csv")}
    assert float(rows["in_a"]["temperature [K]"]) == pytest.approx(300 + q * 0.005, abs=1e-9)
    assert float(rows["in_b"]["temperature [K]"]) == pytest.approx(
        300 + q * (0.010 + 1e-3 + 0.010), abs=1e-9
    )
    assert rows["in_c"]["temperature [K]"] == ""
    assert report.result is not None
    flows = {
        (b.boundary, b.sides): b.value
        for b in report.result.boundary_quantities
        if b.name == "heat_flow"
    }
    # Heat flows from the hot face bc to start: it enters through bc and leaves b into a.
    assert flows[("ab", ("a", "b"))] == pytest.approx(-q, rel=1e-9)
    assert flows[("bc", None)] == pytest.approx(-q, rel=1e-9)

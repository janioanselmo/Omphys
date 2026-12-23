"""Rotational and antiperiodic conditions on heat conduction (ADR 0052, PR 4; rule 6).

The constraint is the core's; heat is the scalar physics that exercises it. The
temperatures of the antiperiodic cases change sign from one side to the other:
read them as differences to a mean.

1. MMS on a sector with a node on the rotation axis: ``T = 10 w``, ``w = h r^2``,
   ``h = Re z^3 + Im z^3`` with ``z = x + iy`` (m). A turn of 120 degrees
   leaves ``w`` as it is (periodic; plus 300 K) and one of 60 degrees changes its
   sign (antiperiodic). Its flux through the cuts is not zero, so natural
   conditions there would give another field. L2 rates P1 -> 2, P2 -> 3; H1
   rates P1 -> 1, P2 -> 2; also with ``k = 1 + 0.01 T^2`` (Newton's method). The
   straight outer edges are no error: ``T`` is prescribed on them.
2. 3D, half a cylinder: antiperiodic under a half-turn about its axis and
   periodic along it. The two cuts lie on one plane, and the nodes of the axis
   (zero) and of the top edges belong to both constraints.
3. Sector against full circle, whose mesh is made of turned copies of the
   sector's: the discrete solutions are the same, to round-off, for
   a load that turns with the sector; stationary and transient.
4. Analytic, antiperiodic strip ``[0, L] x [0, H]``: with ``alpha = pi / L``,
   ``-k Lap(T) = q0 sin(alpha x + phi)`` and ``T = 0`` on y = 0, H gives
   ``T = q0/(k alpha^2) (1 - cosh(alpha (y - H/2))/cosh(alpha H/2)) sin(alpha x + phi)``;
   and the decaying mode ``T = 10 exp(-lambda t) sin(alpha x + phi) sin(pi y / H)``,
   ``lambda = k (alpha^2 + (pi / H)^2) / (rho c_p)``.
5. Meshes that do not match across a turn, up to the outer corner: interpolated
   masters, one of them on the axis, itself constrained, and one at the corner,
   with a prescribed value that the first target nodes follow. A field
   like that of 1 but with no flux through the cuts has its rates; with a flux,
   P2 has lower ones, since interpolated values do not balance it facet by
   facet. Also the first field times ``1 + t/1 s``, which backward Euler
   (at the new time) and Crank-Nicolson step exactly, so that the errors are
   those of the mesh while the prescribed values change at every step.
6. Decay rates of a sector: each is one of the full circle's, to round-off, and the
   circle has others.
7. Values prescribed at a corner against the constraint: a note in the report.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

START, HEIGHT = 0.17, 0.5  # rad (no cut along an axis), m

Write = Callable[[str, str], Path]


def _pie(folder: Path, name: str, sector: float, copies: int, n: int, m: int, layers: int) -> str:
    """Write a pie of radius 1 m as a Gmsh 2.2 file (rank 0); return its name.

    ``copies`` sectors of ``sector`` rad from the angle ``START``, each meshed
    alike (``n`` rings, ``m`` steps in angle, a node on the axis), so that a full
    circle holds the very mesh of one sector, turned. ``layers > 0`` extrudes it
    to ``HEIGHT``: prisms cut into tetrahedra by an order of the nodes that is the
    same in every sector. Groups: ``cut_a`` and ``cut_b`` (first and last cut, unless the circle
    is closed), ``outer``, and in 3D ``bottom`` and ``top``.
    """
    from mpi4py import MPI

    path = folder / f"{name}.msh"
    if MPI.COMM_WORLD.rank == 0:
        steps = copies * m
        closed = abs(copies * sector - 2 * math.pi) < 1e-9

        def node(i: int, j: int, k: int = 0) -> tuple[int, int, int]:
            return (i, 0 if i == 0 else (j % steps if closed else j), k)

        def order(key: tuple[int, int, int]) -> tuple[int, int]:
            return (key[0], key[1] % m)

        flat = [(node(0, 0), node(1, j), node(1, j + 1)) for j in range(steps)] + [
            triangle
            for i in range(1, n)
            for j in range(steps)
            for triangle in (
                (node(i, j), node(i + 1, j), node(i + 1, j + 1)),
                (node(i, j), node(i + 1, j + 1), node(i, j + 1)),
            )
        ]
        edges = [(3, node(n, j), node(n, j + 1)) for j in range(steps)]
        if not closed:
            edges += [(1, node(i, 0), node(i + 1, 0)) for i in range(n)]
            edges += [(2, node(i, steps), node(i + 1, steps)) for i in range(n)]
        cells: list[tuple[int, ...]] = []
        if layers == 0:
            cells += [(1, tag, *pair) for tag, *pair in edges]
            cells += [(2, 10, *triangle) for triangle in flat]
        for k in range(layers):
            for tag, *pair in edges:
                a, b = sorted(pair, key=order)
                a1, b1 = (*a[:2], k + 1), (*b[:2], k + 1)
                a0, b0 = (*a[:2], k), (*b[:2], k)
                cells += [(2, tag, a0, b0, b1), (2, tag, a0, a1, b1)]
            for triangle in flat:
                a, b, c = sorted(triangle, key=order)
                low = [(*p[:2], k) for p in (a, b, c)]
                high = [(*p[:2], k + 1) for p in (a, b, c)]
                cells += [
                    (4, 10, *low, high[2]),
                    (4, 10, low[0], low[1], high[1], high[2]),
                    (4, 10, low[0], *high),
                ]
                if k == 0:
                    cells.append((2, 4, *low))
                if k == layers - 1:
                    cells.append((2, 5, *high))
        cells.sort(key=lambda cell: cell[0])
        keys = sorted({key for cell in cells for key in cell[2:]})
        number = {key: index for index, key in enumerate(keys, start=1)}
        dim = 3 if layers else 2
        names = {1: "cut_a", 2: "cut_b", 3: "outer", 4: "bottom", 5: "top"}
        used = {cell[1] for cell in cells} - {10}
        lines = ["$MeshFormat", "2.2 0 8", "$EndMeshFormat", "$PhysicalNames", f"{len(used) + 1}"]
        lines += [f'{dim - 1} {tag} "{names[tag]}"' for tag in sorted(used)]
        lines += [f'{dim} 10 "pie"', "$EndPhysicalNames", "$Nodes", f"{len(keys)}"]
        for i, j, k in keys:
            angle, z = START + j * sector / m, HEIGHT * k / layers if layers else 0.0
            x, y = i / n * math.cos(angle), i / n * math.sin(angle)
            lines.append(f"{number[i, j, k]} {x:.17g} {y:.17g} {z:.17g}")
        lines += ["$EndNodes", "$Elements", f"{len(cells)}"]
        for index, (kind, tag, *corners) in enumerate(cells, start=1):
            listed = " ".join(str(number[c]) for c in corners)
            lines.append(f"{index} {kind} 2 {tag} {tag} {listed}")
        lines += ["$EndElements", ""]
        path.write_text("\n".join(lines), encoding="ascii")
    MPI.COMM_WORLD.barrier()
    return path.name


def _solve(path: Path, out: Path) -> tuple[Any, list[dict[str, Any]]]:
    """Mesh and solve the model's only physics with the backend; return the field and record."""
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    states: dict[str, Any] = {}
    constrained: list[dict[str, Any]] = []
    label = str(model.physics[0].label)
    FenicsxSolverBackend()._solve_one(
        model,
        mesh,
        model.physics[0],
        model.studies[0].steps[0],
        out,
        "main",
        states,
        constrained=constrained,
    )
    return states[label], constrained


def _values(uh: Any, points: list[tuple[float, ...]]) -> Any:
    """Values of ``uh`` at points (n x components), the same on every process."""
    import numpy as np
    from dolfinx import geometry

    domain = uh.function_space.mesh
    x = np.array([(*p, 0.0, 0.0)[:3] for p in points])
    tree = geometry.bb_tree(domain, domain.topology.dim)
    cells = geometry.compute_colliding_cells(
        domain, geometry.compute_collisions_points(tree, x), x
    )
    local = {i: uh.eval(x[i], cells.links(i)[:1]) for i in range(len(x)) if len(cells.links(i))}
    found: dict[int, Any] = {}
    for part in domain.comm.allgather(local):
        found = {**part, **found}
    assert len(found) == len(x)
    return np.array([np.atleast_1d(found[i]) for i in range(len(x))])


def _errors(uh: Any, exact: Any, degree: int) -> tuple[float, float]:
    """L2 error and H1 seminorm error of ``uh`` against the UFL expression ``exact``."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    domain = uh.function_space.mesh
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    e = uh - exact
    values = [
        fem.assemble_scalar(fem.form(ufl.inner(e, e) * dx)),
        fem.assemble_scalar(fem.form(ufl.inner(ufl.grad(e), ufl.grad(e)) * dx)),
    ]
    l2, h1 = (float(np.sqrt(domain.comm.allreduce(v, op=MPI.SUM))) for v in values)
    return l2, h1


def _rates(errors: list[tuple[float, float]], refinement: float) -> tuple[float, float]:
    """Rates of the last refinement (L2, H1)."""
    (l2a, h1a), (l2b, h1b) = errors[-2:]
    return math.log(l2a / l2b, refinement), math.log(h1a / h1b, refinement)


MODEL = """\
schema_version: 1
name: pie
geometry:
  space: {space}
  regions: [pie]
  boundaries: [{boundaries}]
  source: {{mesh: {mesh}}}
{constraints}
materials:
  m:
    regions: pie
    properties:
      thermal_conductivity: {k}
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    initial: {{temperature: {initial} K}}
    boundary_conditions:
      - {{type: temperature, boundaries: outer, temperature: {{expression: "{outer}"}}}}
    sources:
      - {{type: heat_source, regions: pie, power_density: {{expression: "{source}"}}}}
studies:
  main: {{steps: [{step}]}}
"""

STATIONARY = "{type: stationary, solver: {relative_tolerance: 1e-12}}"
EULER = (
    "{type: transient, span: {end: 0.1 s, step: 0.02 s}, scheme: backward_euler, "
    "solver: {relative_tolerance: 1e-12}}"
)


def _turn(degrees: float, antiperiodic: bool, space: str = "2d") -> str:
    flat = space == "2d"
    where = "center: [0 m, 0 m]" if flat else "center: [0 m, 0 m, 0 m], axis: [0, 0, 1]"
    return (
        "constraints:\n"
        "  sector: {type: periodic, source: cut_a, target: cut_b, "
        f"rotation: {{angle: {degrees} deg, {where}}}, antiperiodic: {str(antiperiodic).lower()}}}"
    )


def _model(**changes: Any) -> str:
    values = {
        "space": "2d",
        "boundaries": "cut_a, cut_b, outer",
        "constraints": "",
        "k": "1 W/(m*K)",
        "degree": 2,
        "initial": 0,
        "step": STATIONARY,
    }
    return MODEL.format(**{**values, **changes})


# -- 1: MMS with a node on the axis ----------------------------------------------------------

X, Y = "(x/1[m])", "(y/1[m])"
R2 = f"({X}^2 + {Y}^2)"
H = f"({X}^3 - 3*{X}*{Y}^2 + 3*{X}^2*{Y} - {Y}^3)"
W = f"({H}*{R2})"  # Lap(w) = 16 h; |grad w|^2 = 18 r^8 + 16 r^2 h^2
LINEAR = ("1 W/(m*K)", f"-160[W/m^3]*{H}")
NONLINEAR = (
    '{expression: "1[W/(m*K)]*(1 + 0.01[1/K^2]*temperature^2)"}',
    f"-1[W/m^3]*((1 + {W}^2)*160*{H} + 0.2*{W}*100*(18*{R2}^4 + 16*{R2}*{H}^2))",
)


@pytest.mark.parametrize(
    ("antiperiodic", "degree", "material"),
    [
        (False, 1, LINEAR),
        (False, 2, LINEAR),
        (True, 1, LINEAR),
        (True, 2, LINEAR),
        (True, 2, NONLINEAR),  # k is even in T, so the equation keeps the change of sign
    ],
    ids=["periodic-p1", "periodic-p2", "anti-p1", "anti-p2", "anti-p2-nonlinear"],
)
def test_mms_on_a_sector_with_its_apex(
    antiperiodic: bool,
    degree: int,
    material: tuple[str, str],
    write_model: Write,
    shared_dir: Path,
) -> None:
    import ufl

    angle = 60 if antiperiodic else 120
    shift = 0 if antiperiodic else 300
    errors = []
    for level in (1, 2, 4):
        n = level * (8 if degree == 1 else 4)
        name = f"mms_{angle}_{degree}_{n}_{len(material[0])}"
        mesh = _pie(shared_dir, name, math.radians(angle), 1, n, n * angle // 60, 0)
        text = _model(
            mesh=mesh,
            constraints=_turn(angle, antiperiodic),
            k=material[0],
            degree=degree,
            outer=f"{shift}[K] + 10[K]*{W}",
            source=material[1],
        )
        uh, [record] = _solve(write_model(name, text), shared_dir / name)
        x, y = ufl.SpatialCoordinate(uh.function_space.mesh)
        h = x**3 - 3 * x * y**2 + 3 * x**2 * y - y**3
        errors.append(_errors(uh, shift + 10 * h * (x**2 + y**2), degree))
        assert record["masters"] == "matching"
        assert record["constraints"][0]["antiperiodic"] is antiperiodic
        # the outer corner is prescribed; the apex is free (periodic) or zero (antiperiodic)
        assert record["slave_dofs"] == n * degree - 1 + antiperiodic
    l2, h1 = _rates(errors, 2)
    print(f"turn {angle} deg, antiperiodic {antiperiodic}, P{degree}: L2 {l2:.3f}, H1 {h1:.3f}")
    assert l2 == pytest.approx(degree + 1, abs=0.2), errors
    assert h1 == pytest.approx(degree, abs=0.2), errors


# -- 2: half a cylinder ------------------------------------------------------------------------


def test_mms_on_half_a_cylinder_periodic_along_its_axis(
    write_model: Write, shared_dir: Path
) -> None:
    import ufl

    h, wave = f"({X} + 0.5*{Y})", "sin(4*pi*z/1[m])"  # one period over HEIGHT = 0.5 m
    exact = f"10[K]*{h}*{R2}*(1 + {wave})"
    source = f"-10[W/m^3]*{h}*(8*(1 + {wave}) - 16*pi^2*{R2}*{wave})"
    constraints = (
        _turn(180, True, "3d")
        + "\n  along: {type: periodic, source: bottom, target: top, translation: [0 m, 0 m, "
        + f"{HEIGHT} m]}}"
    )
    errors = []
    for n in (2, 4):
        mesh = _pie(shared_dir, f"half_{n}", math.pi, 1, n, 3 * n, 2 * n)
        text = _model(
            space="3d",
            boundaries="cut_a, cut_b, outer, bottom, top",
            mesh=mesh,
            constraints=constraints,
            outer=exact,
            source=source,
        )
        uh, [record] = _solve(write_model(f"half_{n}", text), shared_dir / f"half_{n}")
        x, y, z = ufl.SpatialCoordinate(uh.function_space.mesh)
        field = 10 * (x + 0.5 * y) * (x**2 + y**2) * (1 + ufl.sin(4 * ufl.pi * z))
        errors.append(_errors(uh, field, 2))
        axis = _values(uh, [(0.0, 0.0, z) for z in (0.0, 0.2, HEIGHT)])
        assert abs(axis).max() < 1e-12  # antiperiodic: zero on the axis
        sides = [(r, START, z) for r in (0.3, 0.7) for z in (0.0, 0.11, HEIGHT)]
        near = [(r * math.cos(a), r * math.sin(a), z) for r, a, z in sides]
        far = [(-x, -y, z) for x, y, z in near]
        assert _values(uh, far) == pytest.approx(-_values(uh, near), abs=1e-10)
        assert [c["name"] for c in record["constraints"]] == ["sector", "along"]
    l2, h1 = _rates(errors, 2)
    print(f"half cylinder, P2: L2 {l2:.3f}, H1 {h1:.3f}, {errors}")
    assert l2 == pytest.approx(3.0, abs=0.35), errors
    assert h1 == pytest.approx(2.0, abs=0.35), errors


# -- 3: sector against full circle ---------------------------------------------------------


@pytest.mark.parametrize("step", [STATIONARY, EULER], ids=["stationary", "transient"])
@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
def test_a_sector_gives_the_full_circle(
    antiperiodic: bool, step: str, write_model: Write, shared_dir: Path
) -> None:
    angle = 60 if antiperiodic else 120
    mean = 0 if antiperiodic else 1  # a load with a mean keeps the axis warm
    load = {
        "outer": f"{300 * mean}[K] + 20[K]*{H}",
        "source": f"1000[W/m^3]*({mean} + {H})",
        "initial": 300 * mean,
        "step": step,
    }
    sector = math.radians(angle)
    m = angle // 12
    part = _pie(shared_dir, "part", sector, 1, 6, m, 0)
    full = _pie(shared_dir, "full", sector, 360 // angle, 6, m, 0)
    turn = _turn(angle, antiperiodic)
    one, _ = _solve(
        write_model("part", _model(mesh=part, constraints=turn, **load)), shared_dir / "part"
    )
    all_, _ = _solve(
        write_model("full", _model(mesh=full, boundaries="outer", **load)), shared_dir / "full"
    )
    angles = [START + f * sector for f in (0.0, 0.21, 0.5, 0.83, 1.0)]
    points = [(r * math.cos(a), r * math.sin(a)) for r in (0.0, 0.13, 0.5, 0.85) for a in angles]
    small, large = _values(one, points), _values(all_, points)
    print(f"sector {angle} deg against full circle: {abs(small - large).max():.1e} K")
    assert abs(large - 300 * mean).max() > 5
    assert small == pytest.approx(large, abs=1e-8)


# -- 4: analytic antiperiodic strip ----------------------------------------------------------

K, Q0, LENGTH, WIDTH, PHASE = 2.0, 1000.0, 1.0, 0.5, 0.4  # W/(m*K), W/m^3, m, m, rad
RHO_C, END = 1000.0, 5.0  # J/(m^3*K), s
ALPHA = math.pi / LENGTH
DECAY = K * (ALPHA**2 + (math.pi / WIDTH) ** 2) / RHO_C  # 1/s
PROBES = [(0.0, 0.25), (1.0, 0.25), (0.1, 0.1), (0.35, 0.25), (0.6, 0.4), (0.85, 0.2)]

STRIP = f"""\
schema_version: 1
name: strip
geometry:
  space: 2d
  regions: [strip]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{LENGTH} m, {WIDTH} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 0.0625 m}}
constraints:
  strip_x:
    type: periodic
    source: left
    target: right
    translation: [{LENGTH} m, 0 m]
    antiperiodic: true
materials:
  m:
    regions: strip
    properties:
      thermal_conductivity: {K} W/(m*K)
      density: {RHO_C} kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial:
      temperature: {{expression: "10[K]*sin(pi*x/{LENGTH}[m] + {PHASE})*sin(pi*y/{WIDTH}[m])"}}
    boundary_conditions:
      - {{type: temperature, boundaries: [bottom, top], temperature: @WALL@ K}}
    sources:
      - type: heat_source
        regions: strip
        power_density: {{expression: "@LOAD@[W/m^3]*sin(pi*x/{LENGTH}[m] + {PHASE})"}}
studies:
  main: {{steps: [@STEP@]}}
probes:
""" + "".join(f"  p{i}: {{point: [{x} m, {y} m]}}\n" for i, (x, y) in enumerate(PROBES))


def _run_strip(
    name: str, write_model: Write, folder: Path, step: str, load: float = 0, wall: float = 0
) -> tuple[Any, list[float]]:
    """Run the strip; return the report and the last temperatures of the probes."""
    from mpi4py import MPI

    text = STRIP.replace("@STEP@", step).replace("@LOAD@", str(load)).replace("@WALL@", str(wall))
    report = run(write_model(name, text), folder / name)
    assert report.ok, [str(p) for p in report.problems]
    comm = MPI.COMM_WORLD
    values = None
    if comm.rank == 0:
        with (folder / name / "main_heat_probes.csv").open(encoding="utf-8", newline="") as stream:
            values = [float(r["temperature [K]"]) for r in csv.DictReader(stream)]
        values = values[-len(PROBES) :]
    return report, comm.bcast(values, root=0)


def test_analytic_antiperiodic_strip(write_model: Write, shared_dir: Path) -> None:
    report, values = _run_strip("steady", write_model, shared_dir, "{type: stationary}", load=Q0)

    def exact(x: float, y: float) -> float:
        shape = 1 - math.cosh(ALPHA * (y - WIDTH / 2)) / math.cosh(ALPHA * WIDTH / 2)
        return Q0 / (K * ALPHA**2) * shape * math.sin(ALPHA * x + PHASE)

    gaps = [v - exact(x, y) for (x, y), v in zip(PROBES, values, strict=True)]
    print(f"antiperiodic strip: largest probe error {max(map(abs, gaps)):.2e} K")
    assert values[1] == pytest.approx(-values[0], abs=1e-9)
    assert max(map(abs, gaps)) < 2e-3, gaps  # the amplitude is 12.4 K
    [entry] = report.manifest["engine"]["constraints"]
    assert (entry["physics"], entry["study"], entry["step"]) == ("heat", "main", 1)
    assert entry["masters"] == "matching"
    assert entry["constraints"][0]["antiperiodic"] is True
    assert not report.manifest["engine"].get("notes")


def test_analytic_decaying_antiperiodic_mode(write_model: Write, shared_dir: Path) -> None:
    step = f"{{type: transient, span: {{end: {END} s, step: 0.25 s}}, scheme: crank_nicolson}}"
    _, values = _run_strip("decay", write_model, shared_dir, step)
    gaps = [
        v
        - 10 * math.exp(-DECAY * END) * math.sin(ALPHA * x + PHASE) * math.sin(math.pi * y / WIDTH)
        for (x, y), v in zip(PROBES, values, strict=True)
    ]
    print(f"antiperiodic decaying mode: largest probe error {max(map(abs, gaps)):.2e} K")
    assert values[1] == pytest.approx(-values[0], abs=1e-9)
    assert max(map(abs, gaps)) < 5e-3, gaps


# -- 5: meshes that do not match ----------------------------------------------------------------


def _uneven_pie(folder: Path, level: int) -> str:
    """Write an unstructured 60 degree pie whose cuts have 8 and 11 divisions (rank 0).

    The first nodes of the target below the outer corner follow the source's
    corner, where the temperature is prescribed.
    """
    from mpi4py import MPI

    path = folder / f"uneven_{level}.msh"
    if MPI.COMM_WORLD.rank == 0 and not path.exists():
        import gmsh

        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            geo = gmsh.model.geo
            ends = [(math.cos(a), math.sin(a)) for a in (START, START + math.pi / 3)]
            apex, a, b = (geo.addPoint(x, y, 0, 0.12 / level) for x, y in [(0.0, 0.0), *ends])
            cut_a, cut_b = geo.addLine(apex, a), geo.addLine(apex, b)
            outer = geo.addCircleArc(a, apex, b)
            surface = geo.addPlaneSurface([geo.addCurveLoop([cut_a, outer, -cut_b])])
            geo.synchronize()
            gmsh.model.mesh.setTransfiniteCurve(cut_a, 8 * level + 1)
            gmsh.model.mesh.setTransfiniteCurve(cut_b, 11 * level + 1)
            for name, tag in (("cut_a", cut_a), ("cut_b", cut_b), ("outer", outer)):
                gmsh.model.addPhysicalGroup(1, [tag], name=name)
            gmsh.model.addPhysicalGroup(2, [surface], name="pie")
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()
    return path.name


FLAT = (math.cos(3 * START), math.sin(3 * START))
"""Cosine and sine parts of a field with its crests on the cuts: no flux crosses them."""
SLOPED = (1.0, 1.0)
"""Those of the field of 1, whose flux crosses the cuts."""


def _harmonic(parts: tuple[float, float]) -> str:
    """Return ``parts[0] Re z^3 + parts[1] Im z^3`` as an expression."""
    c, s = parts
    return f"({c!r}*({X}^3 - 3*{X}*{Y}^2) + {s!r}*(3*{X}^2*{Y} - {Y}^3))"


def _load(parts: tuple[float, float], case: str) -> tuple[str, str]:
    """Conductivity and heat source of ``T = size h r^2``, with ``size`` 10 K or growing."""
    h = _harmonic(parts)
    size, rate = (SIZE, 10) if case in GROWING else ("10", 0)
    k, bend, slope = "1 W/(m*K)", "1", "0"
    if case.endswith("newton"):
        k = NONLINEAR[0]
        bend = f"(1 + 0.01*{size}^2*{h}^2*{R2}^2)"
        square = f"({9 * (parts[0] ** 2 + parts[1] ** 2)!r}*{R2}^4 + 16*{R2}*{h}^2)"
        slope = f"0.02*{size}^3*{h}*{R2}*{square}"
    return k, f"1[W/m^3]*({rate}*{h}*{R2} - {bend}*16*{size}*{h} - {slope})"


SIZE = "(10*(1 + t/1[s]))"  # K, amplitude of the transient field
GROWING = ("backward_euler", "crank_nicolson", "transient-newton")


def _uneven_errors(
    parts: tuple[float, float], degree: int, case: str, write_model: Write, folder: Path
) -> list[tuple[float, float]]:
    """Errors on three non-matching meshes; checks the values at the axis and the corners."""
    import ufl

    k, source = _load(parts, case)
    step, amplitude, size = STATIONARY, "10[K]", 10.0
    if case in GROWING:
        scheme = "crank_nicolson" if case == "crank_nicolson" else "backward_euler"
        step = EULER.replace("backward_euler", scheme)
        amplitude, size = f"{SIZE}*1[K]", 11.0  # K, at the end: 0.1 s
    shape = f"{_harmonic(parts)}*{R2}"
    corners = [(math.cos(a), math.sin(a)) for a in (START, START + math.pi / 3)]
    inside = [(x * (1 - 1e-9), y * (1 - 1e-9)) for x, y in corners]
    value = size * (parts[0] * FLAT[0] + parts[1] * FLAT[1])  # 13.6 K for 10 K and SLOPED
    errors = []
    for level in (1, 2, 4):
        name = f"uneven_{level}_{degree}_{case}"
        text = _model(
            mesh=_uneven_pie(folder, level),
            constraints=_turn(60, True),
            k=k,
            degree=degree,
            outer=f"{amplitude}*{shape}",
            source=source,
            step=step,
        )
        if case in GROWING:
            text = text.replace(
                "temperature: 0 K", f'temperature: {{expression: "10[K]*{shape}"}}'
            )
        uh, [record] = _solve(write_model(name, text), folder / name)
        assert record["masters"] == "interpolated"
        assert abs(_values(uh, [(0.0, 0.0)])).max() < 1e-12
        assert _values(uh, inside)[:, 0] == pytest.approx([value, -value], abs=1e-6)
        x, y = ufl.SpatialCoordinate(uh.function_space.mesh)
        h = parts[0] * (x**3 - 3 * x * y**2) + parts[1] * (3 * x**2 * y - y**3)
        errors.append(_errors(uh, size * h * (x**2 + y**2), degree))
    return errors


@pytest.mark.parametrize(
    ("degree", "case"),
    [
        (1, "stationary"),
        (2, "stationary"),
        (2, "stationary-newton"),
        (2, "backward_euler"),
        (2, "crank_nicolson"),
        (2, "transient-newton"),
    ],
)
def test_non_matching_cuts(degree: int, case: str, write_model: Write, shared_dir: Path) -> None:
    errors = _uneven_errors(FLAT, degree, case, write_model, shared_dir)
    l2, h1 = _rates(errors, 2)
    print(f"non-matching cuts, {case}, P{degree}: L2 {l2:.3f}, H1 {h1:.3f}, {errors}")
    assert l2 > degree + 1 - 0.25, errors
    assert h1 > degree - 0.25, errors


def test_non_matching_cuts_through_the_continuation(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Newton's method cut short falls back to pseudo-time and reaches the same field."""
    from omphys.infrastructure.fenicsx.nonlinear import _PseudoTransient

    marches: list[bool] = []
    march = _PseudoTransient.march

    def recorded(self: Any, newton: Any, done: Any) -> bool:
        marches.append(march(self, newton, done))
        return marches[-1]

    monkeypatch.setattr(_PseudoTransient, "march", recorded)
    k, source = _load(FLAT, "stationary-newton")
    fields = []
    for name, limit in (("direct", 50), ("short", 3)):
        text = _model(
            mesh=_uneven_pie(shared_dir, 1),
            constraints=_turn(60, True),
            k=k,
            outer=f"10[K]*{_harmonic(FLAT)}*{R2}",
            source=source,
            step=STATIONARY.replace("1e-12", f"1e-12, max_iterations: {limit}"),
        )
        uh, _ = _solve(write_model(f"march_{name}", text), shared_dir / f"march_{name}")
        fields.append(uh.x.array.copy())
    assert marches == [True]
    assert fields[1] == pytest.approx(fields[0], abs=1e-8)


@pytest.mark.parametrize("degree", [1, 2], ids=["p1", "p2"])
def test_non_matching_cuts_crossed_by_a_flux(
    degree: int, write_model: Write, shared_dir: Path
) -> None:
    """Interpolating the source's values does not balance the flux facet by facet.

    That leaves an error of its own, of a lower order than P2's, whatever is prescribed.
    """
    errors = _uneven_errors(SLOPED, degree, "stationary", write_model, shared_dir)
    l2, h1 = _rates(errors, 2)
    print(f"non-matching cuts with flux, P{degree}: L2 {l2:.3f}, H1 {h1:.3f}, {errors}")
    assert l2 > (1.75 if degree == 1 else 1.25), errors
    assert h1 > 0.75, errors


# -- 6: decay rates of a sector ----------------------------------------------------------------


@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
def test_the_rates_of_a_sector_are_among_those_of_the_full_circle(
    antiperiodic: bool, write_model: Write, shared_dir: Path
) -> None:
    angle = 60 if antiperiodic else 120
    sector = math.radians(angle)

    def rates(name: str, copies: int, modes: int, **changes: Any) -> list[float]:
        mesh = _pie(shared_dir, name, sector, copies, 6, angle // 12, 0)
        step = f"{{type: eigenvalue, modes: {modes}}}"
        text = _model(mesh=mesh, step=step, outer="300[K]", source="0[W/m^3]", **changes)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        return [m.eigenvalue for m in report.result.modes]

    part = rates("part", 1, 5, constraints=_turn(angle, antiperiodic))
    full = rates("full", 360 // angle, 40, boundaries="outer")
    gaps = [min(abs(a / b - 1) for b in full) for a in part]
    print(f"sector {angle} deg: rates {part}, largest gap to the circle's {max(gaps):.1e}")
    assert part[-1] < full[-1]
    assert max(gaps) < 1e-9
    # every copy of a repeated value too, except beyond the last one asked for
    for value in part:
        if value < part[-1] * (1 - 1e-6):
            copies = [sum(abs(v / value - 1) < 1e-7 for v in found) for found in (part, full)]
            assert copies[0] == copies[1], (value, copies)
    # Bessel zeros: the first rate of the circle has angular order 0, the next two order 1.
    # The mesh is a polygon with a side every 12 degrees: rates go as one over its area.
    side = math.radians(12)
    area = math.sin(side) / side  # over the circle's
    assert full[0] == pytest.approx(2.4048**2 / area, rel=2e-3)
    assert part[0] == pytest.approx((6.3802 if antiperiodic else 2.4048) ** 2 / area, rel=5e-3)
    assert min(abs(full[1] / a - 1) for a in part) > 0.1


# -- 7: values against the constraint ---------------------------------------------------------


def test_incoherent_corner_values_are_reported(write_model: Write, shared_dir: Path) -> None:
    report, _ = _run_strip("wall", write_model, shared_dir, "{type: stationary}", wall=5)
    [note] = [n for n in report.manifest["engine"]["notes"] if "periodic constraint" in n]
    assert "periodic constraint strip_x on physics heat" in note
    assert "by up to 10 (SI units)" in note  # 5 K on the target, -5 K from the source

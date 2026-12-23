"""A rotation on a vector field: sectors of an elastic body (ADR 0052, PR 4; rule 6).

A turn from one cut to the other also turns the displacement: ``u_t = R u_s``
(``-R u_s`` when antiperiodic), so every component of the target follows
several of the source. The constraint is the core's; solid mechanics is the
vector physics that exercises it. Plane strain, ``E = 10 Pa``, ``nu = 0.3``.

1. MMS on a sector with a node on the axis. With ``z = x + iy`` (m), written as a
   complex number, ``u = A zb^2 |z|^2 + C z^4`` (``zb`` the conjugate, ``A`` and
   ``C`` complex, so no mirror symmetry) satisfies ``u(R x) = R u(x)`` for a
   turn of 120 degrees and ``u(R x) = -R u(x)`` for one of 60 degrees;
   ``f = -(12 mu A + (lambda + mu)(24 conj(C) + 6 A)) zb^2``. L2 rates P1 -> 2,
   P2 -> 3; H1 rates P1 -> 1, P2 -> 2. The displacement of the axis is zero.
2. Sector against full circle, whose mesh is made of turned copies of the
   sector's: the same discrete solution, for linear and neo-Hookean solids,
   static and with inertia (generalized-alpha), and in 3D, where the axis can
   only move along itself. (Antiperiodic only for the linear solid: a finite
   strain is not reversed by reversing the displacement, so there the full
   circle has no such symmetry.)
3. A condition on one component where the rotation mixes two is refused.
4. The MMS of 1 on cuts that do not match, up to the outer corner, whose prescribed
   displacement the first target nodes follow: P1, the same rates (P2 has lower ones
   there, see the heat tests). Static; and
   times ``1 + t/1 s``, which generalized-alpha steps exactly (no acceleration),
   with prescribed values that change at every step, by the linear stepper and by
   Newton's method (a neo-Hookean solid with displacements 1e-6 times smaller,
   where it is linear).
5. Natural frequencies of a sector, also under a prestress, and its load factors: each is
   one of the full circle's, to round-off. No modal masses with a rotation. An
   antiperiodic prestress is refused: its stress changes sign from sector to sector.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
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


E, NU = 10.0, 0.3  # Pa, dimensionless
MU = E / (2 * (1 + NU))  # Pa
LAM = E * NU / ((1 + NU) * (1 - 2 * NU))  # Pa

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
    properties: {{youngs_modulus: 10 Pa, poissons_ratio: 0.3, density: 1 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: {degree}}}
{options}
    boundary_conditions:
{conditions}
    sources:
      - type: body_force
        regions: pie
{force}
studies:
  main: {{steps: [{step}]}}
"""

STATIONARY = "{type: stationary, solver: {relative_tolerance: 1e-12}}"
SWING = (
    "{type: transient, span: {end: 0.5 s, step: 0.1 s}, spectral_radius: 0.8, "
    "solver: {relative_tolerance: 1e-12}}"
)

X, Y = "(x/1[m])", "(y/1[m])"
R2 = f"({X}^2 + {Y}^2)"
SQUARE = (f"({X}^2 - {Y}^2)", f"(-2*{X}*{Y})")  # zb^2
FOURTH = (f"({X}^4 - 6*{X}^2*{Y}^2 + {Y}^4)", f"(4*{X}^3*{Y} - 4*{X}*{Y}^3)")  # z^4
A, C = 0.1 + 0.05j, 0.03 - 0.02j


def _times(factor: complex, z: tuple[str, str]) -> tuple[str, str]:
    """Real and imaginary parts of ``factor z``, as expressions."""
    a, b = factor.real, factor.imag
    return f"(({a})*{z[0]} - ({b})*{z[1]})", f"(({b})*{z[0]} + ({a})*{z[1]})"


def _prescribed(boundary: str, *values: str) -> str:
    lines = [f"      - type: prescribed_displacement\n        boundaries: {boundary}"]
    for axis, value in zip("xyz", values, strict=False):
        if value:
            lines.append(f'        displacement_{axis}: {{expression: "({value})*1[m]"}}')
    return "\n".join(lines)


def _force(*values: str) -> str:
    return "\n".join(
        f'        force_density_{axis}: {{expression: "({value})*1[N/m^3]"}}'
        for axis, value in zip("xyz", values, strict=False)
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
        "degree": 2,
        "options": "",
        "step": STATIONARY,
    }
    return MODEL.format(**{**values, **changes})


# -- 1: MMS --------------------------------------------------------------------------------

EXACT = [f"({p}*{R2} + {q})" for p, q in zip(_times(A, SQUARE), _times(C, FOURTH), strict=True)]
LOAD = -(12 * MU * A + (LAM + MU) * (24 * C.conjugate() + 6 * A))


def _field(domain: Any) -> Any:
    """Return the exact displacement of the MMS, in UFL."""
    import ufl

    x, y = ufl.SpatialCoordinate(domain)
    square = (x**2 - y**2, -2 * x * y)
    fourth = (x**4 - 6 * x**2 * y**2 + y**4, 4 * x**3 * y - 4 * x * y**3)
    r2 = x**2 + y**2
    return ufl.as_vector(
        [
            (A.real * square[0] - A.imag * square[1]) * r2
            + C.real * fourth[0]
            - C.imag * fourth[1],
            (A.imag * square[0] + A.real * square[1]) * r2
            + C.imag * fourth[0]
            + C.real * fourth[1],
        ]
    )


@pytest.mark.parametrize("degree", [1, 2], ids=["p1", "p2"])
@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
def test_mms_on_a_sector_with_its_apex(
    antiperiodic: bool, degree: int, write_model: Write, shared_dir: Path
) -> None:
    angle = 60 if antiperiodic else 120
    errors = []
    for level in (1, 2, 4):
        n = level * (8 if degree == 1 else 4)
        name = f"mms_{angle}_{degree}_{n}"
        text = _model(
            mesh=_pie(shared_dir, name, math.radians(angle), 1, n, n * angle // 60, 0),
            constraints=_turn(angle, antiperiodic),
            degree=degree,
            conditions=_prescribed("outer", *EXACT),
            force=_force(*_times(LOAD, SQUARE)),
        )
        uh, [record] = _solve(write_model(name, text), shared_dir / name)
        errors.append(_errors(uh, _field(uh.function_space.mesh), degree))
        assert record["masters"] == "matching"
        assert record["slave_dofs"] == 2 * n * degree  # every node of the cut but the outer corner
        assert abs(_values(uh, [(0.0, 0.0)])).max() < 1e-14
    l2, h1 = _rates(errors, 2)
    print(f"elastic sector {angle} deg, antiperiodic {antiperiodic}, P{degree}: {l2:.3f} {h1:.3f}")
    assert l2 == pytest.approx(degree + 1, abs=0.2), errors
    assert h1 == pytest.approx(degree, abs=0.2), errors


# -- 2: sector against full circle -----------------------------------------------------------


def _compare(
    angle: int, layers: int, write_model: Write, folder: Path, **load: Any
) -> tuple[Any, Any]:
    """Displacements at the same points of the sector and of the full circle."""
    sector = math.radians(angle)
    m = angle // 15
    part = _pie(folder, "part", sector, 1, 4, m, layers)
    full = _pie(folder, "full", sector, 360 // angle, 4, m, layers)
    space = "3d" if layers else "2d"
    ends = ", bottom, top" if layers else ""
    turn = _turn(angle, angle == 60, space)
    one = _model(
        space=space, boundaries=f"cut_a, cut_b, outer{ends}", mesh=part, constraints=turn, **load
    )
    all_ = _model(space=space, boundaries=f"outer{ends}", mesh=full, **load)
    small, _ = _solve(write_model("part", one), folder / "part")
    large, _ = _solve(write_model("full", all_), folder / "full")
    angles = [START + f * sector for f in (0.0, 0.21, 0.5, 0.83, 1.0)]
    points = [
        (r * math.cos(a), r * math.sin(a), z)
        for r in (0.0, 0.13, 0.5, 0.85)
        for a in angles
        for z in ((0.0, 0.3, HEIGHT) if layers else (0.0,))
    ]
    return _values(small, points), _values(large, points)


@pytest.mark.parametrize("step", [STATIONARY, SWING], ids=["static", "dynamic"])
@pytest.mark.parametrize(
    ("angle", "material"),
    [(120, "linear_elastic"), (120, "neo_hookean"), (60, "linear_elastic")],
    ids=["periodic-linear", "periodic-neo_hookean", "antiperiodic-linear"],
)
def test_a_sector_gives_the_full_circle(
    angle: int, material: str, step: str, write_model: Write, shared_dir: Path
) -> None:
    options = f"    options: {{material_model: {material}}}"
    if step == SWING:
        options += "\n    dynamics: dynamic"
    small, large = _compare(
        angle,
        0,
        write_model,
        shared_dir,
        options=options,
        step=step,
        conditions="      - {type: fixed, boundaries: outer}",
        force=_force(*_times(6 + 3j, SQUARE)),
    )
    size, gap = abs(large).max(), abs(small - large).max()
    print(f"elastic sector {angle} deg, {material}: {gap:.1e} m of {size:.1e} m")
    assert size > 0.005
    assert gap < 1e-9


def test_a_3d_sector_moves_its_axis_only_along_itself(
    write_model: Write, shared_dir: Path
) -> None:
    small, large = _compare(
        120,
        3,
        write_model,
        shared_dir,
        conditions="      - {type: fixed, boundaries: outer}\n"
        + _prescribed("bottom", "", "", f"0.01*{R2}"),
        force=_force(*_times(6 + 3j, SQUARE), f"4*(1 + {R2})"),
    )
    gap = abs(small - large).max()
    print(f"3D elastic sector: {gap:.1e} m of {abs(large).max():.1e} m")
    assert gap < 1e-10
    axis = small[:15]  # the points with r = 0
    assert abs(axis[:, :2]).max() < 1e-14
    assert abs(axis[:, 2]).max() > 0.02


# -- 3: refusal --------------------------------------------------------------------------------


def test_one_prescribed_component_that_the_rotation_mixes_is_refused(
    write_model: Write, shared_dir: Path
) -> None:
    text = _model(
        mesh=_pie(shared_dir, "mixed", math.radians(60), 1, 4, 4, 0),
        constraints=_turn(60, False),
        conditions=_prescribed("outer", "0*x/1[m]"),
        force=_force("1", "0"),
    )
    with pytest.raises(SimulationError, match="prescribes only some components"):
        _solve(write_model("mixed", text), shared_dir / "mixed")


# -- 4: meshes that do not match ---------------------------------------------------------------


def _uneven_pie(folder: Path, level: int) -> str:
    """Write an unstructured 60 degree pie whose cuts have 8 and 11 divisions (rank 0).

    The first nodes of the target below the outer corner follow the source's
    corner, where the displacement is prescribed.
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


@pytest.mark.parametrize(
    ("degree", "case"),
    [(1, "static"), (1, "dynamic"), (1, "dynamic-newton")],
)
def test_non_matching_cuts(degree: int, case: str, write_model: Write, shared_dir: Path) -> None:
    size = 1e-6 if case == "dynamic-newton" else 1.0
    options, step, growth, end = "", STATIONARY, "1", 1.0
    if case != "static":
        step, growth, end = SWING, "(1 + t/1[s])", 1.5  # at the end: 0.5 s
        material = "neo_hookean" if case == "dynamic-newton" else "linear_elastic"
        options = (
            f"    options: {{material_model: {material}}}\n    dynamics: dynamic\n    initial:"
        )
        for axis, value in zip("xy", EXACT, strict=True):
            options += f'\n      displacement_{axis}: {{expression: "{size}[m]*{value}"}}'
            options += f'\n      velocity_{axis}: {{expression: "{size}[m/s]*{value}"}}'
    errors = []
    for level in (1, 2, 4):
        name = f"uneven_{level}_{degree}_{case}"
        text = _model(
            mesh=_uneven_pie(shared_dir, level),
            constraints=_turn(60, True),
            degree=degree,
            options=options,
            step=step,
            conditions=_prescribed("outer", *(f"{size}*{growth}*{v}" for v in EXACT)),
            force=_force(*(f"{size}*{growth}*{v}" for v in _times(LOAD, SQUARE))),
        )
        uh, [record] = _solve(write_model(name, text), shared_dir / name)
        assert record["masters"] == "interpolated"
        corners = [(math.cos(a), math.sin(a)) for a in (START, START + math.pi / 3)]
        near = _values(uh, [(x * (1 - 1e-9), y * (1 - 1e-9)) for x, y in corners])
        for (x, y), value in zip(corners, near, strict=True):  # as prescribed
            z = complex(x, y)
            exact = end * (A * z.conjugate() ** 2 * abs(z) ** 2 + C * z**4)
            assert complex(*value) / size == pytest.approx(exact, abs=1e-8)
        l2, h1 = _errors(uh, size * end * _field(uh.function_space.mesh), degree)
        errors.append((l2 / size, h1 / size))
    l2, h1 = _rates(errors, 2)
    print(f"elastic pie, non-matching cuts, {case}, P{degree}: {l2:.3f} {h1:.3f}, {errors}")
    assert l2 > degree + 1 - 0.25, errors
    assert h1 > degree - 0.25, errors


# -- 5: modes of a sector ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("angle", "kind"), [(120, "free"), (60, "free"), (120, "prestressed"), (120, "buckling")]
)
def test_the_modes_of_a_sector_are_among_those_of_the_full_circle(
    angle: int, kind: str, write_model: Write, shared_dir: Path
) -> None:
    sector, antiperiodic = math.radians(angle), angle == 60

    def values(name: str, copies: int, modes: int, **changes: Any) -> tuple[list[float], Any]:
        step = f"{{type: eigenfrequency, modes: {modes}}}"
        if kind == "prestressed":
            step = f"{STATIONARY}, {{type: eigenfrequency, modes: {modes}, prestress: previous}}"
        elif kind == "buckling":
            step = f"{STATIONARY}, {{type: buckling, modes: {modes}}}"
        text = _model(
            mesh=_pie(shared_dir, name, sector, copies, 5, angle // 15, 0),
            step=step,
            conditions="      - {type: fixed, boundaries: outer}",
            force=_force(*_times(6 + 3j, SQUARE)),
            **changes,
        )
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        return [m.eigenvalue for m in report.result.modes if m.eigenvalue > 0], report

    part, report = values("part", 1, 4, constraints=_turn(angle, antiperiodic))
    full, _ = values("full", 360 // angle, 40, boundaries="outer")
    gaps = [min(abs(a / b - 1) for b in full) for a in part]
    print(f"elastic sector {angle} deg, {kind}: {part}, largest gap {max(gaps):.1e}")
    assert len(part) == 4
    assert part[-1] < full[-1]
    assert max(gaps) < 1e-7
    # every copy of a repeated value too, except beyond the last one asked for
    for value in part:
        if value < part[-1] * (1 - 1e-6):
            copies = [sum(abs(v / value - 1) < 1e-7 for v in found) for found in (part, full)]
            assert copies[0] == copies[1], (value, copies)
    constraints = report.manifest["engine"]["constraints"]
    assert [c["step"] for c in constraints] == ([1] if kind == "free" else [1, 2])
    assert all(m.modal_mass is None for m in report.result.modes)
    if kind != "buckling":
        assert "no participation factors" in " ".join(report.manifest["engine"]["notes"])


@pytest.mark.parametrize(
    "step", ["{type: buckling}", "{type: eigenfrequency, prestress: previous}"]
)
def test_an_antiperiodic_prestress_is_refused(
    step: str, write_model: Write, shared_dir: Path
) -> None:
    text = _model(
        mesh=_pie(shared_dir, "reversed", math.radians(60), 1, 4, 4, 0),
        constraints=_turn(60, True),
        step=f"{STATIONARY}, {step}",
        conditions="      - {type: fixed, boundaries: outer}",
        force=_force(*_times(6 + 3j, SQUARE)),
    )
    report = run(write_model("reversed", text), shared_dir / "reversed")
    assert not report.ok
    assert "antiperiodic constraint sector" in " ".join(str(p) for p in report.problems)

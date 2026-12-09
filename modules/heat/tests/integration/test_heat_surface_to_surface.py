r"""Surface-to-surface radiation solved with the heat equation (ADR 0022, PR 4; tests 6-9).

One patch per named boundary (``patches: boundaries``); meshes written here with the
Gmsh API (rank 0). Every case also runs under ``mpirun -n 2``.

- **6. Two parallel strips** (2D planar), fixed temperatures, open ends to a 0 K
  ambient: the net radiation equals the net-radiation equations solved here with
  Hottel's exact :math:`F_{12} = \sqrt{1 + (H/W)^2} - H/W`, to round-off; with
  :math:`H/W = 0.01` it approaches the infinite-plate answer
  :math:`\sigma (T_1^4 - T_2^4) / (1/\varepsilon_1 + 1/\varepsilon_2 - 1)` within
  :math:`O(H/W)`. The consistent ``heat_flow`` through a radiating face at a fixed
  temperature equals its net radiation.
- **7. Concentric cylinders (2D planar) and spheres (2D axisymmetric)**, fixed
  temperatures: :math:`Q = \sigma A_1 (T_1^4 - T_2^4) / (1/\varepsilon_1 + (A_1/A_2)
  (1/\varepsilon_2 - 1))` with the areas of the faceted surfaces, to round-off (the
  inner surface is convex: :math:`F_{12} = 1`). Then a heated rod inside a cooled
  shell (conduction plus radiation): the 1D closed form, approached with mesh
  refinement.
- **8. Three-surface duct** (equilateral triangle, 2D planar), two walls at fixed
  temperatures and the third re-radiating (an insulated plate, solved): the net
  radiation equations solved here, to the solver's tolerance; the same with the
  lagged irradiation (option A).
- **9. Energy balance:** in the closed enclosures the net radiation sums to zero, and the
  consistent ``heat_flow`` closes the balance with the source.

PR 5, patches ``facets`` (the default) and ``{size: ...}``: energy conserved in closed
enclosures, the symmetric answer on concentric circles, one large patch per boundary
equal to ``patches: boundaries``, convergence with the mesh, quadratic Newton with a
rank that grows with the mesh, and the cache of facet factors.

Also: the patch limit and transient steps are refused with a clear message, and the
view factors are cached next to the results.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SIGMA = 5.670374419e-8

Builder = Callable[[Any], None]


@pytest.fixture
def msh_file(shared_dir: Path) -> Callable[[str, Builder], Path]:
    """Write a .msh file once (rank 0) from a function that builds the Gmsh model."""
    from mpi4py import MPI

    def write(name: str, build: Builder) -> Path:
        path = shared_dir / f"{name}.msh"
        if MPI.COMM_WORLD.rank == 0:
            import gmsh

            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                build(gmsh)
                gmsh.write(str(path))
            finally:
                gmsh.finalize()
        MPI.COMM_WORLD.barrier()
        return path

    return write


MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
  source: {{mesh: {name}.msh}}
materials:
  metal:
    regions: [{regions}]
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: 8000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization:
      degree: {degree}
      surface_to_surface: {settings}
    boundary_conditions:
{conditions}
{extra}studies:
  main: {{steps: [{step}]}}
"""


def _model(
    name: str,
    regions: list[str],
    boundaries: list[str],
    conditions: list[str],
    *,
    space: str = "2d",
    k: float = 50.0,
    degree: int = 1,
    settings: str = "{patches: boundaries}",
    extra: str = "",
    step: str = "{type: stationary}",
) -> str:
    return MODEL.format(
        name=name,
        space=space,
        regions=", ".join(regions),
        boundaries=", ".join(boundaries),
        k=k,
        degree=degree,
        settings=settings,
        conditions="\n".join(f"      - {c}" for c in conditions),
        extra=extra,
        step=step,
    )


def _solve(write_model: Callable[[str, str], Path], shared_dir: Path, name: str, text: str) -> Any:
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    return report


def _quantities(report: Any, name: str) -> dict[str, float]:
    return {q.boundary: q.value for q in report.result.boundary_quantities if q.name == name}


def _enclosure(report: Any) -> dict[str, Any]:
    [entry] = report.manifest["engine"]["nonlocal"]
    return dict(entry)


def _net_radiation_equations(
    factors: Any, ambient: Any, eps: Any, t: Any, t_amb: float, fixed: Any
) -> Any:
    """Net flux (W/m²) of each surface: the textbook radiosity equations, solved here.

    ``fixed`` surfaces have their temperature; the others are re-radiating (q = 0).
    """
    import numpy as np

    n = len(eps)
    a = np.zeros((n, n))
    b = np.zeros(n)
    e_amb = SIGMA * t_amb**4
    for i in range(n):
        a[i] = -factors[i]
        a[i, i] += factors[i].sum() + ambient[i]
        b[i] = ambient[i] * e_amb
        if fixed[i]:  # (Eb - J) eps / (1 - eps) = sum_j F_ij (J_i - J_j) + F_amb (J_i - e_amb)
            k = eps[i] / (1 - eps[i])
            a[i, i] += k
            b[i] += k * SIGMA * t[i] ** 4
    j = np.linalg.solve(a, b)
    g = factors @ j + ambient * e_amb
    return j - g


# ------------------------------------------------------------------ 6. parallel strips


def _strips(width: float, gap: float, thickness: float, size: float) -> Builder:
    def build(gmsh: Any) -> None:
        occ = gmsh.model.occ
        low = occ.addRectangle(0, -thickness, 0, width, thickness)
        high = occ.addRectangle(0, gap, 0, width, thickness)
        occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [low], name="low")
        gmsh.model.addPhysicalGroup(2, [high], name="high")
        for surface, y, name in ((low, 0.0, "face1"), (high, gap, "face2")):
            [line] = [
                c
                for _, c in gmsh.model.getBoundary([(2, surface)], oriented=False)
                if abs(gmsh.model.getBoundingBox(1, c)[1] - y) < 1e-6
                and abs(gmsh.model.getBoundingBox(1, c)[4] - y) < 1e-6
            ]
            gmsh.model.addPhysicalGroup(1, [line], name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.model.mesh.generate(2)

    return build


STRIPS = ("face1", 800.0, 0.8), ("face2", 400.0, 0.5)


def _strips_model(name: str) -> str:
    conditions = []
    for face, t, eps in STRIPS:
        conditions.append(f"{{type: temperature, boundaries: {face}, temperature: {t} K}}")
        conditions.append(
            f"{{type: surface_to_surface, boundaries: {face}, emissivity: {eps}, "
            "ambient_temperature: 0 K}"
        )
    return _model(name, ["low", "high"], ["face1", "face2"], conditions)


def test_parallel_strips_open_to_the_ambient(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import numpy as np

    width, gap = 1.0, 0.1
    msh_file("strips", _strips(width, gap, 0.05, 0.05))
    report = _solve(write_model, shared_dir, "strips", _strips_model("strips"))
    f12 = math.sqrt(1 + (gap / width) ** 2) - gap / width
    factors = np.array([[0.0, f12], [f12, 0.0]])
    eps = np.array([e for _, _, e in STRIPS])
    t = np.array([t for _, t, _ in STRIPS])
    q = _net_radiation_equations(factors, 1 - factors.sum(axis=1), eps, t, 0.0, [True, True])
    net = _quantities(report, "net_radiation")
    assert net["face1"] == pytest.approx(q[0] * width, rel=1e-10)
    assert net["face2"] == pytest.approx(q[1] * width, rel=1e-10)
    flow = _quantities(report, "heat_flow")
    # heat_flow is the flow conducted out of the solid (radiation leaving minus what the
    # fixed temperature supplies): zero, since each strip is isothermal.
    assert abs(flow["face1"]) < 1e-9 * net["face1"]
    assert abs(flow["face2"]) < 1e-9 * net["face1"]
    entry = _enclosure(report)
    assert entry["kind"] == "surface_to_surface"
    assert entry["strategy"] == "exact_jacobian"
    assert entry["patches"] == "boundaries"
    s1 = entry["surfaces"][0]
    assert s1["view_factors"]["face2"] == pytest.approx(f12, rel=1e-12)
    assert s1["ambient_factor"] == pytest.approx(1 - f12, rel=1e-12)
    assert entry["view_factors"]["reciprocity_correction"] < 1e-12
    assert not entry["view_factors"]["cache"]["hit"]
    assert Path(entry["view_factors"]["cache"]["file"]).is_file()
    assert report.result.info["newton_iterations"] <= 2  # every radiating face is fixed


def test_parallel_strips_approach_infinite_plates(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    width, gap = 1.0, 0.01
    msh_file("wide", _strips(width, gap, 0.02, 0.02))
    report = _solve(write_model, shared_dir, "wide", _strips_model("wide"))
    (_, t1, e1), (_, t2, e2) = STRIPS
    infinite = SIGMA * (t1**4 - t2**4) / (1 / e1 + 1 / e2 - 1)
    error = _quantities(report, "net_radiation")["face1"] / (infinite * width) - 1
    assert abs(error) < 3 * gap / width, error


def test_the_cache_is_hit_on_the_second_run(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    msh_file("cached", _strips(1.0, 0.2, 0.05, 0.1))
    path = write_model("cached", _strips_model("cached"))
    first = run(path, shared_dir / "cached")
    second = run(path, shared_dir / "cached")
    assert first.ok and second.ok
    one, two = _enclosure(first), _enclosure(second)
    assert not one["view_factors"]["cache"]["hit"]
    assert two["view_factors"]["cache"]["hit"]
    assert one["view_factors"]["cache"]["key"] == two["view_factors"]["cache"]["key"]
    assert _quantities(first, "net_radiation") == _quantities(second, "net_radiation")
    manifest = json.loads((shared_dir / "cached" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["engine"]["nonlocal"][0]["view_factors"]["cache"]["hit"]


# ------------------------------------------------------------------ 7. concentric shells


R_A, R_1, R_2, R_B = 0.4, 0.5, 1.0, 1.1
"""Inner shell from R_A to R_1, outer shell from R_2 to R_B, m; vacuum between."""


def _annulus(occ: Any, inner: float, outer: float, half: bool) -> int:
    disk = [(2, occ.addDisk(0, 0, 0, outer, outer))]
    if inner > 0:
        disk, _ = occ.cut(disk, [(2, occ.addDisk(0, 0, 0, inner, inner))])
    if half:  # r >= 0 for an axisymmetric (r, z) model
        box = [(2, occ.addRectangle(0, -2 * outer, 0, 2 * outer, 4 * outer))]
        disk, _ = occ.intersect(disk, box)
    [(_, tag)] = disk
    return int(tag)


def _shells(size: float, *, solid: bool = False, half: bool = False) -> Builder:
    """Two concentric shells (or a solid rod inside a shell); curves named by radius."""

    def build(gmsh: Any) -> None:
        occ = gmsh.model.occ
        inner = _annulus(occ, 0.0 if solid else R_A, R_1, half)
        outer = _annulus(occ, R_2, R_B, half)
        occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [inner], name="inner")
        gmsh.model.addPhysicalGroup(2, [outer], name="outer")
        names = {R_A: "hot", R_1: "s1", R_2: "s2", R_B: "cold"}
        curves: dict[str, list[int]] = {}
        for surface in (inner, outer):
            for _, c in gmsh.model.getBoundary([(2, surface)], oriented=False):
                x_max = gmsh.model.getBoundingBox(1, abs(c))[3]
                for radius, name in names.items():
                    if abs(x_max - radius) < 1e-6:
                        curves.setdefault(name, []).append(abs(c))
        for name, tags in curves.items():
            gmsh.model.addPhysicalGroup(1, tags, name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.model.mesh.generate(2)

    return build


EPS_1, EPS_2 = 0.7, 0.4


def _shell_conditions(t1: float | None, t2: float | None) -> list[str]:
    conditions = [
        f"{{type: surface_to_surface, boundaries: s1, emissivity: {EPS_1}}}",
        f"{{type: surface_to_surface, boundaries: s2, emissivity: {EPS_2}}}",
    ]
    if t1 is not None:
        conditions.append(f"{{type: temperature, boundaries: s1, temperature: {t1} K}}")
    if t2 is not None:
        conditions.append(f"{{type: temperature, boundaries: s2, temperature: {t2} K}}")
    return conditions


def _boxes(size: float) -> Builder:
    """A solid cube (side 0.4 m) inside a hollow box (cavity 1 m, walls 0.1 m), 3D."""

    def build(gmsh: Any) -> None:
        occ = gmsh.model.occ
        cube = occ.addBox(-0.2, -0.2, -0.2, 0.4, 0.4, 0.4)
        shell, _ = occ.cut(
            [(3, occ.addBox(-0.6, -0.6, -0.6, 1.2, 1.2, 1.2))],
            [(3, occ.addBox(-0.5, -0.5, -0.5, 1.0, 1.0, 1.0))],
        )
        [(_, outer)] = shell
        occ.synchronize()
        gmsh.model.addPhysicalGroup(3, [cube], name="inner")
        gmsh.model.addPhysicalGroup(3, [outer], name="outer")
        s1 = [abs(f) for _, f in gmsh.model.getBoundary([(3, cube)], oriented=False)]
        s2 = [
            abs(f)
            for _, f in gmsh.model.getBoundary([(3, outer)], oriented=False)
            if max(abs(x) for x in gmsh.model.getBoundingBox(2, abs(f))) < 0.55
        ]
        gmsh.model.addPhysicalGroup(2, s1, name="s1")
        gmsh.model.addPhysicalGroup(2, s2, name="s2")
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.model.mesh.generate(3)

    return build


@pytest.mark.parametrize("space", ["2d", "2d_axisymmetric", "3d"])
def test_concentric_surfaces_at_fixed_temperatures(
    space: str,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    name = {"2d": "cylinders", "2d_axisymmetric": "spheres", "3d": "boxes"}[space]
    t1, t2 = 900.0, 450.0
    msh_file(
        name,
        _boxes(0.2)
        if space == "3d"
        else _shells(0.05 if space == "2d" else 0.1, half=space != "2d"),
    )
    text = _model(name, ["inner", "outer"], ["s1", "s2"], _shell_conditions(t1, t2), space=space)
    report = _solve(write_model, shared_dir, name, text)
    entry = _enclosure(report)
    a1, a2 = (s["area"] for s in entry["surfaces"])
    expected = SIGMA * a1 * (t1**4 - t2**4) / (1 / EPS_1 + (a1 / a2) * (1 / EPS_2 - 1))
    net = _quantities(report, "net_radiation")
    assert net["s1"] == pytest.approx(expected, rel=1e-9)
    assert net["s2"] == pytest.approx(-expected, rel=1e-9)
    assert abs(entry["net_radiation_sum"]) < 1e-9 * expected  # closed: conserved
    assert entry["surfaces"][0]["view_factors"]["s2"] == pytest.approx(1.0, abs=1e-12)
    if space == "2d":  # against the true circles, within the faceting error
        resistance = 1 / EPS_1 + R_1 / R_2 * (1 / EPS_2 - 1)
        true = 2 * math.pi * R_1 * SIGMA * (t1**4 - t2**4) / resistance
        assert net["s1"] == pytest.approx(true, rel=0.05)
    elif space == "3d":  # the cube's faces, exactly
        assert a1 == pytest.approx(6 * 0.4**2, rel=1e-12)
        assert a2 == pytest.approx(6 * 1.0**2, rel=1e-12)
    else:
        assert entry["view_factors"]["sectors"] == 64


def _rod_reference(q: float, k_1: float, k_2: float, t_b: float) -> tuple[float, float]:
    """Hottest temperature of the rod and its surface temperature (1D closed form), K."""
    power = q * math.pi * R_1**2  # W per metre of depth
    t2 = t_b + power / (2 * math.pi * k_2) * math.log(R_B / R_2)
    resistance = 1 / EPS_1 + R_1 / R_2 * (1 / EPS_2 - 1)
    t1 = (t2**4 + power * resistance / (SIGMA * 2 * math.pi * R_1)) ** 0.25
    return t1 + q * R_1**2 / (4 * k_1), t1


@pytest.mark.parametrize("irradiation", ["exact", "lagged"])
def test_heated_rod_in_a_cooled_shell_conduction_and_radiation(
    irradiation: str,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    q, k, t_b = 2.0e5, 20.0, 300.0
    hottest, _ = _rod_reference(q, k, k, t_b)
    conditions = [
        *_shell_conditions(None, None),
        f"{{type: temperature, boundaries: cold, temperature: {t_b} K}}",
    ]
    extra = "    sources: [{type: heat_source, regions: inner, power_density: 2e5 W/m^3}]\n"
    errors = []
    for size in (0.1, 0.05):
        name = f"rod_{irradiation}_{int(1000 * size)}"
        msh_file(name, _shells(size, solid=True))
        text = _model(
            name, ["inner", "outer"], ["s1", "s2", "cold"], conditions, k=k, degree=2,
            extra=extra, settings=f"{{patches: boundaries, irradiation: {irradiation}}}",
        )  # fmt: skip
        report = _solve(write_model, shared_dir, name, text)
        [field] = report.result.fields
        errors.append(abs(field.maximum - hottest) / (hottest - t_b))
        net = _quantities(report, "net_radiation")
        flow = _quantities(report, "heat_flow")
        # 9. Energy balance: radiation conserved, the flows close with the source.
        assert net["s1"] == pytest.approx(-net["s2"], rel=1e-9)
        assert flow["s1"] == pytest.approx(net["s1"], rel=1e-12)  # the same integral
        assert flow["cold"] == pytest.approx(net["s1"], rel=1e-6)  # to Newton's tolerance
        # the source over the polygonal rod, whose area falls short of the disc by O(h^2)
        assert net["s1"] == pytest.approx(q * math.pi * R_1**2, rel=1e-2)
        # exact: Newton with the exact Jacobian (measured 9 and 11; 23 and 34 with the
        # local Jacobian of PR #91); lagged: 20 outer, 49 Newton iterations in all
        assert report.result.info["newton_iterations"] < (15 if irradiation == "exact" else 60)
    assert errors[1] < errors[0] / 2, errors
    assert errors[1] < 5e-3, errors


# ------------------------------------------------------------------ 8. three-surface duct


SIDE, PLATE = 1.0, 0.05
DUCT = (("wall1", 900.0, 0.7), ("wall2", 400.0, 0.4), ("wall3", None, 0.5))


def _duct(size: float) -> Builder:
    """Three separate plates on the sides of an equilateral triangle, radiating inwards."""

    def build(gmsh: Any) -> None:
        gmsh.option.setNumber("Geometry.AutoCoherence", 0)  # corners touch, plates apart
        geo = gmsh.model.geo
        corners = [(0.0, 0.0), (SIDE, 0.0), (SIDE / 2, SIDE * math.sqrt(3) / 2)]
        plates, faces = [], []
        for i in range(3):
            (x0, y0), (x1, y1) = corners[i], corners[(i + 1) % 3]
            nx, ny = (y1 - y0) / SIDE, -(x1 - x0) / SIDE  # outward (corners counterclockwise)
            p = [
                geo.addPoint(x0, y0, 0, size),
                geo.addPoint(x1, y1, 0, size),
                geo.addPoint(x1 + PLATE * nx, y1 + PLATE * ny, 0, size),
                geo.addPoint(x0 + PLATE * nx, y0 + PLATE * ny, 0, size),
            ]
            lines = [geo.addLine(p[j], p[(j + 1) % 4]) for j in range(4)]
            plates.append(geo.addPlaneSurface([geo.addCurveLoop(lines)]))
            faces.append(lines[0])
        geo.synchronize()
        for i in range(3):
            gmsh.model.addPhysicalGroup(2, [plates[i]], name=f"plate{i + 1}")
            gmsh.model.addPhysicalGroup(1, [faces[i]], name=f"wall{i + 1}")
        gmsh.model.mesh.generate(2)

    return build


@pytest.mark.parametrize("irradiation", ["exact", "lagged"])
def test_three_surface_duct_with_a_reradiating_wall(
    irradiation: str,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import numpy as np

    name = f"duct_{irradiation}"
    msh_file(name, _duct(0.05))
    conditions = []
    for wall, t, eps in DUCT:
        conditions.append(f"{{type: surface_to_surface, boundaries: {wall}, emissivity: {eps}}}")
        if t is not None:
            conditions.append(f"{{type: temperature, boundaries: {wall}, temperature: {t} K}}")
    text = _model(
        name,
        ["plate1", "plate2", "plate3"],
        ["wall1", "wall2", "wall3"],
        conditions,
        k=20.0,
        degree=2,
        settings=f"{{patches: boundaries, irradiation: {irradiation}}}",
    )
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    factors = np.full((3, 3), 0.5) - 0.5 * np.eye(3)
    eps = np.array([e for _, _, e in DUCT])
    t = np.array([t or 0.0 for _, t, _ in DUCT])
    q = _net_radiation_equations(factors, np.zeros(3), eps, t, 0.0, [True, True, False])
    net = _quantities(report, "net_radiation")
    # to the tolerance of Newton's method (the insulated plate's temperature is solved)
    assert net["wall1"] == pytest.approx(q[0] * SIDE, rel=1e-6)
    assert net["wall2"] == pytest.approx(q[1] * SIDE, rel=1e-6)
    assert abs(net["wall3"]) < 1e-6 * abs(net["wall1"])  # re-radiating
    entry = _enclosure(report)
    assert abs(entry["net_radiation_sum"]) < 1e-9 * abs(net["wall1"])
    assert entry["view_factors"]["closure_residual"] < 1e-12  # crossed strings: exact
    assert entry["strategy"] == ("lagged" if irradiation == "lagged" else "exact_jacobian")
    # The insulated plate settles at the temperature of a re-radiating wall: sigma T^4 = G.
    g3 = entry["surfaces"][2]["irradiation_W_m2"]
    [field] = report.result.fields
    assert field.minimum == pytest.approx(t[1], rel=1e-12)
    assert 400.0 < (g3 / SIGMA) ** 0.25 < 900.0


# ------------------------------------------------------------------ refusals


def test_the_patch_limit_stops_the_run_with_the_memory_estimate(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    msh_file("limited", _strips(1.0, 0.2, 0.05, 0.1))
    text = _strips_model("limited").replace(
        "surface_to_surface: {patches: boundaries}",
        "surface_to_surface: {patches: facets, max_patches: 10}",
    )
    report = run(write_model("limited", text), shared_dir / "limited")
    assert not report.ok
    [problem] = report.problems
    assert "patches, more than the limit of 10" in problem.message
    assert "patches: {size: ...}" in problem.message


def test_the_lagged_irradiation_is_refused_in_transient_steps(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    msh_file("warm", _strips(1.0, 0.2, 0.05, 0.1))
    conditions = [
        "{type: surface_to_surface, boundaries: [face1, face2], emissivity: 0.5}",
        "{type: temperature, boundaries: face1, temperature: 600 K}",
    ]
    text = _model(
        "warm",
        ["low", "high"],
        ["face1", "face2"],
        conditions,
        settings="{irradiation: lagged}",
        extra="    initial: {temperature: 500 K}\n",
        step="{type: transient, span: {end: 10 s, step: 5 s}}",
    )
    report = run(write_model("warm", text), shared_dir / "warm")
    assert not report.ok
    message = report.problems[0].message
    assert "surface-to-surface radiation in enclosure default" in message
    assert "lagged irradiation is not available in transient steps" in message


# ------------------------------------------------------------------ PR 7: transient


RHO_C = 8000.0 * 500.0
"""Volumetric heat capacity of the model's material, J/(m^3*K)."""


def _rod_cooling(t0: float, t2: float, a1: float, a2: float, end: float) -> float:
    """Temperature of an isothermal rod (the inscribed polygon of perimeter ``a1``) at ``end``.

    ``rho c V dT/dt = -sigma a1 (T^4 - t2^4) / (1/eps1 + a1/a2 (1/eps2 - 1))``, solved
    with RK4 to round-off; V is the area of the regular polygon inscribed in R_1 with
    perimeter ``a1`` (the mesh's rod).
    """
    lo, hi = 3.0, 1e4  # sides n from 2 n R sin(pi/n) = a1, by bisection
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if 2 * mid * R_1 * math.sin(math.pi / mid) < a1:
            lo = mid
        else:
            hi = mid
    n = 0.5 * (lo + hi)
    volume = 0.5 * n * R_1**2 * math.sin(2 * math.pi / n)
    k = SIGMA * a1 / (1 / EPS_1 + a1 / a2 * (1 / EPS_2 - 1)) / (RHO_C * volume)

    def rate(t: float) -> float:
        return -k * (t**4 - t2**4)

    steps = 20000
    h = end / steps
    t = t0
    for _ in range(steps):
        k1 = rate(t)
        k2 = rate(t + h / 2 * k1)
        k3 = rate(t + h / 2 * k2)
        k4 = rate(t + h * k3)
        t += h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
    return t


@pytest.mark.parametrize("patches", ["boundaries", "facets"])
def test_a_rod_cools_by_radiation_as_the_lumped_ode_at_second_order(
    patches: str,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Crank-Nicolson with the exact non-local Jacobian: order 2 in time, the ODE's answer."""
    t0, t2, end = 1000.0, 300.0, 2000.0
    conditions = _shell_conditions(None, t2)
    errors = []
    for steps in (4, 8, 16):
        name = f"cooling_{patches}_{steps}"
        msh_file(name, _shells(0.05, solid=True))
        text = _model(
            name, ["inner", "outer"], ["s1", "s2", "cold"], conditions, k=1e7,
            settings=f"{{patches: {patches}}}",
            extra=f"    initial: {{temperature: {t0} K}}\n",
            step=f"{{type: transient, scheme: crank_nicolson, span: {{end: {end} s, "
            f"step: {end / steps} s}}}}",
        )  # fmt: skip
        report = _solve(write_model, shared_dir, name, text)
        entry = _enclosure(report)
        a1, a2 = (s["area"] for s in entry["surfaces"])
        reference = _rod_cooling(t0, t2, a1, a2, end)
        [field] = report.result.fields
        rod = field.maximum  # the rod is the hottest part, nearly isothermal (k = 1e7)
        errors.append(abs(rod - reference) / (t0 - reference))
        assert entry["strategy"] == "exact_jacobian"
        newton = report.result.info["newton_iterations"]
        print(f"cooling {patches} {steps} steps: T {rod:.6f} K, ODE {reference:.6f} K, "
              f"error {errors[-1]:.3g}, Newton {newton}")  # fmt: skip
    orders = [math.log2(errors[i] / errors[i + 1]) for i in range(2)]
    print(f"cooling {patches}: orders {orders}")
    # measured: 0.0055, 0.0014, 0.00036 of the drop, orders 1.98 and 1.97, both patches
    assert orders[-1] > 1.8, errors
    assert errors[-1] < 1e-3, errors


def test_a_rod_cools_by_radiation_with_an_adaptive_step(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Adaptive θ steps (step doubling, ADR 0023) with radiation: the ODE's answer."""
    t0, t2, end = 1000.0, 300.0, 2000.0
    name = "cooling_adaptive"
    msh_file(name, _shells(0.05, solid=True))
    text = _model(
        name, ["inner", "outer"], ["s1", "s2", "cold"], _shell_conditions(None, t2), k=1e7,
        extra=f"    initial: {{temperature: {t0} K}}\n",
        step=f"{{type: transient, scheme: crank_nicolson, span: {{end: {end} s, "
        f"step: {end} s}}, adaptive: {{tolerance: 1e-4, initial_step: 100 s}}}}",
    )  # fmt: skip
    report = _solve(write_model, shared_dir, name, text)
    entry = _enclosure(report)
    a1, a2 = (s["area"] for s in entry["surfaces"])
    reference = _rod_cooling(t0, t2, a1, a2, end)
    [field] = report.result.fields
    error = abs(field.maximum - reference) / (t0 - reference)
    print(f"cooling adaptive: error {error:.3g}, info {report.result.info}")
    assert error < 1e-3
    # energy: the rod's net radiation at the end is what the ODE's rate gives
    q = SIGMA * a1 * (reference**4 - t2**4) / (1 / EPS_1 + a1 / a2 * (1 / EPS_2 - 1))
    assert _quantities(report, "net_radiation")["s1"] == pytest.approx(q, rel=1e-2)


# ------------------------------------------------------------------ 11. exact Jacobian


def _residual_histories(
    monkeypatch: pytest.MonkeyPatch, *, step_test: bool = True
) -> list[tuple[list[float], int]]:
    """Record the residual norms and the SNES reason of every Newton run.

    Without ``step_test``, SNES's step-size test is turned off on each solver
    (``stol = 0``), so that Newton stops on the residual only.
    """
    from omphys.infrastructure.fenicsx import nonlinear

    histories: list[tuple[list[float], int]] = []
    original = nonlinear._run

    def run_recorded(problem: Any, u: Any, done: Any, rtol: float | None = None) -> bool:
        problem.solver.setConvergenceHistory(length=1000, reset=True)
        if not step_test:
            problem.solver.setTolerances(stol=0.0)
        converged = original(problem, u, done, rtol)
        norms, _ = problem.solver.getConvergenceHistory()
        histories.append(([float(r) for r in norms], int(problem.solver.getConvergedReason())))
        return bool(converged)

    monkeypatch.setattr(nonlinear, "_run", run_recorded)
    return histories


def _local_jacobian_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the terms' ``jacobian``: option B, the solver of PR #91."""
    import dataclasses

    from omphys.infrastructure.fenicsx import backend

    original = backend._nonlocal_terms

    def local_only(*args: Any) -> Any:
        return [dataclasses.replace(t, jacobian=None) for t in original(*args)]

    monkeypatch.setattr(backend, "_nonlocal_terms", local_only)


def _orders(norms: list[float]) -> list[float]:
    """Observed orders ``log(r_k+1 / r_k) / log(r_k / r_k-1)`` above round-off (1e-13 r_0)."""
    floor = 1e-13 * norms[0]
    return [
        math.log(norms[k + 1] / norms[k]) / math.log(norms[k] / norms[k - 1])
        for k in range(1, len(norms) - 1)
        if norms[k + 1] > floor and norms[k] < norms[k - 1]
    ]


EXACT_CASES = {
    "rod": (["inner", "outer"], ["s1", "s2", "cold"], "direct"),
    "duct": (["plate1", "plate2", "plate3"], ["wall1", "wall2", "wall3"], "direct"),
    "duct_iterative": (["plate1", "plate2", "plate3"], ["wall1", "wall2", "wall3"], "iterative"),
}


@pytest.mark.parametrize("case", list(EXACT_CASES))
def test_the_exact_jacobian_converges_quadratically_to_the_same_answer(
    case: str,
    monkeypatch: pytest.MonkeyPatch,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Test 11: option C (exact Jacobian) against option B (local Jacobian, PR #91)."""
    regions, boundaries, linear = EXACT_CASES[case]
    if case == "rod":
        build = _shells(0.05, solid=True)
        conditions = [
            *_shell_conditions(None, None),
            "{type: temperature, boundaries: cold, temperature: 300 K}",
        ]
        extra = "    sources: [{type: heat_source, regions: inner, power_density: 2e5 W/m^3}]\n"
    else:
        build = _duct(0.05)
        conditions = []
        for wall, t, eps in DUCT:
            conditions.append(
                f"{{type: surface_to_surface, boundaries: {wall}, emissivity: {eps}}}"
            )
            if t is not None:
                conditions.append(f"{{type: temperature, boundaries: {wall}, temperature: {t} K}}")
        extra = ""
    solver = f"solver: {{linear_solver: {linear}, relative_tolerance: 1e-12}}"
    results = {}
    for option in ("C", "B"):
        with monkeypatch.context() as patch:
            if option == "B":
                _local_jacobian_only(patch)
            histories = _residual_histories(patch, step_test=option == "C")
            name = f"{case}_{option}"
            msh_file(name, build)
            text = _model(
                name, regions, boundaries, conditions, k=20.0, degree=2, extra=extra,
                step=f"{{type: stationary, {solver}}}",
            )  # fmt: skip
            report = _solve(write_model, shared_dir, name, text)
        [field] = report.result.fields
        results[option] = (
            report.result.info["newton_iterations"],
            histories,
            field.maximum,
            _quantities(report, "net_radiation"),
            _enclosure(report)["strategy"],
        )
    iterations_c, histories_c, hottest_c, net_c, strategy_c = results["C"]
    iterations_b, histories_b, hottest_b, net_b, strategy_b = results["B"]
    assert (strategy_c, strategy_b) == ("exact_jacobian", "exact_residual")
    [(norms_c, reason_c)] = histories_c  # one Newton run each, no continuation
    [(norms_b, reason_b)] = histories_b
    # C: quadratic (measured: rod 12 iterations, last orders 1.98 and 2.0; duct 4, 1.98);
    # B: linear (orders 1.0). With SNES's step test (as in a run) B stops there, before
    # the residual test (rod after 34 iterations, duct 11, 2e-9 from the answer); without
    # it, as here, B meets the residual test too, and both give the same answer.
    assert _orders(norms_c)[-1] > 1.8, norms_c
    assert max(_orders(norms_b)[-4:]) < 1.2, norms_b
    assert iterations_c <= (15 if case == "rod" else 6)
    assert 2 * iterations_c < iterations_b
    assert reason_c in (2, 3)  # the residual test (relative or absolute)
    assert reason_b in (2, 3)
    assert hottest_c == pytest.approx(hottest_b, rel=1e-11)
    scale = max(abs(x) for x in net_b.values())
    for boundary, value in net_b.items():
        assert net_c[boundary] == pytest.approx(value, rel=1e-10, abs=1e-10 * scale)
    if case != "rod":  # the duct's net radiation is exact: C reaches it to round-off
        import numpy as np

        factors = np.full((3, 3), 0.5) - 0.5 * np.eye(3)
        eps = np.array([e for _, _, e in DUCT])
        t = np.array([t or 0.0 for _, t, _ in DUCT])
        q = _net_radiation_equations(factors, np.zeros(3), eps, t, 0.0, [True, True, False])
        assert net_c["wall1"] == pytest.approx(q[0] * SIDE, rel=1e-10)
        assert net_c["wall2"] == pytest.approx(q[1] * SIDE, rel=1e-10)
        assert abs(net_c["wall3"]) < 1e-10 * abs(net_c["wall1"])


# ------------------------------------------------------------------ PR 5: facet patches


FACETS_2D_LUMPED = 1e-6
"""Facets against the lumped answer on concentric circles (measured 1.2e-7, 189 patches)."""
FACETS_3D_LUMPED = 0.03
"""Facets against the lumped answer for a cube in a box (measured -1.1 %, 480 patches)."""
FACET_NEWTON_ITERATIONS = 8
"""Most Newton iterations with facet patches on the duct."""
FACET_GMRES_PER_STEP = 30
"""Most GMRES iterations per Newton step with facet patches (PETSc's restart; measured 6
at 30, 60 and 120 patches)."""


@pytest.mark.parametrize("space", ["2d", "3d"])
def test_facet_patches_conserve_energy_and_match_the_symmetric_answer(
    space: str,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Test 7 with one patch per facet (the default), and the cache of facet factors."""
    name = f"facets_{space}"
    t1, t2 = 900.0, 450.0
    msh_file(name, _boxes(0.25) if space == "3d" else _shells(0.05))
    text = _model(
        name, ["inner", "outer"], ["s1", "s2"], _shell_conditions(t1, t2), space=space,
        settings="{}",
    )  # fmt: skip
    path = write_model(name, text)
    report = run(path, shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    entry = _enclosure(report)
    assert entry["patches"] == "facets"
    assert entry["patch_count"] == sum(s["patches"] for s in entry["surfaces"])
    a1, a2 = (s["area"] for s in entry["surfaces"])
    lumped = SIGMA * a1 * (t1**4 - t2**4) / (1 / EPS_1 + (a1 / a2) * (1 / EPS_2 - 1))
    net = _quantities(report, "net_radiation")
    assert abs(entry["net_radiation_sum"]) < 1e-9 * lumped  # closed: conserved
    assert net["s1"] == pytest.approx(-net["s2"], rel=1e-9)
    assert entry["surfaces"][0]["view_factors"]["s2"] == pytest.approx(1.0, abs=1e-12)
    # 2D: rotational symmetry, the radiosity is nearly uniform on each circle and the
    # facets give the lumped answer; 3D: the cube's corners see the box differently from
    # its face centres, so the facets depart from the lumped answer.
    tolerance = FACETS_2D_LUMPED if space == "2d" else FACETS_3D_LUMPED
    print(
        f"facets {space}: {entry['patch_count']} patches, net/lumped - 1 = "
        f"{net['s1'] / lumped - 1:.3g}, Newton {report.result.info['newton_iterations']}"
    )
    assert net["s1"] == pytest.approx(lumped, rel=tolerance)
    second = run(path, shared_dir / name)
    assert second.ok
    assert _enclosure(second)["view_factors"]["cache"]["hit"]
    assert _quantities(second, "net_radiation") == pytest.approx(net, rel=1e-12)


def _duct_text(name: str, settings: str, *, degree: int = 2) -> str:
    conditions = []
    for wall, t, eps in DUCT:
        conditions.append(f"{{type: surface_to_surface, boundaries: {wall}, emissivity: {eps}}}")
        if t is not None:
            conditions.append(f"{{type: temperature, boundaries: {wall}, temperature: {t} K}}")
    return _model(
        name,
        ["plate1", "plate2", "plate3"],
        ["wall1", "wall2", "wall3"],
        conditions,
        k=20.0,
        degree=degree,
        settings=settings,
    )


def test_one_large_patch_per_boundary_reproduces_the_lumped_enclosure(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    results = {}
    for name, settings in (
        ("duct_lumped", "{patches: boundaries}"),
        ("duct_big", "{patches: {size: 10 m}}"),
        ("duct_quarters", "{patches: {size: 0.26 m}}"),
    ):
        msh_file(name, _duct(0.05))
        report = _solve(write_model, shared_dir, name, _duct_text(name, settings))
        results[name] = (_quantities(report, "net_radiation"), _enclosure(report))
    lumped, big = results["duct_lumped"], results["duct_big"]
    assert big[1]["patch_count"] == 3
    scale = abs(lumped[0]["wall1"])
    for wall, value in lumped[0].items():
        assert big[0][wall] == pytest.approx(value, rel=1e-10, abs=1e-10 * scale)
    quarters = results["duct_quarters"][1]
    assert [s["patches"] for s in quarters["surfaces"]] == [4, 4, 4]
    assert abs(quarters["net_radiation_sum"]) < 1e-9 * scale


def test_facet_patches_converge_with_the_mesh_and_newton_stays_quadratic(
    monkeypatch: pytest.MonkeyPatch,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Test 8 with facets: the radiosity varies along the walls; the flows converge.

    The GMRES iterations of each Newton step (preconditioned by the LU factorisation
    of the local Jacobian) stay well below PETSc's restart of 30 although the rank of
    the correction (the number of patches) grows with the mesh.
    """
    from omphys.infrastructure.fenicsx import nonlinear

    linear: list[tuple[int, int]] = []
    original = nonlinear._run

    def run_counted(problem: Any, u: Any, done: Any, rtol: float | None = None) -> bool:
        converged = original(problem, u, done, rtol)
        snes = problem.solver
        linear.append((snes.getIterationNumber(), snes.getLinearSolveIterations()))
        return bool(converged)

    monkeypatch.setattr(nonlinear, "_run", run_counted)
    flows = []
    per_step = []
    for size in (0.1, 0.05, 0.025):
        name = f"duct_facets_{int(1000 * size)}"
        msh_file(name, _duct(size))
        linear.clear()
        report = _solve(write_model, shared_dir, name, _duct_text(name, "{}", degree=1))
        newton, krylov = linear[-1]
        per_step.append(krylov / max(newton, 1))
        net = _quantities(report, "net_radiation")
        entry = _enclosure(report)
        assert entry["strategy"] == "exact_jacobian"
        assert abs(entry["net_radiation_sum"]) < 1e-9 * abs(net["wall1"])
        assert abs(net["wall3"]) < 1e-6 * abs(net["wall1"])  # re-radiating
        assert report.result.info["newton_iterations"] <= FACET_NEWTON_ITERATIONS
        flows.append(net["wall1"])
    first, second = abs(flows[1] - flows[0]), abs(flows[2] - flows[1])
    print(f"facet duct: flows {flows}, GMRES iterations per Newton step {per_step}")
    assert second < first / 1.8, flows
    assert max(per_step) < FACET_GMRES_PER_STEP, per_step

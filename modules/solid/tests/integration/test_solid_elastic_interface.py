"""Elastic interfaces: two solids joined by linear springs (ADR 0020, ``elastic_interface``).

With ``[u] = u_a - u_b`` the traction through the joint is ``k_n [u]_n n + k_t [u]_t``.

- Bars in series under a force F: ``delta = F (L1/(E1 A) + 1/(k_n A) + L2/(E2 A))``, exact with
  P1 and P2 (nu = 0) in plane strain, plane stress, axisymmetric and 3D, for both orders of
  ``between``, along x or turned by 30 degrees (the normal of the joint is then not an axis),
  and pulled as well as pushed (the joint is bonded).
- Pure shear: ``u_y = tau (L1/G1 + 1/k_t + L2/G2)``, exact for any nu.
- ``tangential_stiffness: 0``: no shear goes through the joint; a stiffness that varies along
  the joint: the force is its integral times the jump.
- MMS 2D with a jump in both components (E, nu and k different on each side): L2 rates p + 1;
  the force through the joint converges to the exact one.
- Large stiffness: the solution goes to that of perfect contact, as 1/k.
- The reactions balance the loads, and the two sides of the joint take opposite forces.
- In a transient step without inertia the exact solution of each instant, with a load and a
  stiffness that vary in time, on fixed and adaptive steps and after another step.
- The stress is continuous within each group of regions and jumps across the joint.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
Rows = Callable[[Path], list[dict[str, str]]]

E_1, E_2 = 200.0e9, 70.0e9  # Pa
L_1, L_2 = 1.0, 0.5  # m
K_N, K_T = 1.0e12, 4.0e11  # N/m^3
PULL = 50.0e6  # Pa


def _blocks(
    path: Path,
    size: float,
    *,
    dimension: int = 2,
    axis: int = 0,
    angle: float = 0.0,
    beyond: bool = False,
) -> None:
    """Two blocks, ``left`` (L_1 long) and ``right`` (L_2), of side 1 m along ``axis``.

    Groups of the outer faces: ``start`` and ``end`` across the axis, ``low`` and ``high``
    along the next one (y, or x for blocks along y), and ``sides`` along z in 3D. ``angle``
    (radians) turns everything about the origin. ``beyond`` adds a third block of that name
    after the second, without groups for its faces (2D only).
    """
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            tags = []
            spans = [(0.0, L_1), (L_1, L_2), (L_1 + L_2, 1.0)][: 3 if beyond else 2]
            for start, length in spans:
                corner, sides = [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
                corner[axis], sides[axis] = start, length
                if dimension == 3:
                    tags.append(occ.addBox(*corner, *sides))
                else:
                    tags.append(occ.addRectangle(*corner, *sides[:2]))
            occ.fragment([(dimension, tags[0])], [(dimension, t) for t in tags[1:]])
            occ.synchronize()
            for tag, name in zip(tags, ("left", "right", "beyond"), strict=False):
                gmsh.model.addPhysicalGroup(dimension, [tag], name=name)
            groups: dict[str, list[int]] = {}
            other = 1 - axis
            for _, tag in gmsh.model.getEntities(dimension - 1):
                c = occ.getCenterOfMass(dimension - 1, tag)
                if abs(c[axis] - L_1) < 1e-9:
                    continue  # the joint
                if beyond and c[axis] > L_1 + L_2 - 1e-9:
                    continue
                if abs(c[axis]) < 1e-9:
                    name = "start"
                elif abs(c[axis] - L_1 - L_2) < 1e-9:
                    name = "end"
                elif dimension == 3 and min(abs(c[2]), abs(c[2] - 1)) < 1e-9:
                    name = "sides"
                else:
                    name = "low" if abs(c[other]) < 1e-9 else "high"
                groups.setdefault(name, []).append(tag)
            for name, faces in groups.items():
                gmsh.model.addPhysicalGroup(dimension - 1, faces, name=name)
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size)
            gmsh.model.mesh.generate(dimension)
            c, s = math.cos(angle), math.sin(angle)
            gmsh.model.mesh.affineTransform([c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0])
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    comm.barrier()


MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
  interfaces:
    joint: {{between: [{between}]}}
  source: {{mesh: {mesh}}}
materials:
  a: {{regions: left, properties: {{youngs_modulus: {e1} Pa, poissons_ratio: {nu}}}}}
  b: {{regions: [{second}], properties: {{youngs_modulus: {e2} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: {physics}
    regions: [left, right]
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{steps}]}}
output: {{formats: [xdmf, vtk], region_aggregates: [von_mises_stress]{output}}}
probes:
{probes}
"""


def _joint(k_n: object = K_N, k_t: object = K_T) -> str:
    """The condition, with stiffnesses in N/m^3 (or expressions)."""
    n, t = (v if isinstance(v, str) else f"{v!r} N/m^3" for v in (k_n, k_t))
    return (
        "{type: elastic_interface, boundaries: joint, "
        f"normal_stiffness: {n}, tangential_stiffness: {t}}}"
    )


def _solve(
    write: Write,
    folder: Path,
    name: str,
    mesh: str,
    conditions: list[str],
    probes: dict[str, tuple[float, ...]],
    **given: Any,
) -> tuple[dict[str, Any], Path]:
    """Run a model on ``mesh``; return the manifest and the results folder."""
    values = {
        "space": "2d",
        "physics": "solid_mechanics",
        "between": "left, right",
        "boundaries": "start, end, low, high",
        "regions": "left, right",
        "second": "right",
        "degree": 1,
        "nu": 0.0,
        "e1": E_1,
        "e2": E_2,
        "steps": "{type: stationary}",
        "output": "",
        **given,
    }
    text = MODEL.format(
        name=name,
        mesh=mesh,
        conditions="\n".join(f"      - {c}" for c in conditions),
        probes="\n".join(f"  {p}: {{point: [{_metres(x)}]}}" for p, x in probes.items()),
        **values,
    )
    out = folder / name
    report = run(write(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    return report.manifest, out


def _metres(point: tuple[float, ...]) -> str:
    return ", ".join(f"{x!r} m" for x in point)


def _displacements(rows: list[dict[str, str]], axis: int) -> dict[str, float]:
    """Component ``axis`` (0, 1 or 2) of the displacement at each point probe, in m."""
    return {r["probe"]: float(r[f"displacement[{axis}] [m]"]) for r in rows}


def _forces(manifest: dict[str, Any], axis: str) -> dict[Any, float]:
    """Reaction forces along ``axis`` by outer boundary, or by (from, to) at the joint."""
    return {
        (e["from"], e["to"]) if "from" in e else e["boundary"]: e["value"]
        for e in manifest["boundary_quantities"]
        if e["name"] == f"reaction_force_{axis}"
    }


def _stretch(k_n: float = K_N) -> float:
    """Elongation of the two bars and the joint under PULL, in m."""
    return PULL * (L_1 / E_1 + 1 / k_n + L_2 / E_2)


SERIES = {
    "plane_strain": {},
    "plane_strain_p2": {"degree": 2},
    "reversed": {"between": "right, left"},
    "plane_stress": {"physics": "solid_mechanics_plane_stress"},
    "axisymmetric": {"space": "2d_axisymmetric"},
    "3d": {"space": "3d", "boundaries": "start, end, low, high, sides"},
}


@pytest.mark.parametrize("sign", [1, -1], ids=["pulled", "pushed"])
@pytest.mark.parametrize("case", SERIES)
def test_bars_in_series(
    case: str, sign: int, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    given = SERIES[case]
    axis = 1 if case == "axisymmetric" else 0
    _blocks(shared_dir / "bars.msh", 0.25, dimension=3 if case == "3d" else 2, axis=axis)
    name = "z" if axis else "x"
    held = [f"{{type: prescribed_displacement, boundaries: start, displacement_{name}: 0 m}}"]
    if axis:  # the axis of revolution; nu = 0, so nothing else moves radially
        held.append("{type: prescribed_displacement, boundaries: low, displacement_r: 0 m}")
        area = math.pi
    else:
        held = ["{type: fixed, boundaries: start}"]
        area = 1.0

    def at(x: float) -> tuple[float, ...]:
        point = [0.4, 0.4, 0.4][: 3 if case == "3d" else 2]
        point[axis] = x
        return tuple(point)

    end = L_1 + L_2
    manifest, out = _solve(
        write_model,
        shared_dir,
        f"series_{case}_{sign}",
        "bars.msh",
        [
            *held,
            f"{{type: traction, boundaries: end, traction_{name}: {sign * PULL} Pa}}",
            _joint(),
        ],
        {"before": at(L_1 - 1e-6), "after": at(L_1 + 1e-6), "end": at(end - 1e-6)},
        **given,
    )
    moved = _displacements(probe_rows(out / "main_solid_probes.csv"), axis)
    before, after = sign * PULL * (L_1 - 1e-6) / E_1, sign * (_stretch() - PULL * L_2 / E_2)
    assert moved["before"] == pytest.approx(before, rel=1e-9)
    assert moved["after"] == pytest.approx(after + sign * PULL * 1e-6 / E_2, rel=1e-9)
    assert moved["end"] == pytest.approx(sign * (_stretch() - PULL * 1e-6 / E_2), rel=1e-9)
    forces = _forces(manifest, name)
    load = sign * PULL * area
    assert forces["end"] == pytest.approx(load, rel=1e-9)
    assert forces["start"] == pytest.approx(-load, rel=1e-9)
    assert forces[("left", "right")] == pytest.approx(load, rel=1e-9)  # b pulls a forward
    assert forces[("right", "left")] == pytest.approx(-load, rel=1e-9)
    [stress] = [f for f in manifest["fields"] if f["name"] == "von_mises_stress"]
    assert (stress["min"], stress["max"]) == pytest.approx((PULL, PULL), rel=1e-9)
    files = {Path(f).name for f in manifest["files"]}
    assert {"main_solid_left.xdmf", "main_solid_right.xdmf", "main_solid.pvd"} <= files


@pytest.mark.parametrize("degree", [1, 2])
def test_bars_in_series_turned_by_30_degrees(
    degree: int, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The same bars at 30 degrees: only k_n counts, though the jump has both components."""
    angle = math.pi / 6
    c, s = math.cos(angle), math.sin(angle)
    _blocks(shared_dir / "turned.msh", 0.25, angle=angle)
    x, y = L_1 + L_2 - 1e-6, 0.4
    pull = f"traction_x: {PULL * c!r} Pa, traction_y: {PULL * s!r} Pa"
    manifest, out = _solve(
        write_model,
        shared_dir,
        f"turned_p{degree}",
        "turned.msh",
        [
            "{type: fixed, boundaries: start}",
            f"{{type: traction, boundaries: end, {pull}}}",
            _joint(),
        ],
        {"end": (c * x - s * y, s * x + c * y)},
        degree=degree,
    )
    rows = probe_rows(out / "main_solid_probes.csv")
    u, v = (_displacements(rows, a)["end"] for a in (0, 1))
    assert c * u + s * v == pytest.approx(_stretch() - PULL * 1e-6 / E_2, rel=1e-9)
    assert c * v - s * u == pytest.approx(0.0, abs=1e-9 * _stretch())
    assert _forces(manifest, "y")[("left", "right")] == pytest.approx(PULL * s, rel=1e-9)


@pytest.mark.parametrize("physics", ["solid_mechanics", "solid_mechanics_plane_stress"])
def test_pure_shear(physics: str, write_model: Write, shared_dir: Path, probe_rows: Rows) -> None:
    """u_y = tau (x/G) with the jump tau/k_t: the shear stress is the same everywhere."""
    _blocks(shared_dir / "shear.msh", 0.25)
    tau, nu = PULL, 0.3
    manifest, out = _solve(
        write_model,
        shared_dir,
        f"shear_{physics}",
        "shear.msh",
        [
            "{type: fixed, boundaries: start}",
            f"{{type: traction, boundaries: end, traction_y: {tau} Pa}}",
            f"{{type: traction, boundaries: high, traction_x: {tau} Pa}}",
            f"{{type: traction, boundaries: low, traction_x: {-tau} Pa}}",
            _joint(),
        ],
        {"end": (L_1 + L_2 - 1e-6, 0.4)},
        nu=nu,
        physics=physics,
    )
    rows = probe_rows(out / "main_solid_probes.csv")
    g_1, g_2 = E_1 / (2 * (1 + nu)), E_2 / (2 * (1 + nu))
    expected = tau * (L_1 / g_1 + 1 / K_T + (L_2 - 1e-6) / g_2)
    assert _displacements(rows, 1)["end"] == pytest.approx(expected, rel=1e-9)
    assert _displacements(rows, 0)["end"] == pytest.approx(0.0, abs=1e-9 * expected)
    assert _forces(manifest, "y")[("left", "right")] == pytest.approx(tau, rel=1e-9)


def test_free_sliding_carries_no_shear(write_model: Write, shared_dir: Path) -> None:
    """k_t = 0: the right block, pushed up, leans on its own supports only."""
    _blocks(shared_dir / "slide.msh", 0.25)
    manifest, _ = _solve(
        write_model,
        shared_dir,
        "slide",
        "slide.msh",
        [
            "{type: fixed, boundaries: start}",
            "{type: prescribed_displacement, boundaries: end, displacement_x: -1 mm, "
            "displacement_y: 1 mm}",
            _joint(k_t=0.0),
        ],
        {"end": (1.2, 0.4)},
        nu=0.3,
    )
    along, across = _forces(manifest, "y"), _forces(manifest, "x")
    pushed = across[("right", "left")]
    assert pushed > 0  # the left block pushes the right one forward
    assert abs(along[("left", "right")]) < 1e-9 * pushed
    assert abs(along["end"]) < 1e-9 * pushed


def test_stiffness_that_varies_along_the_joint(write_model: Write, shared_dir: Path) -> None:
    """Nearly rigid blocks brought together by d: F = d * integral of k_n(y)."""
    _blocks(shared_dir / "varies.msh", 0.25)
    d, k = 1.0e-6, 1.0e6
    manifest, _ = _solve(
        write_model,
        shared_dir,
        "varies",
        "varies.msh",
        [
            "{type: fixed, boundaries: start}",
            f"{{type: prescribed_displacement, boundaries: end, displacement_x: {-d} m, "
            "displacement_y: 0 m}",
            _joint(k_n=f'{{expression: "{k}[N/m^3]*(1 + y/1[m])"}}'),
        ],
        {"end": (1.2, 0.4)},
    )
    assert _forces(manifest, "x")["start"] == pytest.approx(1.5 * k * d, rel=1e-4)


def test_a_solid_on_part_of_the_regions(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """A third block outside the physics (ADR 0025); the right one pulled by a body force f.

    The joint carries f L2 and opens by f L2 / k_n.
    """
    _blocks(shared_dir / "part.msh", 0.25, beyond=True)
    f = 4.0e7  # N/m^3
    manifest, out = _solve(
        write_model,
        shared_dir,
        "part",
        "part.msh",
        [
            "{type: fixed, boundaries: start}",
            f"{_joint()}\n    sources:\n"
            f"      - {{type: body_force, regions: right, force_density_x: {f} N/m^3}}",
        ],
        {"before": (L_1 - 1e-6, 0.4), "after": (L_1 + 1e-6, 0.4)},
        regions="left, right, beyond",
        second="right, beyond",
        boundaries="start, low, high",
        degree=2,  # the displacement is quadratic
    )
    load = f * L_2
    moved = _displacements(probe_rows(out / "main_solid_probes.csv"), 0)
    slopes = 1e-6 * load * (1 / E_1 + 1 / E_2)
    jump = moved["after"] - moved["before"] - slopes
    assert jump == pytest.approx(load / K_N, rel=1e-8)
    forces = _forces(manifest, "x")
    assert forces[("left", "right")] == pytest.approx(load, rel=1e-9)
    assert forces["start"] == pytest.approx(-load, rel=1e-9)


def _loaded(joint: str | None) -> list[str]:
    """A cantilever of the two blocks under a pressure and a load at its end."""
    return [
        "{type: fixed, boundaries: start}",
        "{type: pressure, boundaries: high, pressure: 3 MPa}",
        "{type: traction, boundaries: end, traction_x: 5 MPa, traction_y: 2 MPa}",
        *([] if joint is None else [joint]),
    ]


POINTS = {"near": (0.9, 0.7), "far": (1.1, 0.3), "end": (1.45, 0.5)}


@pytest.mark.parametrize("degree", [1, 2])
def test_reactions_balance_the_loads(degree: int, write_model: Write, shared_dir: Path) -> None:
    _blocks(shared_dir / "balance.msh", 0.2)
    manifest, _ = _solve(
        write_model,
        shared_dir,
        f"balance_p{degree}",
        "balance.msh",
        _loaded(_joint()),
        POINTS,
        degree=degree,
        nu=0.3,
    )
    for axis, end, high in (("x", 5e6, 0.0), ("y", 2e6, -3e6 * (L_1 + L_2))):
        forces = _forces(manifest, axis)
        outer = [v for k, v in forces.items() if isinstance(k, str)]
        assert sum(outer) == pytest.approx(0.0, abs=1e-8 * PULL)
        assert forces["start"] == pytest.approx(-end - high, rel=1e-8)
        through = forces[("left", "right")]
        on_right = 0.0 if axis == "x" else -3e6 * L_2
        assert through == pytest.approx(end + on_right, rel=1e-8)  # what the right block carries
        assert forces[("right", "left")] == pytest.approx(-through, rel=1e-12)


def test_a_stiff_joint_goes_to_perfect_contact(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The largest difference at the probes is proportional to 1/k."""
    _blocks(shared_dir / "stiff.msh", 0.2)

    def moved(name: str, joint: str | None) -> dict[str, float]:
        _, out = _solve(
            write_model, shared_dir, name, "stiff.msh", _loaded(joint), POINTS, degree=2, nu=0.3
        )
        rows = probe_rows(out / "main_solid_probes.csv")
        return {f"{a}{p}": v for a in (0, 1) for p, v in _displacements(rows, a).items()}

    perfect = moved("perfect", None)
    size = max(map(abs, perfect.values()))
    differences = []
    for exponent in (13, 14, 15, 16):
        found = moved(f"stiff_{exponent}", _joint(10.0**exponent, 10.0**exponent))
        differences.append(max(abs(found[p] - perfect[p]) for p in perfect) / size)
    print(f"stiff joint, relative differences for k = 1e13 to 1e16 N/m^3: {differences}")
    for first, second in itertools.pairwise(differences):
        assert first / second == pytest.approx(10.0, rel=0.1), differences
    assert differences[-1] < 1e-4


@pytest.mark.parametrize("varies", [False, True], ids=["constant", "k_of_t"])
@pytest.mark.parametrize("case", ["fixed", "adaptive", "after_a_step"])
def test_a_load_that_varies_in_time(
    case: str, varies: bool, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """Without inertia each instant is the bars in series under the load of that instant."""
    _blocks(shared_dir / "slow.msh", 0.25)
    span = "span: {end: 2 s, step: 0.5 s}"
    steps = {
        "fixed": f"{{type: transient, {span}}}",
        "adaptive": f"{{type: transient, {span}, adaptive: {{tolerance: 1e-3}}}}",
        "after_a_step": f"{{type: stationary}}, {{type: transient, {span}}}",
    }[case]
    stiffness = f'{{expression: "{K_N!r}[N/m^3]*(1 + 2*t/1[s])"}}' if varies else K_N
    manifest, out = _solve(
        write_model,
        shared_dir,
        "slow",
        "slow.msh",
        [
            "{type: fixed, boundaries: start}",
            f'{{type: traction, boundaries: end, traction_x: {{expression: "{PULL!r}[Pa]*'
            '(1 + t/1[s])^2"}}',
            _joint(k_n=stiffness),
        ],
        {"before": (L_1, 0.4), "end": (L_1 + L_2, 0.4)} | {"near": (L_1 + 1e-6, 0.4)},
        steps=steps,
        output=", boundary_series: true",
    )
    step = "_step2" if case == "after_a_step" else ""
    rows = probe_rows(out / f"main{step}_solid_probes.csv")
    times = sorted({float(r["time [s]"]) for r in rows})
    assert times == [0.0, 0.5, 1.0, 1.5, 2.0]
    for time in times:
        load = PULL * (1 + time) ** 2
        k_n = K_N * (1 + 2 * time) if varies else K_N
        moved = _displacements([r for r in rows if float(r["time [s]"]) == time], 0)
        end = load * (L_1 / E_1 + 1 / k_n + L_2 / E_2)
        assert moved["end"] == pytest.approx(end, rel=1e-9)
        after = load * (L_1 / E_1 + 1 / k_n + 1e-6 / E_2)
        assert moved["near"] == pytest.approx(after, rel=1e-9)
    [series] = [
        s
        for s in manifest["boundary_series"]
        if s["name"] == "reaction_force_x" and s.get("from") == "left"
    ]
    assert series["values"] == pytest.approx([PULL * (1 + t) ** 2 for t in times], rel=1e-9)
    assert _forces(manifest, "x")[("left", "right")] == pytest.approx(9 * PULL, rel=1e-9)
    [stress] = [f for f in manifest["fields"] if f["name"] == "von_mises_stress"][-1:]
    assert (stress["min"], stress["max"]) == pytest.approx((9 * PULL, 9 * PULL), rel=1e-8)


def test_a_free_part_is_an_error_in_a_transient_step(write_model: Write, shared_dir: Path) -> None:
    """The check of the supports counts a stiffness that varies in time, and one that is zero."""
    _blocks(shared_dir / "loose.msh", 0.25)
    span = "{type: transient, span: {end: 1 s, step: 1 s}}"
    text = MODEL.format(
        name="loose",
        space="2d",
        regions="left, right",
        boundaries="start, end, low, high",
        between="left, right",
        mesh="loose.msh",
        second="right",
        e1=E_1,
        e2=E_2,
        nu=0.0,
        physics="solid_mechanics",
        degree=1,
        conditions="      - {type: fixed, boundaries: start}\n      - "
        + _joint(k_n=f'{{expression: "{K_N!r}[N/m^3]*(1 + t/1[s])"}}', k_t=0.0),
        steps=span,
        output="",
        probes="  p: {point: [0.4 m, 0.4 m]}",
    )
    report = run(write_model("loose", text), shared_dir / "loose")
    assert not report.ok
    [problem] = [str(p) for p in report.problems]
    assert "region right can move without deforming (translation along y)" in problem


FADING = '{expression: "1e11[N/m^3]*max(0, 1 - t/1[s])"}'
"""A tangential stiffness that is gone at 1 s."""
GROWING = '{expression: "1e11[N/m^3]*t/1[s]"}'


@pytest.mark.parametrize(
    ("k_t", "end", "held", "found", "checks"),
    [
        (1e11, 1.5, False, None, 1),  # constant: once
        (FADING, 0.75, False, None, 4),  # before every instant, the first one too
        (FADING, 1.5, False, "at t = 1 s: region right can move without deforming", 5),
        (GROWING, 1.0, False, "at t = 0 s: region right can move without deforming", 1),
        (FADING, 1.5, True, None, 0),  # the supports are enough: nothing to look at
    ],
    ids=["constant", "until_it_fades", "fades", "grows", "held"],
)
def test_a_stiffness_that_vanishes_during_the_step(
    k_t: Any,
    end: float,
    held: bool,
    found: str | None,
    checks: int,
    write_model: Write,
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The supports are checked again at every instant where only springs k(t) stop a motion."""
    from omphys.infrastructure.fenicsx import supports

    counted = []
    original = supports._by_energy

    def by_energy(*given: Any) -> Any:
        counted.append(given)
        return original(*given)

    monkeypatch.setattr(supports, "_by_energy", by_energy)
    _blocks(shared_dir / "fades.msh", 0.25)
    conditions = ["{type: fixed, boundaries: start}", _joint(k_t=k_t)]
    if held:
        conditions.append("{type: prescribed_displacement, boundaries: end, displacement_y: 0 m}")
    text = MODEL.format(
        name="fades",
        space="2d",
        regions="left, right",
        boundaries="start, end, low, high",
        between="left, right",
        mesh="fades.msh",
        second="right",
        e1=E_1,
        e2=E_2,
        nu=0.0,
        physics="solid_mechanics",
        degree=1,
        conditions="\n".join(f"      - {c}" for c in conditions),
        steps=f"{{type: transient, span: {{end: {end} s, step: 0.25 s}}}}",
        output="",
        probes="  p: {point: [0.4 m, 0.4 m]}",
    )
    report = run(write_model("fades", text), shared_dir / "fades")
    problems = [str(p) for p in report.problems]
    assert len(counted) == checks
    if found is None:
        assert report.ok, problems
    else:
        [problem] = problems
        assert found in problem and "(translation along y)" in problem, problem


@pytest.mark.parametrize("degree", [1, 2])
def test_the_stress_jumps_across_the_joint(
    degree: int, write_model: Write, shared_dir: Path
) -> None:
    """Blocks side by side stretched along the joint: E_i times the strain in each one."""
    _blocks(shared_dir / "beside.msh", 0.25)
    manifest, _ = _solve(
        write_model,
        shared_dir,
        f"beside_p{degree}",
        "beside.msh",
        [
            "{type: prescribed_displacement, boundaries: low, displacement_x: 0 m, "
            "displacement_y: 0 m}",
            "{type: prescribed_displacement, boundaries: high, displacement_x: 0 m, "
            "displacement_y: 1 mm}",
            _joint(),
        ],
        {"end": (1.2, 0.4)},
        degree=degree,
    )
    found = {
        (q["name"], q["region"]): q["value"]
        for q in manifest["region_quantities"]
        if q["region"] is not None
    }
    for region, young in (("left", E_1), ("right", E_2)):
        for what in ("min", "max", "mean"):
            value = found[(f"von_mises_stress_{what}", region)]
            assert value == pytest.approx(young * 1e-3, rel=1e-8)


# ---------------------------------------------------------------------------- MMS

MU = (1.0, 3.0)  # Pa, on each side
NU = (0.25, 0.35)
JUMP_N, JUMP_T = 5.0, 2.0  # N/m^3


def _manufactured() -> tuple[list[tuple[float, float, float, float, float, float]], float]:
    """Coefficients of ``u = (P(x) sin(pi y), Q(x) cos(pi y))`` on each side of x = 1 m.

    Each side: ``P = p0 + p1 x + p2 x^2`` and ``Q = q0 + q1 x`` (x from the joint on the
    right), then lambda. On the left ``P = x^2``, ``Q = x``, so the traction at the joint is
    ``(S sin, C cos)``; the right side starts at the displacement that the springs ask for,
    ``u_b = u_a + (S sin / k_n, C cos / k_t)``, with the slope that keeps the traction.
    Returns the sides and S.
    """
    lam = [2 * m * n / (1 - 2 * n) for m, n in zip(MU, NU, strict=True)]
    s = 2 * (lam[0] + 2 * MU[0]) - math.pi * lam[0]
    c = MU[0] * (math.pi + 1)
    p0, q0 = 1 + s / JUMP_N, 1 + c / JUMP_T
    p1 = (s + math.pi * lam[1] * q0) / (lam[1] + 2 * MU[1])
    q1 = c / MU[1] - math.pi * p0
    return [(0.0, 0.0, 1.0, 0.0, 1.0, lam[0]), (p0, p1, 0.0, q0, q1, lam[1])], s


def _side(index: int) -> dict[str, str]:
    """Displacement and body force of a side, as expressions of the model file."""
    p0, p1, p2, q0, q1, lam = _manufactured()[0][index]
    mu, pi = MU[index], math.pi
    x = "(x/1[m])" if index == 0 else "(x/1[m] - 1)"
    p, q = f"({p0!r} + {p1!r}*{x} + {p2!r}*{x}^2)", f"({q0!r} + {q1!r}*{x})"
    dp = f"({p1!r} + {2 * p2!r}*{x})"
    stiff = lam + 2 * mu
    sine, cosine = "sin(pi*y/1[m])", "cos(pi*y/1[m])"
    fx = (
        f"-({stiff * 2 * p2!r} - {lam * pi * q1!r} - {mu * pi!r}*({pi!r}*{p} + {q1!r}))"
        f"*{sine}*1[N/m^3]"
    )
    fy = f"-({mu * pi!r}*{dp} + {pi!r}*({lam!r}*{dp} - {stiff * pi!r}*{q}))*{cosine}*1[N/m^3]"
    return {"x": f"{p}*{sine}*1[m]", "y": f"{q}*{cosine}*1[m]", "fx": fx, "fy": fy}


MMS = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [around_left, around_right]
  interfaces:
    joint: {{between: [{between}]}}
  source: {{mesh: {mesh}}}
materials:
  a: {{regions: left, properties: {{youngs_modulus: {e1} Pa, poissons_ratio: {nu1}}}}}
  b: {{regions: right, properties: {{youngs_modulus: {e2} Pa, poissons_ratio: {nu2}}}}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {joint}
{sides}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _squares(path: Path, size: float) -> None:
    """Unit squares on each side of x = 1 m; the outer edges of each are one boundary."""
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            tags = [occ.addRectangle(x, 0, 0, 1, 1) for x in (0.0, 1.0)]
            occ.fragment([(2, tags[0])], [(2, tags[1])])
            occ.synchronize()
            for tag, name in zip(tags, ("left", "right"), strict=True):
                gmsh.model.addPhysicalGroup(2, [tag], name=name)
            centres = {t: occ.getCenterOfMass(1, t)[0] for _, t in gmsh.model.getEntities(1)}
            for name, inside in (
                ("around_left", lambda c: c < 1 - 1e-9),
                ("around_right", lambda c: c > 1 + 1e-9),
            ):
                gmsh.model.addPhysicalGroup(
                    1, [t for t, c in centres.items() if inside(c)], name=name
                )
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    comm.barrier()


def _field(path: Path) -> tuple[Any, list[Any]]:
    """Run the backend on a model; return the displacement on the whole mesh and quantities."""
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
    out = path.parent / f"{path.stem}_out"
    out.mkdir(exist_ok=True)
    result = FenicsxSolverBackend()._solve_one(
        model, meshed, model.physics[0], model.studies[0].steps[0], out, "main_solid", states
    )
    return states["solid"], result[4]


def _error(field: Any, degree: int) -> float:
    """L2 error of the displacement, in m^2."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = field.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    parts = []
    for index, (p0, p1, p2, q0, q1, _) in enumerate(_manufactured()[0]):
        s = x[0] - index
        parts.append(
            (
                (p0 + p1 * s + p2 * s**2) * ufl.sin(ufl.pi * x[1]),
                (q0 + q1 * s) * ufl.cos(ufl.pi * x[1]),
            )
        )
    left = ufl.lt(x[0], 1.0)
    exact = ufl.as_vector([ufl.conditional(left, a, b) for a, b in zip(*parts, strict=True)])
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form(ufl.inner(field - exact, field - exact) * dx))
    return float(np.sqrt(mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize("between", ["left, right", "right, left"])
@pytest.mark.parametrize("degree", [1, 2])
def test_mms_with_a_jump_converges(
    degree: int, between: str, write_model: Write, shared_dir: Path
) -> None:
    sides = []
    for index, region in enumerate(("left", "right")):
        e = _side(index)
        sides += [
            f"      - {{type: prescribed_displacement, boundaries: around_{region}, "
            f'displacement_x: {{expression: "{e["x"]}"}}, '
            f'displacement_y: {{expression: "{e["y"]}"}}}}'
        ]
    sides.append("    sources:")
    for index, region in enumerate(("left", "right")):
        e = _side(index)
        sides += [
            f"      - {{type: body_force, regions: {region}, "
            f'force_density_x: {{expression: "{e["fx"]}"}}, '
            f'force_density_y: {{expression: "{e["fy"]}"}}}}'
        ]
    exact = 2 * _manufactured()[1] / math.pi  # integral of S sin(pi y): the pull on the left
    errors, forces = [], []
    for cells in (4, 8, 16, 32):
        name = f"mms_{between.split(',')[0]}_p{degree}_{cells}"
        _squares(shared_dir / f"{name}.msh", 1.0 / cells)
        text = MMS.format(
            name=name,
            mesh=f"{name}.msh",
            degree=degree,
            between=between,
            joint=_joint(JUMP_N, JUMP_T),
            sides="\n".join(sides),
            e1=2 * MU[0] * (1 + NU[0]),
            e2=2 * MU[1] * (1 + NU[1]),
            nu1=NU[0],
            nu2=NU[1],
        )
        field, quantities = _field(write_model(name, text))
        errors.append(_error(field, degree))
        [force] = [
            v
            for n, _, _, v, _, s in quantities
            if n == "reaction_force_x" and s == ("left", "right")
        ]
        forces.append(abs(force - exact))
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    print(f"MMS joint P{degree} {between}: L2 {errors}, rates {rates}, force errors {forces}")
    assert rates[-1] == pytest.approx(degree + 1, abs=0.2), (errors, rates)
    assert forces[-1] < 2e-3 * abs(exact), (forces, exact)
    assert math.log2(forces[-2] / forces[-1]) > 1.5 * degree, forces

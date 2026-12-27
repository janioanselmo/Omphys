"""Supports that leave a rigid motion free are an error, not an absurd displacement.

Without enough supports the stiffness is singular and the direct solver does not say so. Each
case checks the part, the motions named and that nothing else is refused:

- one body: free in the plane, about a pivot, with balanced loads, P2, mixed, plane stress,
  axisymmetric (axial translation only), 3D (six motions, and the hinge), quasi-static steps;
- two bodies apart, only one supported; two joined by springs, with and without a tangential
  stiffness, on a joint along an axis or turned by 30 degrees;
- parts that touch only at a point, or along an edge in 3D, which can turn there, and those
  that other supports, or a closed chain of parts, stop;
- periodic sides, which stop the rotation but not the translation, also of a part on a hinge;
- hyperelastic: a free translation is an error, a free rotation a note (the load may stop it);
- inertia and natural modes hold any motion, and very soft springs count as springs;
- a supported model assembles nothing for the check.

The rule that refuses the plainest cases at validation (``static_rules``) is switched off where
the check of the run is what is tested. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.model import SimulationModel
from omphys.infrastructure.fenicsx import supports
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
Box = tuple[tuple[float, ...], tuple[float, ...]]

ONE: tuple[Box, ...] = (((0, 0), (1, 1)),)
RING: tuple[Box, ...] = (((0.5, 0), (1, 1)),)
CUBE: tuple[Box, ...] = (((0, 0, 0), (1, 1, 1)),)
JOINED: tuple[Box, ...] = (((0, 0), (1, 1)), ((1, 0), (1, 1)))
JOINED_3D: tuple[Box, ...] = (((0, 0, 0), (1, 1, 1)), ((1, 0, 0), (1, 1, 1)))
CORNER: tuple[Box, ...] = (((0, 0), (1, 1)), ((1, 1), (1, 1)))
CORNER_3D: tuple[Box, ...] = (((0, 0, 0), (1, 1, 1)), ((1, 1, 1), (1, 1, 1)))
EDGE_3D: tuple[Box, ...] = (((0, 0, 0), (1, 1, 1)), ((1, 1, 0), (1, 1, 1)))
IN_LINE: tuple[Box, ...] = (*CORNER, ((2, 2), (1, 1)))
APART: tuple[Box, ...] = (((0, 0), (1, 1)), ((2, 0), (1, 1)))


def _mesh(path: Path, boxes: tuple[Box, ...], angle: float) -> list[str]:
    """Mesh the boxes as regions ``a``, ``b``, turned by ``angle``; return the boundaries.

    Their outer faces are named ``a_x0`` (at the start along x), ``a_x1``, ``a_y0``...
    """
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    names: list[str] = []
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            size = len(boxes[0][0])
            tags = [
                occ.addBox(*start, *sides) if size == 3 else occ.addRectangle(*start, 0, *sides)
                for start, sides in boxes
            ]
            if len(tags) > 1:
                occ.fragment([(size, tags[0])], [(size, t) for t in tags[1:]])
            occ.synchronize()
            for name, tag in zip("abc", tags, strict=False):
                gmsh.model.addPhysicalGroup(size, [tag], name=name)
            for _, tag in gmsh.model.getEntities(size - 1):
                owners, _ = gmsh.model.getAdjacencies(size - 1, tag)
                if len(owners) > 1:
                    continue  # the joint
                body = tags.index(owners[0])
                centre = occ.getCenterOfMass(size - 1, tag)
                for axis, (low, side) in enumerate(zip(*boxes[body], strict=True)):
                    for end in (0, 1):
                        if abs(centre[axis] - low - end * side) < 1e-9:
                            names.append(f"{'abc'[body]}_{'xyz'[axis]}{end}")
                            gmsh.model.addPhysicalGroup(size - 1, [tag], name=names[-1])
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.5)
            gmsh.model.mesh.generate(size)
            c, s = math.cos(angle), math.sin(angle)
            gmsh.model.mesh.affineTransform([c, -s, 0, 0, s, c, 0, 0, 0, 0, 1, 0])
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    return list(comm.bcast(names, root=0))


MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
{interfaces}  source: {{mesh: {name}.msh}}
materials:
  m:
    regions: [{regions}]
    properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3, density: 7800 kg/m^3}}
physics:
  solid:
    type: {physics}
    discretization: {{degree: {degree}}}
{settings}    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{step}]}}
{more}"""

PULL = "{type: traction, boundaries: a_x1, traction_x: 1 MPa}"
PUSH_BACK = "{type: traction, boundaries: a_x0, traction_x: -1 MPa}"
SHEAR_B = "{type: traction, boundaries: b_x1, traction_y: 1 MPa}"
LIFT = "{type: traction, boundaries: a_y1, traction_z: 1 MPa}"
CLAMPED = "{type: fixed, boundaries: a_x0}"
QUASI_STATIC = "{type: transient, span: {end: 1 s, step: 0.5 s}}"


def _held(boundary: str, axis: str) -> str:
    return f"{{type: prescribed_displacement, boundaries: {boundary}, displacement_{axis}: 0 m}}"


def _joint(tangential: str) -> str:
    return (
        "{type: elastic_interface, boundaries: joint, normal_stiffness: 1e12 N/m^3, "
        f"tangential_stiffness: {tangential} N/m^3}}"
    )


PIVOT = [_held("a_x0", "y"), _held("a_y0", "x")]  # about the corner (0, 0)


def _run(
    write: Write,
    folder: Path,
    boxes: tuple[Box, ...],
    conditions: list[str],
    *,
    name: str = "body",
    angle: float = 0.0,
    options: str = "",
    **given: Any,
) -> Any:
    """Solve a model of the boxes; return the report."""
    boundaries = _mesh(folder / f"{name}.msh", boxes, angle)
    joined = any("elastic_interface" in c for c in conditions)
    values = {
        "space": "3d" if len(boxes[0][0]) == 3 else "2d",
        "physics": "solid_mechanics",
        "degree": 1,
        "step": "{type: stationary}",
        "more": "",
        **given,
    }
    text = MODEL.format(
        name=name,
        regions=", ".join("abc"[: len(boxes)]),
        boundaries=", ".join(boundaries),
        interfaces="  interfaces: {joint: {between: [a, b]}}\n" if joined else "",
        settings=f"    {options}\n" if options else "",
        conditions="\n".join(f"      - {c}" for c in conditions),
        **values,
    )
    return run(write(name, text), folder / name)


@pytest.fixture
def run_check_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Switch the validation's rule off, so that the run's check sees the plainest cases."""
    monkeypatch.setattr(SimulationModel, "_stands_alone", lambda *_: False)


TOUCHES = "touching others only at a point or along an edge, can move without deforming"
PLANE = "region a can move without deforming (translation along x, translation along y, rotation"
FREE: dict[str, tuple[tuple[Box, ...], list[str], str, dict[str, Any]]] = {
    "plane": (ONE, [PULL], PLANE, {}),
    "balanced": (ONE, [PULL, PUSH_BACK], PLANE, {}),
    "p2": (ONE, [PULL], PLANE, {"degree": 2}),
    "plane_stress": (ONE, [PULL], PLANE, {"physics": "solid_mechanics_plane_stress"}),
    "quasi_static": (ONE, [PULL], PLANE, {"step": QUASI_STATIC}),
    "iterative": (
        ONE,
        [PULL],
        PLANE,
        {"step": "{type: stationary, solver: {linear_solver: iterative}}"},
    ),
    "roller": (
        ONE,
        [_held("a_x0", "x"), PULL],
        "region a can move without deforming (translation along y)",
        {},
    ),
    "pivot": (ONE, [*PIVOT, PULL], "(rotation about z)", {}),
    "mixed": (
        ONE,
        [*PIVOT, PULL],
        "(rotation about z)",
        {"degree": 2, "options": "options: {formulation: mixed}"},
    ),
    "axisymmetric": (RING, [LIFT], "(translation along z)", {"space": "2d_axisymmetric"}),
    "3d": (
        CUBE,
        [PULL],
        "(translation along x, translation along y, translation along z, rotation about x, "
        "rotation about y, rotation about z)",
        {},
    ),
    "hinge": (CUBE, [*PIVOT, _held("a_z0", "z"), PULL], "(rotation about z)", {}),
    "apart": (
        APART,
        [CLAMPED, SHEAR_B],
        "region b can move without deforming (translation along x, translation along y, rotation",
        {},
    ),
    "each_its_own": (
        APART,
        [_held("a_x0", "x"), *(_held(f"b_{s}", a) for s, a in (("x0", "y"), ("y0", "x"))), PULL],
        "region a can move without deforming (translation along y); region b can move without "
        "deforming (rotation about z)",
        {},
    ),
    "joint_slides": (
        JOINED,
        [CLAMPED, SHEAR_B, _joint("0")],
        "region b can move without deforming (translation along y)",
        {},
    ),
    "joint_slides_3d": (
        JOINED_3D,
        [CLAMPED, SHEAR_B, _joint("0")],
        "region b can move without deforming (translation along y, translation along z, "
        "rotation about x)",
        {},
    ),
    "turned_joint": (
        JOINED,
        [CLAMPED, SHEAR_B, _joint("0")],
        "region b can move without deforming (translation along (-0.5, 0.87))",
        {"angle": math.pi / 6},
    ),
    "joined_and_free": (
        JOINED,
        [SHEAR_B, _joint("1e11")],
        "regions a, b can move without deforming (translation along x, translation along y, "
        "rotation about z)",
        {},
    ),
    "corner": (CORNER, [CLAMPED, SHEAR_B], f"region b, {TOUCHES} (rotation about z):", {}),
    "corner_p2": (CORNER, [CLAMPED, SHEAR_B], f"b, {TOUCHES} (rotation about z):", {"degree": 2}),
    "corner_quasi_static": (
        CORNER,
        [CLAMPED, SHEAR_B],
        f"region b, {TOUCHES} (rotation about z):",
        {"step": QUASI_STATIC},
    ),
    "corner_3d": (
        CORNER_3D,
        [CLAMPED, SHEAR_B],
        f"region b, {TOUCHES} (rotation about x, rotation about y, rotation about z):",
        {},
    ),
    "edge_3d": (EDGE_3D, [CLAMPED, SHEAR_B], f"region b, {TOUCHES} (rotation about z):", {}),
    "chain": (  # the last part follows the middle one, and turns too
        IN_LINE,
        [CLAMPED, SHEAR_B],
        f"regions b, c, {TOUCHES} (translation along (0.71, -0.71), rotation about z):",
        {},
    ),
    "corner_of_free_parts": (
        CORNER,
        [_held("a_x0", "x"), SHEAR_B],
        f"regions a, b, {TOUCHES} (translation along y, rotation about z):",
        {},
    ),
    "hyperelastic": (
        ONE,
        [_held("a_x0", "x"), PULL],
        "(translation along y)",
        {"options": "options: {material_model: neo_hookean}"},
    ),
}


@pytest.mark.usefixtures("run_check_only")
@pytest.mark.parametrize("case", FREE)
def test_a_free_motion_is_an_error(case: str, write_model: Write, shared_dir: Path) -> None:
    boxes, conditions, found, given = FREE[case]
    report = _run(write_model, shared_dir, boxes, conditions, **given)
    assert not report.ok
    [problem] = [str(p) for p in report.problems]
    assert "physics solid: region" in problem and found in problem, problem
    assert "the displacement is undetermined and the matrix singular" in problem
    assert ("tangential_stiffness" in problem) is any("elastic" in c for c in conditions)


PERIODIC = (
    "constraints:\n  sides: {type: periodic, source: a_x0, target: a_x1, "
    "translation: [1 m, 0 m]}\n"
)


def test_periodic_sides_stop_the_rotation_only(write_model: Write, shared_dir: Path) -> None:
    pytest.importorskip("dolfinx_mpc")
    load = "{type: traction, boundaries: a_y1, traction_y: 1 MPa}"
    free = _run(write_model, shared_dir, ONE, [_held("a_y0", "y"), load], more=PERIODIC)
    [problem] = [str(p) for p in free.problems]
    assert "region a can move without deforming (translation along x)" in problem
    fixed = "{type: fixed, boundaries: a_y0}"
    held = _run(write_model, shared_dir, ONE, [fixed, load], name="held", more=PERIODIC)
    assert held.ok, [str(p) for p in held.problems]


PRESS_B = "{type: traction, boundaries: b_y1, traction_x: 1 MPa}"
HINGED = {  # part b touches a at (1, 1) only
    "alone": ([CLAMPED], None, f"region b, {TOUCHES} (rotation about z):"),
    "its own sides": ([CLAMPED], ("b_x0", "b_x1", "1 m, 0 m"), None),
    "the other part": (["{type: fixed, boundaries: a_y0}"], ("a_x0", "b_x1", "2 m, 1 m"), None),
    "both slide": (  # the sides stop the turn of b on a, and of both, but no translation
        [_held("a_y0", "y")],
        ("a_x0", "b_x1", "2 m, 1 m"),
        f"regions a, b, {TOUCHES} (translation along x):",
    ),
}


@pytest.mark.usefixtures("run_check_only")
@pytest.mark.parametrize("case", HINGED)
def test_periodic_sides_stop_a_hinge(case: str, write_model: Write, shared_dir: Path) -> None:
    pytest.importorskip("dolfinx_mpc")
    conditions, sides, found = HINGED[case]
    more = ""
    if sides is not None:
        source, target, vector = sides
        more = (
            f"constraints:\n  sides: {{type: periodic, source: {source}, target: {target}, "
            f"translation: [{vector}]}}\n"
        )
    report = _run(write_model, shared_dir, CORNER, [*conditions, PRESS_B], more=more)
    problems = [str(p) for p in report.problems]
    if found is None:
        assert report.ok, problems
        [moved] = [f for f in report.manifest["fields"] if f["name"] == "displacement"]
        assert moved["max"] < 1e-3
    else:
        [problem] = problems
        assert found in problem, problem


def test_a_large_rotation_is_a_note(write_model: Write, shared_dir: Path) -> None:
    """Hung by a pivot: the equilibrium exists, only the first iterations are singular."""
    hung = "{type: traction, boundaries: a_y1, traction_y: 1 MPa}"
    options = "options: {material_model: neo_hookean}"
    report = _run(write_model, shared_dir, ONE, [*PIVOT, hung], options=options)
    assert report.ok, [str(p) for p in report.problems]
    [note] = [n for n in report.manifest["engine"]["notes"] if "without deforming" in n]
    assert "(rotation about z) until the load has turned it" in note


HELD: dict[str, tuple[tuple[Box, ...], list[str], dict[str, Any]]] = {
    "rollers": (ONE, [_held("a_x0", "x"), _held("a_y0", "y"), PULL], {}),
    "joint": (JOINED, [CLAMPED, SHEAR_B, _joint("1e9")], {}),
    "turned_joint": (JOINED, [CLAMPED, SHEAR_B, _joint("1e9")], {"angle": math.pi / 6}),
    "one_side_each": (
        JOINED,
        [_held("a_x0", "x"), _held("b_y0", "y"), PULL.replace("a_x1", "a_y1"), _joint("1e11")],
        {},
    ),
    "corner": (CORNER, [CLAMPED, SHEAR_B, _held("b_y1", "x")], {}),
    "corner_held_apart": (  # each part by its own supports
        CORNER,
        [CLAMPED, SHEAR_B, "{type: fixed, boundaries: b_y1}"],
        {},
    ),
    "corner_3d": (CORNER_3D, [CLAMPED, SHEAR_B, _held("b_z1", "x"), _held("b_x1", "y")], {}),
    "edge_3d": (EDGE_3D, [CLAMPED, SHEAR_B, _held("b_y1", "x")], {"degree": 2}),
    "linkage": (IN_LINE, [CLAMPED, SHEAR_B, _held("c_x1", "x")], {}),  # none alone stops the turn
    "in_line": (  # the end holds the middle through its corner
        IN_LINE,
        [CLAMPED, SHEAR_B, "{type: fixed, boundaries: c_x1}"],
        {},
    ),
    "inertia": (
        ONE,
        [PULL],
        {
            "options": "dynamics: dynamic",
            "step": "{type: transient, span: {end: 2e-5 s, step: 1e-5 s}}",
        },
    ),
    "modes": (ONE, [PULL], {"step": "{type: eigenfrequency, modes: 4}"}),
}


@pytest.mark.parametrize("case", HELD)
def test_what_is_held_runs(case: str, write_model: Write, shared_dir: Path) -> None:
    boxes, conditions, given = HELD[case]
    report = _run(write_model, shared_dir, boxes, conditions, **given)
    assert report.ok, [str(p) for p in report.problems]
    assert not any("deforming" in n for n in report.manifest["engine"].get("notes", []))


@pytest.mark.parametrize("angle", [0.0, math.pi / 6])
def test_a_very_soft_joint_holds_with_a_note(
    angle: float, write_model: Write, shared_dir: Path
) -> None:
    """Eleven orders of magnitude below the solid (1 N/m^3) is still not a free motion."""
    conditions = [CLAMPED, SHEAR_B, _joint("1")]
    report = _run(write_model, shared_dir, JOINED, conditions, angle=angle)
    assert report.ok, [str(p) for p in report.problems]
    [note] = [n for n in report.manifest["engine"]["notes"] if "without deforming" in n]
    assert "region b can move" in note and "against almost no resistance" in note


def test_a_supported_model_integrates_nothing(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The prescribed values alone settle it: no form is compiled for the check."""

    def never(*_: Any) -> None:
        raise AssertionError("the energy of the motions was asked for")

    monkeypatch.setattr(supports, "_by_energy", never)
    report = _run(write_model, shared_dir, ONE, [CLAMPED, PULL])
    assert report.ok, [str(p) for p in report.problems]


def _triangles(path: Path, count: int) -> list[str]:
    """Mesh two or three of the corners of a triangle, which touch at the middles of its sides."""
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            geo = gmsh.model.geo
            at = {p: geo.addPoint(*p, 0) for p in ((0, 0), (1, 0), (2, 0), (1, 1), (0, 1), (0, 2))}
            corners = (
                ((0, 0), (1, 0), (0, 1)),
                ((1, 0), (2, 0), (1, 1)),
                ((0, 1), (1, 1), (0, 2)),
            )
            names = []
            for name, points in zip("abc", corners[:count], strict=False):
                lines = [
                    geo.addLine(
                        at[points[i]], at[points[(i + 1) % 3]], int(f"{len(names)}{i + 1}")
                    )
                    for i in range(3)
                ]
                names.append((name, geo.addPlaneSurface([geo.addCurveLoop(lines)]), lines))
            geo.synchronize()
            for name, surface, lines in names:
                gmsh.model.addPhysicalGroup(2, [surface], name=name)
                for i, line in enumerate(lines):
                    gmsh.model.addPhysicalGroup(1, [line], name=f"{name}_{i}")
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.3)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    comm.barrier()
    return [f"{name}_{i}" for name in "abc"[:count] for i in range(3)]


TRIANGLES = {
    "held": (3, ["{type: fixed, boundaries: a_0}"], None),
    "open": (2, ["{type: fixed, boundaries: a_0}"], f"region b, {TOUCHES} (rotation about z):"),
    "turning": (  # about the corner (0, 0), as one body
        3,
        [_held("a_0", "y"), _held("a_2", "x")],
        None,
    ),
    "sliding": (3, [_held("a_0", "y")], f"regions a, b, c, {TOUCHES} (translation along x):"),
}


@pytest.mark.usefixtures("run_check_only")
@pytest.mark.parametrize("case", TRIANGLES)
def test_a_closed_chain_of_parts_is_a_body(
    case: str, write_model: Write, shared_dir: Path
) -> None:
    """Three parts that touch two by two do not turn on each other: only together."""
    count, conditions, found = TRIANGLES[case]
    boundaries = _triangles(shared_dir / "ring.msh", count)
    load = "{type: traction, boundaries: b_1, traction_x: 1 MPa}"
    text = MODEL.format(
        name="ring",
        space="2d",
        regions=", ".join("abc"[:count]),
        boundaries=", ".join(boundaries),
        interfaces="",
        physics="solid_mechanics",
        degree=1,
        settings="",
        conditions="\n".join(f"      - {c}" for c in [*conditions, load]),
        step="{type: stationary}",
        more="",
    )
    report = run(write_model("ring", text), shared_dir / "ring")
    problems = [str(p) for p in report.problems]
    if found is None:
        assert report.ok, problems
        [moved] = [f for f in report.manifest["fields"] if f["name"] == "displacement"]
        assert moved["max"] < 1e-3
    else:
        [problem] = problems
        assert found in problem, problem


def test_too_many_hinges_are_a_note(
    write_model: Write, shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They are not looked for, and the run says so; the parts apart are still checked."""
    monkeypatch.setattr(supports, "HINGED_PARTS", 0)
    held = _run(write_model, shared_dir, CORNER, [CLAMPED, SHEAR_B, _held("b_y1", "x")])
    assert held.ok, [str(p) for p in held.problems]
    [note] = [n for n in held.manifest["engine"]["notes"] if "touch others only" in n]
    assert "the mesh has 2 parts" in note

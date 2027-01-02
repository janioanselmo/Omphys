"""Buckling and prestressed modes under a pressure that follows the surface (ADR 0081).

- The load stiffness is the derivative of the pressure's work: a central difference of the
  follower load of the hyperelastic form gives the same matrix (plane strain, axisymmetric and
  3D, straight and curved cells).
- Long thin pipe pressed from outside (Levy 1884; Timoshenko and Gere 7.3): ``3 E' I / R^3``, with
  an error that falls as ``(h / R)^2``; plane stress, the mixed form and a slice in 3D too.
- Without the option a buckling step gives ``3 E' I / R^3`` and says so; ``fixed`` gives 4.
- Prestressed modes take the same default. The square of the frequency of mode ``n`` of a thin
  ring falls in a straight line to zero at ``(n^2 - 1) E' I / R^3``, and at ``n^2 E' I / R^3``
  with ``fixed``, for n = 2 and 4.
- Without a choice a pressure that has no potential stops both steps.
- At the factor of the buckling step the first frequency with ``prestress: previous`` is zero.
- Thin sphere (Zoelly 1915): ``2 E (h / R)^2 / sqrt(3 (1 - nu^2))``.
- A pressure on a surface with a free edge, or one that varies, has no potential: refused.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
E = 210e3  # MPa
NU = 0.3
R = 100.0  # mm

RING = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [wall]
  boundaries: [cut_x, cut_y, outside]
  source:
    shapes:
      outer: {{primitive: disk, radius: {b} mm, center: [0 mm, 0 mm]}}
      inner: {{primitive: disk, radius: {a} mm, center: [0 mm, 0 mm]}}
      quarter: {{primitive: rectangle, size: [120 mm, 120 mm]}}
    regions: {{wall: {{intersection: [{{difference: [outer, inner]}}, quarter]}}}}
    boundaries: {{cut_x: quarter.xmin, cut_y: quarter.ymin, outside: outer.outer}}
mesh: {{max_size: {size} mm, geometric_order: 2}}
materials:
  steel:
    regions: wall
    properties: {{youngs_modulus: 210 GPa, poissons_ratio: {nu}, density: 7850 kg/m^3}}
physics:
  solid:
    type: {physics}
    options: {{{options}}}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: cut_x, displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: cut_y, displacement_y: 0 m}}
      - {{type: pressure, boundaries: outside, pressure: "{pressure}"}}
studies:
  main: {{steps: [{{type: stationary}}, {{{step}, modes: 1}}]}}
output: {{formats: []}}
"""
FOLLOWS = "pressure_direction: follows_surface"
PRESTRESSED = "type: eigenfrequency, prestress: previous"


def _ring(name: str, h: float = 4.0, **given: Any) -> str:
    data = {
        "physics": "solid_mechanics",
        "options": FOLLOWS,
        "nu": NU,
        "pressure": "1 MPa",
        "step": "type: buckling",
        "size": h / 2,
    } | given
    return RING.format(name=name, a=R - h / 2, b=R + h / 2, h=h, **data)


def _first(text: str, name: str, write_model: Write, folder: Path) -> float:
    report = run(write_model(name, text), folder / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    notes = report.manifest["engine"].get("notes", [])
    assert not any("keeps its direction" in note for note in notes), notes
    return float(report.result.modes[0].eigenvalue)


def test_a_thin_pipe_under_a_fluid(write_model: Write, shared_dir: Path) -> None:
    errors = []
    for h in (4.0, 2.0, 1.0):
        name = f"pipe_{h:g}"
        factor = _first(_ring(name, h), name, write_model, shared_dir)
        errors.append(factor * R**3 / (E / (1 - NU**2) * h**3 / 12) / 3 - 1)
    print(f"3 E' I / R^3: {errors}")
    assert errors[0] == pytest.approx(-1.95e-3, rel=0.05)  # NGSolve: 3.6851
    assert abs(errors[2]) < 2e-4
    assert all(math.log2(errors[i] / errors[i + 1]) == pytest.approx(2, abs=0.2) for i in (0, 1))


def _solved(text: str, name: str, write_model: Write, folder: Path) -> tuple[float, list[str]]:
    """First eigenvalue and the notes of the manifest on the pressure."""
    report = run(write_model(name, text), folder / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None and report.manifest is not None
    notes = [n for n in report.manifest["engine"].get("notes", []) if "the pressure" in n]
    return float(report.result.modes[0].eigenvalue), notes


def test_the_default_of_a_buckling_step(write_model: Write, shared_dir: Path) -> None:
    unit = E / (1 - NU**2) * 2.0**3 / 12 / R**3
    found = {}
    for name, options in (
        ("default", ""),
        ("follows", FOLLOWS),
        ("fixed", "pressure_direction: fixed"),
    ):
        found[name] = _solved(_ring(name, 2.0, options=options), name, write_model, shared_dir)
    print("factors in E' I / R^3:", {name: value / unit for name, (value, _) in found.items()})
    assert found["default"][0] == pytest.approx(3 * unit, rel=1e-3)
    assert found["default"][0] == pytest.approx(found["follows"][0], rel=1e-9)
    # On the outer radius and through the wall: 1 + h / R in all (as in test_solid_buckling.py).
    assert found["fixed"][0] * (1 + 2.0 / R) == pytest.approx(4 * unit, rel=2e-3)
    [note] = found["default"][1]
    assert "turns with the surface" in note and "Versions up to 1.6.3" in note
    assert not found["follows"][1]
    assert "keeps its direction" in found["fixed"][1][0]


def test_the_default_of_prestressed_modes(write_model: Write, shared_dir: Path) -> None:
    """They follow the surface too, and the run says what changed since 1.6.3."""
    found = {}
    for name, options in (
        ("default", ""),
        ("follows", FOLLOWS),
        ("fixed", "pressure_direction: fixed"),
    ):
        text = _ring(name, options=options, step=PRESTRESSED)
        found[name] = _solved(text, name, write_model, shared_dir)
    assert found["default"][0] == pytest.approx(found["follows"][0], rel=1e-9)
    assert found["default"][0] < found["fixed"][0] * (1 - 1e-3)
    [note] = found["default"][1]
    assert "in the natural frequencies" in note and "Versions up to 1.6.3" in note
    assert not found["follows"][1]
    assert "keeps its direction" in found["fixed"][1][0]


@pytest.mark.parametrize(
    ("options", "loads"), [("", (3, 15)), ("pressure_direction: fixed", (4, 16))]
)
def test_the_frequencies_of_a_ring_under_pressure(
    options: str, loads: tuple[int, int], write_model: Write, shared_dir: Path
) -> None:
    """Thin ring without stretching, modes 2 and 4 (the quarter has the even ones).

    ``omega^2 = E' I / (rho h R^4) n^2 (n^2 - 1)^2 / (n^2 + 1) (1 - p / p_n)``, with ``p_n`` of
    a fluid ``(n^2 - 1) E' I / R^3`` (Levy 1884) and of loads of fixed direction
    ``n^2 E' I / R^3``. The latter act on the outer radius and through the wall, ``1 + h / R`` in
    all, as in ``test_the_default_of_a_buckling_step``.
    """
    h = 1.0
    acting = 1 + h / R if options else 1.0
    unit = E / (1 - NU**2) * h**3 / 12 / R**3  # MPa
    scale = unit * 1e6 / (7850 * h * R * 1e-6)  # E' I / (rho h R^4), in 1/s^2
    free = [scale * n**2 * (n**2 - 1) ** 2 / (n**2 + 1) for n in (2, 4)]
    for part in (-1.0, 0.5, 2.0):  # of E' I / R^3; the first pulls
        text = _ring(
            "ring", h, options=options, step=PRESTRESSED, pressure=f"{part * unit!r} MPa"
        ).replace("modes: 1", "modes: 2")
        report = run(write_model("ring", text), shared_dir / "ring")
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        for mode, start, load in zip(report.result.modes, free, loads, strict=True):
            exact = start * (1 - acting * part / load)
            print(f"{options or 'default'} p {part:+g}: {mode.eigenvalue / exact - 1:+.2e}")
            assert mode.eigenvalue == pytest.approx(exact, rel=3e-3)


@pytest.mark.parametrize(
    ("physics", "options", "nu", "modulus"),
    [
        ("solid_mechanics_plane_stress", FOLLOWS, NU, E),
        ("solid_mechanics", f"{FOLLOWS}, formulation: mixed", NU, E / (1 - NU**2)),
        ("solid_mechanics", f"{FOLLOWS}, formulation: mixed", 0.5, E / 0.75),
    ],
    ids=["plane_stress", "mixed", "incompressible"],
)
def test_the_other_forms(
    physics: str, options: str, nu: float, modulus: float, write_model: Write, shared_dir: Path
) -> None:
    text = _ring("other", 2.0, physics=physics, options=options, nu=nu)
    factor = _first(text, "other", write_model, shared_dir)
    error = factor / (3 * modulus * 2.0**3 / 12 / R**3) - 1
    print(f"{physics} {options} {nu}: {error:+.2e}")
    assert abs(error) < 1e-3


def test_a_hyperelastic_pipe_agrees(write_model: Write, shared_dir: Path) -> None:
    """Its pressure always follows the surface: at the critical load both give the same."""
    linear = _first(_ring("linear"), "linear", write_model, shared_dir)
    text = _ring("large", options="material_model: neo_hookean", pressure=f"{linear!r} MPa")
    factor = _first(text, "large", write_model, shared_dir)
    print(f"neo_hookean at the linear load: factor {factor}")
    assert factor == pytest.approx(1, abs=5e-3)


SLICE = """\
schema_version: 1
name: slice
geometry:
  space: 3d
  regions: [wall]
  boundaries: [cut_x, cut_y, ends, outside]
  source:
    shapes:
      outer: {primitive: cylinder, radius: 105 mm, height: 10 mm}
      inner: {primitive: cylinder, radius: 95 mm, height: 10 mm}
      quarter: {primitive: box, size: [120 mm, 120 mm, 10 mm]}
    regions: {wall: {intersection: [{difference: [outer, inner]}, quarter]}}
    boundaries:
      cut_x: quarter.xmin
      cut_y: quarter.ymin
      ends: [quarter.zmin, quarter.zmax]
      outside: outer.outer
mesh: {max_size: 10 mm, geometric_order: 2}
materials:
  steel: {regions: wall, properties: {youngs_modulus: 210 GPa, poissons_ratio: 0.3}}
physics:
  solid:
    type: solid_mechanics
    options: {pressure_direction: follows_surface}
    discretization: {degree: 2}
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: cut_x, displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: cut_y, displacement_y: 0 m}
      - {type: prescribed_displacement, boundaries: ends, displacement_z: 0 m}
      - {type: pressure, boundaries: outside, pressure: 1 MPa}
studies:
  main: {steps: [{type: stationary}, {type: buckling, modes: 1}]}
output: {formats: []}
"""


def test_a_slice_in_3d_is_the_plane_ring(write_model: Write, shared_dir: Path) -> None:
    plane = _first(_ring("plane", 10.0, size=10), "plane", write_model, shared_dir)
    solid = _first(SLICE, "slice", write_model, shared_dir)
    print(f"slice {solid}, plane {plane}: {solid / plane - 1:+.2e}")
    assert solid == pytest.approx(plane, rel=5e-3)


def test_the_first_frequency_is_zero_at_the_factor(write_model: Write, shared_dir: Path) -> None:
    factor = _first(_ring("factor"), "factor", write_model, shared_dir)
    squares = {
        part: _first(
            _ring(f"w{part * 100:.0f}", step=PRESTRESSED, pressure=f"{part * factor!r} MPa"),
            f"w{part * 100:.0f}",
            write_model,
            shared_dir,
        )
        for part in (1e-6, 0.5, 1.0)
    }
    free = squares[1e-6]
    print(f"omega^2 / that without load: {squares[0.5] / free}, {squares[1.0] / free}")
    assert abs(squares[1.0] / free) < 1e-6
    assert squares[0.5] / free == pytest.approx(0.5, rel=1e-3)  # one shape: a straight line


SPHERE = """\
schema_version: 1
name: sphere
geometry:
  space: 2d_axisymmetric
  regions: [wall]
  boundaries: [cut, outside]
  source:
    shapes:
      outer: {{primitive: disk, radius: {b} mm, center: [0 mm, 0 mm]}}
      inner: {{primitive: disk, radius: {a} mm, center: [0 mm, 0 mm]}}
      quarter: {{primitive: rectangle, size: [120 mm, 120 mm]}}
    regions: {{wall: {{intersection: [{{difference: [outer, inner]}}, quarter]}}}}
    boundaries: {{cut: quarter.ymin, outside: outer.outer}}
mesh: {{max_size: {size} mm, geometric_order: 2}}
materials:
  steel: {{regions: wall, properties: {{youngs_modulus: 210 GPa, poissons_ratio: 0.3}}}}
physics:
  solid:
    type: solid_mechanics
    options: {{pressure_direction: {direction}}}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: cut, displacement_z: 0 m}}
      - {{type: pressure, boundaries: outside, pressure: 1 MPa}}
studies:
  main: {{steps: [{{type: stationary}}, {{type: buckling, modes: 1}}]}}
output: {{formats: []}}
"""


def test_a_thin_sphere(write_model: Write, shared_dir: Path) -> None:
    errors = []
    for h in (2.0, 1.0):
        text = SPHERE.format(a=R - h / 2, b=R + h / 2, size=h / 2, direction="follows_surface")
        factor = _first(text, "sphere", write_model, shared_dir)
        factor *= (1 + h / (2 * R)) ** 2  # the pressure is on the outer radius
        errors.append(factor / (2 * E * (h / R) ** 2 / math.sqrt(3 * (1 - NU**2))) - 1)
    print(f"sphere: {errors}")
    assert abs(errors[1]) < 5e-3
    assert abs(errors[1]) < 0.7 * abs(errors[0])


COLUMN = """\
schema_version: 1
name: column
geometry:
  space: 2d
  regions: [column]
  boundaries: [left, right, sides]
  source:
    primitive: rectangle
    size: [1 m, 20 mm]
    sides: {{left: xmin, right: xmax, sides: [ymin, ymax]}}
mesh: {{max_size: 20 mm}}
materials:
  steel:
    regions: column
    properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3, density: 7850 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    options: {{pressure_direction: {direction}}}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: fixed, boundaries: left}}
      - {{type: pressure, boundaries: {where}, pressure: {pressure}}}
studies:
  main: {{steps: [{{type: stationary}}, {{{step}, modes: 1}}]}}
output: {{formats: []}}
"""


@pytest.mark.parametrize("direction", ["automatic", "follows_surface"])
@pytest.mark.parametrize("step", ["type: buckling", PRESTRESSED], ids=["load", "modes"])
@pytest.mark.parametrize(
    ("where", "pressure"),
    [("right", "1 Pa"), ("[right, sides]", "{expression: '1[Pa]*(1 + x/1[m])'}")],
    ids=["free_edge", "varies"],
)
def test_a_pressure_without_a_potential_is_refused(
    where: str, pressure: str, step: str, direction: str, write_model: Write, shared_dir: Path
) -> None:
    path = write_model(
        "column",
        COLUMN.format(where=where, pressure=pressure, step=step, direction=direction),
    )
    report = run(path, shared_dir / "column")
    assert not report.ok
    text = " ".join(str(p) for p in report.problems)
    assert "its stiffness is not symmetric" in text, text
    assert "pressure_direction: fixed" in text


def test_a_column_pushed_with_a_pressure_and_no_choice(
    write_model: Write, shared_dir: Path
) -> None:
    """Solved up to 1.6.3: it stops and says how to have that back, which gives Euler's load."""
    given = {"where": "right", "pressure": "1 MPa", "step": "type: buckling"}
    text = COLUMN.format(direction="automatic", **given)
    report = run(write_model("column", text), shared_dir / "column")
    assert not report.ok
    said = " ".join(str(p) for p in report.problems)
    assert "pressure_direction: fixed" in said and "as versions up to 1.6.3 did" in said
    text = COLUMN.format(direction="fixed", **given)
    factor, _ = _solved(text, "euler", write_model, shared_dir)
    euler = math.pi**2 * 200e3 / (1 - NU**2) * 20.0**2 / 12 / (4 * 1000.0**2)  # MPa
    assert factor == pytest.approx(euler, rel=2e-3)


def test_a_pressure_all_around_up_to_the_support_is_solved(
    write_model: Write, shared_dir: Path
) -> None:
    """The same pressure on every free side: its edges are held, and nothing is refused."""
    text = COLUMN.format(
        where="[right, sides]", pressure="1 MPa", step="type: buckling", direction="automatic"
    )
    report = run(write_model("around", text), shared_dir / "around")
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize("case", ["plane", "axisymmetric", "slice"])
def test_the_load_stiffness_is_the_derivative_of_the_load(case: str, write_model: Write) -> None:
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import assemble_matrix, assemble_vector
    from petsc4py import PETSc

    from omphys.infrastructure.fenicsx import FenicsxContext
    from omphys.infrastructure.gmsh.mesher import GmshMesher
    from omphys_solid.infrastructure.fenicsx import SOLID_FENICSX

    text = {
        "plane": _ring("plane", 10.0, size=10),
        "axisymmetric": SPHERE.format(a=95, b=105, size=10, direction="follows_surface"),
        "slice": SLICE,
    }[case]
    path = write_model(case, text)
    report = validate(path)
    assert report.model is not None and report.document is not None
    model, setup = report.model, report.model.physics[0]
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    context = FenicsxContext(model, mesh, setup, model.studies[0].steps[1])
    space = SOLID_FENICSX.stationary(context, setup).space
    load = SOLID_FENICSX.load_stiffness(context, setup, space)
    assert load is not None
    matrix = assemble_matrix(context.form(load.form))
    matrix.assemble()

    state, move, v = fem.Function(space), fem.Function(space), ufl.TestFunction(space)
    size = len(state)
    move.interpolate(
        lambda x: np.vstack(
            [np.sin(9 * x[0] + 7 * x[1] + i) * (1 + 5 * x[2]) * x[0] for i in range(size)]
        )
    )
    F = SOLID_FENICSX.deformation_gradient(context, state)  # noqa: N806
    work = context.form(SOLID_FENICSX._follower(context, setup, F, v, 12))

    def force(amplitude: float) -> Any:
        state.x.array[:] = amplitude * move.x.array
        vector = assemble_vector(work)
        vector.ghostUpdate(PETSc.InsertMode.ADD, PETSc.ScatterMode.REVERSE)
        return vector

    difference = force(1e-3)
    difference.axpy(-1.0, force(-1e-3))
    difference.scale(1 / 2e-3)
    given, product = matrix.createVecs()
    given.setArray(move.x.array[: given.getLocalSize()])
    matrix.mult(given, product)
    size = product.norm()
    product.axpy(-1.0, difference)
    print(f"{case}: |K_p w - dF| / |K_p w| = {product.norm() / size:.1e}")
    assert product.norm() / size < 1e-5

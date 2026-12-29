"""Closed-form laminar flows through the formulation (verification plan of ADR 0033).

- Poiseuille flow in a channel (2D, and 3D between slip planes) and in a pipe
  (axisymmetric), driven by the inlet profile or by the pressure at two outlets. The
  parabola and the linear pressure are in the discrete space: velocity, pressure drop
  (12 mu U L / H^2 and 32 mu U L / D^2), wall force and flow rate at round-off; the
  forces on all the boundaries balance.
- Half a channel inclined by 30 degrees, on its symmetry plane: the same flow, through
  Nitsche's method, also exact.
- Fluid at rest under gravity in a closed box: hydrostatic pressure, by its mean or by
  ``pressure_point``.
- Kovasznay flow (Kovasznay 1948, https://doi.org/10.1017/S0305004100023999) at Re = 40,
  velocity given on every side: rates 3 (velocity) and 2 (pressure, zero mean).
- What the formulation refuses.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

RHO, MU = 1000.0, 1e-3  # water: kg/m^3, Pa s
MEAN, LENGTH, HEIGHT = 0.01, 0.04, 0.01  # m/s, m, m

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [fluid]
  boundaries: [{boundaries}]
  source: {source}
mesh: {{max_size: {max_size} m}}
materials:
  water: {{regions: fluid, properties: {{density: 1000 kg/m^3, dynamic_viscosity: 1 mPa*s}}}}
physics:
  flow:
    type: laminar_flow
    discretization: {{degree: {degree}}}
    options: {{inertia: "{inertia}"}}
    boundary_conditions:
{conditions}
{extra}
studies:
  main: {{steps: [{step}]}}
"""


def _model(
    name: str,
    conditions: list[str],
    boundaries: str = "inlet, outlet, walls",
    source: str = (
        "{primitive: rectangle, size: [4 cm, 1 cm], "
        "sides: {inlet: xmin, outlet: xmax, walls: [ymin, ymax]}}"
    ),
    *,
    space: str = "2d",
    max_size: float = 0.0025,
    inertia: str = "true",
    degree: int = 2,
    extra: str = "",
    step: str = "{type: stationary}",
) -> str:
    return MODEL.format(
        name=name,
        space=space,
        boundaries=boundaries,
        source=source,
        max_size=max_size,
        inertia=inertia,
        degree=degree,
        extra=extra,
        step=step,
        conditions="\n".join(f"      - {c}" for c in conditions),
    )


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], float], dict[str, tuple[float, float]]]:
    """Run a model; return boundary quantities by (name, boundary) and field ranges by name."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    quantities = {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}
    fields = {f.name: (f.minimum, f.maximum) for f in report.result.fields}
    print(path.stem, fields, quantities)
    return quantities, fields


def _forces_balance(q: dict[tuple[str, str], float], axis: str, scale: float) -> None:
    """Check that the forces on all the boundaries add up to zero."""
    total = sum(v for (name, _), v in q.items() if name == f"force_{axis}")
    assert abs(total) < 1e-8 * scale


PARABOLA = '{expression: "0.06[m/s]*(y/0.01[m])*(1 - y/0.01[m])"}'
WALLS = "{type: wall, boundaries: walls}"
OUTLET = "{type: outlet, boundaries: outlet}"
DROP = 12 * MU * MEAN * LENGTH / HEIGHT**2  # Pa


@pytest.mark.parametrize("inertia", ["true", "false"])
@pytest.mark.parametrize("drive", ["inlet", "pressure"])
def test_channel_is_exact(
    drive: str, inertia: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    level = 5.0  # Pa, at the outlet
    first = (
        f"{{type: inlet_velocity, boundaries: inlet, normal_velocity: {PARABOLA}}}"
        if drive == "inlet"
        else f"{{type: outlet, boundaries: inlet, pressure: {level + DROP} Pa}}"
    )
    outlet = f"{{type: outlet, boundaries: outlet, pressure: {level} Pa}}"
    name = f"channel_{drive}_{inertia}"
    path = write_model(name, _model(name, [first, outlet, WALLS], inertia=inertia))
    q, fields = _run(path, shared_dir / name)
    assert fields["velocity"][1] == pytest.approx(1.5 * MEAN, rel=1e-8)
    assert fields["pressure"] == pytest.approx((level, level + DROP), rel=1e-8)
    rate = MEAN * HEIGHT
    assert q[("volumetric_flow", "outlet")] == pytest.approx(rate, rel=1e-8)
    assert q[("volumetric_flow", "inlet")] == pytest.approx(-rate, rel=1e-8)
    assert abs(q[("volumetric_flow", "walls")]) < 1e-12 * rate
    _forces_balance(q, "x", level * HEIGHT)
    # Also next to the inlet_velocity, whose corners gather its own pressure force.
    assert q[("force_x", "walls")] == pytest.approx(DROP * HEIGHT, rel=1e-7)
    assert q[("force_x", "inlet")] == pytest.approx(-(level + DROP) * HEIGHT, rel=1e-8)


def test_channel_between_slip_planes_3d(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    source = (
        "{primitive: box, size: [2 cm, 1 cm, 5 mm], "
        "sides: {inlet: xmin, outlet: xmax, walls: [ymin, ymax], front: zmin, back: zmax}}"
    )
    conditions = [
        f"{{type: inlet_velocity, boundaries: inlet, velocity_x: {PARABOLA}}}",
        OUTLET,
        WALLS,
        "{type: slip, boundaries: front}",
        "{type: symmetry, boundaries: back}",
    ]
    text = _model(
        "channel3d",
        conditions,
        "inlet, outlet, walls, front, back",
        source,
        space="3d",
        max_size=0.004,
    )
    q, fields = _run(write_model("channel3d", text), shared_dir / "channel3d")
    assert fields["pressure"][1] == pytest.approx(DROP / 2, rel=1e-8)
    assert q[("volumetric_flow", "outlet")] == pytest.approx(MEAN * HEIGHT * 0.005, rel=1e-8)
    _forces_balance(q, "x", DROP / 2 * HEIGHT * 0.005)
    assert q[("force_x", "walls")] == pytest.approx(DROP / 2 * HEIGHT * 0.005, rel=1e-7)


def test_pipe_is_exact(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    radius = 0.005
    source = (
        "{primitive: rectangle, size: [5 mm, 4 cm], "
        "sides: {inlet: ymin, outlet: ymax, walls: xmax}}"
    )
    drop = 8 * MU * MEAN * LENGTH / radius**2
    text = _model(
        "pipe",
        [
            f"{{type: outlet, boundaries: inlet, pressure: {drop!r} Pa}}",
            OUTLET,
            WALLS,
        ],
        source=source,
        space="2d_axisymmetric",
    )
    q, fields = _run(write_model("pipe", text), shared_dir / "pipe")
    area = math.pi * radius**2
    assert fields["velocity"][1] == pytest.approx(2 * MEAN, rel=1e-8)
    assert fields["pressure"][1] == pytest.approx(drop, rel=1e-8)
    assert q[("volumetric_flow", "outlet")] == pytest.approx(MEAN * area, rel=1e-8)
    assert q[("force_z", "walls")] == pytest.approx(drop * area, rel=1e-8)


def _inclined_half_channel(path: Path, angle: float, size: float) -> None:
    """Write the lower half of the channel, turned by ``angle`` about the origin."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        plate = occ.addRectangle(0, 0, 0, LENGTH, HEIGHT / 2)
        occ.synchronize()
        sides = {}
        for _, tag in gmsh.model.getBoundary([(2, plate)], oriented=False):
            x, y, _ = occ.getCenterOfMass(1, tag)
            name = "walls" if y < 1e-9 else "middle" if y > HEIGHT / 2 - 1e-9 else None
            sides[name or ("inlet" if x < 1e-9 else "outlet")] = tag
        occ.rotate([(2, plate)], 0, 0, 0, 0, 0, 1, angle)
        occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [plate], name="fluid")
        for name, tag in sides.items():
            gmsh.model.addPhysicalGroup(1, [tag], name=name)
        gmsh.option.setNumber("Mesh.MeshSizeMax", size)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_inclined_symmetry_plane(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    angle = math.pi / 6
    if MPI.COMM_WORLD.rank == 0:
        _inclined_half_channel(shared_dir / "half.msh", angle, 0.002)
    MPI.COMM_WORLD.barrier()
    c, s = math.cos(angle), math.sin(angle)
    across = f"((-x*{s!r} + y*{c!r})/0.01[m])"
    conditions = [
        "{type: inlet_velocity, boundaries: inlet, normal_velocity: "
        f'{{expression: "0.06[m/s]*{across}*(1 - {across})"}}}}',
        OUTLET,
        WALLS,
        "{type: symmetry, boundaries: middle}",
    ]
    text = _model("half", conditions, "inlet, outlet, walls, middle", "{mesh: half.msh}")
    q, fields = _run(write_model("half", text), shared_dir / "half")
    assert fields["pressure"][1] == pytest.approx(DROP, rel=1e-7)
    assert q[("volumetric_flow", "outlet")] == pytest.approx(MEAN * HEIGHT / 2, rel=1e-8)
    assert abs(q[("volumetric_flow", "middle")]) < 1e-9 * MEAN * HEIGHT
    for axis in "xy":
        _forces_balance(q, axis, DROP * HEIGHT / 2)
    along = q[("force_x", "walls")] * c + q[("force_y", "walls")] * s
    assert along == pytest.approx(DROP * HEIGHT / 2, rel=1e-6)


BOX = "{primitive: rectangle, size: [1 cm, 1 cm], sides: {walls: [xmin, xmax, ymin, ymax]}}"
GRAVITY = "    sources:\n      - {type: gravity, regions: fluid, acceleration_y: -10 m/s^2}"


@pytest.mark.parametrize("point", [False, True])
def test_fluid_at_rest(
    point: bool, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = f"rest_{point}"
    conditions = [WALLS]
    if point:
        conditions.append(
            "{type: pressure_point, boundaries: walls, point_x: 5 mm, point_y: 1 cm, "
            "pressure: 7 Pa}"
        )
    text = _model(name, conditions, "walls", BOX, extra=GRAVITY)
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    fields = {f.name: (f.minimum, f.maximum) for f in report.result.fields}
    head = RHO * 10 * 0.01  # Pa
    expected = (7, 7 + head) if point else (-head / 2, head / 2)
    assert fields["pressure"] == pytest.approx(expected, rel=1e-9)
    assert max(map(abs, fields["velocity"])) < 1e-12
    assert any("zero mean" in note for note in report.result.info.get("notes", [])) is not point


def _kovasznay(path: Path) -> tuple[float, float]:
    """L2 errors of the velocity (relative) and of the pressure (Pa) of Kovasznay's flow."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.domain.study import Stationary
    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.context import FenicsxContext
    from omphys.infrastructure.fenicsx.fields import solve_forms
    from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
    from omphys.interfaces.api import validate
    from omphys_flow.infrastructure.fenicsx import FLOW_FENICSX

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup, step = model.physics[0], model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    forms = FLOW_FENICSX.fields(context, setup)
    assert forms.constant == 1
    (u, p), _, counts = solve_forms(
        context, forms, step.solver, petsc_options(step.solver), f"kovasznay_{path.stem}_"
    )
    x = ufl.SpatialCoordinate(context.mesh)
    along, across = x[0] - 0.5, x[1] - 0.5
    e = ufl.exp(LAMBDA * along)
    exact = ufl.as_vector(
        [
            1 - e * ufl.cos(2 * ufl.pi * across),
            LAMBDA / (2 * ufl.pi) * e * ufl.sin(2 * ufl.pi * across),
        ]
    )
    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 10})

    def integral(f: object) -> float:
        local = fem.assemble_scalar(fem.form(f * dx))
        return float(context.mesh.comm.allreduce(local, op=MPI.SUM))

    one = fem.Constant(context.mesh, 1.0)
    pressure = -RHO * ufl.exp(2 * LAMBDA * along) / 2
    pressure -= integral(pressure) / integral(one)
    print(f"Kovasznay {path.stem}: Newton iterations {counts.iterations}")
    return (
        float(np.sqrt(integral((u - exact) ** 2) / integral(exact**2))),
        float(np.sqrt(integral((p - pressure) ** 2) / integral(pressure**2))),
    )


LAMBDA = 20 - math.sqrt(400 + 4 * math.pi**2)  # 1/m, Re = 40


def test_kovasznay(write_model: Callable[[str, str], Path]) -> None:
    source = "{primitive: rectangle, size: [1.5 m, 2 m], sides: {inlet: [xmin, xmax, ymin, ymax]}}"
    e = f"exp({LAMBDA!r}*(x/1[m] - 0.5))"
    turn = "2*pi*(y/1[m] - 0.5)"
    given = (
        "{type: inlet_velocity, boundaries: inlet, "
        f'velocity_x: {{expression: "1[m/s]*(1 - {e}*cos({turn}))"}}, '
        f'velocity_y: {{expression: "{LAMBDA / (2 * math.pi)!r}[m/s]*{e}*sin({turn})"}}}}'
    )
    errors = []
    for n in (8, 16):
        text = _model(f"k{n}", [given], "inlet", source, max_size=1 / n)
        text = text.replace("dynamic_viscosity: 1 mPa*s", "dynamic_viscosity: 25 Pa*s")
        errors.append(_kovasznay(write_model(f"k{n}", text)))
    rates = [math.log2(a / b) for a, b in zip(*errors, strict=True)]
    print(f"Kovasznay: errors {errors}, rates {rates}")
    assert rates[0] == pytest.approx(3, abs=0.3)
    assert rates[1] >= 1.8
    assert errors[-1][0] < 1e-3


INLET = "{type: inlet_velocity, boundaries: inlet, normal_velocity: 1 cm/s}"
REFUSED = {
    "net_flow": ({"conditions": [INLET, WALLS, "{type: wall, boundaries: outlet}"]}, "net flow"),
    "point": (
        {
            "conditions": [
                INLET,
                WALLS,
                OUTLET,
                "{type: pressure_point, boundaries: outlet, point_x: 1 cm, point_y: 5 mm}",
            ]
        },
        "already fixes it",
    ),
    "bent": (
        {
            "conditions": ["{type: inlet_velocity, boundaries: walls, normal_velocity: 1 cm/s}"],
        },
        "flat boundary",
    ),
    "fieldsplit": (
        {
            "conditions": [INLET, WALLS, OUTLET],
            "step": "{type: stationary, solver: {linear_solver: fieldsplit}}",
        },
        "linear_solver",
    ),
    "crank_nicolson": (
        {
            "conditions": [INLET, WALLS, OUTLET],
            "extra": "    initial: {velocity: 0 m/s}",
            "step": "{type: transient, scheme: crank_nicolson, span: {end: 1 s, step: 0.5 s}}",
        },
        "choose backward_euler or bdf2",
    ),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_refused(case: str, write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    options, message = REFUSED[case]
    report = run(write_model(case, _model(case, **options)), shared_dir / case)  # type: ignore[arg-type]
    assert not report.ok
    text = " ".join(str(p) for p in report.problems)
    print(case, text)
    assert message in text


def test_probes_and_region_integrals_read_both_fields(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    text = _model(
        "probed",
        [
            f"{{type: inlet_velocity, boundaries: inlet, normal_velocity: {PARABOLA}}}",
            OUTLET,
            WALLS,
        ],
        extra=(
            "probes:\n  middle: {point: [2 cm, 5 mm]}\n"
            "output:\n  region_integrals:\n"
            "    mean_pressure: {expression: pressure, operation: mean, regions: fluid}"
        ),
        step="{type: stationary}, {type: stationary}",
    )
    report = run(write_model("probed", text), shared_dir / "probed")
    assert report.ok and report.result is not None, report.problems
    found = {p.field: p for p in report.result.probes}
    assert {"velocity", "pressure"} <= set(found)
    [row] = probe_rows(shared_dir / "probed" / Path(found["pressure"].file).name)
    print(row)
    means = [r for r in report.result.region_quantities if r.region is None]
    assert [m.value for m in means] == pytest.approx([DROP / 2] * 2, rel=1e-8)  # once per step
    value = next(float(v) for k, v in row.items() if k.startswith("pressure"))
    assert value == pytest.approx(DROP / 2, rel=1e-8)


@pytest.mark.parametrize(("order", "tolerance"), [(1, 0.15), (2, 1e-3)])
def test_slip_on_a_curved_boundary(
    order: int, tolerance: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """A ring turned by its outer wall, on a frictionless core, turns as a rigid body.

    With straight cells the corners of the core hold the fluid back: the error at the
    inner probe is 12 % on this mesh and falls to 7 % and 4 % on halving it twice.
    """
    source = (
        "{primitive: annulus, inner_radius: 1 cm, outer_radius: 2 cm, center: [0 m, 0 m], "
        "sides: {core: inner, rim: outer}}"
    )
    spin = 0.1  # 1/s
    rim = (
        "{type: wall, boundaries: rim, "
        f'wall_velocity_x: {{expression: "-{spin}[1/s]*y"}}, '
        f'wall_velocity_y: {{expression: "{spin}[1/s]*x"}}}}'
    )
    name = f"ring{order}"
    text = _model(
        name,
        [rim, "{type: slip, boundaries: core}"],
        "core, rim",
        source,
        extra="probes:\n  inside: {point: [1.2 cm, 0 cm]}\n  outside: {point: [1.8 cm, 0 cm]}",
    )
    text = text.replace("max_size: 0.0025 m", f"max_size: 0.0025 m, geometric_order: {order}")
    # On curved cells the estimated degree is high, and the forms slow to compile.
    text = text.replace("{degree: 2}", "{degree: 2, quadrature_degree: 8}")
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok and report.result is not None, report.problems
    found = {(p.field, p.probe): p for p in report.result.probes}
    speed = {k: found["velocity", k].components[1][1] for k in ("inside", "outside")}
    rise = found["pressure", "outside"].minimum - found["pressure", "inside"].minimum
    exact = RHO * spin**2 * (0.018**2 - 0.012**2) / 2
    errors = (speed["inside"] / (spin * 0.012) - 1, speed["outside"] / (spin * 0.018) - 1)
    print(f"ring, cells of order {order}: speed {errors}, pressure {rise / exact - 1}")
    assert max(map(abs, errors)) < tolerance
    notes = " ".join(report.result.info.get("notes", []))
    assert ("geometric_order: 2" in notes) == (order == 1)
    assert rise == pytest.approx(exact, rel=2 * tolerance)


def test_an_eigenvalue_step_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _model("modes", [WALLS, OUTLET], step="{type: eigenvalue, modes: 1}")
    report = run(write_model("modes", text), shared_dir / "modes")
    assert not report.ok
    messages = " ".join(str(p) for p in report.problems)
    assert "several fields (velocity, pressure) is not solved in an eigenvalue step" in messages

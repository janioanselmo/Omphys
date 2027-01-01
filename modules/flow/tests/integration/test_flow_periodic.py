"""Laminar flow with periodic sides (ADR 0052), eliminated by the core.

- **Poiseuille flow** driven by a body force, in a plane channel, between slip planes in 3D and in
  a pipe: exact, with the force on the walls.
- **Couette flow**, whose moving wall ends on the periodic sides, and a sector between two
  cylinders (a rotational constraint).
- **A moving strip of the floor** that ends on a side: the forces balance to round-off.
- **Manufactured solution** periodic in x: rates of the velocity and of the pressure.
- **Taylor-Green vortex carried by a uniform stream**, periodic in both directions, so its corners
  follow one node: orders in time, and adaptive steps.
- **Square array of cylinders**: permeability against the series of Sangani and Acrivos and that of
  Drummond and Tahir, as listed in Table 1 of K. Yazdchi, S. Srivastava and S. Luding, Int. J.
  Multiphase Flow 37 (2011), https://www2.msm.ctw.utwente.nl/sluding/PAPERS/Yazdchi_IJMF_v23.pdf,
  with the cylinder in the middle of the cell and in its corners, which is the same array.
- **Pressure level** where the constraint ties two parts of the fluid, and where it does not.
- A later step that reads the velocity.
- What is refused: a net flow, a fluid that may drift, sides meshed apart.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.study import AdaptiveStepping, TimeScheme, Transient
from omphys.infrastructure.fenicsx.backend import _set_start, petsc_options
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.fenicsx.fields import solve_forms
from omphys.infrastructure.fenicsx.fields_transient import SCHEMES, FieldStepper, march
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import RunReport, run, validate
from omphys_flow.infrastructure.fenicsx import FLOW_FENICSX

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

Write = Callable[[str, str], Path]
Rows = list[dict[str, str]]

RHO, MU = 2.0, 0.5  # kg/m^3, Pa s
PUSH = 3.0  # N/m^3

MODEL = """\
schema_version: 1
name: periodic
geometry:
  space: {space}
  regions: {regions}
  boundaries: {boundaries}
{interfaces}  source: {source}
mesh: {{max_size: {size} m, geometric_order: {order}}}
constraints:
{constraints}
materials:
  m:
    regions: {regions}
    properties: {{density: {rho} kg/m^3, dynamic_viscosity: {mu} Pa*s}}
physics:
  flow:
    type: laminar_flow
{fluid}    discretization: {{degree: {degree}}}
    options: {{inertia: "{inertia}"}}
    sources: [{sources}]
    boundary_conditions: [{conditions}]
    initial: {{{initial}}}
{probes}studies:
  main: {{steps: [{{{step}}}]}}
output: {{boundary_series: {series}}}
"""
CHANNEL = (
    "{primitive: rectangle, size: [2 m, 1 m], "
    "sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}}"
)
SIDES = "[left, right, bottom, top]"
ALONG = "  cell_x: {type: periodic, source: left, target: right, translation: [2 m, 0 m]}"
WALLS = "{type: wall, boundaries: [bottom, top]}"
FORCE = f"{{type: body_force, regions: fluid, force_density_x: {PUSH} N/m^3}}"


def _model(**changes: Any) -> str:
    """Return the plane channel, or what ``changes`` make of it."""
    values = {
        "space": "2d",
        "regions": "[fluid]",
        "boundaries": SIDES,
        "interfaces": "",
        "source": CHANNEL,
        "size": 0.25,
        "order": 1,
        "constraints": ALONG,
        "rho": RHO,
        "mu": MU,
        "fluid": "",
        "degree": 2,
        "inertia": "true",
        "sources": FORCE,
        "conditions": WALLS,
        "initial": "",
        "probes": "",
        "step": "type: stationary",
        "series": "false",
    }
    return MODEL.format(**{**values, **changes})


def _solve(path: Path) -> tuple[dict[tuple[str, str], float], dict[str, Any], RunReport]:
    """Run a model; return boundary quantities by (name, boundary), field ranges, the report."""
    report = run(path, path.with_suffix(""))
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    quantities = {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}
    fields = {f.name: (f.minimum, f.maximum) for f in report.result.fields}
    print(path.stem, fields, quantities, report.result.info.get("notes"))
    return quantities, fields, report


def _notes(report: RunReport) -> str:
    assert report.result is not None
    return " ".join(report.result.info.get("notes", []))


@pytest.mark.parametrize("case", ["plane", "stokes", "point", "3d", "pipe"])
def test_poiseuille_is_exact(case: str, write_model: Write) -> None:
    changes: dict[str, Any] = {}
    axis, area, walls = "x", 2.0, ("bottom", "top")
    rate, fastest = PUSH / (12 * MU), PUSH / (8 * MU)
    if case == "stokes":
        changes["inertia"] = "false"
    if case == "point":
        point = (
            "{type: pressure_point, boundaries: top, point_x: 2 m, point_y: 0 m, pressure: 7 Pa}"
        )
        changes["conditions"] = f"{WALLS}, {point}"
    if case == "3d":
        area = 2.0 * 0.5
        rate *= 0.5
        changes |= {
            "space": "3d",
            "boundaries": "[left, right, bottom, top, planes]",
            "source": "{primitive: box, size: [2 m, 1 m, 0.5 m], sides: {left: xmin, right: xmax, "
            "bottom: ymin, top: ymax, planes: [zmin, zmax]}}",
            "size": 0.5,
            "constraints": ALONG.replace("0 m]", "0 m, 0 m]"),
            "conditions": WALLS + ", {type: slip, boundaries: planes}",
        }
    if case == "pipe":
        axis, area, walls = "z", 2 * math.pi, ("top",)
        rate, fastest = math.pi * PUSH / (8 * MU), PUSH / (4 * MU)
        changes |= {
            "space": "2d_axisymmetric",
            "boundaries": "[left, right, top]",
            "source": "{primitive: rectangle, size: [1 m, 2 m], "
            "sides: {left: ymin, right: ymax, top: xmax}}",
            "constraints": ALONG.replace("[2 m, 0 m]", "[0 m, 2 m]"),
            "sources": FORCE.replace("_x", "_z"),
            "conditions": "{type: wall, boundaries: top}",
        }
    q, fields, report = _solve(write_model(case, _model(**changes)))
    level = 7.0 if case == "point" else 0.0
    assert fields["velocity"][1] == pytest.approx(fastest, rel=1e-9)
    assert fields["pressure"] == pytest.approx((level, level), abs=1e-9 * PUSH)
    assert q[("volumetric_flow", "right")] == pytest.approx(rate, rel=1e-9)
    assert q[("volumetric_flow", "left")] == pytest.approx(-rate, rel=1e-9)
    held = sum(q[(f"force_{axis}", wall)] for wall in walls)
    assert held == pytest.approx(PUSH * area, rel=1e-9)  # the whole body force, once
    assert (f"force_{axis}", "left") not in q and (f"force_{axis}", "right") not in q
    notes = _notes(report)
    assert "free of stress" not in notes
    assert ("every boundary that is not periodic" in notes) == (case != "point")
    assert report.result is not None
    [entry] = report.result.info["constraints"]
    assert entry["masters"] == "matching"
    assert entry["slave_dofs"] > 0


def test_couette(write_model: Write) -> None:
    moving = "{type: wall, boundaries: top, wall_velocity_x: 4 m/s}"
    conditions = f"{{type: wall, boundaries: bottom}}, {moving}"
    q, fields, _ = _solve(write_model("couette", _model(sources="", conditions=conditions)))
    assert fields["velocity"] == pytest.approx((0, 4), abs=1e-9)
    assert fields["pressure"] == pytest.approx((0, 0), abs=1e-9)
    assert q[("volumetric_flow", "right")] == pytest.approx(2, rel=1e-9)
    drag = MU * 4 * 2
    assert q[("force_x", "bottom")] == pytest.approx(drag, rel=1e-9)
    assert q[("force_x", "top")] == pytest.approx(-drag, rel=1e-9)
    assert abs(q[("force_y", "top")]) < 1e-9 * drag


@pytest.mark.parametrize("inertia", ["false", "true"])
def test_a_belt_that_ends_on_a_side(inertia: str, write_model: Write) -> None:
    """A moving strip of a frictionless floor, whose first node the other side follows.

    That node has a prescribed velocity and its image has none: the image takes the known value,
    and the force on the strip is whole only with the equation of the image.
    """
    found = []
    for start in (0.0, 0.5):  # the strip next to the side, and the cell cut elsewhere
        corners = [1.0, 2.0] if start == 0 else [0.5, 1.5, 2.0]
        names = ["belt", "floor"] if start == 0 else ["floor", "belt", "floor"]
        segments = "".join(
            f"          - {{to: [{x} m, 0 m], name: {name}{i}}}\n"
            for i, (x, name) in enumerate(zip(corners, names, strict=True))
        )
        source = f"""
    shapes:
      cell:
        primitive: profile
        start: [0 m, 0 m]
        segments:
{segments}          - {{to: [2 m, 1 m], name: right}}
          - {{to: [0 m, 1 m], name: top}}
          - {{to: [0 m, 0 m], name: left}}
    regions: {{fluid: cell}}
    boundaries:
      left: cell.left
      right: cell.right
      top: cell.top
      belt: [{", ".join(f"cell.belt{i}" for i, n in enumerate(names) if n == "belt")}]
      floor: [{", ".join(f"cell.floor{i}" for i, n in enumerate(names) if n == "floor")}]"""
        text = _model(
            boundaries="[left, right, belt, floor, top]",
            source=source,
            size=0.05,
            sources="",
            inertia=inertia,
            rho=10,
            conditions="{type: wall, boundaries: belt, wall_velocity_x: 1 m/s}, "
            "{type: slip, boundaries: floor}, {type: wall, boundaries: top}",
        )
        q, _, _ = _solve(write_model(f"belt_{inertia}_{start}", text))
        assert abs(q["force_x", "belt"]) > 0.5
        # the discrete velocity is free of divergence only weakly, so inertia adds a little
        balance = 1e-9 if inertia == "false" else 1e-3
        assert q["force_x", "belt"] == pytest.approx(-q["force_x", "top"], rel=balance)
        found.append((q["volumetric_flow", "right"], q["force_x", "top"]))
    print(f"belt, inertia {inertia}: flow and force {found}")
    assert found[0] == pytest.approx(found[1], rel=1e-2)


def test_a_sector_between_cylinders(write_model: Write) -> None:
    """The inner cylinder turns: ``u = A r + B / r``; no pressure without inertia."""
    angle, inner, outer = math.pi / 3, 1.0, 2.0
    b = 1 / (1 / inner - inner / outer**2)  # of a unit velocity on the inner cylinder
    c, s = math.cos(angle), math.sin(angle)
    # each arc through the point at half the angle
    half = (math.cos(angle / 2), math.sin(angle / 2))
    source = f"""
    shapes:
      cell:
        primitive: profile
        start: [{inner} m, 0 m]
        segments:
          - {{to: [{outer} m, 0 m], name: left}}
          - {{to: [{outer * c!r} m, {outer * s!r} m], \
through: [{outer * half[0]!r} m, {outer * half[1]!r} m], name: top}}
          - {{to: [{inner * c!r} m, {inner * s!r} m], name: right}}
          - {{to: [{inner} m, 0 m], \
through: [{inner * half[0]!r} m, {inner * half[1]!r} m], name: bottom}}
    regions: {{fluid: cell}}
    boundaries: {{left: cell.left, right: cell.right, top: cell.top, bottom: cell.bottom}}"""
    turning = (
        "{type: wall, boundaries: bottom, "
        'wall_velocity_x: {expression: "-1[1/s]*y"}, wall_velocity_y: {expression: "1[1/s]*x"}}'
    )
    turn = "  cell: {type: periodic, source: left, target: right, rotation: {angle: 60 deg}}"
    found = []
    for size in (0.2, 0.1):
        text = _model(
            source=source,
            constraints=turn.replace("60 deg", "60 deg, center: [0 m, 0 m]"),
            conditions=f"{{type: wall, boundaries: top}}, {turning}",
            sources="",
            inertia="false",
            size=size,
            order=2,
        )
        q, fields, _ = _solve(write_model(f"sector_{size}", text))
        # the fluid pulls the inner wall back with 2 mu B / r^2, along minus the angle
        pull = 2 * MU * b / inner
        exact = {"x": pull * (1 - c), "y": -pull * s}
        errors = [abs(q[(f"force_{a}", "bottom")] - exact[a]) / pull for a in "xy"]
        rate = b * math.log(outer / inner) - b / outer**2 * (outer**2 - inner**2) / 2
        errors.append(abs(abs(q[("volumetric_flow", "right")]) / rate - 1))
        errors.append(max(map(abs, fields["pressure"])) / pull)
        found.append(errors)
    print("sector: relative errors of the forces, the flow and the pressure", found)
    assert found[1][0] < 1e-3 and found[1][1] < 1e-3
    assert found[1][2] < 1e-5
    assert found[1][3] < 2e-2


def _setup(path: Path) -> tuple[Any, Any, Any, Any]:
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, path.parent)
    return model, mesh, model.physics[0], model.studies[0].steps[0]


def _norm(form: Any) -> float:
    from dolfinx import fem
    from mpi4py import MPI

    compiled = fem.form(form)
    return math.sqrt(abs(compiled.mesh.comm.allreduce(fem.assemble_scalar(compiled), MPI.SUM)))


@pytest.mark.parametrize("degree", [2, 3])
def test_mms(degree: int, write_model: Write) -> None:
    import ufl
    from mpi4py import MPI

    errors = []
    for size in (0.25, 0.125, 0.0625) if degree == 2 else (0.25, 0.125):
        text = _model(sources="", size=size, degree=degree, mu=0.7, rho=20)
        path = write_model(f"mms_{degree}_{size}", text)
        model, mesh, setup, step = _setup(path)
        context = FenicsxContext(model, mesh, setup, step)
        forms = FLOW_FENICSX.fields(context, setup)
        assert forms.constant == 1 and forms.constraint is not None
        x = ufl.SpatialCoordinate(context.mesh)
        a, y = ufl.pi * x[0], x[1]
        f, df = y**2 * (1 - y) ** 2, 2 * y * (1 - y) * (1 - 2 * y)
        u = ufl.as_vector(  # curl of (sin a + 0.3 cos 2a) f, and a parabola
            [
                16 * (ufl.sin(a) + 0.3 * ufl.cos(2 * a)) * df + y * (1 - y),
                -16 * ufl.pi * (ufl.cos(a) - 0.6 * ufl.sin(2 * a)) * f,
            ]
        )
        p = 5 * ufl.sin(a + 1) * ufl.cos(ufl.pi * y)
        sigma = 2 * 0.7 * ufl.sym(ufl.grad(u)) - p * ufl.Identity(2)
        force = 20 * ufl.dot(ufl.grad(u), u) - ufl.div(sigma)
        [v] = forms.L[0].arguments()
        forms.L[0] += ufl.dot(force, v) * context.dx()
        (uh, ph), _, counts = solve_forms(
            context, forms, step.solver, petsc_options(step.solver), f"{path.stem}_"
        )
        dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
        errors.append(
            [
                _norm(ufl.inner(uh - u, uh - u) * dx),
                _norm(ufl.inner(ufl.grad(uh - u), ufl.grad(uh - u)) * dx),
                _norm((ph - p) ** 2 * dx),
            ]
        )
        assert counts.iterations <= 12 and counts.continued == 0
        if MPI.COMM_WORLD.size == 2:  # the sides are 2 m apart, on two processes
            low, high = forms.constraint.matrix.getOwnershipRange()
            columns = forms.constraint.matrix.getValuesCSR()[1]
            far = int(((columns < low) | (columns >= high)).sum())
            assert MPI.COMM_WORLD.allreduce(far) > 0
    rates = [[math.log2(a / b) for a, b in zip(*pair, strict=True)] for pair in pairwise(errors)]
    print(f"periodic MMS, P{degree}: errors {errors}, rates {rates}")
    # the pressure still converges faster than its degree on these meshes
    assert rates[-1][:2] == pytest.approx([degree + 1, degree], abs=0.35)
    assert rates[-1][2] > degree - 0.35


def test_the_reduced_matrix_is_regular(write_model: Write) -> None:
    """The constant pressure is held by one row, so the factorisation has no null pivot to find."""
    from dolfinx import fem

    from omphys.infrastructure.fenicsx.fields import attach_constant, release_constant
    from omphys.infrastructure.fenicsx.fields_transient import _LinearSteps

    model, mesh, setup, step = _setup(write_model("regular", _model(inertia="false")))
    context = FenicsxContext(model, mesh, setup, step)
    forms = FLOW_FENICSX.fields(context, setup)
    assert forms.constant == 1
    u = [fem.Function(V) for V in forms.spaces]
    steps = _LinearSteps(context, forms, u, petsc_options(step.solver), "regular_")
    steps.solve(reassemble=True)
    matrix = steps.problem.solver.getOperators()[0]
    kernel = attach_constant(matrix, forms.spaces, 1, (), forms.constraint, singular=False)
    [constant] = kernel[1]
    image = matrix.createVecLeft()
    matrix.mult(constant, image)
    [added] = steps._reduced.pinned.values()
    size = image.norm()  # that of the one row: the number there times the entry of the constant
    assert added > 0
    assert size == pytest.approx(added * constant.max()[1], rel=1e-9)
    factors = steps.problem.solver.getPC().getFactorMatrix()
    assert factors.getMumpsInfog(28) == 0  # null pivots
    release_constant(kernel)
    steps.close()


HEAT = """\
  heat:
    type: heat_transfer
    sources:
      - {type: advection, regions: fluid, velocity_x: VELOCITY}
      - {type: heat_source, regions: fluid, \
power_density: {expression: "90[W/m^3]*cos(pi*x/1[m])"}}
    boundary_conditions:
      - {type: temperature, boundaries: bottom, temperature: 1 K}
      - {type: temperature, boundaries: top, temperature: 3 K}
"""


def test_a_later_step_reads_the_flow(write_model: Write) -> None:
    """Heat carried along the cell, periodic too: as with the parabola given as an expression."""
    found = {}
    parabola = f'{{expression: "{PUSH / (2 * MU)}[1/(m*s)]*y*(1[m] - y)"}}'
    for name, velocity in (
        ("read", "{expression: velocity_x}"),
        ("given", parabola),
        ("still", "0 m/s"),
    ):
        steps = "type: stationary, physics: [flow]}, {type: stationary, physics: [heat]"
        text = _model(step=steps).replace(
            "Pa*s}", "Pa*s, thermal_conductivity: 1 W/(m*K), heat_capacity: 4 J/(kg*K)}"
        )
        text = text.replace("studies:", HEAT.replace("VELOCITY", velocity) + "studies:")
        found[name] = _solve(write_model(f"heat_{name}", text))[1]["temperature"]
    assert found["read"] == pytest.approx(found["given"], rel=1e-9)
    assert found["read"][1] > 3.1  # inside
    assert found["read"][1] != pytest.approx(found["still"][1], rel=1e-3)


STREAM = (0.8, -0.5)  # m/s
SPIN = 2 * MU / RHO * math.pi**2  # 1/s
VORTEX = {
    "source": "{primitive: rectangle, size: [2 m, 2 m], "
    "sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}}",
    "constraints": ALONG
    + "\n  cell_y: {type: periodic, source: bottom, target: top, translation: [0 m, 2 m]}",
    "conditions": "",
    "sources": "",
    "initial": (
        f'velocity_x: {{expression: "{STREAM[0]}[m/s] + 1[m/s]*sin(pi*x/1[m])*cos(pi*y/1[m])"}}, '
        f'velocity_y: {{expression: "{STREAM[1]}[m/s] - 1[m/s]*cos(pi*x/1[m])*sin(pi*y/1[m])"}}'
    ),
    "degree": 3,
}


def test_a_vortex_in_a_stream(write_model: Write) -> None:
    import ufl

    end = 0.1
    text = _model(
        **VORTEX, step=f"type: transient, scheme: bdf2, span: {{end: {end} s, step: {end / 2} s}}"
    )
    model, mesh, setup, first = _setup(write_model("vortex", text))
    assert isinstance(first, Transient)

    def advance(scheme: TimeScheme, count: int, tolerance: float | None = None) -> list[float]:
        """Errors in L2 of the velocity and the pressure at the end."""
        from omphys.domain.shared import Quantity

        step = replace(
            first,
            scheme=scheme,
            span=replace(first.span, step=Quantity.of(end / count, "s")),
            adaptive=None if tolerance is None else AdaptiveStepping(tolerance=tolerance),
        )
        context = FenicsxContext(model, mesh, setup, step)
        context.time.value = 0.0
        forms = FLOW_FENICSX.fields(context, setup)
        stepper = FieldStepper(
            context,
            forms,
            step.solver,
            petsc_options(step.solver),
            f"v{id(step)}_",
            SCHEMES[scheme],
        )
        _set_start(stepper.u[0], context, None, None)
        counts = march(stepper, step, lambda _: None, lambda _: None)
        stepper.close()
        x = ufl.SpatialCoordinate(context.mesh)
        a, b = (ufl.pi * (x[i] - STREAM[i] * end) for i in range(2))
        decay = math.exp(-SPIN * end)
        exact = decay * ufl.as_vector([ufl.sin(a) * ufl.cos(b), -ufl.cos(a) * ufl.sin(b)])
        level = RHO / 4 * decay**2 * (ufl.cos(2 * a) + ufl.cos(2 * b))
        u, p = stepper.u
        wrong = u - ufl.as_vector(STREAM) - exact
        dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
        errors = [_norm(ufl.inner(wrong, wrong) * dx), _norm((p - level) ** 2 * dx)]
        print(f"vortex {scheme.value} {count} {tolerance}: errors {errors}, {counts}")
        return errors

    for scheme, order, count in ((TimeScheme.BACKWARD_EULER, 1, 2), (TimeScheme.BDF2, 2, 4)):
        coarse, fine = advance(scheme, count), advance(scheme, 2 * count)
        rate = math.log2(coarse[0] / fine[0])
        print(f"vortex {scheme.value}: order {rate}")
        assert rate == pytest.approx(order, abs=0.25)
    assert advance(TimeScheme.BDF2, 2, 3e-3)[0] < 3e-3


@pytest.mark.parametrize("scheme", ["backward_euler", "bdf2"])
def test_forces_in_transient_steps(scheme: str, write_model: Write) -> None:
    """The steady flow as the initial state stays, with the exact force at each instant."""
    parabola = f'{{expression: "{PUSH / (2 * MU)}[1/(m*s)]*y*(1[m] - y)"}}'
    text = _model(
        step=f"type: transient, scheme: {scheme}, span: {{end: 0.3 s, step: 0.1 s}}",
        series="true",
        initial=f"velocity_x: {parabola}",
    )
    report = _solve(write_model(f"stays_{scheme}", text))[2]
    assert report.result is not None
    series = {(h.name, h.boundary): h.values for h in report.result.boundary_series}
    for wall in ("bottom", "top"):
        assert series["force_x", wall] == pytest.approx([PUSH] * 3, rel=1e-8)
    assert series["volumetric_flow", "right"] == pytest.approx([0.5] * 3, rel=1e-8)


def test_the_walls_take_what_the_fluid_does_not(write_model: Write) -> None:
    """Start-up of the channel: body force = force on the walls + change of the momentum."""
    dt = 0.05
    text = _model(
        step=f"type: transient, scheme: backward_euler, span: {{end: {4 * dt} s, step: {dt} s}}",
        series="true",
        initial="velocity: 0 m/s",
    )
    path = write_model("start", text)
    _, _, report = _solve(path)
    assert report.result is not None
    series = {(h.name, h.boundary): h.values for h in report.result.boundary_series}
    flow = [0.0, *series["volumetric_flow", "right"]]
    walls = zip(series["force_x", "bottom"], series["force_x", "top"], strict=True)
    assert len(flow) == 5 and flow == sorted(flow)
    assert ("force_x", "right") not in series
    for (before, now), (bottom, top) in zip(pairwise(flow), walls, strict=True):
        rate = RHO * 2 * (now - before) / dt
        # the flow through a side stands for the mean over the cell: exact up to the mesh
        assert bottom + top + rate == pytest.approx(PUSH * 2, rel=5e-3)
        assert bottom == pytest.approx(top, rel=5e-3)


FRACTION = 0.1
ONE = {
    "constraints": ALONG.replace("2 m", "1 m") + "\n"
    "  cell_y: {type: periodic, source: bottom, target: top, translation: [0 m, 1 m]}",
    "boundaries": "[left, right, bottom, top, post]",
    "conditions": "{type: wall, boundaries: post}",
}


def _array(place: str) -> dict[str, str]:
    """The cell of 1 m of the array, with the cylinder in its middle or in its corners."""
    radius = math.sqrt(FRACTION / math.pi)
    where = {
        "centre": "center: [0.5 m, 0.5 m]",
        "corners": "repeat: [{count: 2, step: [1 m, 0 m]}, {count: 2, step: [0 m, 1 m]}]",
    }[place]
    source = f"""
    shapes:
      cell: {{primitive: rectangle, size: [1 m, 1 m]}}
      hole: {{primitive: disk, radius: {radius!r} m, {where}}}
    regions: {{fluid: {{difference: [cell, hole]}}}}
    boundaries:
      left: cell.xmin
      right: cell.xmax
      bottom: cell.ymin
      top: cell.ymax
      post: hole.outer"""
    return {**ONE, "source": source}


def _series(c: float) -> tuple[float, float]:
    """``k`` over the area of the cell: Sangani and Acrivos, Drummond and Tahir."""
    common = math.log(1 / c) - 1.476
    sangani = common + 2 * c - 1.774 * c**2 + 4.076 * c**3
    drummond = common + (2 * c - 0.796 * c**2) / (1 + 0.489 * c - 1.605 * c**2)
    diameter = 2 * math.sqrt(c / math.pi)
    return sangani * diameter**2 / (32 * c), drummond * diameter**2 / (32 * c)


def test_an_array_of_cylinders(write_model: Write) -> None:
    found = {}
    for place in ("centre", "corners"):
        for size in (0.1, 0.05):
            text = _model(**_array(place), size=size, order=2, inertia="false")
            q, _, _ = _solve(write_model(f"{place}_{size}", text))
            found[place, size] = q[("volumetric_flow", "right")] * MU / PUSH
            # the drag is the push on the fluid; the push on the cylinder is not there
            assert q[("force_x", "post")] == pytest.approx(PUSH * (1 - FRACTION), rel=1e-4)
            assert abs(q[("force_y", "post")]) < 1e-3 * PUSH
            assert abs(q[("volumetric_flow", "top")]) < 1e-3 * abs(q[("volumetric_flow", "right")])
    sangani, drummond = _series(FRACTION)
    print(f"array: k {found}, series {sangani}, {drummond}")
    assert sangani == pytest.approx(drummond, rel=1e-3)
    for place in ("centre", "corners"):
        assert found[place, 0.05] == pytest.approx(sangani, rel=2e-3)
        assert abs(found[place, 0.05] - sangani) < abs(found[place, 0.1] - sangani) / 2
    assert found["centre", 0.05] == pytest.approx(found["corners", 0.05], rel=1e-3)


def test_inertia_in_a_displaced_cell(write_model: Write) -> None:
    """At a Reynolds number of some tens the cell cut elsewhere gives the same flow."""
    found = []
    for place in ("centre", "corners"):
        text = _model(**_array(place), size=0.05, order=2, rho=1, mu=0.02)
        q, fields, _ = _solve(write_model(f"inertia_{place}", text))
        found.append((q[("volumetric_flow", "right")], fields["pressure"]))
    rate, stokes = found[0][0], _series(FRACTION)[0] * PUSH / 0.02
    print(f"with inertia: {found}, {stokes} without; Reynolds {rate * 0.357 / 0.02}")
    assert rate < 0.95 * stokes
    assert found[0][0] == pytest.approx(found[1][0], rel=2e-3)


SPLIT = """
    shapes:
      a: {primitive: rectangle, size: [0.75 m, 1 m]}
      s: {primitive: rectangle, size: [0.5 m, 1 m], origin: [0.75 m, 0 m]}
      b: {primitive: rectangle, size: [0.75 m, 1 m], origin: [1.25 m, 0 m]}
    regions: {fluid: a, slab: s, other: b}
    boundaries: {left: a.xmin, right: b.xmax, bottom: [a.ymin, b.ymin], top: [a.ymax, b.ymax],
      ends: [s.ymin, s.ymax]}"""
STACK = """
    shapes:
      a: {primitive: rectangle, size: [2 m, 1 m]}
      s: {primitive: rectangle, size: [2 m, 0.5 m], origin: [0 m, 1 m]}
      b: {primitive: rectangle, size: [2 m, 0.5 m], origin: [0 m, 1.5 m]}
    regions: {fluid: a, slab: s, other: b}
    boundaries: {left: [a.xmin, b.xmin], right: [a.xmax, b.xmax], bottom: a.ymin, top: b.ymax,
      ends: [s.xmin, s.xmax]}"""


@pytest.mark.parametrize("case", ["joined", "apart"])
def test_the_pressure_of_two_parts(
    case: str, write_model: Write, probe_rows: Callable[[Path], Rows]
) -> None:
    """A slab across the cell leaves one fluid, cut by the sides; one along it leaves two."""
    push = "{type: body_force, regions: [fluid, other], force_density_AXIS: 3 N/m^3}"
    joined = case == "joined"
    spots = [[0.1, 0.4], [0.7, 0.9], [1.3, 0.2], [1.9, 0.6]]
    if not joined:
        spots = [[0.1, 0.1], [1.9, 0.9], [0.3, 1.6], [1.7, 1.9]]
    probes = "probes:\n" + "".join(
        f"  p{i}: {{point: [{x} m, {y} m]}}\n" for i, (x, y) in enumerate(spots)
    )
    text = _model(
        source=SPLIT if joined else STACK,
        regions="[fluid, slab, other]",
        boundaries="[left, right, bottom, top, ends]",
        interfaces="  interfaces: {near: {between: [fluid, slab]}, "
        "far: {between: [slab, other]}}\n",
        fluid="    regions: [fluid, other]\n",
        conditions="{type: wall, boundaries: [bottom, top, near, far]}",
        sources=push.replace("AXIS", "x" if joined else "y"),
        probes=probes,
    )
    path = write_model(case, text)
    _, fields, report = _solve(path)
    assert max(map(abs, fields["velocity"])) < 1e-9
    [file] = path.with_suffix("").rglob("*pressure_probes.csv")
    rows = probe_rows(file)
    assert len(rows) == 4
    for row in rows:
        x, y = float(row["x [m]"]), float(row["y [m]"])
        # continuous through the sides with zero mean over both, or each part on its own
        height = (x if x < 1 else x - 2) if joined else (y - (0.5 if y < 1 else 1.75))
        assert float(row["pressure [Pa]"]) == pytest.approx(PUSH * height, abs=1e-8), (x, y)
    assert ("2 separate parts" in _notes(report)) == (not joined)


APART = """
    shapes:
      cell: {primitive: rectangle, size: [2 m, 1 m]}
      part: {primitive: rectangle, size: [0.3 m, 0.37 m], origin: [1.7 m, 0.31 m]}
    regions: {fluid: {difference: [cell, part]}, other: {intersection: [cell, part]}}
    boundaries: {left: cell.xmin, right: cell.xmax, bottom: cell.ymin, top: cell.ymax}"""
"""The same channel, with one side divided by a rectangle, so that the sides do not match."""


def _refusal(path: Path) -> str:
    report = run(path, path.with_suffix(""))
    assert not report.ok
    message = " ".join(str(p) for p in report.problems)
    print(message)
    return message


def test_a_net_flow_is_refused(write_model: Write) -> None:
    """The fluid that enters through the top cannot leave; what crosses the sides is not a loss."""
    blown = "{type: inlet_velocity, boundaries: SIDE, velocity_y: -1 m/s}"
    still = "{type: wall, boundaries: bottom}, " + blown.replace("SIDE", "top")
    assert "net flow of -2 m^2/s" in _refusal(write_model("net", _model(conditions=still)))
    across = _model(conditions=blown.replace("SIDE", "[bottom, top]"))
    q, _, _ = _solve(write_model("across", across))
    assert q[("volumetric_flow", "bottom")] == pytest.approx(2, rel=1e-9)


def test_sides_meshed_apart_are_refused(write_model: Write) -> None:
    changes = {"source": APART, "regions": "[fluid, other]", "sources": ""}
    message = _refusal(write_model("apart", _model(**changes)))
    assert "the same nodes on both" in message


def test_a_fluid_that_nothing_holds_is_refused(write_model: Write) -> None:
    """Slip planes along the flow let it run; as a post they hold it."""
    free = WALLS.replace("wall", "slip")
    assert "it may move along (1, 0) as a whole" in _refusal(
        write_model("drift", _model(conditions=free, sources=""))
    )
    slippery = {**_array("centre"), "conditions": "{type: slip, boundaries: post}"}
    q, _, _ = _solve(write_model("post", _model(**slippery, size=0.1, order=2, inertia="false")))
    assert q[("volumetric_flow", "right")] * MU / PUSH > _series(FRACTION)[0]

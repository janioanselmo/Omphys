"""Thermal expansion of a mixed (displacement-pressure) solid, through ``omphys run`` (ADR 0037).

The constraint is tr(eps) + p / K = 3 alpha dT, so at nu = 0.5 the volume follows the
temperature alone. The incompressible neo-Hookean takes J = J_t (1 - p / K), J_t = t^3 with the
thermal stretch t = 1 + alpha dT (here 1.1).

- Thick cylinder with the steady radial temperature (2d_axisymmetric, u_z = 0 on both ends):
  displacement and pressure in L2 against the closed form (Timoshenko and Goodier, section
  150), von Mises stress at the bore and axial reaction, at nu = 0.3, 0.499 and 0.5.
- MMS (plane strain, 3D) with a temperature solved from its source: L2 rates 3 and 2.
- Free expansion at nu = 0.5: u = alpha dT x without stress, also with the temperature of
  an earlier step; in plane strain u = 1.5 alpha dT x and sigma_zz = -E alpha dT; in time.
- nu = 0.3: the solution of the displacement form.
- A body enclosed at nu = 0.5 has no solution, unless its mean temperature is the reference.
- Heat source that reads the displacement: the segregated loop with a mixed member.
- Rubber: free expansion, a bar held at both ends, two materials and a loop at a uniform
  temperature in closed form; MMS with the stress and the constraint derived from the energy;
  the linear form and the displacement neo-Hookean in the limit of small strains.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.mixed_member import MixedMember
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E, ALPHA = 200e9, 12e-6  # Pa, 1/K
T_REF, DT = 293.15, 100.0  # K
MIXED = "options: {formulation: mixed}"
SIDES = {
    "2d": "x0: xmin, x1: xmax, y0: ymin, y1: ymax",
    "3d": "x0: xmin, x1: xmax, y0: ymin, y1: ymax, z0: zmin, z1: zmax",
}

MODEL = """\
schema_version: 1
name: mixed_expansion
geometry:
  space: {space}
  regions: [body]
  boundaries: [{names}]
  source: {{primitive: {primitive}, origin: {origin}, size: {size}, sides: {{{sides}}}}}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: body
    properties:
      youngs_modulus: {e} Pa
      poissons_ratio: {nu}
      thermal_expansion_coefficient: {alpha} 1/K
      thermal_conductivity: {k}
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
{heat}
  solid:
    type: solid_mechanics
    {options}
    discretization: {{degree: 2}}
{solid}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {t_ref} K
studies: {{main: {{steps: [{steps}]}}}}
"""
LOOP = "{type: stationary, coupling_strategy: segregated, coupling: {tolerance: 1e-9}}"
STATIONARY = "{type: stationary, solver: {relative_tolerance: 1e-10}}"


def _model(space: str, heat: str, solid: str, **given: Any) -> str:
    dim = 3 if space == "3d" else 2
    sides = SIDES["3d" if dim == 3 else "2d"]
    values = {
        "names": ", ".join(s.split(":")[0].strip() for s in sides.split(",")),
        "sides": sides,
        "primitive": "box" if dim == 3 else "rectangle",
        "origin": "[0 m, 0 m, 0 m]" if dim == 3 else "[0 m, 0 m]",
        "size": "[1 m, 0.5 m, 0.25 m]" if dim == 3 else "[1 m, 0.5 m]",
        "h": 0.25,
        "e": E,
        "nu": 0.5,
        "alpha": ALPHA,
        "k": "50 W/(m*K)",
        "options": MIXED,
        "t_ref": T_REF,
        "steps": STATIONARY,
    }
    return MODEL.format(space=space, heat=heat, solid=solid, **{**values, **given})


def _conditions(*lines: str) -> str:
    return "\n".join(["    boundary_conditions:", *(f"      - {{{line}}}" for line in lines)])


def _held(**sides: str) -> str:
    return _conditions(
        *(
            f"type: prescribed_displacement, boundaries: {side}, displacement_{axis}: 0 m"
            for side, axis in sides.items()
        )
    )


def _heated(boundaries: str, value: str = f"{T_REF + DT} K") -> str:
    return _conditions(f"type: temperature, boundaries: [{boundaries}], temperature: {value}")


@pytest.fixture
def solve(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> Callable[[str, str], tuple[Any, dict[str, Any], dict[tuple[str, str], float]]]:
    """Run a model: its mixed member (``None`` without one), fields and boundary values."""
    built: list[MixedMember] = []
    output = MixedMember.output

    def spy(member: MixedMember, directory: Path) -> Any:
        built.append(member)
        return output(member, directory)

    monkeypatch.setattr(MixedMember, "output", spy)

    def solved(name: str, text: str) -> Any:
        built.clear()
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        fields = {f.name: f for f in report.result.fields}
        forces = {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}
        return (built[-1] if built else None), fields, forces

    return solved


def _errors(member: MixedMember, exact: Callable[[Any], tuple[Any, Any]]) -> tuple[float, float]:
    """L2 errors of the displacement and of the pressure, relative to the exact solution."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = member.context.mesh
    x = ufl.SpatialCoordinate(mesh)
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
    weight = x[0] if member.context.axisymmetric else 1

    def norm(value: Any) -> float:
        local = fem.assemble_scalar(fem.form(ufl.inner(value, value) * weight * dx))
        return math.sqrt(mesh.comm.allreduce(local, op=MPI.SUM))

    pairs = zip(ufl.split(member.u), exact(x), strict=True)
    u, p = (norm(found - given) / norm(given) for found, given in pairs)
    return u, p


# ------------------------------------------------------------------ thick cylinder

A, B, HEIGHT = 0.1, 0.2, 0.02  # m


def _cylinder(nu: float, r: Any, log: Callable[[Any], Any]) -> dict[str, Any]:
    """Long cylinder, plane strain, hot by DT at the bore: u_r and the stresses."""

    def moment(x: Any) -> Any:  # int_a^x dT r dr
        return DT * ((x**2 - A**2) / 2 - x**2 / 2 * log(x / A) / ln + (x**2 - A**2) / (4 * ln))

    ln = math.log(B / A)
    rise = DT * (1 - log(r / A) / ln)
    whole = DT * ((B**2 - A**2) / (4 * ln) - A**2 / 2) / (B**2 - A**2)
    k = ALPHA / (1 - nu)
    radial = E * k * (whole * (r**2 - A**2) - moment(r)) / r**2
    hoop = E * k * ((whole * (r**2 + A**2) + moment(r)) / r**2 - rise)
    return {
        "u": k * (1 + nu) * (moment(r) + whole * ((1 - 2 * nu) * r**2 + A**2)) / r,
        "radial": radial,
        "hoop": hoop,
        "axial": nu * (radial + hoop) - ALPHA * E * rise,
    }


@pytest.mark.parametrize("nu", [0.3, 0.499, 0.5])
def test_thick_cylinder(nu: float, solve: Callable[..., Any]) -> None:
    import numpy as np
    import ufl

    heat = _conditions(
        f"type: temperature, boundaries: x0, temperature: {T_REF + DT} K",
        f"type: temperature, boundaries: x1, temperature: {T_REF} K",
    )
    solid = _conditions("type: prescribed_displacement, boundaries: [y0, y1], displacement_z: 0 m")
    errors = []
    for h in (0.01, 0.005):
        size = {"origin": f"[{A} m, 0 m]", "size": f"[{B - A} m, {HEIGHT} m]", "h": h}
        text = _model("2d_axisymmetric", heat, solid, nu=nu, **size)
        member, fields, forces = solve(f"cylinder_{nu}_{h}".replace(".", "_"), text)

        def exact(x: Any) -> tuple[Any, Any]:
            found = _cylinder(nu, x[0], ufl.ln)
            mean = (found["radial"] + found["hoop"] + found["axial"]) / 3
            return ufl.as_vector([found["u"], 0 * x[0]]), -mean

        errors.append(_errors(member, exact))
    bore = _cylinder(nu, A, math.log)
    mises = math.sqrt(bore["hoop"] ** 2 + bore["axial"] ** 2 - bore["hoop"] * bore["axial"])
    points, weights = np.polynomial.legendre.leggauss(20)
    r = (A + B) / 2 + (B - A) / 2 * points
    axial = float(np.sum(weights * _cylinder(nu, r, np.log)["axial"] * r)) * math.pi * (B - A)
    print(
        f"cylinder nu={nu}: u, p L2 {errors}, von Mises at the bore "
        f"{fields['von_mises_stress'].maximum / mises - 1:.1e}, axial force "
        f"{forces['reaction_force_z', 'y1'] / axial - 1:.1e}"
    )
    assert errors[1][0] < 1e-5 and errors[1][1] < 1e-3
    assert errors[0][0] / errors[1][0] > 6 and errors[0][1] / errors[1][1] > 3
    assert fields["von_mises_stress"].maximum == pytest.approx(mises, rel=0.01)
    assert forces["reaction_force_z", "y1"] == pytest.approx(axial, rel=1e-4)


# ----------------------------------------------------------------------------- MMS

MU, RISE, SPIN, SQUEEZE, MMS_ALPHA = 1.0, 100.0, 0.05, 0.3, 1e-3  # Pa, K, m, Pa, 1/K


def _manufactured(dim: int, nu: float) -> tuple[str, str, Callable[[Any], tuple[Any, Any]]]:
    """Heat and solid sections, and the solution; s is the product of the sines.

    dT = RISE s, p = SQUEEZE s, u = grad(phi) + (d psi/dy, -d psi/dx, 0), with
    lap(phi) = 3 alpha dT - p / K = d s and psi = SPIN sin(pi x) sin(pi y).
    """
    axes = "xyz"[:dim]
    compliance = 3 * (1 - 2 * nu) / (2 * MU * (1 + nu))
    d = 3 * MMS_ALPHA * RISE - SQUEEZE * compliance
    slope = -d / (dim * math.pi)  # of grad(phi)

    def product(cosine: str, within: str = axes) -> str:
        return "*".join(f"{'cos' if a in cosine else 'sin'}(pi*{a}/1[m])" for a in within)

    curl = {"x": (SPIN * math.pi, "y"), "y": (-SPIN * math.pi, "x")}
    drop = (SQUEEZE - 4 / 3 * MU * d) * math.pi
    given, forces = [], []
    for axis in axes:
        c, other = curl.get(axis, (0.0, ""))
        turn = product(other, "xy")
        moved = f"({slope!r}*{product(axis)} + {c!r}*{turn})*1[m]"
        given.append(f'displacement_{axis}: {{expression: "{moved}"}}')
        forces.append(
            f'force_density_{axis}: {{expression: "({drop!r}*{product(axis)} + '
            f'{2 * math.pi**2 * MU * c!r}*{turn})*1[N/m^3]"}}'
        )
    # on x = 1 m, where s and p are zero
    pull = [f"{-2 * MU * SPIN * math.pi**2!r}*cos(pi*y/1[m])"]
    pull += [f"{2 * MU * d / dim!r}*{product(a, axes[1:])}" for a in axes[1:]]
    loads = [f'traction_{a}: {{expression: "{t}*1[Pa]"}}' for a, t in zip(axes, pull, strict=True)]
    held = ", ".join(f"{a}0, {a}1" for a in axes).replace("x0, x1", "x0")
    source = f'{{expression: "{dim * math.pi**2 * RISE!r}*{product("")}*1[W/m^3]"}}'
    heat = _heated(", ".join(f"{a}0, {a}1" for a in axes), f"{T_REF} K")
    heat += f"\n    sources: [{{type: heat_source, regions: body, power_density: {source}}}]"
    solid = _conditions(
        f"type: prescribed_displacement, boundaries: [{held}], {', '.join(given)}",
        f"type: traction, boundaries: x1, {', '.join(loads)}",
    )
    solid += f"\n    sources: [{{type: body_force, regions: body, {', '.join(forces)}}}]"

    def exact(x: Any) -> tuple[Any, Any]:
        import ufl

        s = ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
        psi = SPIN * s
        if dim == 3:
            s = s * ufl.sin(ufl.pi * x[2])
        phi = -d / (dim * math.pi**2) * s
        spin = [psi.dx(1), -psi.dx(0), 0][:dim]
        return ufl.as_vector([phi.dx(i) + spin[i] for i in range(dim)]), SQUEEZE * s

    return heat, solid, exact


@pytest.mark.parametrize(
    ("space", "nu", "divisions"),
    [("2d", 0.499, (4, 8, 16)), ("2d", 0.5, (4, 8, 16)), ("3d", 0.5, (3, 6))],
)
def test_mms(space: str, nu: float, divisions: tuple[int, ...], solve: Callable[..., Any]) -> None:
    import numpy as np

    dim = int(space[0])
    heat, solid, exact = _manufactured(dim, nu)
    size = f"[{', '.join(['1 m'] * dim)}]"
    errors = []
    for n in divisions:
        given = {"size": size, "h": 1 / n, "alpha": MMS_ALPHA, "k": "1 W/(m*K)"}
        text = _model(space, heat, solid, nu=nu, e=2 * MU * (1 + nu), **given)
        member, _, _ = solve(f"mms_{space}_{nu}_{n}".replace(".", "_"), text)
        errors.append(_errors(member, exact))
    h = np.log(1 / np.array(divisions))
    rates = [np.polyfit(h, np.log([e[i] for e in errors]), 1)[0] for i in (0, 1)]
    print(f"MMS {space} nu={nu}: u {rates[0]:.2f}, p {rates[1]:.2f}, {errors}")
    assert rates[0] == pytest.approx(3, abs=0.4)  # 2.65 on the coarse 3D meshes
    assert rates[1] > 1.8


# ------------------------------------------------------- free, against the other form, enclosed

HOT = {"2d": "x0, x1, y0, y1", "3d": "x0, x1, y0, y1, z0, z1"}


@pytest.mark.parametrize("case", ["3d", "earlier_step", "axisymmetric", "plane_strain"])
def test_free_expansion(case: str, solve: Callable[..., Any]) -> None:
    space = {"axisymmetric": "2d_axisymmetric", "plane_strain": "2d"}.get(case, "3d")
    held = {"x0": "x", "y0": "y", "z0": "z"} if space == "3d" else {"x0": "x", "y0": "y"}
    if case == "axisymmetric":
        held = {"y0": "z"}
    steps = "{type: stationary, physics: [heat]}, {type: stationary, physics: [solid]}"
    given = {"steps": steps} if case == "earlier_step" else {}
    text = _model(space, _heated(HOT["3d" if space == "3d" else "2d"]), _held(**held), **given)
    _, fields, forces = solve(f"free_{case}", text)
    stress = E * ALPHA * DT
    expected = stress if case == "plane_strain" else 0.0
    stretch = ALPHA * DT * (1.5 if case == "plane_strain" else 1)
    mises, pressure = fields["von_mises_stress"], fields["pressure"]
    print(f"free {case}: {fields['displacement']}, {mises}, {pressure}")
    assert fields["displacement"].maximum == pytest.approx(stretch, rel=1e-9)
    for field, value in ((mises, expected), (pressure, expected / 3)):
        assert (field.minimum, field.maximum) == pytest.approx((value, value), abs=1e-9 * stress)
    assert max(map(abs, forces.values())) < 1e-9 * stress


RAMP = f"    initial: {{temperature: {T_REF} K}}\n" + _heated(
    HOT["2d"], f'{{expression: "{T_REF}[K] + 10[K/s]*t"}}'
)
RAMP += "\n    sources: [{type: heat_source, regions: body, power_density: 10 W/m^3}]"
MARCH = "{type: transient, span: {end: 2 s, step: 0.5 s}}"


def test_free_expansion_in_time(
    solve: Callable[..., Any],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    text = _model("2d", RAMP, _held(x0="x", y0="y"), steps=MARCH)
    solve("ramp", text + "probes: {corner: {point: [1 m, 0.5 m]}}\n")
    rows = probe_rows(shared_dir / "ramp" / "main_solid_probes.csv")
    assert float(rows[-1]["time [s]"]) == pytest.approx(2.0)
    for row in rows:
        stretch = 1.5 * ALPHA * 10.0 * float(row["time [s]"])
        found = [float(row[f"displacement[{i}] [m]"]) for i in (0, 1)]
        assert found == pytest.approx([stretch, 0.5 * stretch], rel=1e-9, abs=1e-18)


def test_the_displacement_form_gives_the_same(solve: Callable[..., Any]) -> None:
    """A bar clamped between a hot and a cold end, at nu = 0.3, on the same mesh."""
    heat = _conditions(
        f"type: temperature, boundaries: x0, temperature: {T_REF + DT} K",
        f"type: temperature, boundaries: x1, temperature: {T_REF} K",
    )
    solid = _held(x0="x", x1="x", y0="y")
    found = {}
    for form in ("mixed", "displacement"):
        options = f"options: {{formulation: {form}}}"
        text = _model("2d", heat, solid, nu=0.3, options=options, h=0.05)
        _, fields, forces = solve(f"against_{form}", text)
        found[form] = (
            fields["displacement"].maximum,
            fields["displacement"].minimum,
            forces["reaction_force_x", "x1"],
        )
    print(f"mixed against displacement: {found}")
    assert found["mixed"] == pytest.approx(found["displacement"], rel=5e-4)


@pytest.mark.parametrize("rubber", [False, True], ids=["linear", "rubber"])
def test_an_enclosed_incompressible_body(
    rubber: bool,
    solve: Callable[..., Any],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """It cannot grow; with a mean rise of zero it can deform, its pressure up to a constant."""
    # above 1 / T_REF: 1 + alpha dT < 0 for the temperature zero the member is built with
    given = {**RUBBER, "alpha": 5e-3} if rubber else {}
    alpha = given.get("alpha", ALPHA)
    solid = _conditions("type: fixed, boundaries: [x0, x1, y0, y1]")
    text = _model("2d", RAMP, solid, steps=MARCH, **given)  # from the reference temperature
    report = run(write_model(f"enclosed_{rubber}", text), shared_dir / f"enclosed_{rubber}")
    assert not report.ok
    [problem] = [str(p) for p in report.problems]
    assert "its thermal expansion does not fit" in problem
    assert "at t = 0.5 s" in problem
    grown = (1 + alpha * 5.0) ** 3 - 1 if rubber else 3 * alpha * 5.0
    assert f"differ by {grown * 0.5:.6g} m^2" in problem
    if rubber:
        return

    heat = _conditions(
        f"type: temperature, boundaries: x0, temperature: {T_REF + DT} K",
        f"type: temperature, boundaries: x1, temperature: {T_REF - DT} K",
    )
    member, fields, forces = solve("balanced", _model("2d", heat, solid))
    assert any("up to a constant" in note for note in member.context.notes)
    pressure = fields["pressure"]
    assert pressure.maximum == pytest.approx(-pressure.minimum, rel=0.02)
    total = sum(v for (name, _), v in forces.items() if name == "reaction_force_x")
    assert abs(total) < 1e-8 * max(map(abs, forces.values()))


@pytest.mark.parametrize("rubber", [False, True], ids=["linear", "rubber"])
def test_a_loop_whose_final_temperature_fits(
    rubber: bool,
    solve: Callable[..., Any],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """The first sweeps do not keep the volume of the enclosed body; the last ones do.

    The uniform part of the source is found from the volumes that the refusals report: the
    last secant step gives one that fits.
    """
    solid = _conditions("type: fixed, boundaries: [x0, x1, y0, y1]")
    given = RUBBER if rubber else {}
    rate = 3e7 * ALPHA / given.get("alpha", ALPHA)  # W/m^4

    def text(uniform: float) -> str:
        power = f"{uniform!r}[W/m^3] + {rate!r}[W/m^4]*displacement_x"
        heat = _conditions(
            f"type: temperature, boundaries: x0, temperature: {T_REF + DT} K",
            f"type: temperature, boundaries: x1, temperature: {T_REF - DT} K",
        )
        heat += (
            "\n    sources: [{type: heat_source, regions: body, "
            f'power_density: {{expression: "{power}"}}}}]'
        )
        return _model("2d", heat, solid, h=0.1, steps=LOOP, **given)

    points: list[tuple[float, float]] = []
    uniform = 0.0
    for trial in range(6):
        name = f"loop_{rubber}_{trial}"
        report = run(write_model(name, text(uniform)), shared_dir / name)
        if report.ok:
            break
        [problem] = [str(p) for p in report.problems]
        points.append((uniform, float(problem.split("differ by ")[1].split(" m^2")[0])))
        if trial == 0:
            uniform = 1000.0
        else:
            (c0, v0), (c1, v1) = points[-2:]
            uniform = c1 - v1 * (c1 - c0) / (v1 - v0)
    print(f"loop {rubber}: fits with {uniform:.6g} W/m^3, refused {points}")
    assert report.ok
    # the first sweep, before any displacement, is far from fitting
    first = uniform * (points[1][1] - points[0][1]) / 1000.0
    assert abs(first) > 0.02 * 3 * given.get("alpha", ALPHA) * DT * 0.5


def test_a_source_that_reads_the_displacement(solve: Callable[..., Any]) -> None:
    """Heat and solid in one segregated group: the same as with the displacement form."""
    heat = _conditions(
        f"type: temperature, boundaries: x0, temperature: {T_REF + DT} K",
        f"type: temperature, boundaries: x1, temperature: {T_REF} K",
    )
    power = '{expression: "2e4[W/m^3] + 1e7[W/m^4]*displacement_x"}'
    heat += f"\n    sources: [{{type: heat_source, regions: body, power_density: {power}}}]"
    found = {}
    for form in ("mixed", "displacement"):
        given = {
            "options": f"options: {{formulation: {form}}}",
            "h": 0.05,
            "nu": 0.3,
            "steps": LOOP,
        }
        text = _model("2d", heat, _held(x0="x", y0="y"), **given)
        member, fields, _ = solve(f"loop_{form}", text)
        assert (member is not None) == (form == "mixed")
        found[form] = (fields["temperature"].maximum, fields["displacement"].maximum)
    print(f"loop: {found}")
    assert found["mixed"] == pytest.approx(found["displacement"], rel=1e-5)


# --------------------------------------------------------------------------------- rubber

RUBBER: dict[str, Any] = {
    "options": "options: {formulation: mixed, material_model: incompressible_neo_hookean}",
    "e": 1e6,
    "alpha": 1e-3,
}
THETA = 1 + 1e-3 * DT


def _root(function: Callable[[float], float], low: float, high: float) -> float:
    """Root of a function that changes sign once, by bisection."""
    sign = function(low) > 0
    for _ in range(200):
        middle = (low + high) / 2
        low, high = (middle, high) if (function(middle) > 0) == sign else (low, middle)
    return (low + high) / 2


def _principal(stretches: tuple[float, float, float], nu: float, axis: int, p: float) -> float:
    """Cauchy stress over E along an axis; elastic stretches, p over E."""
    volume = math.prod(stretches)
    mean = sum(s * s for s in stretches) / 3
    return volume ** (-5 / 3) * (stretches[axis] ** 2 - mean) / (2 * (1 + nu)) - p


def _side_free(held: float, across: int, nu: float) -> tuple[float, float]:
    """Elastic stretch y, free along ``across`` axes and ``held`` on the others, and p / E."""

    def pressure(y: float) -> float:  # of the free directions
        return _principal(stretches(y), nu, 0, 0.0)

    def stretches(y: float) -> tuple[float, float, float]:
        return (y, y, held) if across == 2 else (y, held, held)

    def volume(y: float) -> float:
        return math.prod(stretches(y)) - 1 + 3 * (1 - 2 * nu) * pressure(y)

    y = _root(volume, 0.5, 2.0)
    return y, pressure(y)


@pytest.mark.parametrize("case", ["3d", "earlier_step", "axisymmetric", "plane_strain"])
def test_free_expansion_of_rubber(case: str, solve: Callable[..., Any]) -> None:
    space = {"axisymmetric": "2d_axisymmetric", "plane_strain": "2d"}.get(case, "3d")
    held = {"x0": "x", "y0": "y", "z0": "z"} if space == "3d" else {"x0": "x", "y0": "y"}
    if case == "axisymmetric":
        held = {"y0": "z"}
    steps = "{type: stationary, physics: [heat]}, {type: stationary, physics: [solid]}"
    given = {**RUBBER, "steps": steps} if case == "earlier_step" else RUBBER
    text = _model(space, _heated(HOT["3d" if space == "3d" else "2d"]), _held(**held), **given)
    _, fields, _ = solve(f"rubber_{case}", text)
    stretch, stress = THETA, 0.0
    if case == "plane_strain":  # the thickness is held: F_e = (sqrt t, sqrt t, 1 / t)
        stretch, stress = THETA**1.5, 1e6 / 3 * (1 / THETA**2 - THETA)
    found = fields["displacement"].maximum
    print(f"rubber {case}: {found - stretch + 1:.1e}, {fields['pressure']}")
    assert found == pytest.approx(stretch - 1, rel=1e-9)
    for name, value in (("von_mises_stress", -stress), ("pressure", -stress / 3)):
        field = fields[name]
        assert (field.minimum, field.maximum) == pytest.approx((value, value), abs=1e-3)


@pytest.mark.parametrize("nu", [0.3, 0.499, 0.5])
def test_a_rubber_bar_held_at_both_ends(nu: float, solve: Callable[..., Any]) -> None:
    solid = _held(x0="x", x1="x", y0="y", z0="z")
    _, fields, forces = solve(
        f"held_{nu}".replace(".", "_"), _model("3d", _heated(HOT["3d"]), solid, nu=nu, **RUBBER)
    )
    y, p = _side_free(1 / THETA, 2, nu)
    axial = 1e6 * _principal((y, y, 1 / THETA), nu, 2, p)
    area = (y * THETA) ** 2 * 0.125
    print(f"held nu={nu}: {fields['cauchy_stress_xx']} against {axial}")
    stress, pressure = fields["cauchy_stress_xx"], fields["pressure"]
    assert (stress.minimum, stress.maximum) == pytest.approx((axial, axial), rel=1e-8)
    assert (pressure.minimum, pressure.maximum) == pytest.approx((1e6 * p,) * 2, rel=1e-8)
    assert fields["displacement"].maximum == pytest.approx((y * THETA - 1) * 0.5, rel=1e-9)
    assert forces["reaction_force_x", "x1"] == pytest.approx(axial * area, rel=1e-8)


def test_rubber_in_time(solve: Callable[..., Any]) -> None:
    """The uniform temperature rises by 10 K/s for 2 s; plane strain, free sides."""
    text = _model("2d", RAMP, _held(x0="x", y0="y"), steps=MARCH, **RUBBER)
    _, fields, _ = solve("rubber_ramp", text)
    assert fields["displacement"].maximum == pytest.approx(1.02**1.5 - 1, rel=1e-9)


@pytest.mark.parametrize("rubber", [False, True], ids=["linear", "rubber"])
def test_a_loop_at_a_uniform_temperature(rubber: bool, solve: Callable[..., Any]) -> None:
    """A good conductor heated by q0 + c u_x and cooled by h on its sides: a scalar equation."""
    given = {**RUBBER, "e": 1e6} if rubber else {**RUBBER, "e": 1e6, "options": MIXED}
    rate = 2e4  # W/m^4
    power = f'{{expression: "1e3[W/m^3] + {rate!r}[W/m^4]*displacement_x"}}'
    heat = _conditions(
        f"type: convection, boundaries: [{HOT['2d']}], heat_transfer_coefficient: 10 W/(m^2*K), "
        f"external_temperature: {T_REF} K"
    )
    heat += f"\n    sources: [{{type: heat_source, regions: body, power_density: {power}}}]"
    text = _model(
        "2d",
        heat,
        _held(x0="x", y0="y"),
        k="1e6 W/(m*K)",
        steps=LOOP.replace("1e-9", "1e-7"),
        **given,
    )
    _, fields, _ = solve(f"uniform_{rubber}", text)

    def stretch(rise: float) -> float:
        return (1 + 1e-3 * rise) ** 1.5 if rubber else 1 + 1.5e-3 * rise

    rise = _root(lambda r: 10 * 3 * r - 0.5 * (1e3 + rate * (stretch(r) - 1) / 2), 0.0, 60.0)
    print(f"uniform {rubber}: rise {fields['temperature'].maximum - T_REF} against {rise}")
    assert fields["temperature"].maximum - T_REF == pytest.approx(rise, rel=1e-4)
    assert fields["displacement"].maximum == pytest.approx(stretch(rise) - 1, rel=1e-4)


@pytest.mark.parametrize("rubber", [False, True], ids=["linear", "rubber"])
def test_two_materials(rubber: bool, solve: Callable[..., Any], shared_dir: Path) -> None:
    """Two pieces in a row, free along it and held across; the same pressure, so P1 has it."""
    from mpi4py import MPI

    mesh = shared_dir / "pieces.msh"
    if MPI.COMM_WORLD.rank == 0:
        _pieces(mesh)
    MPI.COMM_WORLD.barrier()
    laws = {"first": (1e-3, 0.5), "second": (5e-4, 0.45)}  # alpha, nu

    def alone(alpha: float, nu: float) -> tuple[float, float]:  # stretch and p / E
        if rubber:
            theta = 1 + alpha * DT
            y, p = _side_free(1 / theta, 1, nu)
            return y * theta, p
        shear = 4 / 3 / (2 * (1 + nu))
        p = shear * 3 * alpha * DT / (1 + shear * 3 * (1 - 2 * nu))
        return 1 + p / shear, p

    stretches = {name: alone(*law)[0] for name, law in laws.items()}
    pressures = {name: alone(*law)[1] for name, law in laws.items()}
    given = RUBBER if rubber else {**RUBBER, "options": MIXED}
    text = _model("2d", _heated(HOT["2d"]), _held(x0="x", y0="y", y1="y"), **given)
    text = text.replace("regions: [body]", "regions: [first, second]")
    lines = text.splitlines()
    source = next(i for i, line in enumerate(lines) if line.startswith("  source:"))
    lines[source] = f"  source: {{mesh: {mesh.name}}}"
    start, end = lines.index("materials:"), lines.index("physics:")
    lines[start:end] = ["materials:"] + [
        f"  {name}_material: {{regions: {name}, properties: {{youngs_modulus: "
        f"{1e6 * pressures['first'] / pressures[name]!r} Pa, poissons_ratio: {nu}, "
        f"thermal_expansion_coefficient: {alpha} 1/K, thermal_conductivity: 1 W/(m*K)}}}}"
        for name, (alpha, nu) in laws.items()
    ]
    _, fields, _ = solve(f"pieces_{rubber}", "\n".join(lines) + "\n")
    end_moves = 0.6 * (stretches["first"] - 1) + 0.4 * (stretches["second"] - 1)
    p = 1e6 * pressures["first"]
    pressure = fields["pressure"]
    print(f"pieces {rubber}: {fields['displacement'].maximum} {end_moves}, {pressure} {p}")
    assert fields["displacement"].maximum == pytest.approx(end_moves, rel=1e-9)
    assert (pressure.minimum, pressure.maximum) == pytest.approx((p, p), rel=1e-8)


def _pieces(path: Path) -> None:
    """Mesh [0, 0.6] and [0.6, 1] x [0, 0.5] m as two regions."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        first, second = occ.addRectangle(0, 0, 0, 0.6, 0.5), occ.addRectangle(0.6, 0, 0, 0.4, 0.5)
        occ.fragment([(2, first)], [(2, second)])
        occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [first], name="first")
        gmsh.model.addPhysicalGroup(2, [second], name="second")
        sides = {"x0": (0, 0.0), "x1": (0, 1.0), "y0": (1, 0.0), "y1": (1, 0.5)}
        for name, (axis, at) in sides.items():
            boxes = {
                tag: gmsh.model.getBoundingBox(1, tag) for _, tag in gmsh.model.getEntities(1)
            }
            tags = [
                t for t, b in boxes.items() if max(abs(b[axis] - at), abs(b[axis + 3] - at)) < 1e-5
            ]
            gmsh.model.addPhysicalGroup(1, tags, name=name)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.25)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_small_strains_of_rubber(solve: Callable[..., Any]) -> None:
    """Against the linear mixed form and the displacement neo-Hookean: differences of order dT.

    The bar held at both ends, nu = 0.3; its deformation is homogeneous, so the difference is
    that of the laws, which agree to first order in the strain.
    """
    others = {
        "linear": MIXED,
        "neo_hookean": "options: {material_model: neo_hookean}",
    }
    gaps: dict[str, list[float]] = {name: [] for name in others}
    for alpha in (1e-5, 1e-6):
        found = {}
        for name, options in {"rubber": RUBBER["options"], **others}.items():
            given = {**RUBBER, "options": options, "alpha": alpha, "nu": 0.3}
            text = _model("2d", _heated(HOT["2d"]), _held(x0="x", x1="x", y0="y"), **given)
            _, fields, forces = solve(f"small_{name}_{alpha:g}", text)
            found[name] = (forces["reaction_force_x", "x1"], fields["displacement"].maximum)
        for name, gap in gaps.items():
            pairs = zip(found[name], found["rubber"], strict=True)
            gap.append(max(abs(a / b - 1) for a, b in pairs))
    print(f"small strains: {gaps}")
    for coarse, fine in gaps.values():
        assert coarse < 5e-3
        assert coarse / fine == pytest.approx(10, rel=0.05)


@pytest.mark.parametrize(
    ("space", "nu", "divisions"),
    [("2d", 0.49, (4, 8, 16)), ("2d", 0.5, (4, 8, 16)), ("3d", 0.5, (3, 6))],
)
def test_mms_of_rubber(
    space: str,
    nu: float,
    divisions: tuple[int, ...],
    solve: Callable[..., Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stress and constraint of the test derive from the energy, and are given as loads."""
    import numpy as np
    import ufl

    dim = int(space[0])
    young, squeeze = 1.0, 0.2  # Pa
    shear, compliance = young / (2 * (1 + nu)), 3 * (1 - 2 * nu) / young

    def exact(x: Any) -> tuple[Any, Any]:
        s = ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
        moved = [0.025 * s, 0.015 * ufl.sin(ufl.pi * x[0]) * x[1] ** 2]
        if dim == 3:
            moved = [moved[0] * x[2], moved[1], 0.02 * s * x[2]]
        return ufl.as_vector(moved), squeeze * ufl.cos(ufl.pi * x[0]) * x[1]

    def loads(member: MixedMember) -> Any:
        mesh = member.context.mesh
        x = ufl.SpatialCoordinate(mesh)
        u, p_exact = exact(x)
        g = ufl.grad(u)
        rows = [[g[i, j] if i < dim and j < dim else 0 for j in range(3)] for i in range(3)]
        gradient = ufl.variable(ufl.Identity(3) + ufl.as_matrix(rows))
        p = ufl.variable(p_exact)
        s = ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
        theta = 1 + MMS_ALPHA * RISE * (s if dim == 2 else s * ufl.sin(ufl.pi * x[2]))
        elastic = gradient / theta
        volume = ufl.det(elastic)
        isochoric = volume ** (-2 / 3) * ufl.tr(elastic.T * elastic)
        energy = shear / 2 * (isochoric - 3) - p * (volume - 1) - compliance * p**2 / 2
        energy = theta**3 * energy
        stress = ufl.diff(energy, gradient)
        v, q = ufl.TestFunctions(member.forms.space)
        degree = {"quadrature_degree": 8}
        dx = ufl.dx(domain=mesh, metadata=degree)
        ds = ufl.ds(domain=mesh, metadata=degree)
        block = ufl.as_matrix([[stress[i, j] for j in range(dim)] for i in range(dim)])
        n = ufl.FacetNormal(mesh)
        return (
            -ufl.dot(ufl.div(block), v) * dx
            + ufl.dot(block * n, v) * ds
            + q * ufl.diff(energy, p) * dx
        )

    build = MixedMember.build

    def loaded(member: MixedMember) -> None:
        build(member)
        assert member.forms is not None
        member.forms.L += loads(member)

    monkeypatch.setattr(MixedMember, "build", loaded)
    heat, _, _ = _manufactured(dim, nu)
    one = {"x": "x/1[m]", "y": "y/1[m]", "z": "z/1[m]"}
    s = f"sin(pi*{one['x']})*sin(pi*{one['y']})"
    moved = [f"0.025*{s}", f"0.015*sin(pi*{one['x']})*({one['y']})^2"]
    if dim == 3:
        moved = [f"{moved[0]}*{one['z']}", moved[1], f"0.02*{s}*{one['z']}"]
    given = ", ".join(
        f'displacement_{a}: {{expression: "{m}*1[m]"}}' for a, m in zip("xyz", moved, strict=False)
    )
    held = ", ".join(f"{a}0, {a}1" for a in "xyz"[:dim]).replace("x0, x1", "x0")
    solid = _conditions(f"type: prescribed_displacement, boundaries: [{held}], {given}")
    errors = []
    for n in divisions:
        text = _model(
            space,
            heat,
            solid,
            nu=nu,
            size=f"[{', '.join(['1 m'] * dim)}]",
            h=1 / n,
            k="1 W/(m*K)",
            **{**RUBBER, "e": young, "alpha": MMS_ALPHA},
        )
        member, _, _ = solve(f"rubber_mms_{space}_{nu}_{n}".replace(".", "_"), text)
        errors.append(_errors(member, exact))
    h = np.log(1 / np.array(divisions))
    rates = [np.polyfit(h, np.log([e[i] for e in errors]), 1)[0] for i in (0, 1)]
    print(f"rubber MMS {space} nu={nu}: u {rates[0]:.2f}, p {rates[1]:.2f}, {errors}")
    assert rates[0] > 2.6  # 3.6 on the coarse 3D meshes
    assert rates[1] > 1.8

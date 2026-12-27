"""Thermal expansion of a mixed (displacement-pressure) solid, through ``omphys run`` (ADR 0037).

The constraint is tr(eps) + p / K = 3 alpha dT, so at nu = 0.5 the volume follows the
temperature alone.

- Thick cylinder with the steady radial temperature (2d_axisymmetric, u_z = 0 on both ends):
  displacement and pressure in L2 against the closed form (Timoshenko and Goodier, section
  150), von Mises stress at the bore and axial reaction, at nu = 0.3, 0.499 and 0.5.
- MMS (plane strain, 3D) with a temperature solved from its source: L2 rates 3 and 2.
- Free expansion at nu = 0.5: u = alpha dT x without stress, also with the temperature of
  an earlier step; in plane strain u = 1.5 alpha dT x and sigma_zz = -E alpha dT; in time.
- nu = 0.3: the solution of the displacement form.
- A body enclosed at nu = 0.5 has no solution, unless its mean temperature is the reference.
- Heat source that reads the displacement: the segregated loop with a mixed member.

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


def test_an_enclosed_incompressible_body(
    solve: Callable[..., Any], write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """It cannot grow; with a mean rise of zero it can deform, its pressure up to a constant."""
    solid = _conditions("type: fixed, boundaries: [x0, x1, y0, y1]")
    text = _model("2d", RAMP, solid, steps=MARCH)  # it starts at the reference temperature
    report = run(write_model("enclosed", text), shared_dir / "enclosed")
    assert not report.ok
    [problem] = [str(p) for p in report.problems]
    assert "its thermal expansion does not fit" in problem
    assert "at t = 0.5 s" in problem
    assert f"differ by {3 * ALPHA * 5.0 * 0.5:.6g} m^2" in problem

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


def test_a_source_that_reads_the_displacement(solve: Callable[..., Any]) -> None:
    """Heat and solid in one segregated group: the same as with the displacement form."""
    heat = _conditions(
        f"type: temperature, boundaries: x0, temperature: {T_REF + DT} K",
        f"type: temperature, boundaries: x1, temperature: {T_REF} K",
    )
    power = '{expression: "2e4[W/m^3] + 1e7[W/m^4]*displacement_x"}'
    heat += f"\n    sources: [{{type: heat_source, regions: body, power_density: {power}}}]"
    step = "{type: stationary, coupling_strategy: segregated, coupling: {tolerance: 1e-9}}"
    found = {}
    for form in ("mixed", "displacement"):
        given = {
            "options": f"options: {{formulation: {form}}}",
            "h": 0.05,
            "nu": 0.3,
            "steps": step,
        }
        text = _model("2d", heat, _held(x0="x", y0="y"), **given)
        member, fields, _ = solve(f"loop_{form}", text)
        assert (member is not None) == (form == "mixed")
        found[form] = (fields["temperature"].maximum, fields["displacement"].maximum)
    print(f"loop: {found}")
    assert found["mixed"] == pytest.approx(found["displacement"], rel=1e-5)

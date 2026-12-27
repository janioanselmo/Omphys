"""Thermal expansion (thermal stress), heat -> solid, through ``omphys run`` (ADR 0018).

- Free expansion, uniform temperature, on rollers: u = alpha dT x and no stress
  in 3D, plane stress and 2D axisymmetric; in plane strain u = (1 + nu) alpha dT x
  and the only stress is sigma_zz = -E alpha dT (von Mises E alpha dT). P1 is exact.
- Clamped bar (3D, both ends held axially, sides free): sigma_xx = -E alpha dT,
  so the von Mises stress is E alpha dT and the reaction on an end is
  E alpha dT A.
- Thick cylinder with the steady radial temperature between a hot bore and a
  cool outside (2D axisymmetric, plane strain by u_z = 0 on both ends): the
  radial displacement against the closed form (Timoshenko and Goodier, section
  150).
- Transient heat with a quasi-static solid: a uniform temperature rising
  linearly in time; at every step the displacement is alpha dT(t) x.
- Coupled MMS (plane strain): P1 -> 2, P2 -> 3, pointwise error off the nodes.

Every case runs with both coupling strategies; each check holds under
``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import BoundaryQuantity, FieldSummary
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

E, NU, ALPHA = 200e9, 0.3, 12e-6  # Pa, -, 1/K
T_REF, T_HOT = 293.15, 393.15  # K
STRATEGIES = ("segregated", "monolithic")
STEP = "coupling_strategy: {strategy}, solver: {{relative_tolerance: 1e-12}}"

BLOCK = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [{boundaries}]
  source: {{primitive: {primitive}, size: {size}, sides: {{{sides}}}}}
mesh: {{max_size: {max_size} m}}
materials:
  steel:
    regions: body
    properties:
      youngs_modulus: {e} Pa
      poissons_ratio: {nu}
      thermal_expansion_coefficient: {alpha} 1/K
      thermal_conductivity: 50 W/(m*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [{boundaries}], temperature: {t_hot} K}}
  solid:
    type: {solid}
    boundary_conditions:
{supports}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {t_ref} K
studies:
  main: {{steps: [{{type: stationary, {step}}}]}}
probes:
  corner: {{point: [{corner}]}}
"""

CASES = {  # space, solid type, primitive, size, sides, corner, supports
    "3d": (
        "3d",
        "solid_mechanics",
        "box",
        "[1 m, 0.5 m, 0.25 m]",
        {"x0": "xmin", "x1": "xmax", "y0": "ymin", "y1": "ymax", "z0": "zmin", "z1": "zmax"},
        "1 m, 0.5 m, 0.25 m",
        ("x", "y", "z"),
    ),
    "plane_strain": (
        "2d",
        "solid_mechanics",
        "rectangle",
        "[1 m, 0.5 m]",
        {"x0": "xmin", "x1": "xmax", "y0": "ymin", "y1": "ymax"},
        "1 m, 0.5 m",
        ("x", "y"),
    ),
    "plane_stress": (
        "2d",
        "solid_mechanics_plane_stress",
        "rectangle",
        "[1 m, 0.5 m]",
        {"x0": "xmin", "x1": "xmax", "y0": "ymin", "y1": "ymax"},
        "1 m, 0.5 m",
        ("x", "y"),
    ),
    "axisymmetric": (
        "2d_axisymmetric",
        "solid_mechanics",
        "rectangle",
        "[1 m, 0.5 m]",
        {"x0": "xmin", "x1": "xmax", "y0": "ymin", "y1": "ymax"},
        "1 m, 0.5 m",
        ("r", "z"),
    ),
}


def _block(name: str, case: str, strategy: str, clamped: bool = False) -> str:
    space, solid, primitive, size, sides, corner, axes = CASES[case]
    lines = []
    for axis, low in zip(axes, ("x0", "y0", "z0"), strict=False):
        if axis == "r":
            continue  # the axis (r = 0, xmin) needs no support: u_r = 0 by symmetry
        lines.append(
            f"      - {{type: prescribed_displacement, boundaries: {low}, "
            f"displacement_{axis}: 0 m}}"
        )
    if clamped:
        lines.append(
            "      - {type: prescribed_displacement, boundaries: x1, displacement_x: 0 m}"
        )
    if case == "axisymmetric":
        lines.append(
            "      - {type: prescribed_displacement, boundaries: x0, displacement_r: 0 m}"
        )
    return BLOCK.format(
        name=name,
        space=space,
        boundaries=", ".join(sides),
        primitive=primitive,
        size=size,
        sides=", ".join(f"{k}: {v}" for k, v in sides.items()),
        max_size=0.25,
        e=E,
        nu=NU,
        alpha=ALPHA,
        t_hot=T_HOT,
        solid=solid,
        supports="\n".join(lines),
        t_ref=T_REF,
        step=STEP.format(strategy=strategy),
        corner=corner,
    )


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], BoundaryQuantity], dict[str, FieldSummary], object]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q for q in report.result.boundary_quantities}
    fields = {f"{f.physics}.{f.name}": f for f in report.result.fields}
    return forces, fields, report.result


def _corner(probe_rows: Callable[[Path], list[dict[str, str]]], out: Path) -> list[float]:
    row = probe_rows(out / "main_solid_probes.csv")[-1]
    return [float(v) for k, v in row.items() if k.startswith("displacement[")]


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("case", sorted(CASES))
def test_free_expansion(
    case: str,
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"free_{case}_{strategy}"
    _, fields, _ = _run(write_model(name, _block(name, case, strategy)), shared_dir / name)
    strain = ALPHA * (T_HOT - T_REF)
    if case == "plane_strain":
        strain *= 1 + NU
    corner = _corner(probe_rows, shared_dir / name)
    size = [1.0, 0.5, 0.25]
    print(f"free {case} {strategy}: corner {corner}")
    for value, length in zip(corner, size, strict=False):
        assert value == pytest.approx(strain * length, rel=1e-9)
    von_mises = fields["solid.von_mises_stress"]
    expected = E * ALPHA * (T_HOT - T_REF) if case == "plane_strain" else 0.0
    print(f"free {case} {strategy}: von Mises {von_mises.minimum} .. {von_mises.maximum} Pa")
    assert von_mises.maximum == pytest.approx(expected, abs=1e-6 * E * ALPHA * 100)
    assert von_mises.minimum == pytest.approx(expected, abs=1e-6 * E * ALPHA * 100)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_a_free_translation_is_an_error(
    strategy: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The coupled solid needs its supports too: without them the matrix is singular."""
    name = f"unsupported_{strategy}"
    lines = _block(name, "plane_strain", strategy).splitlines()
    text = "\n".join(line for line in lines if "displacement_y" not in line)
    report = run(write_model(name, text), shared_dir / name)
    assert not report.ok
    [problem] = [str(p) for p in report.problems]
    assert "physics solid: region body can move without deforming (translation along y)" in problem


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_clamped_bar(
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"clamped_{strategy}"
    text = _block(name, "3d", strategy, clamped=True)
    forces, fields, _ = _run(write_model(name, text), shared_dir / name)
    stress = E * ALPHA * (T_HOT - T_REF)
    von_mises = fields["solid.von_mises_stress"]
    reaction = forces[("reaction_force_x", "x1")]
    print(
        f"clamped {strategy}: von Mises {von_mises.maximum} Pa (E alpha dT {stress}), "
        f"reaction {reaction.value} N (E alpha dT A {stress * 0.125})"
    )
    assert von_mises.minimum == pytest.approx(stress, rel=1e-9)
    assert von_mises.maximum == pytest.approx(stress, rel=1e-9)
    # The support pushes the end back into the bar: -x on the x1 end.
    assert reaction.value == pytest.approx(-stress * 0.5 * 0.25, rel=1e-9)
    assert forces[("reaction_force_x", "x0")].value == pytest.approx(stress * 0.125, rel=1e-9)
    corner = _corner(probe_rows, shared_dir / name)
    lateral = (1 + NU) * ALPHA * (T_HOT - T_REF)  # sigma_xx < 0 widens the section
    assert corner[0] == pytest.approx(0.0, abs=1e-15)
    assert corner[1] == pytest.approx(lateral * 0.5, rel=1e-9)
    assert corner[2] == pytest.approx(lateral * 0.25, rel=1e-9)


A, B, T_A, T_B = 0.1, 0.2, 393.15, 293.15  # m, m, K, K (T_REF = T_B)

CYLINDER = """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [wall]
  boundaries: [bore, outside, bottom, top]
  source:
    primitive: rectangle
    origin: [{a} m, 0 m]
    size: [{t} m, 0.02 m]
    sides: {{bore: xmin, outside: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: {size} m}}
materials:
  steel:
    regions: wall
    properties:
      youngs_modulus: {e} Pa
      poissons_ratio: {nu}
      thermal_expansion_coefficient: {alpha} 1/K
      thermal_conductivity: 50 W/(m*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: bore, temperature: {t_a} K}}
      - {{type: temperature, boundaries: outside, temperature: {t_b} K}}
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_z: 0 m}}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {t_b} K
studies:
  main: {{steps: [{{type: stationary, {step}}}]}}
probes:
{probes}
"""

RADII = [0.1, 0.125, 0.15, 0.175, 0.2]


def _cylinder_displacement(r: float) -> float:
    """u_r of the long thick cylinder (plane strain) with the logarithmic temperature."""
    lam = E * NU / ((1 + NU) * (1 - 2 * NU))
    mu = E / (2 * (1 + NU))
    beta = (3 * lam + 2 * mu) * ALPHA
    d, log = T_A - T_B, math.log(B / A)
    k = (1 + NU) / (1 - NU) * ALPHA

    def dt(x: float) -> float:
        return d * (1 - math.log(x / A) / log)

    def integral(x: float) -> float:  # int_a^x dT r dr
        return d * ((x**2 - A**2) / 2 - (x**2 / 2 * math.log(x / A) - (x**2 - A**2) / 4) / log)

    def radial(x: float, c1: float, c2: float) -> float:  # sigma_r
        p = k * integral(x) / x
        dp = k * (dt(x) - integral(x) / x**2)
        return (
            (lam + 2 * mu) * (dp + c1 - c2 / x**2) + lam * (p / x + c1 + c2 / x**2) - beta * dt(x)
        )

    # sigma_r is affine in (c1, c2): zero at both radii.
    s0a, s0b = radial(A, 0, 0), radial(B, 0, 0)
    s1a, s1b = radial(A, 1, 0) - s0a, radial(B, 1, 0) - s0b
    s2a, s2b = radial(A, 0, 1) - s0a, radial(B, 0, 1) - s0b
    det = s1a * s2b - s1b * s2a
    c1 = (-s0a * s2b + s0b * s2a) / det
    c2 = (-s1a * s0b + s1b * s0a) / det
    return k * integral(r) / r + c1 * r + c2 / r


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_thick_cylinder_radial_temperature(
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"cylinder_{strategy}"
    probes = "\n".join(f"  p{i}: {{point: [{r} m, 0.01 m]}}" for i, r in enumerate(RADII))
    text = CYLINDER.format(
        name=name,
        a=A,
        t=B - A,
        size=0.0025,
        e=E,
        nu=NU,
        alpha=ALPHA,
        t_a=T_A,
        t_b=T_B,
        step=STEP.format(strategy=strategy),
        probes=probes,
    )
    _run(write_model(name, text), shared_dir / name)
    rows = probe_rows(shared_dir / name / "main_solid_probes.csv")
    worst = axial = 0.0
    for row in rows:
        r = RADII[int(row["probe"].removeprefix("p"))]
        exact = _cylinder_displacement(r)
        value = float(row["displacement[0] [m]"])
        worst = max(worst, abs(value / exact - 1))
        axial = max(axial, abs(float(row["displacement[1] [m]"])))
    print(f"cylinder {strategy}: u_r largest relative error {worst:.2e}, |u_z| {axial:.1e} m")
    assert axial < 1e-9  # zero by symmetry; u_r is about 1e-4 m
    assert worst < 1e-5


TRANSIENT = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [body]
  boundaries: [x0, x1, y0, y1]
  source:
    primitive: rectangle
    size: [1 m, 0.5 m]
    sides: {{x0: xmin, x1: xmax, y0: ymin, y1: ymax}}
mesh: {{max_size: 0.25 m}}
materials:
  steel:
    regions: body
    properties:
      youngs_modulus: {e} Pa
      poissons_ratio: {nu}
      thermal_expansion_coefficient: {alpha} 1/K
      thermal_conductivity: 50 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {{temperature: {t_ref} K}}
    boundary_conditions:
      - type: temperature
        boundaries: [x0, x1, y0, y1]
        temperature: {{expression: "{t_ref}[K] + 10[K/s]*t"}}
    sources:
      - {{type: heat_source, regions: body, power_density: 10 W/m^3}}
  solid:
    type: solid_mechanics_plane_stress
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: x0, displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: y0, displacement_y: 0 m}}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {t_ref} K
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 2 s, step: 0.5 s}}, {step}}}
probes:
  corner: {{point: [1 m, 0.5 m]}}
"""


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_transient_heat_quasi_static_solid(
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"transient_{strategy}"
    text = TRANSIENT.format(
        name=name, e=E, nu=NU, alpha=ALPHA, t_ref=T_REF, step=STEP.format(strategy=strategy)
    )
    _run(write_model(name, text), shared_dir / name)
    rows = probe_rows(shared_dir / name / "main_solid_probes.csv")
    times = sorted({float(r["time [s]"]) for r in rows})
    assert times[-1] == pytest.approx(2.0)
    assert len(times) >= 4
    for row in rows:
        t = float(row["time [s]"])
        strain = ALPHA * 10.0 * t
        assert float(row["displacement[0] [m]"]) == pytest.approx(strain, rel=1e-9, abs=1e-18)
        assert float(row["displacement[1] [m]"]) == pytest.approx(
            strain * 0.5, rel=1e-9, abs=1e-18
        )
    print(f"transient {strategy}: instants {times}")


# Coupled MMS, plane strain, unit square. lambda = mu = 1 Pa (E = 2.5 Pa, nu = 0.25),
# alpha = 1e-3 1/K, k = 1 W/(m K). With s = sin(pi X) sin(pi Y), q = cos(pi X) cos(pi Y):
#   T = T0 + a s,  u = c (s, s),  T_ref = T0;
#   -div sigma = -(lambda + mu) grad div u - mu lap u + (3 lambda + 2 mu) alpha grad T.
MMS_A, MMS_C, MMS_ALPHA = 100.0, 0.1, 1e-3  # K, m, 1/K
X, Y = "(x/1[m])", "(y/1[m])"

MMS = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [body]
  boundaries: [sides]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{sides: [xmin, xmax, ymin, ymax]}}}}
mesh: {{max_size: {max_size} m}}
materials:
  m:
    regions: body
    properties:
      youngs_modulus: 2.5 Pa
      poissons_ratio: 0.25
      thermal_expansion_coefficient: {alpha} 1/K
      thermal_conductivity: 1 W/(m*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: sides, temperature: 300 K}}
    sources:
      - type: heat_source
        regions: body
        power_density: {{expression: "{heat}"}}
  solid:
    type: solid_mechanics
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: fixed, boundaries: sides}}
    sources:
      - type: body_force
        regions: body
        force_density_x: {{expression: "{fx}"}}
        force_density_y: {{expression: "{fy}"}}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: 300 K
studies:
  main: {{steps: [{{type: stationary, {step}}}]}}
probes:
{probes}
"""

PLANE_POINTS = [(0.13 + 0.25 * i, 0.17 + 0.25 * j) for i in range(4) for j in range(4)]


def _mms_sources() -> tuple[str, str, str]:
    lam = mu = 1.0
    pi2 = math.pi**2
    s = f"sin(pi*{X})*sin(pi*{Y})"
    q = f"cos(pi*{X})*cos(pi*{Y})"
    beta = (3 * lam + 2 * mu) * MMS_ALPHA * MMS_A * math.pi
    heat = f"{2 * pi2 * MMS_A!r}*{s}*1[W/m^3]"
    common = f"{(lam + mu) * MMS_C * pi2!r}*({s} - {q}) + {2 * mu * MMS_C * pi2!r}*{s}"
    fx = f"({common} + {beta!r}*cos(pi*{X})*sin(pi*{Y}))*1[N/m^3]"
    fy = f"({common} + {beta!r}*sin(pi*{X})*cos(pi*{Y}))*1[N/m^3]"
    return heat, fx, fy


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize(("degree", "divisions"), [(1, (8, 16, 32)), (2, (4, 8, 16))])
def test_coupled_mms(
    strategy: str,
    degree: int,
    divisions: tuple[int, ...],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    import numpy as np

    heat, fx, fy = _mms_sources()
    probes = "\n".join(
        f"  p{i}: {{point: [{x} m, {y} m]}}" for i, (x, y) in enumerate(PLANE_POINTS)
    )
    errors = []
    for n in divisions:
        name = f"mms_{strategy}_p{degree}_{n}"
        text = MMS.format(
            name=name,
            max_size=1 / n,
            alpha=MMS_ALPHA,
            degree=degree,
            heat=heat,
            fx=fx,
            fy=fy,
            step=STEP.format(strategy=strategy),
            probes=probes,
        )
        _run(write_model(name, text), shared_dir / name)
        error = 0.0
        for row in probe_rows(shared_dir / name / "main_solid_probes.csv"):
            x, y = PLANE_POINTS[int(row["probe"].removeprefix("p"))]
            exact = MMS_C * math.sin(math.pi * x) * math.sin(math.pi * y)
            for i in (0, 1):
                error = max(error, abs(float(row[f"displacement[{i}] [m]"]) - exact))
        errors.append(error)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"thermal stress MMS {strategy} P{degree}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(degree + 1, abs=0.3), (rate, errors)

"""Thermal expansion of a hyperelastic solid (heat -> solid, ``omphys run``).

The thermal strain enters by the multiplicative split ``F = F_e F_theta``,
``F_theta = (1 + alpha dT) I`` (``omphys_solid`` formulation). A rubber-like
material (E = 1 MPa, nu = 0.3) heated by 100 K with alpha = 1e-3 1/K: a 10 %
thermal stretch, so the large-deformation terms matter. The deformations below
are homogeneous, so P1 is exact and the closed forms hold to round-off:

- Free expansion on rollers: the stretch is 1 + alpha dT exactly and there is no
  stress, in 3D, plane stress and 2d_axisymmetric; in plane strain the
  thickness is held, so the in-plane stretch is the root of sigma_xx = 0 and the
  only stress is the Cauchy sigma_zz (von Mises |sigma_zz|).
- Bar held axially at both ends, sides free (3D): F = diag(1, b, b), the lateral
  stretch b from P22 = 0, the nominal stress P11 = theta^2 P_e11 (the
  reaction over the reference area) and the Cauchy sigma11 = P11 / b^2 (von
  Mises).

Neo-Hookean and Saint Venant-Kirchhoff, both coupling strategies. Then a
non-uniform temperature: the thick cylinder of ``test_thermal_expansion.py``
(alpha = 12e-6 1/K, strains of 1e-3) with the neo-Hookean model matches the
linear closed form to the order of the strains. Each check holds under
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

E, NU, ALPHA = 1.0e6, 0.3, 1e-3  # Pa, -, 1/K
LAM = E * NU / ((1 + NU) * (1 - 2 * NU))
MU = E / (2 * (1 + NU))
T_REF, T_HOT = 293.15, 393.15  # K
THETA = 1 + ALPHA * (T_HOT - T_REF)  # thermal stretch, 1.1
STRATEGIES = ("segregated", "monolithic")
MODELS = ("neo_hookean", "saint_venant_kirchhoff")
STEP = (
    "coupling_strategy: {strategy}, "
    "solver: {{relative_tolerance: 1e-12, absolute_tolerance: 1e-14, max_iterations: 50}}"
)

BLOCK = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [{boundaries}]
  source: {{primitive: {primitive}, size: {size}, sides: {{{sides}}}}}
mesh: {{max_size: 0.25 m}}
materials:
  rubber:
    regions: body
    properties:
      youngs_modulus: {e!r} Pa
      poissons_ratio: {nu!r}
      thermal_expansion_coefficient: {alpha!r} 1/K
      thermal_conductivity: 1 W/(m*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [{boundaries}], temperature: {t_hot!r} K}}
  solid:
    type: {solid}
    options: {{material_model: {model}}}
    boundary_conditions:
{supports}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {t_ref!r} K
studies:
  main: {{steps: [{{type: stationary, {step}}}]}}
probes:
  corner: {{point: [{corner}]}}
"""

CASES = {  # space, solid type, primitive, size, sides, corner, axes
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
SIZE = (1.0, 0.5, 0.25)  # m


def _block(name: str, case: str, model: str, strategy: str, clamped: bool = False) -> str:
    space, solid, primitive, size, sides, corner, axes = CASES[case]
    lines = []
    for axis, low in zip(axes, ("x0", "y0", "z0"), strict=False):
        if axis == "r":
            continue  # the axis needs u_r = 0, below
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
        e=E,
        nu=NU,
        alpha=ALPHA,
        t_hot=T_HOT,
        solid=solid,
        model=model,
        supports="\n".join(lines),
        t_ref=T_REF,
        step=STEP.format(strategy=strategy),
        corner=corner,
    )


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], BoundaryQuantity], dict[str, FieldSummary]]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q for q in report.result.boundary_quantities}
    fields = {f"{f.physics}.{f.name}": f for f in report.result.fields}
    return forces, fields


def _corner(probe_rows: Callable[[Path], list[dict[str, str]]], out: Path) -> list[float]:
    row = probe_rows(out / "main_solid_probes.csv")[-1]
    return [float(v) for k, v in row.items() if k.startswith("displacement[")]


def _newton(function: Callable[[float], float], start: float) -> float:
    """Root of a scalar function by Newton's method with a central-difference slope."""
    x = start
    for _ in range(100):
        h = 1e-7 * max(abs(x), 1.0)
        slope = (function(x + h) - function(x - h)) / (2 * h)
        step = function(x) / slope
        x -= step
        if abs(step) < 1e-15 * max(abs(x), 1.0):
            break
    return x


def _plane_strain_free(model: str) -> tuple[float, float]:
    """In-plane stretch and Cauchy sigma_zz of free expansion in plane strain (F_zz = 1).

    ``F_e = diag(a, a, c)``, ``c = 1 / theta``, from ``sigma_xx = 0``.
    """
    c = 1 / THETA
    if model == "neo_hookean":
        a = math.sqrt(_newton(lambda q: MU * (q - 1) + LAM * math.log(q * c), 1.0))
        volume = a * a * c
        szz = (MU * (c * c - 1) + LAM * math.log(volume)) / volume
    else:  # S11 = lam (2 E11 + E33) + 2 mu E11 = 0
        e33 = (c * c - 1) / 2
        e11 = -LAM * e33 / (2 * LAM + 2 * MU)
        a = math.sqrt(1 + 2 * e11)
        volume = a * a * c
        szz = c * c * (LAM * (2 * e11 + e33) + 2 * MU * e33) / volume
    return THETA * a, szz


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("case", sorted(CASES))
def test_free_expansion_of_a_hyperelastic_body(
    case: str,
    model: str,
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"hyper_free_{case}_{model}_{strategy}"
    text = _block(name, case, model, strategy)
    _, fields = _run(write_model(name, text), shared_dir / name)
    corner = _corner(probe_rows, shared_dir / name)
    stretch, stress = (THETA, 0.0) if case != "plane_strain" else _plane_strain_free(model)
    vm = fields["solid.von_mises_stress"]
    print(
        f"hyperelastic free {case} {model} {strategy}: corner {corner}, stretch "
        f"{stretch!r}, von Mises {vm.minimum!r} .. {vm.maximum!r} (exact {abs(stress)!r})"
    )
    for value, length in zip(corner, SIZE, strict=False):
        assert value == pytest.approx((stretch - 1) * length, rel=1e-9)
    assert vm.minimum == pytest.approx(abs(stress), abs=1e-8 * E)
    assert vm.maximum == pytest.approx(abs(stress), abs=1e-8 * E)
    if case == "plane_strain":
        szz = fields["solid.cauchy_stress_zz"]
        assert (szz.minimum, szz.maximum) == pytest.approx((stress, stress), rel=1e-8)
    if case == "plane_stress":  # the plate thickens freely too
        thickness = fields["solid.out_of_plane_stretch"]
        assert (thickness.minimum, thickness.maximum) == pytest.approx((THETA, THETA), rel=1e-12)


def _held_bar(model: str) -> tuple[float, float, float]:
    """Lateral stretch b, nominal P11 and Cauchy sigma11 of the bar held at both ends.

    ``F = diag(1, b, b)``, ``F_e = diag(c, y, y)`` with ``c = 1 / theta``, ``y = b c``.
    """
    c = 1 / THETA
    if model == "neo_hookean":  # P_e22 = 0: mu (y^2 - 1) + lam ln(c y^2) = 0
        y = math.sqrt(_newton(lambda q: MU * (q - 1) + LAM * math.log(c * q), 1.0))
        piola = MU * (c - 1 / c) + LAM * math.log(c * y * y) / c
    else:  # S22 = lam (E11 + 2 E22) + 2 mu E22 = 0
        e11 = (c * c - 1) / 2
        e22 = -LAM * e11 / (2 * LAM + 2 * MU)
        y = math.sqrt(1 + 2 * e22)
        piola = c * (LAM * (e11 + 2 * e22) + 2 * MU * e11)
    lateral = y / c
    nominal = THETA**2 * piola  # J_s P_e F_s^-T
    return lateral, nominal, nominal / lateral**2


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("model", MODELS)
def test_bar_held_at_both_ends(
    model: str,
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"hyper_held_{model}_{strategy}"
    text = _block(name, "3d", model, strategy, clamped=True)
    forces, fields = _run(write_model(name, text), shared_dir / name)
    lateral, nominal, cauchy = _held_bar(model)
    area = SIZE[1] * SIZE[2]
    vm = fields["solid.von_mises_stress"]
    sxx = fields["solid.cauchy_stress_xx"]
    reaction = forces[("reaction_force_x", "x1")].value
    corner = _corner(probe_rows, shared_dir / name)
    print(
        f"hyperelastic held bar {model} {strategy}: reaction {reaction!r} vs {nominal * area!r},"
        f" sigma_xx {sxx.minimum!r} vs {cauchy!r}, lateral stretch {lateral!r}, corner {corner}"
    )
    assert cauchy < 0  # compressed
    assert (sxx.minimum, sxx.maximum) == pytest.approx((cauchy, cauchy), rel=1e-9)
    assert (vm.minimum, vm.maximum) == pytest.approx((-cauchy, -cauchy), rel=1e-9)
    assert reaction == pytest.approx(nominal * area, rel=1e-9)
    assert forces[("reaction_force_x", "x0")].value == pytest.approx(-nominal * area, rel=1e-9)
    assert corner[0] == pytest.approx(0.0, abs=1e-14)
    assert corner[1] == pytest.approx((lateral - 1) * SIZE[1], rel=1e-9)
    assert corner[2] == pytest.approx((lateral - 1) * SIZE[2], rel=1e-9)


A, B, T_A, T_B = 0.1, 0.2, 393.15, 293.15  # m, m, K, K
STEEL_E, STEEL_ALPHA = 200e9, 12e-6  # Pa, 1/K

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
mesh: {{max_size: 0.0025 m}}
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
    options: {{material_model: neo_hookean}}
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
    """u_r of the long thick cylinder (plane strain, linear) with the logarithmic temperature."""
    lam = STEEL_E * NU / ((1 + NU) * (1 - 2 * NU))
    mu = STEEL_E / (2 * (1 + NU))
    beta = (3 * lam + 2 * mu) * STEEL_ALPHA
    d, log = T_A - T_B, math.log(B / A)
    k = (1 + NU) / (1 - NU) * STEEL_ALPHA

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

    s0a, s0b = radial(A, 0, 0), radial(B, 0, 0)
    s1a, s1b = radial(A, 1, 0) - s0a, radial(B, 1, 0) - s0b
    s2a, s2b = radial(A, 0, 1) - s0a, radial(B, 0, 1) - s0b
    det = s1a * s2b - s1b * s2a
    c1 = (-s0a * s2b + s0b * s2a) / det
    c2 = (-s1a * s0b + s1b * s0a) / det
    return k * integral(r) / r + c1 * r + c2 / r


def test_thick_cylinder_with_small_strains_matches_the_linear_closed_form(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = "hyper_cylinder"
    probes = "\n".join(f"  p{i}: {{point: [{r} m, 0.01 m]}}" for i, r in enumerate(RADII))
    text = CYLINDER.format(
        name=name,
        a=A,
        t=B - A,
        e=STEEL_E,
        nu=NU,
        alpha=STEEL_ALPHA,
        t_a=T_A,
        t_b=T_B,
        step=STEP.format(strategy="monolithic"),
        probes=probes,
    )
    _run(write_model(name, text), shared_dir / name)
    worst = 0.0
    for row in probe_rows(shared_dir / name / "main_solid_probes.csv"):
        r = RADII[int(row["probe"].removeprefix("p"))]
        worst = max(worst, abs(float(row["displacement[0] [m]"]) / _cylinder_displacement(r) - 1))
    print(f"hyperelastic cylinder: u_r largest relative difference to the linear form {worst:.2e}")
    assert worst < 2e-3  # the strains are about 1e-3

"""Prestressed natural frequencies through ``omphys run`` (ADR 0051, verification items 5 and 6).

An ``eigenfrequency`` step with ``prestress: previous`` after a ``stationary`` one
solves ``(K + K_sigma) phi = omega^2 M phi`` with the geometric stiffness of the
stationary stress (linear elasticity) or ``K_T(u_0) phi = omega^2 M phi`` with the
tangent at the stationary solution (hyperelastic).

- Pinned-pinned beam, plane stress strip ``L = 1 m``, ``h = 20 mm``, ``nu = 0``, P2,
  on a half beam (symmetry at mid-span; the pinned end carries a roller on the
  middle third of its edge and the axial load on the outer thirds, as in the
  buckling test). Euler-Bernoulli: ``omega^2 = omega_0^2 (1 - P / P_cr)``, exact
  for the first mode; tension raises the frequency, compression lowers it.
  Checked against ``P_cr = pi^2 E I / L^2`` and against the load factor of a
  ``buckling`` step on the same mesh (``P / P_cr = 1 / lambda_1``).
- The column at its own buckling load (the reference load times ``lambda_1``):
  ``omega_1 -> 0`` through the ``previous`` path, the same critical load as the
  ``buckling`` step.
- With Rayleigh damping and ``damped: true``: ``C = a_M M + b_K K_0``, ``K_0`` the stiffness
  of the unloaded beam, against the closed form of the sine mode.
- Beyond the buckling load: a negative ``omega^2``, flagged ``unstable``, with no
  frequency and a note.
- Saint Venant-Kirchhoff (the hyperelastic path, item 6): the tangent gives the
  frequencies and the buckling factor of the linear path to the order of the
  prestrain.
- Refusal: a hyperelastic solid in an ``eigenfrequency`` step without prestress.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, sweep

pytestmark = pytest.mark.integration

E = 200e9  # Pa
RHO = 7850.0  # kg/m^3
H = 0.02  # m
L = 1.0  # m
EI = E * H**3 / 12  # N m^2 per metre of depth
P_CR = math.pi**2 * EI / L**2  # N per metre of depth, pinned-pinned
OMEGA_0 = (math.pi / L) ** 2 * math.sqrt(EI / (RHO * H))  # rad/s, first bending mode
LOADED = 2 * H / 3  # m, the loaded part of the end edge

BEAM = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [low, middle, high]
  boundaries: [roller, loaded, centre]
  source:
    shapes:
      a: {{primitive: rectangle, size: [{half} m, {t} m]}}
      b: {{primitive: rectangle, size: [{half} m, {t} m], origin: [0 m, {t} m]}}
      c: {{primitive: rectangle, size: [{half} m, {t} m], origin: [0 m, {t2} m]}}
    regions: {{low: a, middle: b, high: c}}
    boundaries:
      roller: [b.xmin]
      loaded: [a.xmin, c.xmin]
      centre: [a.xmax, b.xmax, c.xmax]
mesh: {{max_size: 0.005 m}}
materials:
  steel:
    regions: [low, middle, high]
    properties: {{youngs_modulus: {e} Pa, poissons_ratio: 0, density: {rho} kg/m^3}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: 2}}
{options}    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: roller, displacement_y: 0 m}}
      - {{type: traction, boundaries: loaded, traction_x: {traction!r} Pa}}
      - {{type: prescribed_displacement, boundaries: centre, displacement_x: 0 m}}
studies:
  beam:
    steps:
      - {{type: stationary}}
{steps}"""

FREE = "      - {type: eigenfrequency, modes: 2, normalization: max}\n"
PRESTRESSED = "      - {type: eigenfrequency, modes: 2, normalization: max, prestress: previous}\n"
BUCKLING = "      - {type: buckling, modes: 1}\n"
SVK = "    options: {material_model: saint_venant_kirchhoff}\n"


def _traction(ratio: float) -> float:
    """Edge traction (Pa, positive compresses) giving the axial force ``ratio * P_cr``."""
    return ratio * P_CR / LOADED


def _beam(name: str, traction: float, steps: str, options: str = "") -> str:
    return BEAM.format(
        name=name,
        half=L / 2,
        t=H / 3,
        t2=2 * H / 3,
        e=E,
        rho=RHO,
        options=options,
        traction=traction,
        steps=steps,
    )


def test_a_sweep_keeps_the_modes_of_both_steps(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The free and the prestressed frequency of each load, neither in place of the other."""
    name = "beam_sweep"
    text = _beam(name, 1.0, FREE + PRESTRESSED + BUCKLING)
    assert text.count("traction_x: 1.0 Pa") == 1
    text = text.replace("traction_x: 1.0 Pa", "traction_x: $load")
    low, high = _traction(0.25), _traction(0.5)
    text += (
        f"parameters: {{load: {low!r} Pa}}\n"
        f"sweep: {{parameters: {{load: [{low!r} Pa, {high!r} Pa]}}, "
        'results: ["mode.solid.1.*", "mode.solid.2.frequency"]}\n'
    )
    report = sweep(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    first, second = (
        {key: entry["value"] for key, entry in point["results"].items()}
        for point in report.summary["points"]
    )
    free, loaded = "mode.solid.1.frequency@beam.2", "mode.solid.1.frequency@beam.3"
    factor = "mode.solid.1.load_factor@beam.4"
    print(first, second)
    assert first[free] == pytest.approx(second[free], rel=1e-9)
    assert first[factor] == pytest.approx(2 * second[factor], rel=1e-7)
    for point, ratio in ((first, 0.25), (second, 0.5)):
        assert point[factor] == pytest.approx(1 / ratio, rel=1e-2)
        # omega^2 = omega_0^2 (1 - P / P_cr)
        assert (point[loaded] / point[free]) ** 2 == pytest.approx(1 - 1 / point[factor], rel=1e-3)
        assert point["mode.solid.1.effective_mass_y@beam.3"] > 0
    assert report.unmatched == ("mode.solid.2.frequency",)
    assert "mode.solid.2.frequency@beam.2, mode.solid.2.frequency@beam.3" in " ".join(
        report.summary["notes"]
    )


def _run(write_model: Callable[[str, str], Path], out: Path, name: str, text: str) -> Any:
    report = run(write_model(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report


def _first(report: Any, step: int) -> Any:
    """The first mode of step ``step``."""
    return next(m for m in report.result.modes if m.step == step and m.number == 1)


@pytest.mark.parametrize("ratio", [-0.5, 0.5])
def test_axial_load_moves_the_first_frequency_as_euler_bernoulli(
    write_model: Callable[[str, str], Path], shared_dir: Path, ratio: float
) -> None:
    name = f"beam_{'tension' if ratio < 0 else 'compression'}"
    text = _beam(name, _traction(ratio), FREE + PRESTRESSED + BUCKLING)
    report = _run(write_model, shared_dir, name, text)
    free, loaded, buckled = _first(report, 2), _first(report, 3), _first(report, 4)
    assert free.residual < 1e-6 and loaded.residual < 1e-6 and loaded.flag == ""  # slender
    measured = loaded.eigenvalue / free.eigenvalue
    factor = buckled.eigenvalue  # P_cr / P of this mesh, negative in tension
    print(
        f"P/P_cr {ratio}: omega_0 {math.sqrt(free.eigenvalue)!r} rad/s (Euler-Bernoulli "
        f"{OMEGA_0!r}), omega^2/omega_0^2 {measured!r}, 1 - P/P_cr {1 - ratio}, "
        f"1 - 1/lambda_1 {1 - 1 / factor!r}; lambda_1 {factor!r}"
    )
    assert math.sqrt(free.eigenvalue) == pytest.approx(OMEGA_0, rel=2e-3)
    assert measured == pytest.approx(1 - ratio, rel=5e-3)  # continuum P_cr: -0.34 %
    assert measured == pytest.approx(1 - 1 / factor, rel=1e-4)
    assert (measured > 1) is (ratio < 0)  # tension raises, compression lowers
    [settings, prestressed, _] = report.manifest["engine"]["eigensolver"]
    assert (settings["step"], prestressed["step"]) == (2, 3)
    entry = next(m for m in report.manifest["modes"] if m["step"] == 3 and m["mode"] == 1)
    assert entry["frequency"] == pytest.approx(math.sqrt(loaded.eigenvalue) / (2 * math.pi))


DAMPED = (
    "      - {type: eigenfrequency, modes: 2, normalization: max, prestress: previous, "
    "damped: true}\n"
)


@pytest.mark.parametrize("options", ["", SVK], ids=["linear", "svk"])
@pytest.mark.parametrize("ratio", [0.5, 1.5])
@pytest.mark.parametrize("part", ["mass", "both"])
def test_rayleigh_damping_about_a_prestress(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    options: str,
    ratio: float,
    part: str,
) -> None:
    """``lambda^2 + (a_M + b_K w0^2) lambda + w0^2 (1 - P / P_cr) = 0`` of Euler-Bernoulli.

    The sine is a mode of the beam with and without the axial load, and the damping is that
    of the unloaded beam: ``b_K w0^2``, not ``b_K w0^2 (1 - P / P_cr)``.
    """
    if options and ratio > 1:
        pytest.skip("the stationary step of a nonlinear beam beyond its buckling load")
    a_m, b_k = 0.05 * OMEGA_0, (0.2 / OMEGA_0 if part == "both" else 0.0)
    name = f"damped_{part}_{'svk' if options else 'linear'}_{ratio:g}".replace(".", "_")
    text = _beam(name, _traction(ratio), DAMPED, options).replace(
        "    boundary_conditions:",
        f"    damping: {{rayleigh: {{mass: {a_m!r} 1/s, stiffness: {b_k!r} s}}}}\n"
        "    boundary_conditions:",
    )
    report = _run(write_model, shared_dir, name, text)
    entry = report.manifest["modes"][0]
    found = complex(entry["eigenvalue_real"], entry["eigenvalue_imaginary"])
    half = (a_m + b_k * OMEGA_0**2) / 2
    inside = half**2 - OMEGA_0**2 * (1 - ratio)
    exact = -half + (math.sqrt(inside) if inside > 0 else 1j * math.sqrt(-inside))
    print(f"{name}: {found!r}, Euler-Bernoulli {exact!r}")
    assert found == pytest.approx(exact, rel=1e-2 if ratio < 1 else 2e-2)
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == ("quadratic" if b_k else "symmetric_definite")
    assert entry["flag"] == ("unstable" if ratio > 1 else "")


def test_damped_modes_of_a_loaded_beam_around_a_frequency(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The same modes as those found from the slowest one up."""
    damping = "    damping: {rayleigh: {stiffness: 1e-4 s}}\n    boundary_conditions:"
    found = []
    for name, step in (("up", "modes: 4"), ("near", "modes: 2, around: 150 Hz")):
        text = _beam(f"damped_{name}", _traction(0.5), DAMPED.replace("modes: 2", step))
        text = text.replace("    boundary_conditions:", damping)
        report = run(write_model(f"damped_{name}", text), shared_dir / f"damped_{name}")
        assert report.ok, [str(p) for p in report.problems]
        found.append(
            [complex(m["eigenvalue_real"], m["eigenvalue_imaginary"])
             for m in report.manifest["modes"]]
        )  # fmt: skip
    target = 2j * math.pi * 150
    nearest = sorted(sorted(found[0], key=lambda r: abs(r - target))[:2], key=abs)
    print(f"up {found[0]}, near {found[1]}")
    assert found[1] == pytest.approx(nearest, rel=1e-6)


def test_the_buckling_load_through_prestress_gives_zero_frequency(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    reference = _traction(0.5)
    name = "column_reference"
    factor = _first(
        _run(write_model, shared_dir, name, _beam(name, reference, BUCKLING)), 2
    ).eigenvalue
    name = "column_critical"
    text = _beam(name, factor * reference, FREE + PRESTRESSED)
    report = _run(write_model, shared_dir, name, text)
    free, critical = _first(report, 2), _first(report, 3)
    ratio = critical.eigenvalue / free.eigenvalue
    print(
        f"column at lambda_1 = {factor!r} times the reference: omega_1^2/omega_0^2 {ratio!r}, "
        f"second {_mode(report, 3, 2).eigenvalue / free.eigenvalue!r}"
    )
    assert abs(ratio) < 1e-6
    assert _mode(report, 3, 2).eigenvalue > free.eigenvalue  # the next mode stays stable


def _mode(report: Any, step: int, number: int) -> Any:
    return next(m for m in report.result.modes if m.step == step and m.number == number)


def test_beyond_the_buckling_load_the_mode_is_unstable(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "beam_beyond"
    text = _beam(name, _traction(1.5), FREE + PRESTRESSED + BUCKLING)
    report = _run(write_model, shared_dir, name, text)
    free, first, factor = _first(report, 2), _first(report, 3), _first(report, 4).eigenvalue
    ratio = first.eigenvalue / free.eigenvalue
    print(
        f"P = 1.5 P_cr: omega_1^2/omega_0^2 {ratio!r}, 1 - 1/lambda_1 {1 - 1 / factor!r}, "
        f"Euler-Bernoulli -0.5; flag {first.flag}"
    )
    assert first.eigenvalue < 0 and first.flag == "unstable" and first.frequency is None
    assert ratio == pytest.approx(-0.5, rel=2e-2)  # P_cr of the continuum is lower
    assert ratio == pytest.approx(1 - 1 / factor, rel=1e-3)
    entry = next(m for m in report.manifest["modes"] if m["step"] == 3 and m["mode"] == 1)
    assert entry["frequency"] is None and entry["flag"] == "unstable"
    assert any("unstable under this prestress" in n for n in report.result.info["notes"])


def test_saint_venant_kirchhoff_tangent_matches_the_linear_path(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    traction = _traction(0.5)
    found = {}
    for label, options in (("linear", ""), ("svk", SVK)):
        name = f"beam_{label}"
        report = _run(
            write_model, shared_dir, name, _beam(name, traction, PRESTRESSED + BUCKLING, options)
        )
        found[label] = (_first(report, 2).eigenvalue, _first(report, 3).eigenvalue)
    (omega2, factor), (omega2_svk, factor_svk) = found["linear"], found["svk"]
    strain = 0.5 * P_CR / (H * E)
    print(
        f"prestrain {strain:.3g}: omega^2 linear {omega2!r}, SVK {omega2_svk!r} "
        f"(relative {(omega2_svk - omega2) / omega2:.3g}); lambda_1 linear {factor!r}, "
        f"SVK {factor_svk!r} (relative {(factor_svk - factor) / factor:.3g})"
    )
    assert omega2_svk == pytest.approx(omega2, rel=20 * strain)
    assert factor_svk == pytest.approx(factor, rel=20 * strain)


def test_a_hyperelastic_solid_needs_prestress_for_its_modes(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "svk_unloaded_modes"
    report = run(write_model(name, _beam(name, 0.0, FREE, SVK)), shared_dir / name)
    assert not report.ok
    text = " ".join(str(p) for p in report.problems)
    assert "it has nonlinear terms; solve its modes about the previous step's solution" in text
    assert "prestress: previous" in text

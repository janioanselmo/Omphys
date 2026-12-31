r"""Pennes bioheat against closed forms (ADR 0032, item 4), through ``omphys run``.

With :math:`h_v = \omega_b \rho_b c_b`, :math:`m^2 = h_v / k` and the equilibrium
:math:`T_{eq} = T_a + Q_{met}/h_v`, :math:`\theta = T - T_{eq}` satisfies
:math:`\theta'' = m^2 \theta` in steady 1D. A muscle-like slab (k = 0.5 W/(m·K),
:math:`\omega_b` = 5e-4 1/s, :math:`Q_{met}` = 700 W/m³, blood 1050 kg/m³ and
3617 J/(kg·K), :math:`T_a` = 37 °C; :math:`1/m` = 16.2 mm), its core
(:math:`x = L`) insulated:

- **skin at a fixed temperature** :math:`T_s`:
  :math:`\theta = \theta_0 \cosh(m(L - x)) / \cosh(mL)`, and the consistent heat
  flow out through the skin :math:`-k \theta_0 m \tanh(mL)` (W/m² in 1D);
- **deep tissue** (:math:`mL` = 12): :math:`\theta = \theta_0 e^{-mx}`, the half-space
  solution, to 1e-6 K over the half next to the skin;
- **convection at the skin** (h, :math:`T_\infty`):
  :math:`\theta = A \cosh(m(L - x))`,
  :math:`A = h \theta_\infty / (h \cosh(mL) + k m \sinh(mL))`.

Transient, with :math:`\beta = h_v / (\rho c_p)`:

- **lumped** (insulated, uniform start :math:`T_0`):
  :math:`T = T_{eq} + (T_0 - T_{eq}) e^{-\beta t}`, exact in space, so the error
  is the time scheme's: order 1 for backward Euler and 2 for Crank-Nicolson,
  measured over three steps; and the long-time (steady) limit is :math:`T_{eq}`. With
  adaptive steps (ADR 0023) the error at the end falls as the tolerance to the power
  p/(p + 1), 1/2 and 2/3;
- **decay of a sine** (faces held at :math:`T_{eq}`):
  :math:`T = T_{eq} + a\, e^{-(\beta + \alpha \pi^2/L^2) t} \sin(\pi x / L)`,
  :math:`\alpha = k/(\rho c_p)`: the substitution :math:`T - T_{eq} = e^{-\beta t} w`
  turns Pennes into the heat equation in :math:`w`;
- **modes of a perfused tissue carried along** at :math:`v` (faces held):
  :math:`\lambda_n = \beta + \alpha (n \pi / L)^2 + v^2 / (4 \alpha)` (ADR 0051).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K, OMEGA, Q_MET = 0.5, 5.0e-4, 700.0  # W/(m*K), 1/s, W/m^3
RHO_B, C_B, T_A = 1050.0, 3617.0, 310.15  # kg/m^3, J/(kg*K), K
RHO, C_P = 1090.0, 3421.0  # kg/m^3, J/(kg*K) of the tissue
H_V = OMEGA * RHO_B * C_B  # W/(m^3*K)
M = math.sqrt(H_V / K)  # 1/m
T_EQ = T_A + Q_MET / H_V  # K
BETA = H_V / (RHO * C_P)  # 1/s

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [muscle]
  boundaries: [skin, core]
  source: {{primitive: interval, size: [{length!r} m], sides: {{skin: xmin, core: xmax}}}}
mesh: {{max_size: {max_size!r} m}}
materials:
  muscle:
    regions: muscle
    properties:
      thermal_conductivity: 0.5 W/(m*K)
      density: 1090 kg/m^3
      heat_capacity: 3421 J/(kg*K)
      blood_perfusion_rate: 5e-4 1/s
      metabolic_heat: 700 W/m^3
physics:
  tissue:
    type: bioheat
    discretization: {{degree: 2}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
{conditions}{initial}studies:
  main: {{steps: [{step}]}}
probes:
  across: {{line: {{from: [0 m], to: [{length!r} m], points: 41}}}}
  middle: {{point: [{middle!r} m]}}
"""


def _model(
    name: str,
    length: float,
    *,
    conditions: tuple[str, ...] = (),
    initial: str = "",
    step: str = "{type: stationary}",
    max_size: float | None = None,
) -> str:
    lines = "".join(f"      - {c}\n" for c in conditions)
    return MODEL.format(
        name=name,
        length=length,
        middle=length / 2,
        max_size=max_size if max_size is not None else length / 40,
        conditions=f"    boundary_conditions:\n{lines}" if conditions else "",
        initial=f"    initial: {{temperature: {initial}}}\n" if initial else "",
        step=step,
    )


def _probe(
    rows: list[dict[str, str]], name: str, time: float | None = None
) -> list[tuple[float, float]]:
    """(x, T) of a probe, at the last instant (or at ``time``), in x order."""
    times = sorted({float(r["time [s]"]) for r in rows})
    wanted = times[-1] if time is None else time
    found = [
        (float(r["x [m]"]), float(r["temperature [K]"]))
        for r in rows
        if r["probe"] == name and float(r["time [s]"]) == pytest.approx(wanted)
    ]
    return sorted(found)


def _solve(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    name: str,
    text: str,
) -> tuple[list[dict[str, str]], dict[str, float]]:
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    flows = {
        e["boundary"]: e["value"]
        for e in report.manifest.get("boundary_quantities", [])
        if e["name"] == "heat_flow" and "time" not in e
    }
    parameters = report.manifest["physics"]["tissue"]["parameters"]
    assert parameters["arterial_temperature"] == {"value": pytest.approx(T_A), "unit": "K"}
    return probe_rows(out / "main_tissue_probes.csv"), flows


SKIN = 34.0 + 273.15  # K


@pytest.mark.parametrize("length", [0.02, 12 / M])
def test_steady_slab_with_fixed_skin_temperature(
    length: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"skin_{round(length * 1e3)}mm"
    condition = "{type: temperature, boundaries: skin, temperature: 34 degC}"
    rows, flows = _solve(
        write_model,
        shared_dir,
        probe_rows,
        name,
        _model(name, length, conditions=(condition,), max_size=5e-4),
    )
    theta_0 = SKIN - T_EQ
    worst = 0.0
    for x, t in _probe(rows, "across"):
        exact = T_EQ + theta_0 * math.cosh(M * (length - x)) / math.cosh(M * length)
        worst = max(worst, abs(t - exact))
        if M * length > 10 and x <= length / 2:  # deep tissue: the half-space solution
            assert t == pytest.approx(T_EQ + theta_0 * math.exp(-M * x), abs=1e-6)
    flow = -K * theta_0 * M * math.tanh(M * length)  # W/m^2, positive leaving
    print(f"{name}: max |T - exact| {worst:.2e} K; skin flow {flows['skin']:.6f} vs {flow:.6f}")
    assert worst < 1e-5
    assert flows["skin"] == pytest.approx(flow, rel=1e-6)
    assert flows["core"] == pytest.approx(0.0, abs=1e-9)


def test_steady_slab_with_convection_at_the_skin(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    length, h, t_inf = 0.03, 10.0, 25.0 + 273.15
    condition = (
        "{type: convection, boundaries: skin, heat_transfer_coefficient: 10 W/(m^2*K), "
        "external_temperature: 25 degC}"
    )
    rows, flows = _solve(
        write_model,
        shared_dir,
        probe_rows,
        "convection",
        _model("convection", length, conditions=(condition,)),
    )
    amplitude = h * (t_inf - T_EQ) / (h * math.cosh(M * length) + K * M * math.sinh(M * length))
    worst = max(
        abs(t - (T_EQ + amplitude * math.cosh(M * (length - x))))
        for x, t in _probe(rows, "across")
    )
    skin = T_EQ + amplitude * math.cosh(M * length)
    print(f"convection: max |T - exact| {worst:.2e} K; skin {skin:.6f} K")
    assert worst < 1e-5
    assert flows["skin"] == pytest.approx(h * (skin - t_inf), rel=1e-6)


T_0 = 30.0 + 273.15  # K
LUMPED_END = 1000.0  # s


def _lumped(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    scheme: str,
    dt: float,
    end: float = LUMPED_END,
) -> float:
    name = f"lumped_{scheme}_{round(dt)}"
    step = f"{{type: transient, span: {{end: {end!r} s, step: {dt!r} s}}, scheme: {scheme}}}"
    text = _model(name, 0.01, initial="30 degC", step=step, max_size=0.005)
    rows, _ = _solve(write_model, shared_dir, probe_rows, name, text)
    [(_, t)] = _probe(rows, "middle")
    for _, value in _probe(rows, "across"):  # uniform: no gradient ever appears
        assert value == pytest.approx(t, abs=1e-9)
    return t


@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1.0), ("crank_nicolson", 2.0)])
def test_lumped_decay_and_the_order_of_the_time_scheme(
    scheme: str,
    order: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    exact = T_EQ + (T_0 - T_EQ) * math.exp(-BETA * LUMPED_END)
    steps = (100.0, 50.0, 25.0)
    errors = [
        abs(_lumped(write_model, shared_dir, probe_rows, scheme, dt) - exact) for dt in steps
    ]
    rates = [math.log2(errors[i] / errors[i + 1]) for i in range(2)]
    print(f"lumped {scheme}: errors {errors} K, rates {rates}")
    assert rates[-1] == pytest.approx(order, abs=0.1)
    assert errors[-1] < (2e-2 if order == 1 else 5e-4)


@pytest.mark.parametrize(
    ("scheme", "tolerances", "order"),
    [("backward_euler", (1e-5, 1e-6, 1e-7), 1), ("crank_nicolson", (1e-7, 1e-8, 1e-9), 2)],
)
def test_lumped_decay_with_adaptive_steps(
    scheme: str,
    tolerances: tuple[float, ...],
    order: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """The error follows the tolerance; exact: the exponential of the perfusion alone.

    The tolerance is of the local error of a step, relative to the 310 K of the field. A step of
    order p is then ``~ tol^(1/(p + 1))`` and what the steps add up to ``~ tol^(p/(p + 1))``.
    """
    exact = T_EQ + (T_0 - T_EQ) * math.exp(-BETA * LUMPED_END)
    errors, taken = [], []
    for tolerance in tolerances:
        name = f"adaptive_{scheme}_{tolerance:g}"
        step = (
            f"{{type: transient, span: {{end: {LUMPED_END!r} s, step: {LUMPED_END!r} s}}, "
            f"scheme: {scheme}, adaptive: {{tolerance: {tolerance}}}}}"
        )
        text = _model(name, 0.02, initial=f"{T_0!r} K", step=step, max_size=0.01)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        rows = probe_rows(shared_dir / name / "main_tissue_probes.csv")
        [(_, value)] = _probe(rows, "middle")
        errors.append(abs(value - exact))
        taken.append(report.result.info["time_steps"])
    rates = [
        math.log(errors[i] / errors[i + 1]) / math.log(tolerances[i] / tolerances[i + 1])
        for i in range(2)
    ]
    print(f"lumped adaptive {scheme}: errors {errors} K, steps {taken}, exponents {rates}")
    assert rates[-1] == pytest.approx(order / (order + 1), abs=0.1)
    assert taken[0] < taken[1] < taken[2]


def test_lumped_long_transient_reaches_the_steady_equilibrium(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    end = 40.0 / BETA  # e^-40 of the initial gap is left
    t = _lumped(write_model, shared_dir, probe_rows, "backward_euler", end / 200, end)
    assert t == pytest.approx(T_EQ, abs=1e-9)


def test_decay_of_a_sine_profile(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    length, amplitude, end = 0.02, 2.0, 300.0
    alpha = K / (RHO * C_P)
    rate = BETA + alpha * math.pi**2 / length**2
    held = f"{{type: temperature, boundaries: [skin, core], temperature: {T_EQ!r} K}}"
    initial = f'{{expression: "{T_EQ!r}[K] + {amplitude!r}[K]*sin(pi*x/{length!r}[m])"}}'
    step = "{type: transient, span: {end: 300 s, step: 2 s}, scheme: crank_nicolson}"
    rows, _ = _solve(
        write_model,
        shared_dir,
        probe_rows,
        "sine",
        _model("sine", length, conditions=(held,), initial=initial, step=step, max_size=5e-4),
    )
    decay = math.exp(-rate * end)
    worst = max(
        abs(t - (T_EQ + amplitude * decay * math.sin(math.pi * x / length)))
        for x, t in _probe(rows, "across")
    )
    print(f"sine: decay {decay:.6f}, max |T - exact| {worst:.2e} K")
    assert worst < 1e-4 * amplitude


def test_decay_rates_of_a_perfused_tissue_that_moves(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    length, alpha = 0.03, K / (RHO * C_P)
    velocity = 8 * alpha / length  # v L / alpha = 8
    text = _model(
        "moving_modes",
        length,
        conditions=("{type: temperature, boundaries: [skin, core], temperature: 37 degC}",),
        step="{type: eigenvalue, modes: 3}",
    ).replace(
        "studies:",
        f"    sources:\n      - {{type: advection, velocity_x: {velocity!r} m/s}}\nstudies:",
    )
    report = run(write_model("moving_modes", text), shared_dir / "moving_modes")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    found = [m.eigenvalue for m in report.result.modes]
    exact = [
        BETA + alpha * (n * math.pi / length) ** 2 + velocity**2 / (4 * alpha) for n in (1, 2, 3)
    ]
    print(f"moving tissue: {found}, exact {exact}")
    [note] = [n for n in report.manifest["engine"]["notes"] if "Péclet" in n]
    assert note.startswith("physics ") and "SUPG on" in note and "far off" not in note
    assert found == pytest.approx(exact, rel=1e-5)
    assert all(m.imaginary == 0 for m in report.result.modes)


def test_moving_tissue_with_terms_that_read_the_temperature(
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
    shared_dir: Path,
) -> None:
    """A perfusion table and a SAR in T, both flat, give the constants' result with SUPG."""
    moving = "      - {type: advection, velocity_x: 1e-4 m/s}\n"
    absorbed = "      - {type: specific_absorption_rate, specific_absorption_rate: %s}\n"
    text = _model(
        "moving",
        0.03,
        conditions=("{type: temperature, boundaries: [skin, core], temperature: 34 degC}",),
    )
    table = (
        "blood_perfusion_rate:\n        table:\n          temperature: [200 K, 400 K]\n"
        "          value: [5e-4 1/s, 5e-4 1/s]"
    )
    found = {}
    for name, rate in (
        ("flat", "1 W/kg"),
        ("read", '{expression: "1[W/kg] + 0[W/kg/K]*temperature"}'),
    ):
        sources = f"    sources:\n{moving}{absorbed % rate}studies:"
        model = text.replace("name: moving", f"name: {name}").replace("studies:", sources)
        if name == "read":
            model = model.replace("blood_perfusion_rate: 5e-4 1/s", table)
        report = run(write_model(name, model), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        found[name] = _probe(probe_rows(shared_dir / name / "main_tissue_probes.csv"), "across")
    assert max(abs(a[1] - b[1]) for a, b in zip(found["flat"], found["read"], strict=True)) < 1e-8

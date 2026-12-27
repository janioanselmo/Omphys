"""Equations with ``mass`` (e_a) in transient steps, by generalized-alpha (ADR 0028, PR 7).

``e_a u_tt + d_a u_t - div(c grad u) + beta . grad u + a u = f`` through ``omphys run``:

- Standing waves on a line and a square against the closed form of a mode: the wave equation,
  the telegraph equation (``damping``), Klein-Gordon (``absorption``) and both; order 2 in
  time for ``rho_inf`` 1 and 0.5, with an initial velocity.
- MMS in time (order 2) and in space (P1 -> 2, P2 -> 3) with every coefficient, prescribed
  values that move and a boundary flux with absorption; on a line, a square and an
  axisymmetric body; with a cubic term and with an absorption that varies in time (Newton).
- Energy: kinetic + stored + dissipated = work to round-off; the consistent boundary flow.
- Two densities (``by_region``), a periodic travelling wave, Rayleigh damping, the general
  and the weak form, adaptive steps.
- Plane elasticity as two coupled equations against ``solid_mechanics`` with inertia.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]

LINE = """\
  space: 1d
  regions: [body]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}"""
SQUARE = """\
  space: 2d
  regions: [body]
  boundaries: [left, right, low, high]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, low: ymin, high: ymax}"""
RING = """\
  space: 2d_axisymmetric
  regions: [body]
  boundaries: [right, low, high]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {right: xmax, low: ymin, high: ymax}"""
MODEL = """\
schema_version: 1
name: {name}
geometry:
{geometry}
mesh: {{max_size: {h} m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: {degree}}}
{extra}    equation:
      form: {form}
      field: u
      unit: 1
      source_unit: 1/m^2
{equation}
    initial: {{u: {start}, u_rate: {rate}}}
    boundary_conditions: [{conditions}]
{constraints}studies:
  main:
    steps:
      - type: transient
        span: {{end: {end!r} s, step: {step!r} s}}
        spectral_radius: {radius}{adaptive}
output:
  region_integrals:
    error: {{expression: "({exact} - u)^2", physics: eq}}
"""


def _text(expression: str) -> str:
    return f'{{expression: "{expression}"}}'


def _model(name: str, coefficients: str, **given: Any) -> str:
    values: dict[str, Any] = {
        "geometry": LINE,
        "h": 0.1,
        "degree": 3,
        "extra": "",
        "form": "coefficient",
        "equation": f"      coefficients: {{{coefficients}}}",
        "start": 0,
        "rate": "0 1/s",
        "conditions": "{type: dirichlet, boundaries: [left, right], u: 0}",
        "constraints": "",
        "radius": 1,
        "adaptive": "",
        **given,
    }
    return MODEL.format(name=name, **values)


def _run(write: Write, out: Path, name: str, coefficients: str, **given: Any) -> Any:
    report = run(write(name, _model(name, coefficients, **given)), out / name)
    assert report.ok, [str(p) for p in report.problems]
    return report


def _error(report: Any) -> float:
    """L2 norm of the error at the end."""
    return math.sqrt(_at_the_end(report)["error"])


def _largest_error(out: Path) -> float:
    """Largest L2 norm of the error over the steps."""
    with (out / "main_eq_regions.csv").open(encoding="utf-8") as file:
        rows = [row for row in csv.DictReader(file) if row["quantity"] == "error"]
    return math.sqrt(max(float(row["value"]) for row in rows))


def _at_the_end(report: Any) -> dict[str, float]:
    """The region integrals at the last instant (they are listed in time order)."""
    return {q.name: q.value for q in report.result.region_quantities}


def _rates(errors: list[float]) -> list[float]:
    return [math.log2(a / b) for a, b in itertools.pairwise(errors)]


def _energies(report: Any) -> list[dict[str, float]]:
    [entry] = report.manifest["engine"]["dynamics"]
    return list(entry["energies"])


# ------------------------------------------------------------------------- standing waves

WAVES = {  # e_a, d_a, c, a
    "wave": (4.0, 0.0, 9.0, 0.0),
    "telegraph": (4.0, 3.0, 9.0, 0.0),
    "klein_gordon": (4.0, 0.0, 9.0, 50.0),
    "damped_klein_gordon": (4.0, 3.0, 9.0, 50.0),
}


def _mode(e: float, d: float, c: float, a: float, squares: int, speed: float) -> tuple[str, float]:
    """Amplitude in time of the mode ``sin(pi x)...`` from 1 at ``speed``, and its period."""
    slow = d / (2 * e)
    omega = math.sqrt((c * squares * math.pi**2 + a) / e - slow**2)
    text = (
        f"exp(-{slow!r}[1/s]*t)*(cos({omega!r}[1/s]*t)"
        f" + {(slow + speed) / omega!r}*sin({omega!r}[1/s]*t))"
    )
    return text, 2 * math.pi / omega


def _coefficients(e: float, d: float, c: float, a: float) -> str:
    text = f"mass: {e} s^2/m^2, diffusion: {c}"
    text += f", damping: {d} s/m^2" if d else ""
    return text + (f", absorption: {a} 1/m^2" if a else "")


@pytest.mark.parametrize("radius", [1, 0.5])
@pytest.mark.parametrize("kind", list(WAVES))
def test_standing_waves_on_a_line(
    write_model: Write, shared_dir: Path, kind: str, radius: float
) -> None:
    amplitude, period = _mode(*WAVES[kind], 1, speed=2.0)
    errors = []
    for count in (20, 40, 80):
        report = _run(
            write_model,
            shared_dir,
            f"{kind}_{radius}_{count}",
            _coefficients(*WAVES[kind]),
            start=_text("sin(pi*x/1[m])"),
            rate=_text("2[1/s]*sin(pi*x/1[m])"),
            exact=f"{amplitude}*sin(pi*x/1[m])",
            end=1.3 * period,
            step=1.3 * period / count,
            radius=radius,
        )
        errors.append(_error(report))
    print(f"{kind}, rho {radius}: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.1)
    assert errors[-1] < 2e-2


def test_a_damped_membrane(write_model: Write, shared_dir: Path) -> None:
    """The mode (1, 1) of the square; time and P2 mesh refined together."""
    given = WAVES["damped_klein_gordon"]
    amplitude, period = _mode(*given, 2, speed=0.0)
    shape = "sin(pi*x/1[m])*sin(pi*y/1[m])"
    errors = []
    for h, count in ((0.2, 20), (0.1, 40), (0.05, 80)):
        report = _run(
            write_model,
            shared_dir,
            f"membrane_{count}",
            _coefficients(*given),
            geometry=SQUARE,
            conditions="{type: dirichlet, boundaries: [left, right, low, high], u: 0}",
            h=h,
            degree=2,
            start=_text(shape),
            exact=f"{amplitude}*{shape}",
            end=period,
            step=period / count,
        )
        errors.append(_error(report))
    print(f"membrane: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.15)


# ------------------------------------------------------------------------------------ MMS

E, D, C, B, A, Q = 2.0, 1.5, 3.0, 4.0, 5.0, 2.5
"""Mass, damping, diffusion, convection along x, absorption and boundary absorption."""


def _manufactured(
    shape: str,
    slope: str,
    laplacian: str,
    time: tuple[str, str, str],
    *,
    absorption: tuple[str, str] = (f"{A} 1/m^2", f"{A}[1/m^2]"),
    line: bool = True,
) -> dict[str, Any]:
    """Coefficients, data and exact text of ``u = T(t) S(x)`` (``time``: T, T', T'')."""
    amount, rate, change = time
    exact = f"({amount})*({shape})"
    source = (
        f"{E}[s^2/m^2]*({change})*({shape}) + {D}[s/m^2]*({rate})*({shape})"
        f" - {C}*({amount})*({laplacian}) + {B}[1/m]*({amount})*({slope})"
        f" + ({absorption[1]})*({exact})"
    )
    others = "left" if line else "left, low, high"
    flux = f"{C}*({amount})*({slope}) + {Q}[1/m]*({exact})"
    zero = "0[s]"
    return {
        "coefficients": (
            f"mass: {E} s^2/m^2, damping: {D} s/m^2, diffusion: {C}, absorption: {absorption[0]}, "
            f"convection: [{', '.join([f'{B} 1/m', '0 1/m'][: 1 if line else 2])}], "
            f"source: {_text(source)}"
        ),
        "conditions": (
            f"{{type: dirichlet, boundaries: [{others}], u: {_text(exact)}}}, "
            f"{{type: flux, boundaries: right, flux: {_text(flux)}, absorption: {Q} 1/m}}"
        ),
        "start": _text(exact.replace("*t)", f"*{zero})").replace("t/1[s]", "0")),
        "rate": _text(f"({rate})*({shape})".replace("*t)", f"*{zero})")),
        "exact": exact,
    }


SWING = ("sin(3[1/s]*t)", "3[1/s]*cos(3[1/s]*t)", "-9[1/s^2]*sin(3[1/s]*t)")
RAMP = ("t/1[s]", "1[1/s]", "0[1/s^2]")
CASES: dict[str, dict[str, Any]] = {
    "line": {},
    "varying_absorption": {
        "absorption": (_text(f"{A}[1/m^2]*(1 + t/1[s])"), f"{A}[1/m^2]*(1 + t/1[s])")
    },
    "cubic": {"absorption": (_text(f"{A}[1/m^2]*u^2"), "CUBE")},
}


@pytest.mark.parametrize("radius", [1, 0.5])
@pytest.mark.parametrize("case", list(CASES))
def test_mms_in_time(write_model: Write, shared_dir: Path, case: str, radius: float) -> None:
    """A shape that P2 holds exactly, so all the error is of the time step."""
    shape = "1 + x/1[m] + (x/1[m])^2"
    options = dict(CASES[case])
    if case == "cubic":
        square = f"(({SWING[0]})*({shape}))^2"
        options["absorption"] = (options["absorption"][0], f"{A}[1/m^2]*{square}")
    data = _manufactured(shape, "(1 + 2*x/1[m])/1[m]", "2/1[m^2]", SWING, **options)
    errors = []
    for count in (20, 40, 80):
        report = _run(
            write_model,
            shared_dir,
            f"time_{case}_{radius}_{count}",
            degree=2,
            end=1.0,
            step=1 / count,
            radius=radius,
            **data,
        )
        errors.append(_error(report))
    print(f"MMS in time, {case}, rho {radius}: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.15)
    [entry] = report.manifest["engine"]["dynamics"]
    assert entry["nonlinear"] == (case != "line")
    assert not entry["energy_conserving"]  # convection


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 3.0)])
def test_mms_in_space(write_model: Write, shared_dir: Path, degree: int, rate: float) -> None:
    """A field linear in time, which the scheme holds exactly; on the square."""
    shape = "sin(2*x/1[m])*cos(3*y/1[m])"
    slope = "2*cos(2*x/1[m])*cos(3*y/1[m])/1[m]"
    data = _manufactured(shape, slope, f"-13*{shape}/1[m^2]", RAMP, line=False)
    errors = []
    for h in (0.2, 0.1, 0.05):
        report = _run(
            write_model,
            shared_dir,
            f"space_{degree}_{h}",
            geometry=SQUARE,
            h=h,
            degree=degree,
            end=1.0,
            step=0.1,
            **data,
        )
        errors.append(_error(report))
    print(f"MMS in space, P{degree}: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(rate, abs=0.25)


def test_mms_in_time_of_an_axisymmetric_body(write_model: Write, shared_dir: Path) -> None:
    shape = "1 + (r/1[m])^2 + z/1[m]"
    amount, rate, change = SWING
    exact = f"{amount}*({shape})"
    source = (
        f"{E}[s^2/m^2]*({change})*({shape}) + {D}[s/m^2]*({rate})*({shape})"
        f" - {4 * C}[1/m^2]*{amount}"
    )
    errors = []
    for count in (20, 40, 80):
        report = _run(
            write_model,
            shared_dir,
            f"axisymmetric_{count}",
            f"mass: {E} s^2/m^2, damping: {D} s/m^2, diffusion: {C}, source: {_text(source)}",
            geometry=RING,
            h=0.25,
            degree=2,
            conditions=(
                f"{{type: dirichlet, boundaries: [low, high], u: {_text(exact)}}}, "
                f"{{type: flux, boundaries: right, flux: {_text(f'{2 * C}[1/m]*{amount}')}}}"
            ),
            rate=_text(f"3[1/s]*({shape})"),
            exact=exact,
            end=1.0,
            step=1 / count,
        )
        errors.append(_error(report))
    print(f"axisymmetric: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.1)


# ----------------------------------------------------------------------- energy and flows


def test_the_energy_balance_and_the_boundary_flow(write_model: Write, shared_dir: Path) -> None:
    """Free, damped and pushed by a source: the balance closes to round-off with rho_inf 1."""
    e, d, c, a = WAVES["damped_klein_gordon"]
    slow = d / (2 * e)
    omega = math.sqrt((c * math.pi**2 + a) / e - slow**2)
    end = 2 * math.pi / omega
    shape = "sin(pi*x/1[m])"
    for name, damping, source in (("free", 0.0, ""), ("held", d, ""), ("pushed", d, "20 1/m^2")):
        report = _run(
            write_model,
            shared_dir,
            f"energy_{name}",
            _coefficients(e, damping, c, a) + (f", source: {source}" if source else ""),
            start=_text(shape),
            exact="0",
            end=end,
            step=end / 100,
        )
        [entry] = report.manifest["engine"]["dynamics"]
        assert entry["energy_unit"] == "1/m"  # [f] [u] m on a line
        assert entry["energy_conserving"]
        rows = _energies(report)
        first = rows[0]["kinetic"] + rows[0]["strain"]
        assert first == pytest.approx((c * math.pi**2 + a) / 4, rel=1e-6)
        gaps = [r["kinetic"] + r["strain"] + r["dissipated"] - r["work"] - first for r in rows]
        print(f"energy, {name}: largest gap {max(map(abs, gaps)) / first:.2e} of the start")
        assert max(map(abs, gaps)) < 1e-11 * first
        assert (rows[-1]["dissipated"] > 0.1 * first) == bool(damping)
        assert (abs(rows[-1]["work"]) > 1e-3 * first) == bool(source)
        if name == "held":  # u_x at an end, near one period of the damped mode
            [flow] = [
                q
                for q in report.result.boundary_quantities
                if (q.name, q.boundary) == ("flow", "left")
            ]
            assert flow.time == pytest.approx(0.995 * end)  # where rho_inf 1 balances the step
            swing = math.cos(omega * flow.time) + slow / omega * math.sin(omega * flow.time)
            wave = c * math.pi * math.exp(-slow * flow.time) * swing
            assert flow.value == pytest.approx(wave, rel=2e-3)


# ------------------------------------------------------------------- other ways to say it


def test_two_densities(write_model: Write, shared_dir: Path) -> None:
    """The first mode of a string four times as heavy on one half (see the wave modes)."""
    geometry = """\
  space: 1d
  regions: [light, heavy]
  boundaries: [left, right]
  source: {primitive: interval, layers: {light: 0.5 m, heavy: 0.5 m},
           sides: {left: xmin, right: xmax}}"""
    omega = 2 * math.atan(math.sqrt(2))
    side = math.sin(omega / 2) / math.sin(omega)
    shape = f"if(x < 0.5[m], sin({omega!r}*x/1[m]), {side!r}*sin({2 * omega!r}*(1 - x/1[m])))"
    errors = []
    for count in (20, 40):
        report = _run(
            write_model,
            shared_dir,
            f"densities_{count}",
            "",
            equation=(
                "      coefficients: {mass: 1 s^2/m^2, diffusion: 1}\n      by_region: "
                "[{regions: [heavy], coefficients: {mass: 4 s^2/m^2}}]"
            ),
            geometry=geometry,
            h=0.05,
            start=_text(shape),
            exact=f"cos({omega!r}[1/s]*t)*{shape}",
            end=4.0,
            step=4 / count,
        )
        errors.append(_error(report))
    print(f"two densities: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.1)


def test_a_periodic_travelling_wave(write_model: Write, shared_dir: Path) -> None:
    errors = []
    for count in (40, 80):
        report = _run(
            write_model,
            shared_dir,
            f"travelling_{count}",
            "mass: 1 s^2/m^2, diffusion: 1",
            conditions="",
            constraints=(
                "constraints:\n  ends: {type: periodic, source: left, target: right, "
                "translation: [1 m]}\n"
            ),
            h=0.05,
            start=_text("sin(2*pi*x/1[m])"),
            rate=_text("-2*pi*1[1/s]*cos(2*pi*x/1[m])"),
            exact="sin(2*pi*(x/1[m] - t/1[s]))",
            end=1.0,
            step=1 / count,
        )
        errors.append(_error(report))
    print(f"travelling wave: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.1)


def test_rayleigh_damping(write_model: Write, shared_dir: Path) -> None:
    """``a_M M`` is the damping ``a_M e_a``; ``b_K K`` slows a mode by ``b_K omega^2 / 2``."""
    e, _, c, _ = WAVES["wave"]
    slow = 0.05 * math.pi**2 * c / e / 2
    omega = math.sqrt(math.pi**2 * c / e - slow**2)
    amplitude = (
        f"exp(-{slow!r}[1/s]*t)*(cos({omega!r}[1/s]*t) + {slow / omega!r}*sin({omega!r}[1/s]*t))"
    )
    common = {
        "start": _text("sin(pi*x/1[m])"),
        "exact": f"{amplitude}*sin(pi*x/1[m])",
        "end": 1.0,
        "step": 0.005,
    }
    rayleigh = "    damping: {{rayleigh: {{{}}}}}\n"
    wave = _coefficients(e, 0, c, 0)
    stiffness = _run(
        write_model,
        shared_dir,
        "rayleigh_stiffness",
        wave,
        extra=rayleigh.format("stiffness: 0.05 s"),
        **common,
    )
    print(f"Rayleigh b_K: error {_error(stiffness):.2e}")
    assert _error(stiffness) < 1e-3
    mass = _run(
        write_model,
        shared_dir,
        "rayleigh_mass",
        wave,
        extra=rayleigh.format("mass: 0.75 1/s"),
        **common,
    )
    own = _run(write_model, shared_dir, "own_damping", _coefficients(e, 3, c, 0), **common)
    for one, other in zip(_energies(mass), _energies(own), strict=True):
        for name, value in one.items():
            assert other[name] == pytest.approx(value, rel=1e-11, abs=1e-11)


@pytest.mark.parametrize("form", ["general", "weak"])
def test_the_other_forms_give_the_same_motion(
    write_model: Write, shared_dir: Path, form: str
) -> None:
    given = WAVES["damped_klein_gordon"]
    e, d, c, a = given
    times = f"mass: {e} s^2/m^2, damping: {d} s/m^2"
    equation = {
        "general": (
            f"      coefficients: {{{times}, flux: [{_text(f'-{c}*diff(u, x)')}], "
            f"source: {_text(f'-{a}[1/m^2]*u')}}}"
        ),
        "weak": (
            f"      coefficients: {{{times}}}\n      weak: "
            f"[{_text(f'-{c}*inner(grad(u), grad(test(u))) - {a}[1/m^2]*u*test(u)')}]"
        ),
    }[form]
    common = {"start": _text("sin(pi*x/1[m])"), "exact": "0", "end": 1.0, "step": 0.02}
    one = _run(write_model, shared_dir, f"as_coefficients_{form}", _coefficients(*given), **common)
    other = _run(write_model, shared_dir, f"as_{form}", "", form=form, equation=equation, **common)
    assert _error(other) == pytest.approx(_error(one), rel=1e-9)
    before = _energies(one)[0]["strain"]  # a nonlinear form counts from the start of the step
    for one_row, other_row in zip(_energies(one), _energies(other), strict=True):
        for name, value in one_row.items():
            since = value - before if name == "strain" else value
            assert other_row[name] == pytest.approx(since, rel=1e-8, abs=1e-8)
    flows = [[q.value for q in r.result.boundary_quantities] for r in (one, other)]
    assert flows[1] == pytest.approx(flows[0], rel=1e-8)


def test_adaptive_steps_follow_the_tolerance(write_model: Write, shared_dir: Path) -> None:
    given = WAVES["damped_klein_gordon"]
    amplitude, period = _mode(*given, 1, speed=0.0)
    errors = []
    for tolerance in (1e-3, 1e-4, 1e-5):
        report = _run(
            write_model,
            shared_dir,
            f"adaptive_{tolerance}",
            _coefficients(*given),
            start=_text("sin(pi*x/1[m])"),
            exact=f"{amplitude}*sin(pi*x/1[m])",
            end=2.25 * period,
            step=2.25 * period / 5,
            adaptive=f"\n        adaptive: {{tolerance: {tolerance}}}",
        )
        errors.append(_error(report))
    slopes = [math.log10(a / b) for a, b in itertools.pairwise(errors)]
    print(f"adaptive: errors {errors}, slopes {slopes} (2/3)")
    assert all(0.45 < slope < 0.95 for slope in slopes)


@pytest.mark.parametrize("radius", [1, 0.8])
def test_adaptive_steps_with_a_cubic_term(
    write_model: Write, shared_dir: Path, radius: float
) -> None:
    """The manufactured cubic problem of the fixed steps, with Newton in each attempt.

    About 1.5: where the whole field crosses zero, a relative tolerance alone stops the steps.
    The value prescribed at an end moves: its acceleration, which ``rho_inf = 1`` lets
    alternate, is no error of the step.
    """
    motion = ("(1.5 + sin(3[1/s]*t))", *SWING[1:])
    shape = "1 + x/1[m] + (x/1[m])^2"
    cube = f"{A}[1/m^2]*(({motion[0]})*({shape}))^2"
    data = _manufactured(
        shape,
        "(1 + 2*x/1[m])/1[m]",
        "2/1[m^2]",
        motion,
        absorption=(CASES["cubic"]["absorption"][0], cube),
    )
    errors = []
    for tolerance in (1e-3, 1e-4, 1e-5):
        report = _run(
            write_model,
            shared_dir,
            f"adaptive_cubic_{radius}_{tolerance}",
            degree=2,
            end=3.0,
            step=0.2,
            radius=radius,
            adaptive=f"\n        adaptive: {{tolerance: {tolerance}}}",
            **data,
        )
        errors.append(_error(report))
    slope = math.log10(errors[0] / errors[-1]) / 2  # the error at one instant scatters
    steps = report.manifest["engine"]["time_steps"]
    assert steps < 1000  # 357 and 210 for the smallest tolerance
    print(f"adaptive, cubic, rho {radius}: {steps}, errors {errors}, slope {slope:.2f} (2/3)")
    assert 0.45 < slope < 0.95


TWIN = """\
  twin:
    type: pde
    discretization: {{degree: 3}}
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients: {{{coefficients}, source: {{expression: "-{pull!r}[1/m^2]*u"}}}}
    initial: {{w: {start}, w_rate: 0 1/s}}
    boundary_conditions: [{{type: dirichlet, boundaries: [left, right], w: 0}}]
studies:
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_two_coupled_waves(write_model: Write, shared_dir: Path, strategy: str) -> None:
    """Each pulls the other: alike at the start, both move as one with the pull as absorption."""
    e, d, c, a = WAVES["damped_klein_gordon"]
    amplitude, period = _mode(e, d, c, a, 1, speed=0.0)
    start = _text("sin(pi*x/1[m])")
    slow = d / (2 * e)

    def solve(name: str, step: float, adaptive: str = "") -> Any:
        text = _model(
            name,
            _coefficients(e, d, c, 0) + f", source: {_text(f'-{a!r}[1/m^2]*w')}",
            start=start,
            exact=f"{amplitude}*sin(pi*x/1[m])",
            end=period,
            step=step,
            adaptive=adaptive,
        )
        twin = TWIN.format(coefficients=_coefficients(e, d, c, 0), pull=a, start=start)
        text = text.replace("studies:\n", twin, 1)
        if strategy == "monolithic":
            text = text.replace("  main:\n", "  main:\n    coupling_strategy: monolithic\n")
        else:
            line = "        coupling: {tolerance: 1.0e-10, max_iterations: 100}\n"
            text = text.replace("output:\n", line + "output:\n", 1)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        return report

    errors = []
    for count in (20, 40, 80):
        report = solve(f"twins_{strategy}_{count}", period / count)
        errors.append(_error(report))
    [flow] = [
        q
        for q in report.result.boundary_quantities
        if (q.physics, q.boundary, q.name) == ("eq", "left", "flow")
    ]
    omega = 2 * math.pi / period
    swing = math.cos(omega * flow.time) + slow / omega * math.sin(omega * flow.time)
    wave = c * math.pi * math.exp(-slow * flow.time) * swing
    print(
        f"two waves, {strategy}: errors {errors}, rates {_rates(errors)}, "
        f"flow {flow.value / wave - 1:.1e}"
    )
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.1)
    assert flow.time == pytest.approx(period * (1 - 0.5 / 80))
    assert flow.value == pytest.approx(wave, rel=3e-3)
    errors = [
        _error(
            solve(
                f"twins_{strategy}_{tolerance}",
                period / 5,
                f"\n        adaptive: {{tolerance: {tolerance}}}",
            )
        )
        for tolerance in (1e-3, 1e-4, 1e-5)
    ]
    slopes = [math.log10(a / b) for a, b in itertools.pairwise(errors)]
    print(f"two waves, {strategy}, adaptive: errors {errors}, slopes {slopes} (2/3)")
    assert all(0.45 < slope < 0.95 for slope in slopes)


CLOCK = """\
  clock:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients:
        damping: 1 s/m^2
        diffusion: 1
        source: {expression: "1[1/m^2] + 1e-12[1/m^2]*u"}
    initial: {w: 1}
studies:
"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_an_absorption_that_reads_the_other_field(
    write_model: Write, shared_dir: Path, strategy: str
) -> None:
    """The manufactured absorption ``1 + t``, given by the field ``w`` of a coupled equation."""
    data = _manufactured(
        "1 + x/1[m] + (x/1[m])^2",
        "(1 + 2*x/1[m])/1[m]",
        "2/1[m^2]",
        SWING,
        absorption=(_text(f"{A}[1/m^2]*w"), f"{A}[1/m^2]*(1 + t/1[s])"),
    )
    errors = []
    for count in (20, 40, 80):
        name = f"clock_{strategy}_{count}"
        text = _model(name, degree=2, end=1.0, step=1 / count, **data)
        text = text.replace("studies:\n", CLOCK, 1)
        if strategy == "monolithic":
            text = text.replace("  main:\n", "  main:\n    coupling_strategy: monolithic\n")
        else:
            line = "        coupling: {tolerance: 1.0e-10, max_iterations: 100}\n"
            text = text.replace("output:\n", line + "output:\n", 1)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        errors.append(_error(report))
    print(f"absorption of w, {strategy}: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.1)


# ------------------------------------------------------------------------------ elasticity

BLOCK = """\
schema_version: 1
name: {name}
geometry:
{geometry}
mesh: {{max_size: 0.2 m}}
materials: {{{materials}}}
physics:
{physics}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 2 s, step: 0.05 s}}
        spectral_radius: 1
{coupling}output:
  region_integrals:
    square: {{expression: "{square}", physics: {label}}}
"""
SOLID = """\
  solid:
    type: solid_mechanics
    dynamics: dynamic
    discretization: {degree: 2}
    boundary_conditions:
      - {type: fixed, boundaries: left}
      - {type: traction, boundaries: right, traction_x: 0.02 Pa, traction_y: 0.01 Pa}"""


def _component(axis: str, own: tuple[float, float], cross: tuple[str, str], pull: str) -> str:
    return f"""\
  {axis}:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: u{axis}
      unit: m
      source_unit: N/m^3
      coefficients:
        mass: 1 kg/m^3
        diffusion: [{own[0]!r} Pa, {own[1]!r} Pa]
        conservative_source: [{_text(cross[0])}, {_text(cross[1])}]
    boundary_conditions:
      - {{type: dirichlet, boundaries: left, u{axis}: 0 m}}
      - {{type: flux, boundaries: right, flux: {pull}}}"""


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_elasticity_as_two_equations(write_model: Write, shared_dir: Path, strategy: str) -> None:
    """Plane strain (E 1 Pa, nu 0.3, 1 kg/m^3): each displacement an equation, both at once."""
    lame, shear = 0.3 / (1.3 * 0.4), 1 / 2.6
    both = lame + 2 * shear
    equations = "\n".join(
        (
            _component(
                "x",
                (both, shear),
                (f"-{lame!r}[Pa]*diff(uy, y)", f"-{shear!r}[Pa]*diff(uy, x)"),
                "0.02 Pa",
            ),
            _component(
                "y",
                (shear, both),
                (f"-{shear!r}[Pa]*diff(ux, y)", f"-{lame!r}[Pa]*diff(ux, x)"),
                "0.01 Pa",
            ),
        )
    )
    steel = (
        "m: {regions: [body], properties: "
        "{youngs_modulus: 1 Pa, poissons_ratio: 0.3, density: 1 kg/m^3}}"
    )
    solid = BLOCK.format(
        name="solid",
        geometry=SQUARE,
        materials=steel,
        physics=SOLID,
        coupling="",
        square="norm(displacement)^2",
        label="solid",
    )
    pair = BLOCK.format(
        name="pair",
        geometry=SQUARE,
        materials="",
        physics=equations,
        coupling="",
        square="ux^2 + uy^2",
        label="x",
    ).replace(
        "        spectral_radius: 1\n",
        "        spectral_radius: 1\n"
        "        coupling: {tolerance: 1.0e-10, max_iterations: 200}\n",
    )
    if strategy == "monolithic":
        pair = pair.replace("  main:\n", "  main:\n    coupling_strategy: monolithic\n").replace(
            "        coupling: {tolerance: 1.0e-10, max_iterations: 200}\n", ""
        )
    found = []
    for name, text in (("solid", solid), (f"pair_{strategy}", pair)):
        path = write_model(f"{name}_{strategy}", text)
        report = run(path, shared_dir / f"{name}_{strategy}")
        assert report.ok, [str(p) for p in report.problems]
        found.append(_at_the_end(report))
        rows = [e["energies"] for e in report.manifest["engine"]["dynamics"]]
        kinetic = [
            sum(r.get("kinetic_J", r.get("kinetic", 0.0)) for r in at)
            for at in zip(*rows, strict=True)
        ]
        found[-1]["kinetic"] = kinetic[-1]
        found[-1]["largest"] = max(kinetic)
        sides = {
            (q.physics, q.name): q.value
            for q in report.result.boundary_quantities
            if q.boundary == "left"
        }
        for axis in "xy":  # the outward flow of a momentum is the force of the body
            force = sides.get(("solid", f"reaction_force_{axis}"))
            found[-1][f"force_{axis}"] = -sides[axis, "flow"] if force is None else force
    one, other = found
    print(f"elasticity, {strategy}: solid {one}, equations {other}")
    for name in ("square", "kinetic", "largest", "force_x", "force_y"):
        assert other[name] == pytest.approx(one[name], rel=1e-9)


WITNESS = """\
  witness:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients: {damping: 1 s/m^2, diffusion: 1, source: {expression: "1[1/m^2]*u"}}
    initial: {w: 0}
    boundary_conditions: [{type: dirichlet, boundaries: [left, right], w: 0}]
studies:
"""


@pytest.mark.parametrize("radius", [1, 0.5])
def test_a_cubic_term_in_a_group_moves_as_alone(
    write_model: Write, shared_dir: Path, radius: float
) -> None:
    """The manufactured cubic problem beside a physics that reads it and hardly acts on it."""
    shape = "1 + x/1[m] + (x/1[m])^2"
    cube = f"{A}[1/m^2]*(({SWING[0]})*({shape}))^2"
    own = f"{A}[1/m^2]*u^2"
    given = _manufactured(shape, "(1 + 2*x/1[m])/1[m]", "2/1[m^2]", SWING, absorption=("@", cube))
    tight = "\n        solver: {relative_tolerance: 1e-12}"
    data = {"degree": 2, "end": 1.0, "step": 1 / 20, "radius": radius}
    coefficients = given.pop("coefficients")
    alone = _run(
        write_model,
        shared_dir,
        f"cubic_alone_{radius}",
        coefficients.replace("@", _text(own)),
        adaptive=tight,
        **data,
        **given,
    )
    for strategy in ("segregated", "monolithic"):
        name = f"cubic_group_{strategy}_{radius}"
        closer = "\n        coupling: {tolerance: 1.0e-11, max_iterations: 100}"
        solver = tight + (closer if strategy == "segregated" else "")
        text = _model(
            name,
            coefficients.replace("@", _text(f"{own} + 1e-14[1/m^2]*w")),
            adaptive=solver,
            **data,
            **given,
        )
        text = text.replace("studies:\n", WITNESS, 1).replace(
            "  main:\n", f"  main:\n    coupling_strategy: {strategy}\n"
        )
        together = run(write_model(name, text), shared_dir / name)
        assert together.ok, [str(p) for p in together.problems]
        [entry] = together.manifest["engine"]["dynamics"]
        assert entry["nonlinear"]
        assert not entry["energy_conserving"]
        gap = _error(together) / _error(alone) - 1
        ends = [_energies(r)[-1] for r in (alone, together)]
        print(f"cubic in a group, {strategy}, rho {radius}: error {gap:.1e}, energies {ends}")
        assert abs(gap) < 1e-6
        for key, value in ends[0].items():
            assert ends[1][key] == pytest.approx(value, rel=1e-8, abs=1e-8), key


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_twins_with_a_cubic_term(write_model: Write, shared_dir: Path, strategy: str) -> None:
    """Two fields pull each other and each has its own cubic term; both follow one exact motion."""
    shape = "1 + x/1[m] + (x/1[m])^2"
    pull = 20.0
    motion = ("(1.5 + sin(3[1/s]*t))", *SWING[1:])
    cube = f"{A}[1/m^2]*(({motion[0]})*({shape}))^2"
    data = _manufactured(shape, "(1 + 2*x/1[m])/1[m]", "2/1[m^2]", motion, absorption=("@", cube))
    first = data.pop("coefficients")

    def member(own: str, other: str) -> str:
        """The equation of ``own``, with ``pull * (own - other)`` more."""
        text = first.replace("@", _text(f"{A}[1/m^2]*{own}^2 + {pull}[1/m^2]"))
        head, tail = text.rsplit('"', 1)
        return f'{head} + {pull}[1/m^2]*{other}"{tail}'

    def error(name: str, step: float, adaptive: str = "") -> float:
        text = _model(
            name, member("u", "w"), degree=2, end=1.0, step=step, adaptive=adaptive, **data
        )
        conditions = data["conditions"].replace(", u: ", ", w: ")
        twin = (
            "  twin:\n    type: pde\n    discretization: {degree: 2}\n    equation:\n"
            "      form: coefficient\n      field: w\n      unit: 1\n      source_unit: 1/m^2\n"
            f"      coefficients: {{{member('w', 'u')}}}\n"
            f"    initial: {{w: {data['start']}, w_rate: {data['rate']}}}\n"
            f"    boundary_conditions: [{conditions}]\nstudies:\n"
        )
        text = text.replace("studies:\n", twin, 1).replace(
            "  main:\n", f"  main:\n    coupling_strategy: {strategy}\n"
        )
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        return _largest_error(shared_dir / name)

    errors = [error(f"cubic_twins_{strategy}_{count}", 1 / count) for count in (20, 40, 80)]
    print(f"cubic twins, {strategy}: errors {errors}, rates {_rates(errors)}")
    assert _rates(errors)[-1] == pytest.approx(2, abs=0.15)
    adaptive = "\n        adaptive: {tolerance: 1e-4}"
    together = error(f"cubic_twins_{strategy}_adaptive", 0.1, adaptive)
    name = f"cubic_twins_{strategy}_alone"
    own = first.replace("@", _text(f"{A}[1/m^2]*u^2"))
    _run(
        write_model,
        shared_dir,
        name,
        own,
        degree=2,
        end=1.0,
        step=0.1,
        adaptive=adaptive,
        **data,
    )
    alone = _largest_error(shared_dir / name)
    print(f"cubic twins, {strategy}, adaptive: error {together}, alone {alone}")
    assert together == pytest.approx(alone, rel=1e-6)  # the same steps


@pytest.mark.parametrize("adaptive", [False, True])
@pytest.mark.parametrize("case", ["alone", "cubic", "segregated", "monolithic"])
def test_work_of_values_that_move(
    write_model: Write, shared_dir: Path, case: str, adaptive: bool
) -> None:
    """Prescribed values that move at both ends, a source and damping; two fields in a group."""
    own = f"{A}[1/m^2]*u^2" if case != "alone" else f"{A}[1/m^2]"
    grouped = case in ("segregated", "monolithic")
    ends = (
        '{type: dirichlet, boundaries: left, u: {expression: "0.3*sin(4[1/s]*t)^2"}}, '
        '{type: dirichlet, boundaries: right, u: {expression: "-0.2*(t/1[s])^2"}}'
    )
    solver = "\n        solver: {relative_tolerance: 1e-12}"
    if case == "segregated":
        solver += "\n        coupling: {tolerance: 1.0e-12, max_iterations: 100}"
    if adaptive:
        solver += "\n        adaptive: {tolerance: 1e-3, absolute_tolerance: 1e-3}"
    pull = " + 2[1/m^2]*w" if grouped else ""
    name = f"moved_{case}_{adaptive}"
    text = _model(
        name,
        f"mass: {E} s^2/m^2, damping: {D} s/m^2, diffusion: {C}, absorption: {_text(own)}, "
        f"source: {_text('if(t < 0.7[s], 0, 30)*1[1/m^2]' + pull)}",
        conditions=ends,
        exact="0",
        end=1.0,
        step=0.5 if adaptive else 0.02,
        adaptive=solver,
    )
    if grouped:
        twin = TWIN.format(coefficients=_coefficients(E, D, C, 0), pull=-2.0, start=0)
        text = text.replace("studies:\n", twin, 1).replace(
            "  main:\n", f"  main:\n    coupling_strategy: {case}\n"
        )
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    if adaptive:
        assert report.manifest["engine"]["time_steps_rejected"] > 0
    for entry in report.manifest["engine"]["dynamics"]:
        rows = entry["energies"]
        totals = [r["kinetic"] + r["strain"] + r["dissipated"] - r["work"] for r in rows]
        gap = max(abs(t - totals[0]) for t in totals) / max(abs(r["work"]) for r in rows)
        last = rows[-1]
        print(
            f"values that move, {name}, {entry['physics']}: prescribed "
            f"{last['prescribed_work']:.4e} of {last['work']:.4e}, balance {gap:.1e}"
        )
        assert (abs(last["prescribed_work"]) > 0.05 * abs(last["work"])) == (
            entry["physics"] == "eq"
        )
        assert gap < 1e-9


MEMORY = """\
  slow:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients:
        diffusion: 1
        absorption: 5 1/m^2
        source: {expression: "1[1/m^2]*(1 + u - m)"}
state_variables:
  m: {physics: slow, rate: "4[1/s]*(w - m) + 1[1/s]", initial: 0, coupling: implicit}
studies:
"""


def test_a_step_repeated_for_an_implicit_state(write_model: Write, shared_dir: Path) -> None:
    """A quasi-static field iterated with its state variable, beside a field with inertia.

    The step is solved again until the variable settles: each time from the same velocity,
    acceleration, work and dissipation.
    """
    text = _model(
        "memory",
        _coefficients(E, D, C, A) + f", source: {_text('10[1/m^2]*w')}",
        conditions='{type: dirichlet, boundaries: left, u: {expression: "0.3*sin(4[1/s]*t)^2"}}',
        exact="0",
        end=1.0,
        step=0.05,
        adaptive="\n        solver: {relative_tolerance: 1e-12}",
    )
    report = run(
        write_model("memory", text.replace("studies:\n", MEMORY, 1)), shared_dir / "memory"
    )
    assert report.ok, [str(p) for p in report.problems]
    [note] = [n for n in report.manifest["engine"]["notes"] if "implicit coupling" in str(n)]
    rows = _energies(report)
    totals = [r["kinetic"] + r["strain"] + r["dissipated"] - r["work"] for r in rows]
    gap = max(abs(t - totals[0]) for t in totals) / max(abs(r["work"]) for r in rows)
    print(f"implicit state beside a field with inertia: {rows[-1]}, balance {gap:.1e}; {note}")
    assert gap < 1e-9

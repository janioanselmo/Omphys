"""Thermal expansion of an incompressible solid with inertia (ADR 0018, ADR 0028, ADR 0037).

A free unit square in plane strain, heated evenly: ``T = T_ref + 1 - cos(2 t)``. It swells as
``u = 3/2 alpha (T - T_ref) (x, y) + C h(t) (-x^2 / 2, y^2)`` under body forces and tractions
that also hold the pressure ``p = h(t) (x - 2 y)``, with ``C = 1/K``. The elements hold both, so
only the error in time is seen: order 2, the pressure once the first steps have damped its start.
The incompressible neo-Hookean swells by ``J = q^3``, ``q = 1 + alpha (T - T_ref)``: the
in-plane stretch is ``L = q^(3/2)``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

ALPHA, YOUNG = 0.05, 3.0
MODEL = f"""\
schema_version: 1
name: @NAME@
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: 0.5 m}}
materials:
  m:
    regions: body
    properties:
      youngs_modulus: {YOUNG} Pa
      poissons_ratio: @NU@
      density: 1 kg/m^3
      thermal_expansion_coefficient: {ALPHA} 1/K
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
    sources:
      - {{type: heat_source, regions: body, power_density: @HEAT@}}
  solid:
    type: solid_mechanics
    options: {{material_model: linear_elastic, formulation: mixed}}
    discretization: {{degree: 2}}
    dynamics: dynamic
    initial:
      displacement_x: @UX@
      displacement_y: @UY@
      velocity_x: @VX@
      velocity_y: @VY@
    sources:
      - {{type: body_force, regions: body, force_density_x: @FX@, force_density_y: @FY@}}
    boundary_conditions:
      - {{type: traction, boundaries: left, traction_x: @LEFT@}}
      - {{type: traction, boundaries: right, traction_x: @RIGHT@}}
      - {{type: traction, boundaries: bottom, traction_y: @BOTTOM@}}
      - {{type: traction, boundaries: top, traction_y: @TOP@}}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: 300 K
studies:
  main:
    steps:
      - type: transient
        span: {{end: 2 s, step: @STEP@ s}}
        scheme: crank_nicolson
        spectral_radius: @RADIUS@
output: {{formats: []}}
"""
X, Y = "(x/1[m])", "(y/1[m])"
H, H2 = "(cos(2[1/s]*t) + 0.5*sin(5[1/s]*t))", "(-4*cos(2[1/s]*t) - 12.5*sin(5[1/s]*t))"


def _model(name: str, nu: float, radius: float, count: int) -> str:
    c, two = 3 * (1 - 2 * nu) / YOUNG, YOUNG / (1 + nu)
    swell = f"{1.5 * ALPHA!r}*(1 - cos(2[1/s]*t))"
    faster = f"{1.5 * ALPHA!r}*4*cos(2[1/s]*t)"
    pressure, trace = f"({X} - 2*{Y})*{H}", f"({X} - 2*{Y})/3"
    along = f"{two!r}*({swell}/3 + {c!r}*{H}*(-{X} + {trace})) - {pressure}"
    across = f"{two!r}*({swell}/3 + {c!r}*{H}*(2*{Y} + {trace})) - {pressure}"
    values = {
        "HEAT": ("W/m^3", "2*sin(2[1/s]*t)"),
        "UX": ("m", f"-{c!r}*{X}^2/2"),
        "UY": ("m", f"{c!r}*{Y}^2"),
        "VX": ("m/s", f"-2.5*{c!r}*{X}^2/2"),
        "VY": ("m/s", f"2.5*{c!r}*{Y}^2"),
        "FX": ("N/m^3", f"{X}*{faster} - {c!r}*{X}^2/2*{H2} + {two!r}*2*{c!r}*{H}/3 + {H}"),
        "FY": ("N/m^3", f"{Y}*{faster} + {c!r}*{Y}^2*{H2} - {two!r}*4*{c!r}*{H}/3 - 2*{H}"),
        "RIGHT": ("Pa", along),
        "LEFT": ("Pa", f"-({along})"),
        "TOP": ("Pa", across),
        "BOTTOM": ("Pa", f"-({across})"),
    }
    return _filled(name, values, nu, radius, count)


def _rubber(name: str, nu: float, radius: float, count: int) -> str:
    """The incompressible neo-Hookean, 5 times as stiff: dead loads must not make it unstable."""
    q = f"(1 + {ALPHA!r}*(1 - cos(2[1/s]*t)))"
    rate, second = f"({ALPHA!r}*2*sin(2[1/s]*t))", f"({ALPHA!r}*4*cos(2[1/s]*t))"
    stretch = f"{q}^1.5"
    faster = f"1.5*(0.5*{rate}^2/{q}^0.5 + {q}^0.5*{second})"
    shear = 5 * YOUNG / 3
    stress = f"{shear!r}*{q}^2*({q}^0.5 - (2*{q} + 1/{q}^2)/3/{q}^0.5)"
    stress = f"{stress} - ({X} - 2*{Y})*{H}*{stretch}"
    values = {
        "HEAT": ("W/m^3", "2*sin(2[1/s]*t)"),
        **{key: ("m", "0") for key in ("UX", "UY")},
        **{key: ("m/s", "0") for key in ("VX", "VY")},
        "FX": ("N/m^3", f"{X}*{faster} + {H}*{stretch}"),
        "FY": ("N/m^3", f"{Y}*{faster} - 2*{H}*{stretch}"),
        **{key: ("Pa", stress) for key in ("RIGHT", "TOP")},
        **{key: ("Pa", f"-({stress})") for key in ("LEFT", "BOTTOM")},
    }
    text = _filled(name, values, nu, radius, count)
    text = text.replace("linear_elastic", "incompressible_neo_hookean")
    return text.replace(f"youngs_modulus: {YOUNG} Pa", f"youngs_modulus: {5 * YOUNG} Pa")


def _filled(
    name: str, values: dict[str, tuple[str, str]], nu: float, radius: float, count: int
) -> str:
    text = MODEL
    for key, (unit, value) in values.items():
        text = text.replace(f"@{key}@", f'{{expression: "1[{unit}]*({value})"}}')
    given = {"NAME": name, "NU": nu, "RADIUS": radius, "STEP": 2 / count}
    for key, number in given.items():
        text = text.replace(f"@{key}@", str(number))
    return text


@pytest.mark.parametrize(
    ("nu", "radius", "model"),
    [(0.5, 0.8, _model), (0.5, 0.5, _model), (0.3, 0.8, _model), (0.5, 0.8, _rubber)],
    ids=["incompressible", "damped", "compressible", "rubber"],
)
def test_order_in_time(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    nu: float,
    radius: float,
    model: Callable[[str, float, float, int], str],
) -> None:
    import numpy as np
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import coupled

    c, step = 3 * (1 - 2 * nu) / YOUNG, [0.0]
    errors: list[tuple[float, float]] = []
    finish = coupled._Inertia.finish

    def watched(self: Any, previous: Any, u: Any, dt: float) -> None:
        finish(self, previous, u, dt)
        step[0] += dt
        t, space = step[0], u.function_space
        h = math.cos(2 * t) + 0.5 * math.sin(5 * t)
        s = 1.5 * ALPHA * (1 - math.cos(2 * t))
        if model is _rubber:
            s = (1 + ALPHA * (1 - math.cos(2 * t))) ** 1.5 - 1
        gaps = []
        for index, size in ((0, 2), (1, 1)):
            part, dofs = space.sub(index).collapse()
            x, y = part.tabulate_dof_coordinates()[:, :2].T
            exact = np.stack([s * x - c * x**2 / 2 * h, s * y + c * y**2 * h], axis=1)
            if index:
                exact = ((x - 2 * y) * h)[:, None]
            gap = u.x.array[np.asarray(dofs).reshape(-1, size)] - exact
            largest = float(np.max(np.abs(gap), initial=0.0))
            gaps.append(MPI.COMM_WORLD.allreduce(largest, op=MPI.MAX))
        errors.append((gaps[0], gaps[1]))

    monkeypatch.setattr(coupled._Inertia, "finish", watched)
    found = []
    counts = (80, 160) if nu == 0.5 else (40, 80)  # coarser, the start still shows
    for count in counts:
        errors.clear()
        step[0] = 0.0
        name = f"swells_{nu}_{radius}_{model.__name__}_{count}"
        report = run(write_model(name, model(name, nu, radius, count)), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert len(errors) == count + 2  # two half steps to start Crank-Nicolson, twice
        found.append((max(e[0] for e in errors), max(e[1] for e in errors[count // 2 :])))
    rates = [math.log2(a / b) for a, b in zip(*found, strict=True)]
    print(f"swelling, {model.__name__}, nu {nu}, rho {radius}: errors {found}, rates {rates}")
    assert rates[0] == pytest.approx(2, abs=0.15)
    assert rates[1] > 1.8


def test_adaptive_steps(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    """The largest component of the displacement at the end: ``3/2 alpha (T - T_ref) 1 m``."""
    exact = 1.5 * ALPHA * (1 - math.cos(4))
    text = _model("adaptive", 0.5, 0.8, 40).replace(
        "        scheme:",
        "        adaptive: {tolerance: 1e-3, absolute_tolerance: 1e-4 m}\n        scheme:",
    )
    report = run(write_model("adaptive", text), shared_dir / "adaptive")
    assert report.ok, [str(p) for p in report.problems]
    [field] = [f for f in report.result.fields if f.name == "displacement"]
    notes = report.manifest["engine"]["notes"]
    assert any("pressure of the first steps" in note for note in notes), notes
    count = report.manifest["engine"]["time_steps"]
    print(f"adaptive: {count} steps, largest displacement {field.maximum / exact - 1:+.1e}")
    assert field.maximum == pytest.approx(exact, rel=0.02)
    assert 10 < count < 300


def test_what_is_refused(write_model: Callable[[str, str], Path]) -> None:
    report = validate(write_model("refused", _model("refused", 0.5, 1, 40)))
    words = "does not take spectral_radius: 1 with the coupling expansion"
    assert any(words in p.message for p in report.problems), [str(p) for p in report.problems]

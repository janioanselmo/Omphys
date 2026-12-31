"""A pulse shorter than the output interval, against a balance by hand (``domain.time_data``).

An insulated bar of 1 cm (rho c L = 1e4 J/(m^2 K)) receives 1 MW/m^2 at one end for 1 s, within
100 s: whatever its shape in time, 1 MJ/m^2 warms it by 100 K on average. The adaptive steps end
where the data bend or jump, so they see it; steps of 10 s do not (backward Euler) or see it in one
of the start-up halves of Crank-Nicolson, of 5 s, and the run says so.

Measured: the mean after the pulse is within 0.02 K of 400 K with adaptive steps; with fixed ones
it is 300 K (backward Euler) and 800 K (Crank-Nicolson). Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: NAME
geometry:
  space: 1d
  regions: [bar]
  boundaries: [end]
  source: {primitive: interval, size: [1 cm], sides: {end: xmin}}
mesh: {max_size: 1 mm}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: heat_flux, boundaries: end, heat_flux: FLUX}
studies:
  main:
    steps:
      - type: transient
        scheme: SCHEME
        span: {end: 100 s, step: STEP}
        ADAPTIVE
output:
  formats: []
  region_integrals: {mean: {expression: temperature, operation: mean}}
"""

RAMPED = (
    "{table: {time: [0 s, 14 s, 14.1 s, 15 s, 15.1 s, 100 s], "
    "value: [0 W/m^2, 0 W/m^2, 1 MW/m^2, 1 MW/m^2, 0 W/m^2, 0 W/m^2]}}"
)
STEPPED = (
    "{table: {time: [0 s, 14 s, 15 s], value: [0 W/m^2, 1 MW/m^2, 0 W/m^2]}, "
    "interpolation: previous}"
)
WRITTEN = '{expression: "if(abs(t - 14.5[s]) < 0.5[s], 1[MW/m^2], 0[W/m^2])"}'
OF_THE_FIELD = (
    '{expression: "if(t > 14[s] and t <= 15[s], 1[MW/m^2], 1e-9[W/(m^2*K)]*temperature)"}'
)

Write = Callable[[str, str], Path]


def _mean(write: Write, out: Path, name: str, **given: str) -> tuple[float, Any]:
    text = MODEL.replace("NAME", name)
    for key, value in given.items():
        text = text.replace(key, value)
    report = run(write(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    mean = [q.value for q in report.result.region_quantities if q.name == "mean"][-1]
    return mean, report.result.info


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
@pytest.mark.parametrize(
    "shape", [RAMPED, STEPPED, WRITTEN, OF_THE_FIELD], ids=["ramped", "stepped", "if", "newton"]
)
def test_adaptive_steps_see_the_pulse(
    write_model: Write, shared_dir: Path, shape: str, scheme: str
) -> None:
    name = f"pulse_{len(shape)}_{scheme}"
    given = {"FLUX": shape, "SCHEME": scheme, "STEP": "100 s"}
    mean, info = _mean(
        write_model, shared_dir, name, **given, ADAPTIVE="adaptive: {initial_step: 1 s}"
    )
    assert mean == pytest.approx(400, abs=0.05)
    assert info["time_steps"] < 600
    assert "notes" not in info


@pytest.mark.parametrize(
    ("scheme", "expected", "effect"),
    [
        ("backward_euler", 300, "does not see it"),
        ("crank_nicolson", 800, "counts it as 5 times what it is"),
    ],
)
def test_fixed_steps_say_what_they_miss(
    write_model: Write, shared_dir: Path, scheme: str, expected: float, effect: str
) -> None:
    given = {"FLUX": RAMPED, "SCHEME": scheme, "ADAPTIVE": ""}
    mean, info = _mean(write_model, shared_dir, f"fixed_{scheme}", **given, STEP="10 s")
    assert mean == pytest.approx(expected, abs=1e-6)
    [note] = info["notes"]
    assert "heat_flux: the time step of 10 s is too long" in note
    assert "between 14 s and 15.1 s" in note
    assert effect in note


def test_a_measured_table_does_not_set_every_step(write_model: Write, shared_dir: Path) -> None:
    """300 points of a slow, noisy signal with the pulse on top: 1e4 J/m^2 are 1 K."""
    times = [100 * i / 300 for i in range(301)]
    values = [1e4 * ((7919 * i) % 101) / 101 + 1e6 * (14 <= t < 15) for i, t in enumerate(times)]
    table = f"{{table: {{time: {[f'{t!r} s' for t in times]}, value: "
    table += f"{[f'{v!r} W/m^2' for v in values]}}}}}"
    pairs = zip(times, times[1:], values, values[1:], strict=False)
    given = sum((b - a) * (v + w) / 2 for a, b, v, w in pairs)
    mean, info = _mean(
        write_model,
        shared_dir,
        "measured",
        FLUX=table,
        SCHEME="crank_nicolson",
        STEP="100 s",
        ADAPTIVE="adaptive: {}",
    )
    assert mean == pytest.approx(300 + given / 1e4, abs=0.1)
    assert info["time_steps"] < 600

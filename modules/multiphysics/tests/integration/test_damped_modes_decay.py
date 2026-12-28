"""Damped modes against the free decay that a transient step computes (ADR 0051, ADR 0028).

The transient step knows nothing of modes: the ``exp(lambda t)`` in its probes, found by the
matrix pencil method, are compared with the ``lambda`` of the ``eigenfrequency`` step of the
same run. With ``spectral_radius: 1`` a step multiplies such a term by ``z = (2 + lambda dt) /
(2 - lambda dt)``, so ``lambda`` comes back from ``z`` without the error of the time step.

- A string damped on one half only (``pde``): ``damping`` is not proportional to anything and
  the modes are complex.
- A cantilever with Rayleigh damping of both kinds (``damped: true``).
- The same string free of conditions, whose modes around a frequency are asked for.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

STRING = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [left, right]
  boundaries: [edge]
  source:
    shapes:
      a: {{primitive: interval, size: [0.5 m]}}
      b: {{primitive: interval, size: [0.5 m], origin: [0.5 m]}}
    regions: {{left: a, right: b}}
    boundaries: {{edge: [a.xmin, b.xmax]}}
mesh: {{max_size: 0.05 m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients: {{mass: 1 s^2/m^2, damping: 0 s/m^2, diffusion: 1}}
      by_region:
        - {{regions: [right], coefficients: {{damping: 4 s/m^2}}}}
{conditions}    initial: {{u: {{expression: "{start}"}}}}
studies:
  main:
    steps:
      - {{type: eigenfrequency, modes: 2{around}}}
      - {{type: transient, span: {{end: 6 s, step: {step} s}}, spectral_radius: 1}}
probes: {{a: {{point: [0.15 m]}}, b: {{point: [0.4 m]}}, c: {{point: [0.85 m]}}}}
"""
HELD = "    boundary_conditions: [{type: dirichlet, boundaries: edge, u: 0}]\n"
BEAM = """\
schema_version: 1
name: beam
geometry:
  space: 2d
  regions: [beam]
  boundaries: [left]
  source: {primitive: rectangle, size: [1 m, 0.05 m], sides: {left: [xmin]}}
mesh: {max_size: 0.05 m}
materials:
  steel:
    regions: beam
    properties: {youngs_modulus: 200 GPa, poissons_ratio: 0.3, density: 7850 kg/m^3}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {degree: 2}
    dynamics: dynamic
    damping: {rayleigh: {mass: 20 1/s, stiffness: 1e-4 s}}
    boundary_conditions: [{type: fixed, boundaries: left}]
    initial: {displacement_y: {expression: "1e-3[1/m]*x^2"}}
studies:
  main:
    steps:
      - {type: eigenfrequency, modes: 2, damped: true}
      - {type: transient, span: {end: 60 ms, step: 0.2 ms}, spectral_radius: 1}
probes: {middle: {point: [0.6 m, 0.025 m]}, tip: {point: [1 m, 0.025 m]}}
"""


def _exponents(rows: list[dict[str, str]], column: str, step: float) -> tuple[Any, Any]:
    """``lambda`` of the terms of all probes, the strongest first, as given and by steps."""
    series: dict[str, list[float]] = {}
    for row in rows:
        series.setdefault(row["probe"], []).append(float(row[column]))
    signals = np.array(list(series.values()))
    count = signals.shape[1]
    half = count // 2
    hankel = np.vstack([[s[i : i + half] for i in range(count - half + 1)] for s in signals]).T
    vectors, sizes, _ = np.linalg.svd(hankel, full_matrices=False)
    span = vectors[:, sizes > 1e-7 * sizes[0]]
    z = np.linalg.eigvals(np.linalg.pinv(span[:-1]) @ span[1:])
    powers = np.vander(z, count, increasing=True).T
    amplitudes = np.linalg.lstsq(powers, signals.T, rcond=None)[0]
    order = np.argsort(-np.abs(amplitudes).max(axis=1))
    z = z[order]
    return np.log(z) / step, 2 / step * (z - 1) / (z + 1)


def _compare(
    text: str, name: str, column: str, step: float, physics: str, given: Any, count: int
) -> tuple[list[float], list[float]]:
    write_model, probe_rows, out = given
    report = run(write_model(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    modes = [complex(m["eigenvalue_real"], m["eigenvalue_imaginary"])
             for m in report.manifest["modes"]]  # fmt: skip
    rows = probe_rows(out / name / f"main_step2_{physics}_probes.csv")
    raw, inverted = _exponents(rows, column, step)
    print(f"{name}: modes {modes}, strongest terms {inverted[:6]}")
    errors: tuple[list[float], list[float]] = ([], [])
    strongest = 2 * count + 2  # both signs of each pair, and two terms that do not oscillate
    for found, kept in zip((raw, inverted), errors, strict=True):
        kept.extend(min(abs(found[:strongest] - m)) / abs(m) for m in modes[:count])
    print(f"{name}: errors as sampled {errors[0]}, without that of the step {errors[1]}")
    for mode, entry in zip(modes, report.manifest["modes"], strict=True):
        assert entry["damped_frequency"] == pytest.approx(mode.imag / (2 * math.pi), rel=1e-12)
        assert entry["damping_ratio"] == pytest.approx(-mode.real / abs(mode), rel=1e-12)
    return errors


@pytest.fixture
def given(
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
    shared_dir: Path,
) -> Any:
    return write_model, probe_rows, shared_dir


@pytest.mark.parametrize(
    ("name", "conditions", "start", "around"),
    [
        ("held", HELD, "x/1[m]*(1 - x/1[m])*(1 + x/1[m])", ""),
        ("free", "", "cos(pi*x/1[m]) + cos(2*pi*x/1[m])", ", around: 0.7 Hz"),
    ],
)
def test_a_string_with_one_half_damped(
    name: str, conditions: str, start: str, around: str, given: Any
) -> None:
    step = 0.02
    text = STRING.format(name=name, conditions=conditions, start=start, around=around, step=step)
    raw, inverted = _compare(text, name, "u [1]", step, "eq", given, 2)
    assert max(raw) < 5e-3 and max(inverted) < 1e-6


def test_a_beam_with_rayleigh_damping(given: Any) -> None:
    raw, inverted = _compare(BEAM, "beam", "displacement[1] [m]", 2e-4, "solid", given, 2)
    assert max(raw) < 2e-2 and max(inverted) < 1e-6

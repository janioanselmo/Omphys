"""Natural frequencies of a second-order ``pde`` (ADR 0051, PR 2, verification item 2).

``e_a d2u/dt2 - div(c grad u) = 0`` with ``u = 0`` on the boundary, through
``eigenfrequency`` steps:

- Membrane on the unit square, ``omega = pi sqrt(c / e_a) sqrt(m^2 + n^2)``: the first four
  ``omega^2`` (2, 5, 5, 8 times ``pi^2 c / e_a``) at rate 2 (P1) and 4 (P2).
- String of two densities (``by_region``), ``e_a = 1`` on one half and 4 on the other,
  ``c = 1``, unit length: ``cot(omega / 2) + 2 cot(omega) = 0`` gives ``2 atan(sqrt(2))``,
  ``2 (pi - atan(sqrt(2)))``, and ``2 pi`` where both sines vanish.
- The general form, whose flux reads the field, about a stationary solution
  (``prestress: previous``): the frequencies of the coefficient form.
- Convection: refused in an ``eigenfrequency`` step (the operator is not symmetric); in an
  ``eigenvalue`` one, ``lambda = pi^2 (m^2 + n^2) + b^2 / 4`` (ADR 0051).

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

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
    equation:
      form: {form}
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients: {{{coefficients}}}
{more}    boundary_conditions:
      - {{type: dirichlet, boundaries: edge, u: 0}}
studies:
  modes: {{steps: [{steps}]}}
"""

SQUARE = """\
  space: 2d
  regions: [body]
  boundaries: [edge]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {edge: [xmin, xmax, ymin, ymax]}"""
STRING = """\
  space: 1d
  regions: [light, heavy]
  boundaries: [edge]
  source:
    shapes:
      a: {primitive: interval, size: [0.5 m]}
      b: {primitive: interval, size: [0.5 m], origin: [0.5 m]}
    regions: {light: a, heavy: b}
    boundaries: {edge: [a.xmin, b.xmax]}"""
MODES = "{type: eigenfrequency, modes: 4}"
HEAVY = """\
      by_region:
        - {regions: [heavy], coefficients: {mass: 4 s^2/m^2}}
"""


def _solve(
    write_model: Callable[[str, str], Path], out: Path, name: str, coefficients: str, **more: Any
) -> Any:
    options = {"geometry": SQUARE, "h": 0.1, "degree": 2, "form": "coefficient", "more": ""}
    options |= {"steps": MODES, **more}
    text = MODEL.format(name=name, coefficients=coefficients, **options)
    return run(write_model(name, text), out / name)


def _squares(report: Any) -> list[float]:
    """Return ``omega^2`` of the modes, in 1/s^2."""
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    assert all(mode.residual < 1e-6 for mode in report.result.modes)
    return [mode.eigenvalue for mode in report.result.modes]


@pytest.mark.parametrize(
    ("degree", "sizes", "rate"), [(1, (0.1, 0.05, 0.025), 2.0), (2, (0.2, 0.1, 0.05), 4.0)]
)
def test_membrane_frequencies_and_rates(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    degree: int,
    sizes: tuple[float, ...],
    rate: float,
) -> None:
    exact = [math.pi**2 * k * 9 / 4 for k in (2, 5, 5, 8)]  # c = 9, e_a = 4 s^2/m^2
    errors = []
    for index, h in enumerate(sizes):
        report = _solve(
            write_model,
            shared_dir,
            f"membrane_p{degree}_{index}",
            "mass: 4 s^2/m^2, diffusion: 9",
            h=h,
            degree=degree,
        )
        found = _squares(report)
        errors.append([f / e - 1 for f, e in zip(found, exact, strict=True)])
        first = report.manifest["modes"][0]
        assert first["frequency"] == pytest.approx(math.sqrt(found[0]) / (2 * math.pi))
    rates = [math.log2(a / b) for a, b in zip(errors[-2], errors[-1], strict=True)]
    print(f"membrane P{degree}: errors of omega^2 {errors}, rates {rates}")
    assert all(rate - 0.35 < r < rate + 0.35 for r in rates)


def test_string_of_two_densities(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = _solve(
        write_model,
        shared_dir,
        "string",
        "mass: 1 s^2/m^2, diffusion: 1",
        geometry=STRING,
        h=0.05,
        more=HEAVY,
        steps="{type: eigenfrequency, modes: 3}",
    )
    angle = math.atan(math.sqrt(2))
    exact = [2 * angle, 2 * (math.pi - angle), 2 * math.pi]
    found = [math.sqrt(value) for value in _squares(report)]
    print(f"string: omega {found}, exact {exact}")
    assert found == pytest.approx(exact, rel=1e-4)


def test_general_form_about_a_stationary_solution(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    plain = _squares(
        _solve(write_model, shared_dir, "coefficient", "mass: 1 s^2/m^2, diffusion: 1")
    )
    flux = "flux: [{expression: '-diff(u, x)'}, {expression: '-diff(u, y)'}]"
    general = _squares(
        _solve(
            write_model,
            shared_dir,
            "general",
            f"mass: 1 s^2/m^2, {flux}",
            form="general",
            steps="{type: stationary}, {type: eigenfrequency, modes: 4, prestress: previous}",
        )
    )
    assert general == pytest.approx(plain, rel=1e-8)


def test_convection_in_an_eigenfrequency_step_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = _solve(
        write_model,
        shared_dir,
        "convection_frequency",
        "mass: 1 s^2/m^2, diffusion: 1, convection: [5 1/m, 0 1/m]",
    )
    assert not report.ok
    assert "needs a symmetric operator" in report.problems[0].message


def test_decay_rates_with_convection(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = _solve(
        write_model,
        shared_dir,
        "convection_decay",
        "damping: 1 s/m^2, diffusion: 1, convection: [5 1/m, 0 1/m]",
        h=0.05,
        steps="{type: eigenvalue, modes: 4}",
    )
    found = _squares(report)
    exact = [math.pi**2 * k + 25 / 4 for k in (2, 5, 5, 8)]
    print(f"convection: {found}, exact {exact}")
    assert found == pytest.approx(exact, rel=1e-4)
    assert all(abs(m.imaginary) < 1e-2 for m in report.result.modes)  # zero, but for the mesh

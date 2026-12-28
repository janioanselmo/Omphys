"""Pressure level of an enclosed body whose elastic constants read a field of its own group.

Whether the pressure is known only up to a constant (``poissons_ratio: 0.5``, ADR 0037) is
decided before anything is solved, when that field is not known yet. Taken as zero it hid the
free constant of a stiffness that vanishes there (a pressure of -3e12 Pa, with no error), and
found one in a body that is incompressible only there. The references are the same problems with
the field solved in an earlier step, where it is known.

Units: SI. Requires dolfinx and gmsh. Runs with mpirun -n 2 too.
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
name: enclosed
geometry:
  space: 2d
  regions: [body]
  boundaries: [x0, x1, y0, y1]
  source:
    primitive: rectangle
    size: [1 m, 0.5 m]
    sides: {{x0: xmin, x1: xmax, y0: ymin, y1: ymax}}
mesh: {{max_size: 0.1 m}}
materials:
  m:
    regions: body
    properties:
      youngs_modulus: {stiffness}
      poissons_ratio: {ratio}
      thermal_expansion_coefficient: 12e-6 1/K
      thermal_conductivity: 50 W/(m*K)
      electrical_conductivity: 1 S/m
      density: 7800 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
{others}
  solid:
    type: solid_mechanics
    options: {{formulation: mixed}}
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: [x0, x1], displacement_x: 0 m}}
      - {{type: prescribed_displacement, boundaries: [y0, y1], displacement_y: 0 m}}
{more}
studies: {{main: {{steps: [{steps}]}}}}
"""
HEAT = """\
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: {initial}}}
    sources:
      - {{type: heat_source, power_density: {{expression: "1e-6[W/m^4]*displacement_x"}}}}
    boundary_conditions:
      - {{type: {kind}, boundaries: x0, {hot}}}
      - {{type: {kind}, boundaries: x1, {cold}}}"""
"""The source makes a group of the two that has to be iterated; its heat is nothing."""
EXPANSION = """\
couplings:
  expansion:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}
    reference_temperature: 293.15 K"""
STEEL = "200e9 Pa"
LAWS = {
    "stiffness": ('{expression: "200e9[Pa]*temperature/293.15[K]"}', "0.5"),
    "ratio": (STEEL, '{expression: "0.5 - 1e-4[1/K]*temperature"}'),
}
SPAN = "span: {start: 0 s, end: 1000 s, step: 250 s}"


def _model(law: tuple[str, str], steps: str, **given: Any) -> str:
    hot, cold = given.pop("ends", ("393.15 K", "193.15 K"))
    heat = {
        "initial": "293.15 K",
        "kind": "temperature",
        "hot": f"temperature: {hot}",
        "cold": f"temperature: {cold}",
        **given,
    }
    others = HEAT.format(**heat)
    if not given.get("initial", True):
        others = others.replace("    initial: {temperature: None}\n", "")
    stiffness, ratio = law
    return MODEL.format(
        stiffness=stiffness, ratio=ratio, others=others, more=EXPANSION, steps=steps
    )


@pytest.fixture
def fields(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> Callable[[str, str], dict[str, tuple[float, float]]]:
    """Run a model; the last extremes of each field, by name."""

    def solved(name: str, text: str) -> dict[str, tuple[float, float]]:
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        return {f.name: (f.minimum, f.maximum) for f in report.result.fields}

    return solved


def _same(found: Any, exact: Any) -> None:
    for name in ("displacement", "pressure"):
        size = max(map(abs, exact[name]))
        assert found[name] == pytest.approx(exact[name], rel=0, abs=1e-6 * size)


@pytest.mark.parametrize("law", LAWS)
@pytest.mark.parametrize("time", ["stationary", "transient"])
@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_the_level_is_that_of_separate_steps(
    strategy: str, time: str, law: str, fields: Callable[..., Any]
) -> None:
    kind = f"type: {time}" if time == "stationary" else f"type: transient, {SPAN}"
    apart = f"{{{kind}, physics: [heat]}}, {{type: stationary, physics: [solid]}}"
    # without the source: a step cannot read what a later one solves
    text = _model(LAWS[law], apart).replace("1e-6[W/m^4]*displacement_x", "0[W/m^3]")
    exact = fields("apart", text)
    loop = "" if strategy == "monolithic" else ", coupling: {tolerance: 1e-10}"
    step = f"{{{kind}, coupling_strategy: {strategy}{loop}}}"
    found = fields("together", _model(LAWS[law], step))
    print(f"{strategy}, {time}, {law}: {found} against {exact}")
    _same(found, exact)
    if time == "stationary":  # and with nothing to start from but the prescribed values
        found = fields("no_initial", _model(LAWS[law], step, initial=None))
        _same(found, exact)


def test_a_stiffness_that_reads_a_potential(fields: Callable[..., Any]) -> None:
    others = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: x0, electric_potential: 1 V}
      - {type: electric_potential, boundaries: x1, electric_potential: 2 V}"""
    text = MODEL.replace(
        "\n{more}",
        "\n    sources:\n      - {{type: body_force, regions: body, force_density_x: "
        '{{expression: "1e6[N/m^4]*(x + y)"}}}}\n{more}',
    )
    law = '{expression: "200e9[Pa]*electric_potential/1[V]"}'
    given = {"stiffness": law, "ratio": "0.5", "others": others, "more": ""}
    apart = "{type: stationary, physics: [electric]}, {type: stationary, physics: [solid]}"
    exact = fields("apart", text.format(steps=apart, **given))
    found = fields("together", text.format(steps="{type: stationary}", **given))
    print(f"potential: {found} against {exact}")
    _same(found, exact)


REFUSED = {
    "left": (
        (STEEL, '{expression: "min(0.5, 0.5 - 1e-4[1/K]*(temperature - 320[K]))"}'),
        {},
        "poissons_ratio left 0.5",
    ),
    "became": (
        (STEEL, '{expression: "min(0.5, 0.48 + 1e-4[1/K]*temperature)"}'),
        {"initial": "100 K", "ends": ("250 K", "250 K")},
        "poissons_ratio became 0.5",
    ),
    "unclear": (
        ('{expression: "200e9[Pa]*max(0, temperature/293.15[K] - 0.5)"}', "0.5"),
        {
            "initial": None,
            "kind": "convection, heat_transfer_coefficient: 10 W/(m^2*K)",
            "hot": "external_temperature: 393.15 K",
            "cold": "external_temperature: 193.15 K",
        },
        "is not a finite number",
    ),
}


@pytest.mark.parametrize(
    ("case", "strategy"),
    [
        ("left", "segregated"),
        ("left", "monolithic"),
        ("became", "segregated"),  # Newton's method fails first in a block, and says so
        ("unclear", "segregated"),
    ],
)
def test_what_cannot_be_decided_is_refused(
    case: str, strategy: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """A ratio that reaches 0.5, or leaves it, with the solution; a stiffness of 0 at the start."""
    law, given, words = REFUSED[case]
    kind = "type: stationary"
    if case != "unclear":
        kind = "type: transient, span: {start: 0 s, end: 1e6 s, step: 1e6 s}"
    text = _model(law, f"{{{kind}, coupling_strategy: {strategy}}}", **given)
    if case == "became":  # nothing expands, so what does not fit is not the reason
        text = text.replace("12e-6 1/K", "1e-30 1/K")
    if case == "unclear":  # heat alone is linear, and starts from 0 K
        text = text.replace("1e-6[W/m^4]*displacement_x", "0[W/m^3]")
    report = run(write_model(case, text), shared_dir / case)
    told = [str(problem) for problem in report.problems]
    print(f"{case}: {told}")
    assert not report.ok
    assert "physics solid: " in told[0] and words in told[0]

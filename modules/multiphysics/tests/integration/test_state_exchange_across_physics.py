"""Heat exchanged with a state variable by hand, alone and in a group (ADR 0061, item 6).

- Heat alone: a state filled by the temperature, its rate a source of heat. At a steady state
  nothing is exchanged, so the flows out of the faces are those of the bar plus the power of
  another source, a jump that falls on a node of the mesh and must be integrated between them.
- Sites that take a species and release heat, their rate depending on both fields: at a
  steady state the species flows through and no heat is left.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

BAR = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.1 m}}
materials:
  m:
    regions: [bar]
    properties: {{thermal_conductivity: 0.1 W/(m*K), density: 1 kg/m^3,
      heat_capacity: 1 J/(kg*K), diffusivity: 0.1 m^2/s}}
physics:
"""
END = """\
studies:
  main: {steps: [{type: transient, span: {end: 400 s, step: 2 s}, scheme: backward_euler}]}
output: {formats: []}
"""
FILL = "10[1/(K*s)]*(temperature - 300[K])*(1 - fill) - 1e3[1/s]*fill"
HEAT = """\
  h:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: {left}}}
      - {{type: temperature, boundaries: right, temperature: 300 K}}
    sources:
{sources}    initial: {{temperature: 300 K}}
"""


def _flows(
    write_model: Callable[[str, str], Path], folder: Path, name: str, text: str
) -> dict[tuple[str, str], float]:
    """Run a bar without a warning; return the flows out of its faces at the end."""
    report = run(write_model(name, BAR.format(name=name) + text + END), folder / name)
    assert report.ok, [str(p) for p in report.problems]
    assert not [n for n in report.result.info.get("notes", ()) if "not conserved" in n]
    flows = {(q.name, str(q.boundary)): q.value for q in report.result.boundary_quantities}
    print(f"{name}: {flows}")
    return flows


@pytest.mark.parametrize("degree", [1, 2])
def test_heat_stored_in_a_state_and_a_source_with_a_jump(
    shared_dir: Path, write_model: Callable[[str, str], Path], degree: int
) -> None:
    sources = (
        f'      - {{type: heat_source, power_density: {{expression: "-50[J/m^3]*({FILL})"}}}}\n'
        '      - {type: heat_source, power_density: {expression: "if(x < 0.5[m], 8[W/m^3], '
        '0[W/m^3])"}}\n'
    )
    states = (
        'state_variables:\n  fill: {physics: h, unit: "1", initial: 0, coupling: implicit, '
        f'rate: "{FILL}"}}\n'
    )
    text = HEAT.format(degree=degree, left="400 K", sources=sources) + states
    flows = _flows(write_model, shared_dir, f"stored_{degree}", text)
    # k dT / L = 10 W/m^2 through the bar; 8 W/m^3 on [0, 1/2]: 3/4 of its 4 W/m^2 to the left
    assert flows["heat_flow", "left"] == pytest.approx(-10 + 3, rel=1e-6)
    assert flows["heat_flow", "right"] == pytest.approx(10 + 1, rel=1e-6)


def test_sites_that_take_a_species_and_release_heat(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    rate = "1e4[m^3/(mol*s)]*(temperature/300[K])*c*(2[mol/m^3] - held) - 1e3[1/s]*held"
    heat = f'      - {{type: heat_source, power_density: {{expression: "50[J/mol]*({rate})"}}}}\n'
    text = (
        HEAT.format(degree=1, left="300 K", sources=heat)
        + f"""\
  s:
    type: species_transport
    field: c
    discretization: {{degree: 1}}
    boundary_conditions:
      - {{type: concentration, boundaries: left, concentration: 1 mol/m^3}}
      - {{type: concentration, boundaries: right, concentration: 0 mol/m^3}}
    sources: [{{type: species_source, production_rate: {{expression: "-({rate})"}}}}]
    initial: {{c: 0 mol/m^3}}
state_variables:
  held: {{physics: s, unit: mol/m^3, initial: 0 mol/m^3, coupling: implicit, rate: "{rate}"}}
"""
    )
    flows = _flows(write_model, shared_dir, "sorption_heat", text)
    assert flows["molar_flow", "left"] == pytest.approx(-0.1, rel=1e-6)
    assert flows["molar_flow", "right"] == pytest.approx(0.1, rel=1e-6)
    assert flows["heat_flow", "left"] == pytest.approx(0, abs=1e-6)
    assert flows["heat_flow", "right"] == pytest.approx(0, abs=1e-6)

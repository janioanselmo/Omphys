"""An exchange of a species with a state variable written by hand (ADR 0061, item 6).

The user gives the rate twice: to a ``state_variables`` entry with ``coupling: implicit`` and,
with the opposite sign, to the sources of the species. The variable is kept at the nodes of its
elements; the sources are integrated there too, or every step would take the error of the
interpolation from the species, for ever.

- The steady flow through sites that are full is ``D c0 / L`` on both faces, on ten cells.
- The same numbers as the source ``immobile_exchange``, which writes the rate once.
- An exchange split between a first-order ``reaction`` and a source.

Each check holds under ``mpirun -n 2``.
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
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.1 m}}
materials:
  m: {{regions: [bar], properties: {{diffusivity: 0.1 m^2/s}}}}
physics:
  s:
    type: species_transport
    field: c
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: concentration, boundaries: left, concentration: 1 mol/m^3}}
      - {{type: concentration, boundaries: right, concentration: 0 mol/m^3}}
    sources: [{sources}]
    initial: {{c: 0 mol/m^3}}
{states}studies:
  main: {{steps: [{{type: transient, span: {{end: {end} s, step: 2 s}}, scheme: backward_euler}}]}}
output: {{formats: []}}
"""
N, K, P = "2[mol/m^3]", "1e4[m^3/(mol*s)]", "1e3[1/s]"
RATE = f"{K}*c*({N} - held) - {P}*held"
WHOLE = '{type: species_source, production_rate: {expression: "-(' + RATE + ')"}}'
SPLIT = (
    "{type: reaction, rate_constant: 2e4 1/s}, {type: species_source, production_rate: "
    '{expression: "' + f"{K}*c*held + {P}*held" + '"}}'
)
SOURCE = (
    "{type: immobile_exchange, capacity: 2 mol/m^3, capture_constant: 1e4 m^3/(mol*s), "
    "release_constant: 1e3 1/s, field: held}"
)
STATE = (
    "state_variables:\n  held: {physics: s, unit: mol/m^3, initial: 0 mol/m^3, "
    f'coupling: implicit, rate: "{RATE}"}}\n'
)


def _flows(
    write_model: Callable[[str, str], Path],
    folder: Path,
    name: str,
    sources: str,
    states: str = STATE,
    degree: int = 1,
    end: int = 400,
) -> tuple[dict[str, float], list[Any]]:
    """Run a slab; return the molar flow out of each face at the end, and the warnings."""
    text = MODEL.format(name=name, sources=sources, states=states, degree=degree, end=end)
    report = run(write_model(name, text), folder / name)
    assert report.ok, [str(p) for p in report.problems]
    result = report.result
    flows = {
        str(q.boundary): q.value for q in result.boundary_quantities if q.name == "molar_flow"
    }
    print(f"{name}: {flows}")
    return flows, [n for n in result.info.get("notes", ()) if "not conserved" in n]


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("sources", [WHOLE, SPLIT], ids=["whole", "split"])
def test_filled_sites_let_the_steady_flow_through(
    shared_dir: Path, write_model: Callable[[str, str], Path], sources: str, degree: int
) -> None:
    """Long after breakthrough nothing is exchanged: what enters is what leaves."""
    name = f"slab_{'whole' if sources == WHOLE else 'split'}_{degree}"
    flows, warned = _flows(write_model, shared_dir, name, sources, degree=degree)
    assert flows["right"] == pytest.approx(0.1, rel=1e-6)
    assert flows["left"] == pytest.approx(-0.1, rel=1e-6)
    assert not warned


def test_the_same_as_the_source_that_writes_the_rate_once(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    """While the sites still fill."""
    hand, _ = _flows(write_model, shared_dir, "slab_hand", WHOLE, end=40)
    once, _ = _flows(write_model, shared_dir, "slab_once", SOURCE, states="", end=40)
    assert hand["left"] == pytest.approx(once["left"], rel=1e-7)
    assert hand["right"] == pytest.approx(once["right"], abs=1e-7 * abs(once["left"]))

"""The coefficient-form PDE against the heat, species and electric modules and closed forms.

Each equivalence writes the same problem twice, once for the dedicated module
and once as a ``pde``, runs both with ``omphys run`` on the same mesh and
compares the field on the probes and the consistent boundary flows: the forms
are the same up to the order of summation, so they agree to round-off.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

GEOMETRY_2D = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [base, walls]
  source: {{primitive: rectangle, size: [1 m, 0.5 m], sides: {{base: ymin, walls: xmax}}}}
mesh: {{max_size: 0.05 m}}
probes:
  line: {{line: {{from: [0 m, 0.25 m], to: [1 m, 0.25 m], points: 11}}}}
"""

HEAT = """\
materials:
  steel:
    regions: plate
    properties:
      thermal_conductivity: 45 W/(m*K)
      density: 7800 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: base, temperature: 80 degC}}
      - type: convection
        boundaries: walls
        heat_transfer_coefficient: 10 W/(m^2*K)
        external_temperature: 20 degC
    sources:
      - {{type: heat_source, power_density: 1 kW/m^3}}
    initial: {{temperature: 20 degC}}
"""

HEAT_AS_PDE = """\
materials: {{}}
physics:
  heat:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: temperature
      unit: K
      source_unit: W/m^3
      coefficients:
        damping: 3.9e6 J/(m^3*K)
        diffusion: 45 W/(m*K)
        source: 1 kW/m^3
    boundary_conditions:
      - {{type: dirichlet, boundaries: base, temperature: 80 degC}}
      - type: flux
        boundaries: walls
        flux: 2931.5 W/m^2                   # h T_ext = 10 W/(m^2 K) x 293.15 K
        absorption: 10 W/(m^2*K)
    initial: {{temperature: 20 degC}}
"""

STATIONARY = """\
studies:
  main: {steps: [{type: stationary}]}
"""
TRANSIENT = """\
studies:
  main:
    steps:
      - {type: transient, span: {end: 2 h, step: 10 min}, scheme: crank_nicolson}
"""


def _column(rows: list[dict[str, str]], field: str) -> list[float]:
    [key] = [k for k in rows[0] if k.startswith(f"{field} [")]
    return [float(row[key]) for row in rows]


def _flows(report: object, name: str) -> dict[str, float]:
    result = report.result  # type: ignore[attr-defined]
    return {q.boundary: q.value for q in result.boundary_quantities if q.name == name}


def _run(
    shared_dir: Path, write_model: Callable[[str, str], Path], name: str, text: str
) -> tuple[object, Path]:
    out = shared_dir / f"out_{name}"
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    return report, out


@pytest.mark.parametrize(("study", "degree"), [(STATIONARY, 1), (STATIONARY, 2), (TRANSIENT, 2)])
def test_heat_written_as_a_pde_gives_the_heat_module_answer(
    study: str,
    degree: int,
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    tag = f"{'t' if 'transient' in study else 's'}{degree}"
    heat, heat_out = _run(
        shared_dir,
        write_model,
        f"heat_{tag}",
        GEOMETRY_2D.format(name=f"heat_{tag}") + HEAT.format(degree=degree) + study,
    )
    pde, pde_out = _run(
        shared_dir,
        write_model,
        f"pde_{tag}",
        GEOMETRY_2D.format(name=f"pde_{tag}") + HEAT_AS_PDE.format(degree=degree) + study,
    )
    expected = _column(probe_rows(heat_out), "temperature")
    got = _column(probe_rows(pde_out), "temperature")
    worst = max(abs(a - b) / abs(a) for a, b in zip(expected, got, strict=True))
    flows_heat, flows_pde = _flows(heat, "heat_flow"), _flows(pde, "flow")
    print(f"heat as pde {tag}: worst relative probe difference {worst:.2e}")
    print(f"  heat_flow {flows_heat}\n  flow      {flows_pde}")
    assert worst < 1e-11
    assert flows_pde.keys() == flows_heat.keys()
    for boundary, value in flows_heat.items():
        assert flows_pde[boundary] == pytest.approx(value, rel=1e-9, abs=1e-9)


CHANNEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [channel]
  boundaries: [inlet, outlet, fed]
  source:
    primitive: rectangle
    size: [1 m, 0.2 m]
    sides: {{inlet: xmin, outlet: xmax, fed: ymax}}
mesh: {{max_size: 0.02 m}}
probes:
  line: {{line: {{from: [0 m, 0.1 m], to: [1 m, 0.1 m], points: 11}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

SPECIES = """\
materials:
  water: {regions: channel, properties: {diffusivity: 0.01 m^2/s}}
physics:
  species:
    type: species_transport
    discretization: {degree: 2}
    boundary_conditions:
      - {type: concentration, boundaries: inlet, concentration: 1 mol/m^3}
      - {type: outflow, boundaries: outlet}
      - {type: molar_flux, boundaries: fed, molar_flux: 0.002 mol/(m^2*s)}
    sources:
      - {type: advection, velocity_x: 0.05 m/s, velocity_y: 0.01 m/s, streamline_stabilization: 0}
      - {type: reaction, rate_constant: 0.02 1/s}
      - {type: species_source, production_rate: 0.001 mol/(m^3*s)}
"""

SPECIES_AS_PDE = """\
materials: {}
physics:
  species:
    type: pde
    discretization: {degree: 2}
    equation:
      form: coefficient
      field: concentration
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
        diffusion: 0.01 m^2/s
        conservative_convection: [-0.05 m/s, -0.01 m/s]     # Gamma = -D grad c + u c
        absorption: 0.02 1/s
        source: 0.001 mol/(m^3*s)
    boundary_conditions:
      - {type: dirichlet, boundaries: inlet, concentration: 1 mol/m^3}
      - {type: flux, boundaries: outlet, absorption: 0.05 m/s}   # outflow: q = u . n
      - {type: flux, boundaries: fed, flux: 0.002 mol/(m^2*s)}
"""


def test_species_written_as_a_pde_gives_the_species_module_answer(
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    species, species_out = _run(
        shared_dir, write_model, "species", CHANNEL.format(name="species") + SPECIES
    )
    pde, pde_out = _run(
        shared_dir, write_model, "species_pde", CHANNEL.format(name="species_pde") + SPECIES_AS_PDE
    )
    expected = _column(probe_rows(species_out), "concentration")
    got = _column(probe_rows(pde_out), "concentration")
    worst = max(abs(a - b) / abs(a) for a, b in zip(expected, got, strict=True))
    flows_species, flows_pde = _flows(species, "molar_flow"), _flows(pde, "flow")
    print(f"species as pde: worst relative probe difference {worst:.2e}")
    print(f"  molar_flow {flows_species}\n  flow       {flows_pde}")
    assert worst < 1e-11
    for boundary, value in flows_species.items():
        assert flows_pde[boundary] == pytest.approx(value, rel=1e-9, abs=1e-12)


LINE = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.01 m}}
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
      coefficients: {{{coefficients}}}
    boundary_conditions:
{conditions}
probes:
  line: {{line: {{from: [0 m], to: [1 m], points: 11}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_reaction_diffusion_against_cosh(
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """``-c u'' + a u = 0``, ``u'(0) = 0``, ``u(1) = 1``: ``cosh(x/l)/cosh(1/l)``, l² = c/a."""
    c, a = 0.5, 8.0
    ell = math.sqrt(c / a)
    text = LINE.format(
        name="cosh",
        coefficients="diffusion: 0.5, absorption: 8 1/m^2",
        conditions="      - {type: dirichlet, boundaries: right, u: 1}",
    )
    report, out = _run(shared_dir, write_model, "cosh", text)
    got = _column(probe_rows(out), "u")
    exact = [math.cosh(i / 10 / ell) / math.cosh(1 / ell) for i in range(11)]
    worst = max(abs(g - e) for g, e in zip(got, exact, strict=True))
    flow = _flows(report, "flow")["right"]  # outward Gamma . n = -c u'(1)
    expected_flow = -c * math.tanh(1 / ell) / ell
    print(f"cosh: worst probe error {worst:.2e}; flow {flow!r} exact {expected_flow!r}")
    assert worst < 1e-6
    assert flow == pytest.approx(expected_flow, rel=1e-6)


def test_convection_diffusion_boundary_layer(
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """``-c u'' + b u' = 0``, ``u(0) = 0``, ``u(1) = 1``: ``(e^(Pe x) - 1)/(e^Pe - 1)``."""
    peclet = 10.0
    text = LINE.format(
        name="layer",
        coefficients="diffusion: 0.1, convection: [1 1/m]",
        conditions=(
            "      - {type: dirichlet, boundaries: left, u: 0}\n"
            "      - {type: dirichlet, boundaries: right, u: 1}"
        ),
    )
    _, out = _run(shared_dir, write_model, "layer", text)
    got = _column(probe_rows(out), "u")
    exact = [math.expm1(peclet * i / 10) / math.expm1(peclet) for i in range(11)]
    worst = max(abs(g - e) for g, e in zip(got, exact, strict=True))
    print(f"boundary layer: worst probe error {worst:.2e}")
    assert worst < 1e-5


ELECTRIC_GEOMETRY = {
    "plane": """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [plate]
  boundaries: [terminal, ground_end, fed]
  source:
    primitive: rectangle
    size: [10 cm, 4 cm]
    sides: {{terminal: xmin, ground_end: xmax, fed: ymax}}
mesh: {{max_size: 4 mm}}
probes:
  line: {{line: {{from: [0 m, 2 cm], to: [10 cm, 2 cm], points: 11}}}}
""",
    "axisymmetric": """\
schema_version: 1
name: {name}
geometry:
  space: 2d_axisymmetric
  regions: [plate]
  boundaries: [terminal, ground_end, fed]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [4 mm, 2 mm]
    sides: {{terminal: xmin, ground_end: xmax, fed: ymax}}
mesh: {{max_size: 0.2 mm}}
probes:
  line: {{line: {{from: [1 mm, 1 mm], to: [5 mm, 1 mm], points: 11}}}}
""",
}

ELECTRIC = """\
materials:
  m: {{regions: plate, properties: {{electrical_conductivity: 2 S/m}}}}
physics:
  electric:
    type: electric_currents
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 5 V}}
      - {{type: ground, boundaries: ground_end}}
      - {{type: normal_current_density, boundaries: fed, current_density: 3 A/m^2}}
    sources:
      - {{type: current_source, current_source: 40 A/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

ELECTRIC_AS_PDE = """\
materials: {{}}
physics:
  electric:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: electric_potential
      unit: V
      source_unit: A/m^3
      coefficients:
        diffusion: 2 S/m            # J = -sigma grad V, div J = Q_j
        source: 40 A/m^3
    boundary_conditions:
      - {{type: dirichlet, boundaries: terminal, electric_potential: 5 V}}
      - {{type: dirichlet, boundaries: ground_end, electric_potential: 0 V}}
      - {{type: flux, boundaries: fed, flux: 3 A/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize(("space", "degree"), [("plane", 1), ("plane", 2), ("axisymmetric", 2)])
def test_electric_currents_written_as_a_pde_give_the_electric_module_answer(
    space: str,
    degree: int,
    shared_dir: Path,
    write_model: Callable[[str, str], Path],
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """The same sigma problem (electrode, ground, fed face, current source) both ways (V3)."""
    tag = f"{space}{degree}"
    geometry = ELECTRIC_GEOMETRY[space]
    electric, electric_out = _run(
        shared_dir,
        write_model,
        f"electric_{tag}",
        geometry.format(name=f"electric_{tag}") + ELECTRIC.format(degree=degree),
    )
    pde, pde_out = _run(
        shared_dir,
        write_model,
        f"electric_pde_{tag}",
        geometry.format(name=f"electric_pde_{tag}") + ELECTRIC_AS_PDE.format(degree=degree),
    )
    expected = _column(probe_rows(electric_out), "electric_potential")
    got = _column(probe_rows(pde_out), "electric_potential")
    worst = max(abs(a - b) for a, b in zip(expected, got, strict=True)) / 5.0
    currents, flows = _flows(electric, "current"), _flows(pde, "flow")
    print(f"electric as pde {tag}: worst probe difference / 5 V {worst:.2e}")
    print(f"  current {currents}\n  flow    {flows}")
    assert worst < 1e-11
    assert flows.keys() == currents.keys()
    for boundary, value in currents.items():
        assert flows[boundary] == pytest.approx(value, rel=1e-9, abs=1e-12)

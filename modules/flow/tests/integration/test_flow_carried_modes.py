"""Decay rates of heat and species carried by a velocity that ``laminar_flow`` solves (ADR 0051).

Poiseuille flow is in the discrete space, so an ``eigenvalue`` step after the flow's gives the
rates of the same parabola written as an expression. Holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

PARABOLA = '{expression: "6[m/s]*(y/1[m])*(1 - y/1[m])"}'
COMPUTED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"

CHANNEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{inlet: xmin, outlet: xmax, walls: [ymin, ymax]}}
mesh: {{max_size: 0.1 m}}
materials:
  fluid:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 1 Pa*s
      thermal_conductivity: 0.5 W/(m*K)
      heat_capacity: 1 J/(kg*K)
      diffusivity: 0.25 m^2/s
physics:
  flow:
    type: laminar_flow
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: inlet_velocity, boundaries: inlet, normal_velocity: {parabola}}}
      - {{type: outlet, boundaries: outlet}}
      - {{type: wall, boundaries: walls}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: temperature, boundaries: [inlet, walls], temperature: 300 K}}
    sources:
      - {{type: advection, {velocity}}}
  species:
    type: species_transport
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: concentration, boundaries: inlet, concentration: 0 mol/m^3}}
      - {{type: outflow, boundaries: outlet}}
    sources:
      - {{type: advection, {velocity}}}
studies:
  main:
    steps:
      - {{type: stationary, physics: [flow]}}
      - {{type: eigenvalue, modes: 3, physics: [heat, species]}}
"""


def test_modes_in_a_solved_flow(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    found, notes = {}, {}
    for name, velocity in (("solved", COMPUTED), ("written", f"velocity_x: {PARABOLA}")):
        text = CHANNEL.format(name=name, velocity=velocity, parabola=PARABOLA)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        modes = report.result.modes
        assert [m.physics for m in modes[:1]] == ["heat"] and len(modes) >= 6
        assert not any(m.flag == "sensitive" for m in modes)
        [note] = [n for n in report.manifest["engine"]["notes"] if "Péclet" in n]
        assert note.startswith("physics heat: advection, largest cell Péclet number 0.")
        notes[name] = note
        degrees = [n for n in report.manifest["engine"]["notes"] if "elements of degree 2" in n]
        assert len(degrees) == (2 if name == "solved" else 0)  # heat and species (ADR 0063)
        found[name] = [complex(m.eigenvalue, m.imaginary or 0) for m in modes]
    print(f"modes in a channel: {found}")
    assert notes["solved"] == notes["written"]  # the velocity is known before the step
    assert found["solved"] == pytest.approx(found["written"], rel=1e-7)

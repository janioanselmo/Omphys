"""``engine.elements`` and the line of ``omphys run`` name the elements that were solved."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.use_cases.elements import element_lines
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

HEAD = """\
schema_version: 1
name: names
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [west, east, sides]
  interfaces: {joint: {between: [left, right]}}
  source:
    shapes:
      a: {primitive: rectangle, size: [1 cm, 1 cm]}
      b: {primitive: rectangle, size: [1 cm, 1 cm], origin: [1 cm, 0 cm]}
    regions: {left: a, right: b}
    boundaries: {west: a.xmin, east: b.xmax, sides: [a.ymin, a.ymax, b.ymin, b.ymax]}
mesh: {max_size: 5 mm}
materials:
  all:
    regions: [left, right]
    properties:
      thermal_conductivity: 1 W/(m*K)
      electrical_conductivity: 1 S/m
      density: 1000 kg/m^3
      dynamic_viscosity: 1 Pa*s
      youngs_modulus: 1 GPa
      poissons_ratio: 0.3
physics:
"""
STATIONARY = "studies: {main: {steps: [{type: stationary}]}}\n"
HEAT = """\
  heat:
    type: heat_transfer
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: temperature, boundaries: west, temperature: 300 K}
      - {type: temperature, boundaries: east, temperature: 310 K}
"""
CONTACT = "      - {type: thermal_contact, boundaries: joint, contact_resistance: 0.01 m^2*K/W}\n"
CURRENT = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: west, electric_potential: 0 V}
      - {type: electric_potential, boundaries: east, electric_potential: 1 V}
"""
JOULE = "couplings: {joule: {type: joule_heating, physics: {electric: electric, heat: heat}}}\n"
FLOW = """\
  flow:
    type: laminar_flow
    boundary_conditions:
      - {type: wall, boundaries: [west, east, sides]}
"""
SOLID = """\
  solid:
    type: solid_mechanics
    options: {formulation: mixed}
    discretization: {degree: 2}
    boundary_conditions:
      - {type: fixed, boundaries: west}
"""
MODES = "studies: {main: {steps: [{type: eigenfrequency, modes: 1}]}}\n"
CAVITY = """\
schema_version: 1
name: cavity
geometry:
  space: 3d
  regions: [air]
  boundaries: [metal]
  source:
    shapes: {box: {primitive: box, size: [3 cm, 2 cm, 4 cm]}}
    regions: {air: box}
    boundaries: {metal: [box.xmin, box.xmax, box.ymin, box.ymax, box.zmin, box.zmax]}
mesh: {max_size: 2 cm}
materials:
  air: {regions: air, properties: {relative_permittivity: 1}}
physics:
  box:
    type: cavity_modes
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
"""
P2 = "Lagrange P2 elements"


@pytest.fixture
def shared_dir(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


@pytest.mark.parametrize(
    ("body", "said"),
    [
        (HEAT.replace("DEGREE", "1") + STATIONARY, []),
        (HEAT.replace("DEGREE", "2") + STATIONARY, [f"heat: {P2}"]),
        (HEAT.replace("DEGREE", "2") + CONTACT + STATIONARY, [f"heat: {P2}"]),
        (CURRENT + HEAT.replace("DEGREE", "2") + JOULE + STATIONARY, [f"heat: {P2}"]),
        (CURRENT + HEAT.replace("DEGREE", "2") + CONTACT + JOULE + STATIONARY, [f"heat: {P2}"]),
        (FLOW + STATIONARY, [f"flow: {P2} (velocity), Lagrange P1 elements (pressure)"]),
        *(
            (
                SOLID + study,
                [f"solid: {P2} (displacement), Lagrange P1 elements (auxiliary unknown)"],
            )
            for study in (STATIONARY, MODES)
        ),
        (
            CAVITY + MODES,
            [
                "box: Nédélec (first kind) elements of degree 2 (electric_field), "
                f"{P2} (auxiliary unknown)"
            ],
        ),
    ],
    ids=[
        "p1",
        "p2",
        "contact",
        "coupled",
        "coupled contact",
        "flow",
        "mixed",
        "mixed modes",
        "cavity",
    ],
)
def test_the_elements_that_were_solved(body: str, said: list[str], shared_dir: Path) -> None:
    from mpi4py import MPI

    if "type: cavity_modes" in body:
        pytest.importorskip("omphys_rf")  # no release has it, nor the engine image
    path = shared_dir / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(
            body if body.startswith("schema_version") else HEAD + body, encoding="utf-8"
        )
    MPI.COMM_WORLD.barrier()
    report = run(path, shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    entries: list[dict[str, Any]] = report.manifest["engine"]["elements"]
    assert element_lines(entries) == said
    assert [e["physics"] for e in entries] == list(report.manifest["physics"])
    # what the model asked for stays where it was
    for entry in entries:
        asked = report.manifest["physics"][entry["physics"]]["discretization"]["degree"]
        assert entry["elements"][0]["degree"] == asked

"""A property with a default value in the formulation (``FenicsxContext.material_field``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh import GmshMesher
from omphys.interfaces.api import validate

pytest.importorskip("dolfinx")

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: rods
geometry:
  space: 1d
  regions: [given, varying, left_out]
  boundaries: [ends]
  source:
    shapes:
      a: {primitive: interval, size: [1 m]}
      b: {primitive: interval, size: [1 m], origin: [1 m]}
      c: {primitive: interval, size: [1 m], origin: [2 m]}
    regions: {given: a, varying: b, left_out: c}
    boundaries: {ends: [a.xmin, c.xmax]}
mesh: {max_size: 0.25 m}
materials:
  one: {regions: given, properties: {thermal_conductivity: 1 W/(m*K), density: 5 kg/m^3}}
  two:
    regions: varying
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: {expression: "2[kg/m^3]*x/1[m]"}
  three: {regions: left_out, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions: [{type: temperature, boundaries: ends, temperature: 0 degC}]
studies:
  main: {steps: [{type: stationary}]}
"""


def test_the_default_holds_only_where_the_material_gives_nothing(tmp_path: Path) -> None:
    from dolfinx import fem
    from mpi4py import MPI

    path = tmp_path / "rods.yaml"
    path.write_text(MODEL, encoding="utf-8")
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, tmp_path)
    context = FenicsxContext(model, mesh, model.physics[0], model.studies[0].steps[0])

    with pytest.raises(SimulationError, match="three has no property 'density'"):
        context.material_field("density")

    density = context.material_field("density", 7.0)
    found = [
        context.mesh.comm.allreduce(
            fem.assemble_scalar(context.form(density * context.dx([region]))), op=MPI.SUM
        )
        for region in context.regions()
    ]
    assert found == pytest.approx([5.0, 3.0, 7.0])

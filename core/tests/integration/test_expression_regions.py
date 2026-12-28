"""The expression of a property is evaluated in the regions of its material only.

A field solved in part of the regions is zero elsewhere, and so ``1 / temperature`` has no value
there: neither the property, nor its derivative, nor its trace on an interface may take it. In
the region of the material nothing is hidden: a value that is not a number stays one.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh import GmshMesher
from omphys.interfaces.api import validate

pytest.importorskip("dolfinx")

pytestmark = pytest.mark.integration

CONDUCTIVITY = "thermal_conductivity"
OF_T = '{expression: "6[W/(m*K)]*1[K]/temperature"}'
OF_X = '{expression: "1[W/(m*K)]*sqrt((1[m] - x)/1[m])"}'
PRINCIPAL = f"{{principal: [{OF_T}, 1 W/(m*K)]}}"

MODEL = """\
schema_version: 1
name: plates
geometry:
  space: 2d
  regions: [warm, other]
  boundaries: [ends]
  interfaces: {middle: {between: [warm, other]}}
  source:
    shapes:
      a: {primitive: rectangle, size: [1 m, 1 m]}
      b: {primitive: rectangle, size: [1 m, 1 m], origin: [1 m, 0 m]}
    regions: {warm: a, other: b}
    boundaries: {ends: [a.xmin, a.ymin, a.ymax, b.xmax, b.ymin, b.ymax]}
mesh: {max_size: 0.5 m}
materials:
  one: {regions: warm, properties: {thermal_conductivity: VALUE}}
  two: {regions: other, properties: {thermal_conductivity: 5 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions: [{type: temperature, boundaries: ends, temperature: 300 K}]
studies:
  main: {steps: [{type: stationary}]}
"""


def _context(folder: Path, value: str) -> FenicsxContext:
    path = folder / "plates.yaml"
    path.write_text(MODEL.replace("VALUE", value), encoding="utf-8")
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshMesher().mesh(model, report.document.geometry.source, folder)
    return FenicsxContext(model, mesh, model.physics[0], model.studies[0].steps[0])


def _temperature(context: FenicsxContext, value: float) -> Any:
    """``value`` in the cells of the region ``warm``, zero in the others."""
    from dolfinx import fem

    found = fem.Function(fem.functionspace(context.mesh, ("DG", 1)))
    cells = context.region_cells(Identifier("warm"))
    found.x.array[found.function_space.dofmap.list[cells].ravel()] = value
    return found


def _integral(context: FenicsxContext, integrand: Any) -> float:
    from dolfinx import fem
    from mpi4py import MPI

    local = fem.assemble_scalar(context.form(integrand))
    return float(context.mesh.comm.allreduce(local, op=MPI.SUM))


def _by_region(context: FenicsxContext, value: Any) -> list[float]:
    return [_integral(context, value * context.dx([region])) for region in context.regions()]


def test_the_value_the_derivative_and_the_trace(tmp_path: Path) -> None:
    import ufl
    from dolfinx import fem

    context = _context(tmp_path, OF_T)
    temperature = _temperature(context, 3.0)
    k = context.material_expression(CONDUCTIVITY, {"temperature": temperature})
    assert _by_region(context, k) == pytest.approx([2.0, 5.0])

    change = fem.Function(temperature.function_space)
    change.x.array[:] = 1.0
    slope = ufl.derivative(k * context.dx(), temperature, change)
    assert _integral(context, slope) == pytest.approx(-6 / 3.0**2)

    middle = context.dS([Identifier("middle")])
    traces = [_integral(context, k(side) * middle) for side in "+-"]
    assert sorted(traces) == pytest.approx([2.0, 5.0])


def test_a_principal_value(tmp_path: Path) -> None:
    context = _context(tmp_path, PRINCIPAL)
    fields = {"temperature": _temperature(context, 3.0)}
    k = context.material_tensor_expression(CONDUCTIVITY, fields)
    assert _by_region(context, k[0, 0]) == pytest.approx([2.0, 5.0])
    assert _by_region(context, k[1, 1]) == pytest.approx([1.0, 5.0])


@pytest.mark.parametrize("helper", ["material_field", "material_expression"])
def test_an_expression_of_the_coordinates(tmp_path: Path, helper: str) -> None:
    context = _context(tmp_path, OF_X)
    arguments: tuple[Any, ...] = () if helper == "material_field" else ({},)
    k = getattr(context, helper)(CONDUCTIVITY, *arguments)
    assert _by_region(context, k) == pytest.approx([2 / 3, 5.0], rel=0.02)


def test_what_is_not_a_number_in_the_region_itself_is_not_hidden(tmp_path: Path) -> None:
    context = _context(tmp_path, OF_T.replace("1[K]/temp", "(temperature/1[K])*1[K]/temp"))
    k = context.material_expression(CONDUCTIVITY, {"temperature": _temperature(context, 0.0)})
    here, other = _by_region(context, k)
    assert math.isnan(here)
    assert other == pytest.approx(5.0)

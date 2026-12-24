"""Quadrature of a rate divided by the concentration, without SUPG (CLAUDE.md, rule 6).

UFL counts ``c / (K + c)`` as ``c^2`` and gives a quotient no margin. The core adds
that of ``exp``, 2 degrees, to the terms divided by the unknown and to no other.

- **Degrees** of the nonlinear terms, for a Michaelis-Menten rate and for one that
  is polynomial.
- **Accuracy** of a whole run: a stiff Michaelis-Menten rate, balanced by the
  production of c = 5 sin(pi x) sin(pi y), has the error of a degree 20 rule. With
  UFL's own degree the error is 2 to 3 times larger with P2.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.infrastructure.fenicsx import FenicsxContext
from omphys.infrastructure.fenicsx.quadrature import nonlinear_terms
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_species.infrastructure.fenicsx import SpeciesFenicsxFormulation

pytestmark = pytest.mark.integration

WriteModel = Callable[[str, str], Path]
MICHAELIS = (
    "{type: michaelis_menten, maximum_rate: 1e4 mol/(m^3*s), michaelis_constant: 0.1 mol/m^3}"
)
SQUARE = "{type: power_law_reaction, rate_constant: 1 1/s, order: 2}"

MODEL = """\
schema_version: 1
name: rate
geometry:
  space: 2d
  regions: [body]
  boundaries: [fixed]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {fixed: [xmin, xmax, ymin, ymax]}
mesh: {max_size: SIZE m}
materials:
  m: {regions: body, properties: {diffusivity: 0.01 m^2/s}}
physics:
  species:
    type: species_transport
    discretization: {degree: DEGREE}
    boundary_conditions:
      - {type: concentration, boundaries: fixed, concentration: 0 mol/m^3}
    sources:
      - RATE
      - {type: species_source, production_rate: {expression: "PRODUCTION"}}
studies:
  main: {steps: [{type: stationary}]}
probes: {PROBES}
"""


def _model(rate: str, degree: str, n: int, production: str = "1[mol/m^3/s]") -> str:
    grid = "center: {point: [0.5 m, 0.5 m]}"
    for i, j in ((i, j) for i in range(8) for j in range(8)):
        grid += f", p{i}{j}: {{point: [{(i + 0.5) / 8} m, {(j + 0.5) / 8} m]}}"
    values = {"SIZE": str(1 / n), "DEGREE": degree, "RATE": rate}
    values |= {"PRODUCTION": production, "PROBES": grid}
    text = MODEL
    for key, value in values.items():
        text = text.replace(key, value)
    return text


@pytest.mark.parametrize(
    ("rate", "degree", "expected"),
    [(MICHAELIS, 1, 3 + 2), (MICHAELIS, 2, 6 + 2), (SQUARE, 2, None)],
)
def test_only_a_quotient_by_the_field_raises_the_degree(
    rate: str, degree: int, expected: int | None, write_model: WriteModel
) -> None:
    from dolfinx import fem

    path = write_model("degrees", _model(rate, str(degree), 2))
    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    context = FenicsxContext(model, mesh, setup, model.studies[0].steps[0])
    formulation = SpeciesFenicsxFormulation()
    u = fem.Function(formulation.stationary(context, setup).space)
    terms = nonlinear_terms(formulation, context, setup, u)
    assert terms is not None
    found = {i.metadata().get("quadrature_degree") for i in terms.form.integrals()}
    assert found == {expected}


def test_a_stiff_rate_has_the_error_of_a_fine_quadrature(
    write_model: WriteModel, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    shape = "5[mol/m^3]*sin(pi*x/1[m])*sin(pi*y/1[m])"
    production = f"0.02[1/s]*pi^2*{shape} + 1e4[mol/m^3/s]*{shape}/(0.1[mol/m^3] + {shape})"
    errors = {}
    for name, degree in (("rule", "2"), ("fine", "2, quadrature_degree: 20")):
        path = write_model(f"stiff_{name}", _model(MICHAELIS, degree, 12, production))
        report = run(path, path.parent / path.stem)
        assert report.ok and report.result is not None, [str(p) for p in report.problems]
        rows = probe_rows(path.parent / path.stem / "main_species_probes.csv")
        found = [float(row["concentration [mol/m**3]"]) for row in rows]
        exact = [
            5 * math.sin(math.pi * float(row["x [m]"])) * math.sin(math.pi * float(row["y [m]"]))
            for row in rows
        ]
        errors[name] = math.dist(found, exact)
    print(f"stiff rate P2: errors {errors}")
    assert errors["fine"] < 0.05  # mol/m^3: the production is that of the exact solution
    assert errors["rule"] < 1.3 * errors["fine"]

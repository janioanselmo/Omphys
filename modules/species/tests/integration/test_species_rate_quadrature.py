"""Quadrature of a stiff rate, without SUPG (CLAUDE.md, rule 6).

UFL counts ``c / (K + c)`` as ``c^2`` (degree 6 with P2), too little for a stiff
Michaelis-Menten rate on its own, but gives all the volume terms of a residual the
largest degree among them. The source that balances the rate then raises it. This
guards that: a degree fixed on some terms only would take the others out of the
group, with an error 3.5 times larger here.

- **Accuracy** of a whole run: a stiff rate balanced by the production of
  c = 5 sin(pi x) sin(pi y) has the error of a degree 20 rule.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

WriteModel = Callable[[str, str], Path]
MICHAELIS = (
    "{type: michaelis_menten, maximum_rate: 1e4 mol/(m^3*s), michaelis_constant: 0.1 mol/m^3}"
)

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


def _model(degree: str, n: int, production: str) -> str:
    grid = "center: {point: [0.5 m, 0.5 m]}"
    for i, j in ((i, j) for i in range(8) for j in range(8)):
        grid += f", p{i}{j}: {{point: [{(i + 0.5) / 8} m, {(j + 0.5) / 8} m]}}"
    values = {"SIZE": str(1 / n), "DEGREE": degree, "RATE": MICHAELIS}
    values |= {"PRODUCTION": production, "PROBES": grid}
    text = MODEL
    for key, value in values.items():
        text = text.replace(key, value)
    return text


def test_a_stiff_rate_has_the_error_of_a_fine_quadrature(
    write_model: WriteModel, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    shape = "5[mol/m^3]*sin(pi*x/1[m])*sin(pi*y/1[m])"
    production = f"0.02[1/s]*pi^2*{shape} + 1e4[mol/m^3/s]*{shape}/(0.1[mol/m^3] + {shape})"
    errors = {}
    for name, degree in (("rule", "2"), ("fine", "2, quadrature_degree: 20")):
        path = write_model(f"stiff_{name}", _model(degree, 12, production))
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

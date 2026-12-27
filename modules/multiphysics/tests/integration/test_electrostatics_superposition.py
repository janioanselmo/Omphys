"""Floating conductors and capacitance matrix with data that read another physics' field.

The superposition (ADR 0049) is solved while the forms are built, when the fields of the
physics solved in the same step have no values yet (ADR 0018). A metal plate between two
dielectrics (1D), one with a permittivity or a space charge that depends on the
temperature (600 K everywhere):

- the heat in an earlier step: ``V_f`` and the capacitance against the closed form, 1e-10;
- both in one step, segregated or monolithic: refused with a message;
- the capacitance matrix alone, with a space charge that reads the temperature: accepted in
  one step, since the matrix leaves the charges out.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
C_1, C_2 = EPS0 * 4.0 / 1e-3, EPS0 * 5.0 / 3e-3  # F/m^2, at 600 K
MODEL = """\
schema_version: 1
name: plate
geometry:
  space: 1d
  regions: [first, plate, second]
  boundaries: [left, right]
  interfaces:
    face_1: {{between: [first, plate]}}
    face_2: {{between: [plate, second]}}
  source:
    primitive: interval
    layers: {{first: 1 mm, plate: 0.5 mm, second: 3 mm}}
    sides: {{left: xmin, right: xmax}}
mesh: {{max_size: 0.25 mm}}
materials:
  a:
    regions: first
    properties: {{relative_permittivity: {eps}, thermal_conductivity: 1 W/(m*K)}}
  metal: {{regions: plate, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
  b: {{regions: second, properties: {{relative_permittivity: 5, thermal_conductivity: 1 W/(m*K)}}}}
physics:
  ht:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 600 K}}
  es:
    type: electrostatics
    regions: [first, second]
    boundary_conditions:
      - {{type: electric_potential, boundaries: left, electric_potential: 10 V{terminal}}}
      - {{type: ground, boundaries: right}}
      - {{type: {plate}, boundaries: [face_1, face_2]}}
    sources: [{source}]
studies:
  main: {{steps: [{steps}]{strategy}}}
"""
APART = "{type: stationary, physics: [ht]}, {type: stationary, physics: [es]}"
EPS = '{expression: "1 + temperature/200[K]"}'
CHARGE = (
    "{type: space_charge_density, regions: first, space_charge_density: "
    '{expression: "1e-5[C/m^3]*temperature/600[K]"}}'
)


def _text(**given: str) -> str:
    values = {
        "eps": "4",
        "terminal": "",
        "plate": "floating_potential",
        "source": "",
        "steps": APART,
        "strategy": "",
    }
    return MODEL.format(**{**values, **given})


def _together(strategy: str) -> dict[str, str]:
    return {"steps": "{type: stationary}", "strategy": f", coupling_strategy: {strategy}"}


def _solve(path: Path, out: Path) -> Any:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _floating(result: Any) -> float:
    pattern = re.compile(r"floating conductor \(.*\) at (\S+) V")
    [value] = [float(m.group(1)) for n in result.info["notes"] if (m := pattern.search(n))]
    return value


@pytest.mark.parametrize(
    ("given", "charge"),
    [
        ({"eps": EPS, "terminal": ", terminal: a"}, 0.0),
        ({"source": CHARGE}, 1e-5),
    ],
    ids=["permittivity", "charge"],
)
def test_the_field_of_an_earlier_step_is_read_as_it_is(
    given: dict[str, str],
    charge: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    result = _solve(write_model("apart", _text(**given)), shared_dir / "out")
    # A uniform charge rho over d puts half of rho d on each of its faces
    exact = (C_1 * 10.0 + charge * 1e-3 / 2) / (C_1 + C_2)
    print(f"V_f/exact - 1 = {_floating(result) / exact - 1:.2e}")
    assert _floating(result) == pytest.approx(exact, rel=1e-10)
    if "terminal" in given:
        [entry] = result.info["matrices"]
        assert entry["values"] == [[pytest.approx(C_1 * C_2 / (C_1 + C_2), rel=1e-10)]]


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize(
    ("given", "read"),
    [
        ({"eps": EPS}, "material model/a: relative_permittivity"),
        ({"eps": EPS, "plate": "zero_charge", "terminal": ", terminal: a"}, "a terminal"),
        ({"source": CHARGE}, "space_charge_density"),
    ],
    ids=["permittivity", "terminal", "charge"],
)
def test_a_field_of_the_same_step_is_refused(
    given: dict[str, str],
    read: str,
    strategy: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    path = write_model("together", _text(**given, **_together(strategy)))
    report = run(path, shared_dir / "out")
    problems = " ".join(str(p) for p in report.problems)
    print(problems)
    assert not report.ok
    assert "solve ht in an earlier step" in problems
    assert read in problems


def test_the_capacitance_matrix_leaves_out_a_charge_of_the_same_step(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = _text(
        source=CHARGE, plate="ground", terminal=", terminal: a", **_together("segregated")
    )
    [entry] = _solve(write_model("matrix", text), shared_dir / "out").info["matrices"]
    assert entry["values"] == [[pytest.approx(C_1, rel=1e-10)]]

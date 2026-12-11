"""``omphys validate`` of ``pde`` models in weak form (ADR 0026, item 8).

The weak form is checked like the other forms: units, test functions and the
linearity in them, with the file, the line, the key and the column of every
problem, before any FEM run.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omphys.interfaces.api import validate

HEAD = """\
schema_version: 1
name: m
geometry:
  space: 2d
  regions: [gel]
  boundaries: [coating, outer]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{coating: xmin, outer: xmax}}}}
physics:
  drug:
    type: pde
{body}
studies:
  s: {{steps: [{{type: {step}}}]}}
"""

# The drug of ADR 0026 section 1 in weak form, with a nonlinear decay and a
# coated face that releases the drug and lets part of it back.
GOOD = """\
    equation:
      form: weak
      field: c
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      weak:
        - {expression: "-2e-10[m^2/s]*inner(grad(c), grad(test(c)))"}
        - {expression: "-1e-4[1/s]*(1 + c/1[mol/m^3])*c*test(c)"}
        - {expression: "1e-6[mol/(m^3*s)]*test(c)"}
      coefficients: {damping: 1}
    boundary_conditions:
      - type: weak_contribution
        boundaries: coating
        contribution: {expression: "(1e-7[mol/(m^2*s)] - 1e-6[m/s]*c)*test(c)"}
      - {type: dirichlet, boundaries: outer, c: 0 mol/m^3}
    initial: {c: 0 mol/m^3}
"""

TRANSIENT = "transient, span: {end: 1 h, step: 10 min}"


def check(tmp_path: Path, body: str, step: str = TRANSIENT):  # type: ignore[no-untyped-def]
    path = tmp_path / "m.yaml"
    path.write_text(HEAD.format(body=body, step=step), encoding="utf-8")
    return validate(path)


def messages(report) -> list[str]:  # type: ignore[no-untyped-def]
    return [str(p) for p in report.problems]


def test_a_weak_form_is_valid_and_transient(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD)
    assert report.ok, messages(report)
    [setup] = report.model.physics
    form = setup.specification
    assert form.form == "weak"
    assert len(form.weak) == 3
    assert not setup.interface.quasi_static  # damping
    types = [str(t.name) for t in setup.interface.boundary_condition_types]
    assert types == ["dirichlet", "flux", "weak_contribution"]
    [spec] = setup.interface.boundary_condition_type("weak_contribution").parameters
    assert spec.tests == ("c",)
    assert spec.unit == "(mol/m**3/s)*m*(mol/m**3)"


def test_the_record_lists_each_contribution_with_its_unit_and_form(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD)
    assert report.ok, messages(report)
    [setup] = report.model.physics
    record = setup.specification.record(setup)
    assert record["form"] == "weak"
    terms = [(w["term"], w["unit"]) for w in record["weak"]]
    unit = "mol**2/m**6/s"
    assert terms == [("N", unit), ("N", unit), ("L", unit)]
    [boundary] = record["weak_conditions"]
    assert boundary["boundaries"] == ["coating"]
    assert boundary["term"] == "N"
    assert boundary["unit"] == "mol**2/m**5/s"
    assert record["coefficients"]["damping"]["term"] == "m"
    assert record["linear"] is False
    json.dumps(record)


def test_other_forms_have_no_weak_contribution_condition(tmp_path: Path) -> None:
    body = """\
    equation:
      form: coefficient
      field: c
      unit: 1
      source_unit: 1/m^2
      coefficients: {diffusion: 1}
    boundary_conditions:
      - {type: weak_contribution, boundaries: coating, contribution: {expression: "test(c)"}}
      - {type: dirichlet, boundaries: outer, c: 0}
"""
    report = check(tmp_path, body, "stationary")
    assert any("no boundary condition 'weak_contribution'" in m for m in messages(report))


@pytest.mark.parametrize(
    ("old", "new", "where", "message", "column"),
    [
        (  # an unknown symbol
            "-1e-4[1/s]*(1 + c/1[mol/m^3])",
            "-1e-4[1/s]*(1 + k/1[mol/m^3])",
            "physics.drug.equation.weak[1]",
            "unknown variable 'k'",
            17,
        ),
        (  # a wrong dimension: a diffusivity in m^2 instead of m^2/s
            "-2e-10[m^2/s]*inner",
            "-2e-10[m^2]*inner",
            "physics.drug.equation.weak[0]",
            "must have the dimension of",
            1,
        ),
        (  # a term without the test function
            '1e-6[mol/(m^3*s)]*test(c)"',
            '1e-6[mol/(m^3*s)]*test(c) + 1[mol^2/(m^6*s)]"',
            "physics.drug.equation.weak[2]",
            "one side of this + has it and the other has not",
            27,
        ),
        (  # no test function at all
            '1e-6[mol/(m^3*s)]*test(c)"',
            '1e-6[mol/(m^3*s)]*c"',
            "physics.drug.equation.weak[2]",
            "must hold the test function test(c) in every term",
            1,
        ),
        (  # nonlinear in the test function
            "*c*test(c)",
            "*test(c)*test(c)/1[mol/m^3]",
            "physics.drug.equation.weak[1]",
            "multiplies it by itself",
            38,
        ),
        (  # a vector where a scalar is due
            "inner(grad(c), grad(test(c)))",
            "grad(c)*test(c)",
            "physics.drug.equation.weak[0]",
            "a weak contribution is a scalar",
            1,
        ),
        (  # the boundary contribution: a wrong dimension (a domain unit)
            '(1e-7[mol/(m^2*s)] - 1e-6[m/s]*c)*test(c)"',
            '1e-6[mol/(m^3*s)]*test(c)"',
            "physics.drug.boundary_conditions[0].contribution",
            "must have the dimension of",
            1,
        ),
        (  # the boundary contribution: nonlinear in the test function
            "1e-6[m/s]*c)*test(c)",
            "1e-6[m/s]*c)*test(c)*test(c)/1[mol/m^3]",
            "physics.drug.boundary_conditions[0].contribution",
            "multiplies it by itself",
            42,
        ),
    ],
)
def test_weak_contributions_are_refused_where_they_are_written(
    tmp_path: Path, old: str, new: str, where: str, message: str, column: int
) -> None:
    assert old in GOOD
    report = check(tmp_path, GOOD.replace(old, new, 1))
    found = [p for p in report.problems if message in p.message]
    assert found, messages(report)
    [problem] = found
    assert problem.field == where
    assert problem.line is not None
    assert f"column {column}:" in problem.message or problem.column == column


@pytest.mark.parametrize(
    ("old", "new", "where", "message"),
    [
        (
            "c: 0 mol/m^3}\n    initial",
            'c: {expression: "0[mol/m^3]*test(c)"}}\n    initial',
            "physics.drug.boundary_conditions[1].c",
            "test is available only in the weak form",
        ),
        (
            "coefficients: {damping: 1}",
            "coefficients: {damping: 1, diffusion: 1e-9 m^2/s}",
            "physics.drug.equation.coefficients.diffusion",
            "unknown coefficient 'diffusion'; coefficients of the weak form",
        ),
        (
            "coefficients: {damping: 1}",
            "coefficients: {damping: 1}\n      by_region: [{regions: gel, coefficients: {}}]",
            "physics.drug.equation.by_region",
            "by_region is not a key of the weak form",
        ),
        (
            '        - {expression: "1e-6[mol/(m^3*s)]*test(c)"}\n',
            "        - 1e-6 mol/(m^3*s)\n",
            "physics.drug.equation.weak[2]",
            "a weak contribution is an expression with the test function",
        ),
    ],
)
def test_misplaced_or_malformed_weak_keys_are_located(
    tmp_path: Path, old: str, new: str, where: str, message: str
) -> None:
    assert old in GOOD
    report = check(tmp_path, GOOD.replace(old, new, 1))
    found = [p for p in report.problems if message in p.message]
    assert found, messages(report)
    assert found[0].field == where


def test_a_weak_form_needs_its_contributions(tmp_path: Path) -> None:
    body = GOOD[: GOOD.index("      weak:")] + GOOD[GOOD.index("      coefficients:") :]
    report = check(tmp_path, body)
    [problem] = report.problems
    assert "the weak form needs weak" in problem.message
    assert problem.field == "physics.drug.equation.weak"


def test_a_weak_form_without_a_term_in_the_field_is_refused(tmp_path: Path) -> None:
    body = """\
    equation:
      form: weak
      field: c
      unit: 1
      source_unit: 1/m^2
      weak: {expression: "1[1/m^2]*test(c)"}
    boundary_conditions: [{type: dirichlet, boundaries: outer, c: 0}]
"""
    report = check(tmp_path, body, "stationary")
    [problem] = report.problems
    assert "no weak contribution reads the field c" in problem.message
    assert problem.field == "physics.drug.equation.weak"


def test_a_floating_weak_form_is_warned(tmp_path: Path) -> None:
    body = """\
    equation:
      form: weak
      field: c
      unit: 1
      source_unit: 1/m^2
      weak: {expression: "-inner(grad(c), grad(test(c))) + 1[1/m^2]*test(c)"}
"""
    report = check(tmp_path, body, "stationary")
    assert report.ok, messages(report)
    assert any("up to a constant" in str(w) for w in report.warnings)
    held = body + (
        "    boundary_conditions:\n"
        "      - {type: weak_contribution, boundaries: coating, contribution: {expression: "
        '"-1[1/m]*c*test(c)"}}\n'
    )
    report = check(tmp_path, held, "stationary")
    assert report.ok, messages(report)
    assert not any("up to a constant" in str(w) for w in report.warnings)


def test_a_weak_form_may_read_another_physics_field_and_its_gradient(tmp_path: Path) -> None:
    body = GOOD.replace(
        '"1e-6[mol/(m^3*s)]*test(c)"',
        '"1e-6[mol/(m^3*s)]*(1 + w)*test(c) - 1e-9[mol/(m*s)]*dot(grad(w), grad(test(c)))"',
    )
    other = """\
  other:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients: {diffusion: 1}
    boundary_conditions: [{type: dirichlet, boundaries: outer, w: 0}]
"""
    path = tmp_path / "m.yaml"
    text = HEAD.format(body=body, step=TRANSIENT).replace("studies:", other + "studies:")
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    assert report.ok, messages(report)

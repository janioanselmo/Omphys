"""``omphys validate`` of systems of ``pde`` physics (ADR 0026, PR 7).

A coefficient may read the field of another physics and its derivatives,
``diff(w, x)`` (ADR 0018's "no gradients of other fields" is lifted for the
coefficients of a ``pde``); the reads group the physics for the coupled solve.
A coupling role written into checks the residual unit of a ``pde`` bound to it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

SYSTEM = """\
schema_version: 1
name: system
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{left: xmin, right: xmax}}}}
physics:
  u:
    type: pde
    equation:
      form: {form}
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients:
{u_coefficients}
    boundary_conditions:
{u_conditions}
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: K
      source_unit: K/m^2
      coefficients:
        diffusion: 1
        conservative_source:
          - {{expression: "0.5[K]*diff(u, x)"}}
          - {{expression: "0.5[K]*diff(u, y)"}}
    boundary_conditions: [{{type: dirichlet, boundaries: [left, right], w: 300 K}}]
studies:
  main: {{steps: [{{type: stationary{strategy}}}]}}
"""

# Diffusion in w, convection along grad w (a chemotaxis-like drift), absorption.
CONVECTION = """\
        diffusion: {expression: "1 + (w/300[K])^2"}
        convection: [{expression: "diff(w, x)/1[K]"}, {expression: "diff(w, y)/1[K]"}]
        absorption: 1 1/m^2"""

DIRICHLET = "      - {type: dirichlet, boundaries: [left, right], u: 0}"


def check(tmp_path: Path, **values: str):  # type: ignore[no-untyped-def]
    fields = {
        "form": "coefficient",
        "u_coefficients": CONVECTION,
        "u_conditions": DIRICHLET,
        "strategy": "",
    }
    fields.update(values)
    path = tmp_path / "system.yaml"
    path.write_text(SYSTEM.format(**fields), encoding="utf-8")
    return validate(path)


def messages(report) -> list[str]:  # type: ignore[no-untyped-def]
    return [str(p) for p in report.problems]


@pytest.mark.parametrize("strategy", ["", ", coupling_strategy: monolithic"])
def test_two_equations_reading_each_others_gradients_are_one_group(
    tmp_path: Path, strategy: str
) -> None:
    report = check(tmp_path, strategy=strategy)
    assert report.ok, messages(report)
    study = report.model.studies[0]
    plan = report.model.solve_plan(study, study.steps[0])
    assert [[str(label) for label in group] for group in plan.groups] == [["u", "w"]]
    reads = sorted(n.message.strip() for n in report.notes if "reads" in n.message)
    assert reads == [
        "u reads w from w (equation: convection)",
        "u reads w from w (equation: diffusion)",
        "w reads u from u (equation: conservative_source)",
    ]
    [u, w] = report.model.physics
    convection = u.specification.coefficients.get("convection")
    assert [c.derivatives for c in convection] == [(("w", "x"),), (("w", "y"),)]
    # A coefficient reading only another physics' field stays in a or L (ADR 0018).
    record = u.specification.record(u)
    assert record["coefficients"]["convection"]["term"] == "a"
    assert record["coefficients"]["diffusion"]["term"] == "a"
    assert record["linear"] is True
    assert w.specification.record(w)["coefficients"]["conservative_source"]["term"] == "L"
    assert u.interface.residual_unit == "1/m^2"


def test_the_general_form_reads_the_gradient_of_another_field(tmp_path: Path) -> None:
    flux = """\
        flux:
          - {expression: "-diff(u, x) - u*diff(w, x)/1[K]"}
          - {expression: "-diff(u, y) - u*diff(w, y)/1[K]"}"""
    report = check(tmp_path, form="general", u_coefficients=flux)
    assert report.ok, messages(report)
    [u, _] = report.model.physics
    assert u.specification.record(u)["coefficients"]["flux"]["term"] == "N"


def test_diff_of_a_field_no_physics_solves_is_refused(tmp_path: Path) -> None:
    report = check(tmp_path, u_coefficients=CONVECTION.replace("diff(w, y)", "diff(c, y)"))
    unsolved, unknown = report.problems
    for problem in (unsolved, unknown):
        assert problem.field == "physics.u.equation.coefficients.convection[1]"
        assert problem.line is not None
    assert "convection reads c, which no other physics of the model solves" in unsolved.message
    assert "column 1: diff of 'c': no such field here; fields: w, u" in unknown.message


def test_diff_of_another_field_with_the_wrong_unit_is_refused(tmp_path: Path) -> None:
    report = check(tmp_path, u_coefficients=CONVECTION.replace("diff(w, x)/1[K]", "diff(w, x)"))
    [problem] = report.problems
    assert problem.field == "physics.u.equation.coefficients.convection[0]"
    assert "convection (beta, source_unit * m / unit)" in problem.message
    assert "1/m" in problem.message and "K/m" in problem.message


def test_diff_of_another_field_is_not_offered_in_conditions(tmp_path: Path) -> None:
    conditions = (
        DIRICHLET.replace("[left, right]", "left")
        + '\n      - {type: flux, boundaries: right, flux: {expression: "diff(w, x)*1[m/K]"}}'
    )
    report = check(tmp_path, u_conditions=conditions)
    [problem] = report.problems
    assert "derivatives (diff) are not allowed here" in problem.message


def test_storage_reads_no_derivative(tmp_path: Path) -> None:
    coefficients = """\
        storage: {expression: "u*1[s/m^2] + diff(w, x)*1[s/(m*K)]"}
        flux:
          - {expression: "-diff(u, x)"}
          - {expression: "-diff(u, y)"}"""
    report = check(tmp_path, form="general", u_coefficients=coefficients)
    assert any(
        p.field == "physics.u.equation.coefficients.storage"
        and "derivatives (diff) are not allowed here" in p.message
        for p in report.problems
    ), messages(report)


# ----------------------------------------------------------------- written roles (section 6)

JOULE = """\
schema_version: 1
name: joule_pde
geometry:
  space: 1d
  regions: [wire]
  boundaries: [terminal, ground_end]
  source: {{primitive: interval, size: [10 cm], sides: {{terminal: xmin, ground_end: xmax}}}}
materials:
  m: {{regions: wire, properties: {{electrical_conductivity: 1e6 S/m}}}}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: terminal, electric_potential: 1 mV}}
      - {{type: ground, boundaries: ground_end}}
  heat:
    type: pde
    equation:
      form: coefficient
      field: temperature
      unit: K
      source_unit: {source_unit}
      coefficients: {{diffusion: {diffusion}}}
    boundary_conditions:
      - {{type: dirichlet, boundaries: [terminal, ground_end], temperature: 300 K}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_a_pde_bound_to_a_written_role_has_its_residual_unit(tmp_path: Path) -> None:
    pytest.importorskip("omphys_multiphysics")
    path = tmp_path / "joule.yaml"
    path.write_text(JOULE.format(source_unit="W/m^3", diffusion="50 W/(m*K)"), encoding="utf-8")
    report = validate(path)
    assert report.ok, messages(report)
    # The same equation divided by rho c_p (K/s) would receive W/m^3: refused.
    path.write_text(JOULE.format(source_unit="K/s", diffusion="1e-5 m^2/s"), encoding="utf-8")
    report = validate(path)
    [problem] = report.problems
    assert problem.field == "couplings.joule.physics.heat"
    assert problem.message == (
        "coupling joule: role heat adds terms in W/m^3, but the equation of heat is in K/s; "
        "bind a physics whose equation is in W/m^3 (for a pde, source_unit: W/m^3)"
    )

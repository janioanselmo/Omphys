"""``omphys validate`` of ``pde`` models in general form: flux, source, storage (ADR 0026)."""

from __future__ import annotations

import json
from pathlib import Path

from omphys.domain.shared import Quantity
from omphys.interfaces.api import validate

HEAD = """\
schema_version: 1
name: m
geometry:
  space: 2d
  regions: [gel, tissue]
  boundaries: [coating, outer]
  source:
    shapes:
      a: {{primitive: rectangle, size: [1 m, 0.5 m]}}
      b: {{primitive: rectangle, size: [1 m, 0.5 m], origin: [0 m, 0.5 m]}}
    regions: {{gel: a, tissue: b}}
    boundaries: {{coating: [a.xmin, b.xmin], outer: [a.xmax, b.xmax]}}
physics:
  other:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/m^2
      coefficients: {{diffusion: 1}}
    boundary_conditions: [{{type: dirichlet, boundaries: outer, w: 0}}]
  heat:
    type: pde
{body}
studies:
  s: {{steps: [{{type: {step}}}]}}
"""

# Heat with a capacity that grows with the temperature, written as an enthalpy
# H(T) = rho c0 (T + 0.5 b T^2): storage J/m^3, flux W/m^2, source W/m^3.
GOOD = """\
    equation:
      form: general
      field: T
      unit: K
      source_unit: W/m^3
      coefficients:
        damping: 1e5 J/(m^3*K)
        storage: {expression: "3.9e6[J/(m^3*K)] * (T + 1e-3[1/K]*T^2/2)"}
        flux:
          - {expression: "-45[W/(m*K)] * diff(T, x)"}
          - {expression: "-45[W/(m*K)] * (1 + x/1[m]) * diff(T, y)"}
        source: {expression: "1[MW/m^3] - 10[W/(m^3*K)]*T"}
      by_region:
        - regions: [tissue]
          coefficients:
            storage: {expression: "2e6[J/(m^3*K)] * T"}
    boundary_conditions:
      - {type: flux, boundaries: coating, flux: 1 kW/m^2, absorption: 10 W/(m^2*K)}
      - {type: dirichlet, boundaries: outer, T: 300 K}
    initial: {T: 300 K}
"""

TRANSIENT = "transient, span: {end: 1 h, step: 10 min}"


def check(tmp_path: Path, body: str, step: str = TRANSIENT):  # type: ignore[no-untyped-def]
    path = tmp_path / "m.yaml"
    path.write_text(HEAD.format(body=body, step=step), encoding="utf-8")
    return validate(path)


def messages(report) -> list[str]:  # type: ignore[no-untyped-def]
    return [str(p) for p in report.problems]


def test_a_general_form_with_storage_is_valid_and_transient(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD)
    assert report.ok, messages(report)
    setup = next(s for s in report.model.physics if str(s.label) == "heat")
    form = setup.specification
    assert form.form == "general"
    assert not setup.interface.quasi_static  # the storage is a time term
    assert "general form" in setup.interface.description
    assert Quantity.of(1, "J/m^3").has_dimension_of(form.unit_of("storage"))
    assert Quantity.of(1, "W/m^2").has_dimension_of(form.unit_of("flux"))
    assert Quantity.of(1, "W/m^3").has_dimension_of(form.unit_of("source"))


def test_storage_alone_makes_the_equation_transient(tmp_path: Path) -> None:
    body = GOOD.replace("        damping: 1e5 J/(m^3*K)\n", "")
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    heat = next(s for s in report.model.physics if str(s.label) == "heat")
    assert not heat.interface.quasi_static
    without = body.replace(
        '        storage: {expression: "3.9e6[J/(m^3*K)] * (T + 1e-3[1/K]*T^2/2)"}\n', ""
    ).replace(
        """      by_region:
        - regions: [tissue]
          coefficients:
            storage: {expression: "2e6[J/(m^3*K)] * T"}
""",
        "",
    )
    report = check(tmp_path, without)
    assert report.ok, messages(report)
    heat = next(s for s in report.model.physics if str(s.label) == "heat")
    assert heat.interface.quasi_static


def test_the_storage_has_the_dimension_of_the_source_times_a_second(tmp_path: Path) -> None:
    body = GOOD.replace('"2e6[J/(m^3*K)] * T"', '"2e6[W/(m^3*K)] * T"')
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.heat.equation.by_region[0].coefficients.storage"
    assert "storage (S" in problem.message
    assert "source_unit * s" in problem.message
    body = GOOD.replace(
        'storage: {expression: "3.9e6[J/(m^3*K)] * (T + 1e-3[1/K]*T^2/2)"}', "storage: 3 W/m^3"
    )
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.heat.equation.coefficients.storage"
    assert "storage (S) must have the dimension of" in problem.message


def test_the_storage_may_not_depend_on_time_or_on_the_gradient(tmp_path: Path) -> None:
    timed = GOOD.replace('"2e6[J/(m^3*K)] * T"', '"2e6[J/(m^3*K)] * T * (1 + t/1[h])"')
    [problem] = check(tmp_path, timed).problems
    assert problem.field == "physics.heat.equation.by_region[0].coefficients.storage"
    graded = GOOD.replace('"2e6[J/(m^3*K)] * T"', '"2e6[J/(m^2*K)] * diff(T, x) * 1[m^2]/1[m]"')
    [problem] = check(tmp_path, graded).problems
    assert problem.field == "physics.heat.equation.by_region[0].coefficients.storage"
    assert "diff" in problem.message


def test_the_storage_reads_only_its_own_field(tmp_path: Path) -> None:
    body = GOOD.replace('"2e6[J/(m^3*K)] * T"', '"2e6[J/(m^3*K)] * T * (1 + w)"')
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.heat.equation.by_region[0].coefficients.storage"
    assert "may read only the field T" in problem.message


def test_a_storage_that_does_not_read_the_field_is_warned(tmp_path: Path) -> None:
    body = GOOD.replace('{expression: "2e6[J/(m^3*K)] * T"}', "2e6 J/m^3")
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    assert any("time derivative is zero" in str(w) for w in report.warnings)


def test_the_flux_must_read_the_field(tmp_path: Path) -> None:
    body = GOOD.replace('"-45[W/(m*K)] * diff(T, x)"', '"-45[W/m^2]"').replace(
        '"-45[W/(m*K)] * (1 + x/1[m]) * diff(T, y)"', '"x*1[W/m^3]"'
    )
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.heat.equation.coefficients.flux"
    assert "must read the field T" in problem.message


def test_the_flux_is_a_vector_with_its_unit(tmp_path: Path) -> None:
    body = GOOD.replace(
        '          - {expression: "-45[W/(m*K)] * (1 + x/1[m]) * diff(T, y)"}\n', ""
    )
    [problem] = check(tmp_path, body).problems
    assert "flux (Gamma) is a vector: give a list of 2 values" in problem.message
    body = GOOD.replace('"-45[W/(m*K)] * diff(T, x)"', '"-45[W/(m^2*K)] * diff(T, x)"')
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.heat.equation.coefficients.flux[0]"


def test_a_general_form_needs_a_flux_on_every_region(tmp_path: Path) -> None:
    body = """\
    equation:
      form: general
      field: T
      unit: K
      source_unit: W/m^3
      coefficients: {source: 1 W/m^3}
"""
    report = check(tmp_path, body, "stationary")
    assert any("needs flux (Gamma) on every region" in m for m in messages(report))


def test_coefficient_form_names_are_refused_in_the_general_form(tmp_path: Path) -> None:
    body = GOOD.replace("damping: 1e5 J/(m^3*K)", "diffusion: 45 W/(m*K)")
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.heat.equation.coefficients.diffusion"
    assert "general form" in problem.message
    assert "storage (S)" in problem.message


def test_a_field_dependent_damping_points_to_the_storage(tmp_path: Path) -> None:
    body = GOOD.replace("damping: 1e5 J/(m^3*K)", 'damping: {expression: "1[J/(m^3*K^2)]*T"}')
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.heat.equation.coefficients.damping"
    assert "storage S(u) in the general form" in problem.message


def test_the_record_gives_the_storage_with_its_unit(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD)
    assert report.ok, messages(report)
    setup = next(s for s in report.model.physics if str(s.label) == "heat")
    record = setup.specification.record(setup)
    assert record["form"] == "general"
    assert record["unit"] == "K"
    coefficients = record["coefficients"]
    assert coefficients["storage"] == {
        "symbol": "S",
        "value": "3.9e6[J/(m^3*K)] * (T + 1e-3[1/K]*T^2/2)",
        "unit": "kg/m/s**2",
        "term": "storage",
    }
    assert coefficients["damping"]["term"] == "storage"  # folded into d_a T + S(T)
    assert coefficients["flux"]["symbol"] == "Gamma"
    assert coefficients["flux"]["unit"] == "kg/s**3"
    assert coefficients["flux"]["term"] == "N"
    assert len(coefficients["flux"]["value"]) == 2
    assert coefficients["source"]["term"] == "N"  # reads T
    [entry] = record["by_region"]
    assert entry["coefficients"]["storage"]["term"] == "storage"
    assert entry["coefficients"]["storage"]["unit"] == "kg/m/s**2"
    assert record["linear"] is False
    json.dumps(record)


def test_without_storage_the_damping_goes_to_the_mass_form(tmp_path: Path) -> None:
    body = GOOD.replace(
        '        storage: {expression: "3.9e6[J/(m^3*K)] * (T + 1e-3[1/K]*T^2/2)"}\n', ""
    ).replace(
        """      by_region:
        - regions: [tissue]
          coefficients:
            storage: {expression: "2e6[J/(m^3*K)] * T"}
""",
        "",
    )
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    setup = next(s for s in report.model.physics if str(s.label) == "heat")
    record = setup.specification.record(setup)
    assert record["coefficients"]["damping"]["term"] == "m"
    assert "storage" not in record["coefficients"]


def test_the_general_form_is_not_separated_term_by_term(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD)
    setup = next(s for s in report.model.physics if str(s.label) == "heat")
    assert setup.specification.separated() == ()

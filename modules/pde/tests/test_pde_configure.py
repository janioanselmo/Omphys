"""``omphys validate`` of ``pde`` models: units, shapes, rules and located messages (ADR 0026)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from omphys.domain.geometry import Space
from omphys.domain.physics import BoundaryConditionKind, EquationBlock
from omphys.domain.shared import Quantity
from omphys.interfaces.api import validate
from omphys_pde.domain import PDE, CoefficientForm, configure
from omphys_pde.manifest import MANIFEST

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
  drug:
    type: pde
{body}
studies:
  s: {{steps: [{{type: {step}}}]}}
"""

GOOD = """\
    equation:
      form: coefficient
      field: concentration
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients:
        damping: 1
        diffusion: 2e-10 m^2/s
        absorption: 1e-4 1/s
      by_region:
        - regions: [tissue]
          coefficients:
            diffusion: 5e-11 m^2/s
            absorption: {expression: "1e-4[1/s] + 2e-5[1/s]*(concentration/1[mol/m^3])"}
    boundary_conditions:
      - type: flux
        boundaries: coating
        flux: {expression: "1e-7[mol/(m^2*s)]*exp(-t/1[h])"}
      - {type: dirichlet, boundaries: outer, concentration: 0 mol/m^3}
    initial: {concentration: 0 mol/m^3}
"""


FLUX_T = '{expression: "1e-7[mol/(m^2*s)]*exp(-t/1[h])"}'


def check(tmp_path: Path, body: str, step: str = "transient, span: {end: 1 h, step: 10 min}"):  # type: ignore[no-untyped-def]
    path = tmp_path / "m.yaml"
    path.write_text(HEAD.format(body=body, step=step), encoding="utf-8")
    return validate(path)


def messages(report) -> list[str]:  # type: ignore[no-untyped-def]
    return [str(p) for p in report.problems]


def test_manifest() -> None:
    assert MANIFEST.physics == ("pde",)
    assert str(PDE.name) == "pde"


def test_the_drug_release_model_of_the_adr_is_valid(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD, "transient, span: {end: 1 h, step: 10 min}")
    assert report.ok, messages(report)
    [setup] = report.model.physics
    form = setup.specification
    assert isinstance(form, CoefficientForm)
    assert str(form.field) == "concentration"
    assert [str(r) for r in form.by_region[0].regions] == ["tissue"]
    interface = setup.interface
    assert not interface.quasi_static
    assert interface.variable("concentration").dimension == Quantity.of(1, "mol/m^3").dimension
    kinds = {str(t.name): t.kind for t in interface.boundary_condition_types}
    assert kinds == {
        "dirichlet": BoundaryConditionKind.DIRICHLET,
        "flux": BoundaryConditionKind.ROBIN,
    }
    assert interface.degrees == (1, 2, 3)
    assert Quantity.of(1, "m^2/s").has_dimension_of(form.unit_of("diffusion"))


def test_a_coefficient_with_the_wrong_dimension_is_located(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD.replace("diffusion: 2e-10 m^2/s", "diffusion: 2e-10 m^2"))
    [problem] = report.problems
    assert problem.field == "physics.drug.equation.coefficients.diffusion"
    assert "diffusion (c) must have the dimension of" in problem.message
    assert "source_unit * m**2 / unit" in problem.message


def test_an_expression_with_the_wrong_dimension_is_located(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD.replace("2e-5[1/s]*(conc", "2e-5[mol/(m^3*s)]*(conc"))
    [problem] = report.problems
    assert problem.field == "physics.drug.equation.by_region[0].coefficients.absorption"
    assert "absorption (a" in problem.message


def test_units_are_required(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD.replace("      source_unit: mol/(m^3*s)\n", ""))
    [problem] = report.problems
    assert problem.field == "physics.drug.equation.source_unit"


def test_unknown_coefficient_and_key(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD.replace("damping: 1", "dampin: 1"))
    [problem] = report.problems
    assert problem.field == "physics.drug.equation.coefficients.dampin"
    assert "unknown coefficient 'dampin'" in problem.message


def test_vectors_have_one_entry_per_coordinate(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD.replace("damping: 1", "convection: [1 1/s]"))
    [problem] = report.problems
    assert "is a vector: give a list of 2 values" in problem.message


def test_diffusion_must_be_positive_definite(tmp_path: Path) -> None:
    body = GOOD.replace(
        "diffusion: 2e-10 m^2/s",
        "diffusion: [[1 m^2/s, 2 m^2/s], [2 m^2/s, 1 m^2/s]]",
    )
    [problem] = check(tmp_path, body).problems
    assert "positive definite" in problem.message


def test_damping_cannot_depend_on_the_field(tmp_path: Path) -> None:
    body = GOOD.replace("damping: 1", 'damping: {expression: "concentration/1[mol/m^3]"}')
    [problem] = check(tmp_path, body).problems
    assert problem.field == "physics.drug.equation.coefficients.damping"
    assert "storage" in problem.message


def test_a_field_name_must_be_free(tmp_path: Path) -> None:
    [problem] = check(tmp_path, GOOD.replace("field: concentration", "field: t")).problems
    assert problem.field == "physics.drug.equation.field"


def test_by_region_regions_must_exist(tmp_path: Path) -> None:
    [problem] = check(tmp_path, GOOD.replace("regions: [tissue]", "regions: [bone]")).problems
    assert "unknown region bone" in problem.message
    assert problem.field == "physics.drug.equation.by_region[0].regions"


def test_an_equation_is_needed_and_only_for_pde(tmp_path: Path) -> None:
    report = check(tmp_path, "    boundary_conditions: []\n")
    [problem] = report.problems
    assert "needs an 'equation' block" in problem.message


def test_mass_gets_a_note_and_no_time_term_makes_it_quasi_static(tmp_path: Path) -> None:
    body = GOOD.replace("damping: 1", "mass: 1 s").replace(FLUX_T, "1e-7 mol/(m^2*s)")
    report = check(tmp_path, body, "stationary")
    assert report.ok, messages(report)
    assert any("mass (e_a) is ignored" in str(n) for n in report.notes)
    body = GOOD.replace("        damping: 1\n", "").replace(
        "    initial: {concentration: 0 mol/m^3}\n", ""
    )
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    assert report.model.physics[0].interface.quasi_static


def test_a_floating_solution_is_warned(tmp_path: Path) -> None:
    body = """\
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients: {diffusion: 1, source: 1 1/m^2}
"""
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    assert any("up to a constant" in str(w) for w in report.warnings)


def test_configure_directly() -> None:
    block = EquationBlock.of(
        {
            "form": "coefficient",
            "field": "u",
            "unit": 1,
            "source_unit": "1/m^2",
            "coefficients": EquationBlock.of({"diffusion": ("1", "2")}),
        }
    )
    configured = configure(block, Space.PLANE)
    assert isinstance(configured.specification, CoefficientForm)
    with pytest.raises(Exception, match="form 'strong' is not available"):
        configure(
            EquationBlock(tuple((k, "strong" if k == "form" else v) for k, v in block.entries)),
            Space.PLANE,
        )
    with pytest.raises(Exception, match=r"unknown coefficient 'diffusion'.*general form"):
        configure(
            EquationBlock(tuple((k, "general" if k == "form" else v) for k, v in block.entries)),
            Space.PLANE,
        )


@pytest.mark.parametrize(
    ("source_unit", "measure", "expected"),
    [
        ("W/m^3", "m", "W/m"),  # plane 2D: per metre of depth
        ("W/m^3", "m^2", "W"),
        ("A/m^3", "m^2", "A"),
        ("mol/(m^3*s)", "m", "mol/m/s"),  # no named symbol: the base form
        ("1/m^2", "1", "1/m"),
        ("1/m", "1", "1"),  # dimensionless
    ],
)
def test_the_flow_unit_uses_the_named_si_units(
    source_unit: str, measure: str, expected: str
) -> None:
    block = EquationBlock.of(
        {
            "form": "coefficient",
            "field": "u",
            "unit": 1,
            "source_unit": source_unit,
            "coefficients": EquationBlock.of({"diffusion": f"1 ({source_unit})*m^2"}),
        }
    )
    form = configure(block, Space.PLANE).specification
    assert isinstance(form, CoefficientForm)
    assert form.flow_unit(measure) == expected


DIFF_DIFFUSION = (
    'diffusion: {expression: "2e-10[m^2/s] * (1 + 1[m^8/mol^2] * '
    '(diff(concentration, x)^2 + diff(concentration, y)^2))"}'
)


def test_diffusion_may_depend_on_the_gradient_of_the_field(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD.replace("diffusion: 2e-10 m^2/s", DIFF_DIFFUSION))
    assert report.ok, messages(report)
    [setup] = report.model.physics
    [diffusion] = [v for n, v in setup.specification.coefficients.entries if n == "diffusion"]
    assert diffusion.derivatives == (("concentration", "x"), ("concentration", "y"))


def test_diff_with_the_wrong_dimension_is_located(tmp_path: Path) -> None:
    wrong = DIFF_DIFFUSION.replace("m^8/mol^2", "m^6/mol^2")
    report = check(tmp_path, GOOD.replace("diffusion: 2e-10 m^2/s", wrong))
    [problem] = report.problems
    assert problem.field == "physics.drug.equation.coefficients.diffusion"
    assert "cannot add" in problem.message


def test_diff_along_a_coordinate_outside_the_space_is_located(tmp_path: Path) -> None:
    absorption = 'absorption: {expression: "1[m^4/(mol*s)] * diff(concentration, z)"}'
    report = check(tmp_path, GOOD.replace("absorption: 1e-4 1/s", absorption))
    [problem] = report.problems
    assert problem.field == "physics.drug.equation.coefficients.absorption"
    assert "coordinate z does not exist" in problem.message


def test_diff_is_not_offered_in_boundary_conditions(tmp_path: Path) -> None:
    body = GOOD.replace(
        'flux: {expression: "1e-7[mol/(m^2*s)]*exp(-t/1[h])"}',
        'flux: {expression: "1e-9[m^2/s] * diff(concentration, x)"}',
    )
    report = check(tmp_path, body)
    [problem] = report.problems
    assert "derivatives (diff) are not allowed here" in problem.message


def test_a_transient_step_takes_mass_with_damping(tmp_path: Path) -> None:
    body = GOOD.replace("damping: 1\n", "mass: 1 s\n        damping: 1\n").replace(
        "initial: {concentration: 0 mol/m^3}",
        "initial: {concentration: 0 mol/m^3, concentration_rate: 1 mol/(m^3*s)}",
    )
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    form = report.model.physics[0].specification
    assert form.destination("mass", Quantity.parse("1 s")) == "m"
    assert form.destination("damping", Quantity.parse("1")) == "c"


@pytest.mark.parametrize(
    ("old", "new", "said", "where"),
    [
        ("damping: 1", "mass: -1 s", "must not be negative", ("coefficients", "mass")),
        (
            "        damping: 1\n        diffusion: 2e-10 m^2/s\n        absorption: 1e-4 1/s\n"
            "      by_region:\n        - regions: [tissue]\n          coefficients:\n",
            "        diffusion: 2e-10 m^2/s\n        absorption: 1e-4 1/s\n"
            "      by_region:\n        - regions: [tissue]\n          coefficients:\n"
            "            mass: 1 s\n",
            "there is none in gel",
            (),
        ),
    ],
)
def test_what_a_transient_step_refuses_with_mass(
    tmp_path: Path, old: str, new: str, said: str, where: tuple[str, ...]
) -> None:
    assert old in GOOD
    report = check(tmp_path, GOOD.replace(old, new))
    [problem] = report.problems
    assert said in problem.message
    assert problem.location == ("physics", "drug", "equation", *where)
    assert problem.line is not None


@pytest.mark.parametrize(
    ("diffusion", "more", "symmetric"),
    [
        ("2 m^2/s", "", True),
        ("[[2 m^2/s, 1 m^2/s], [1 m^2/s, 3 m^2/s]]", "", True),
        ("[[2 m^2/s, 1 m^2/s], [0 m^2/s, 3 m^2/s]]", "", False),
        ("2 m^2/s", "convection: [1 m/s, 0 m/s]", False),
        ("2 m^2/s", "convection: [0 m/s, 0 m/s]", True),
        ("2 m^2/s", "convection: [1 m/s, 0 m/s], conservative_convection: [1 m/s, 0 m/s]", True),
    ],
)
def test_which_equations_keep_an_energy(
    tmp_path: Path, diffusion: str, more: str, symmetric: bool
) -> None:
    more = "".join(f"        {line}\n" for line in more.replace("], c", "]|c").split("|"))
    body = GOOD.replace("diffusion: 2e-10 m^2/s\n", f"diffusion: {diffusion}\n{more}")
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    assert report.model.physics[0].specification.symmetric is symmetric


def test_mass_is_neither_quasi_static_nor_next_to_a_storage(tmp_path: Path) -> None:
    body = GOOD.replace("damping: 1", "mass: 1 s")
    report = check(tmp_path, "    dynamics: quasi_static\n" + body)
    assert any("remove mass (e_a)" in m for m in messages(report))
    general = """\
    equation:
      form: general
      field: v
      unit: 1
      source_unit: 1/s
      coefficients:
        mass: 1 s
        flux: [{expression: "-1[m^2/s]*diff(v, x)"}, {expression: "-1[m^2/s]*diff(v, y)"}]
        storage: {expression: "v^2"}
    initial: {v: 0}
"""
    [problem] = check(tmp_path, general).problems
    assert "does not solve storage (S) next to mass" in problem.message
    assert problem.location == ("physics", "drug", "equation", "coefficients", "storage")


def test_mass_makes_the_field_second_order(tmp_path: Path) -> None:
    modes = "eigenfrequency, modes: 2"
    linear = GOOD.replace(
        '{expression: "1e-4[1/s] + 2e-5[1/s]*(concentration/1[mol/m^3])"}', "2e-4 1/s"
    ).replace(FLUX_T, "0 mol/(m^2*s)")
    report = check(tmp_path, linear.replace("damping: 1", "mass: 1 s"), modes)
    assert report.ok, messages(report)
    setup = report.model.physics[0]
    assert setup.interface.variables[0].time_order == 2
    assert setup.specification.record(setup)["coefficients"]["mass"]["term"] == "m"

    zero = check(tmp_path, linear.replace("damping: 1", "damping: 1\n        mass: 0 s"))
    assert zero.ok, messages(zero)  # a zero mass leaves the equation first order
    assert zero.model.physics[0].interface.variables[0].time_order == 1

    report = check(tmp_path, linear, modes)  # damping only
    [problem] = report.problems
    assert "use an eigenvalue step" in problem.message

    report = check(tmp_path, linear.replace("damping: 1", "damping: 1\n        mass: 1 s"), modes)
    assert report.ok, messages(report)  # damped modes


@pytest.mark.parametrize(
    ("change", "step", "message", "at"),
    [
        ("damping: 1", "solver: {options: {eps_ncv: 40}}", "start with pep_", ("equation",)),
        ("damping: 1", "around: 10 Hz, solver: {options: {pep_ncv: 40}}", "start with eps_",
         ("equation",)),
        ("damping: -1", "modes: 2", "damping (d_a) must not be negative",
         ("equation", "coefficients", "damping")),
    ],
)  # fmt: skip
def test_what_damped_modes_do_not_take(
    tmp_path: Path, change: str, step: str, message: str, at: tuple[str, ...]
) -> None:
    linear = GOOD.replace(
        '{expression: "1e-4[1/s] + 2e-5[1/s]*(concentration/1[mol/m^3])"}', "2e-4 1/s"
    ).replace(FLUX_T, "0 mol/(m^2*s)")
    model = linear.replace("damping: 1", f"{change}\n        mass: 1 s")
    report = check(tmp_path, model, f"eigenfrequency, {step}")
    [problem] = [p for p in report.problems if message in p.message]
    assert problem.location == ("physics", "drug", *at)
    undamped = check(
        tmp_path, linear.replace("damping: 1", "mass: 1 s"), f"eigenfrequency, {step}"
    )
    assert not any(message in p.message for p in undamped.problems)


def test_damped_modes_take_no_constraint_nor_rayleigh(tmp_path: Path) -> None:
    reading = GOOD.replace(FLUX_T, "0 mol/(m^2*s)")
    reading = reading.replace("damping: 1", "damping: 1\n        mass: 1 s")
    model = reading.replace(
        '{expression: "1e-4[1/s] + 2e-5[1/s]*(concentration/1[mol/m^3])"}', "2e-4 1/s"
    )
    about = "stationary}, {type: eigenfrequency, prestress: previous"
    report = check(tmp_path, reading, about)
    assert report.ok, messages(report)
    report = check(tmp_path, model, about)  # nothing reads the field: the state changes nothing
    [message] = messages(report)
    assert "no coefficient or condition reads concentration" in message
    assert report.problems[0].location == ("physics", "drug", "equation")

    rayleigh = "    damping: {rayleigh: {mass: 1 1/s}}\n"
    [message] = messages(check(tmp_path, model + rayleigh, "eigenfrequency, modes: 2"))
    assert "not a Rayleigh damping" in message

    check(tmp_path, model, "eigenfrequency, modes: 2")
    path = tmp_path / "m.yaml"
    periodic = (
        "constraints:\n  tie: {type: periodic, source: coating, target: outer, "
        "translation: [1 m, 0 m]}\n"
    )
    before, _, rest = path.read_text(encoding="utf-8").partition("    boundary_conditions:")
    path.write_text(before + rest[rest.index("    initial:") :] + periodic, encoding="utf-8")
    assert any("do not take periodic constraints" in m for m in messages(validate(path)))


@pytest.mark.parametrize("damping", ["", "        damping: 1\n"])
@pytest.mark.parametrize(
    ("absorption", "taken"),
    [
        ("2e-4 1/s", False),
        ('{expression: "2e-4[1/s]*(1 + x/1[m])"}', False),
        ('{expression: "2e-4[1/s]*concentration/1[mol/m^3]"}', True),
        ('{expression: "2e-4[1/s]*(1 + t/1[h])"}', True),  # solved by Newton's method too
        ('{expression: "2e-4[1/s]*level"}', True),
    ],
)
def test_a_state_that_does_not_change_the_modes_is_not_taken(
    tmp_path: Path, absorption: str, taken: bool, damping: str
) -> None:
    model = GOOD.replace(FLUX_T, "0 mol/(m^2*s)").replace(
        '{expression: "1e-4[1/s] + 2e-5[1/s]*(concentration/1[mol/m^3])"}', absorption
    )
    model = model.replace("        damping: 1\n", f"        mass: 1 s\n{damping}")
    check(tmp_path, model, "stationary}, {type: eigenfrequency, prestress: previous")
    path = tmp_path / "m.yaml"
    level = "global_variables: {level: {unit: '1', initial: 1}}\n" if "level" in absorption else ""
    path.write_text(path.read_text(encoding="utf-8") + level, encoding="utf-8")
    report = validate(path)
    if taken:
        assert report.ok, messages(report)
        return
    [problem] = report.problems
    assert "leave out prestress: previous (ADR 0051)" in problem.message
    assert problem.location == ("physics", "drug", "equation")


def test_the_record_gives_each_term_as_written_with_its_unit_and_form(tmp_path: Path) -> None:
    report = check(tmp_path, GOOD)
    assert report.ok, messages(report)
    [setup] = report.model.physics
    record = setup.specification.record(setup)
    assert record["form"] == "coefficient"
    assert record["field"] == "concentration"
    assert record["source_unit"] == "mol/(m^3*s)"
    coefficients = record["coefficients"]
    assert coefficients["diffusion"] == {
        "symbol": "c",
        "value": "2e-10 m^2/s",
        "unit": "m**2/s",
        "term": "a",
    }
    assert coefficients["damping"]["term"] == "m"
    assert coefficients["absorption"]["unit"] == "1/s"
    [entry] = record["by_region"]
    assert entry["regions"] == ["tissue"]
    assert entry["coefficients"]["absorption"]["term"] == "N"  # reads concentration
    [flux] = record["flux_conditions"]
    assert flux["boundaries"] == ["coating"]
    assert flux["flux"]["term"] == "L"  # varies in time, but does not multiply the field
    assert record["linear"] is False
    json.dumps(record)  # plain data


def test_the_separated_terms_keep_the_diffusion(tmp_path: Path) -> None:
    body = GOOD[: GOOD.index("      by_region:")] + GOOD[GOOD.index("    boundary_conditions:") :]
    body = body.replace("damping: 1\n", "damping: 1\n        source: 1 mol/(m^3*s)\n")
    report = check(tmp_path, body)
    assert report.ok, messages(report)
    variants = report.model.physics[0].specification.separated()
    assert [name for name, _ in variants] == ["diffusion", "source", "absorption"]
    kept = [[name for name, _ in form.coefficients.entries] for _, form in variants]
    assert kept == [["diffusion"], ["diffusion", "source"], ["diffusion", "absorption"]]
    report = check(tmp_path, GOOD)
    assert report.model.physics[0].specification.separated() == ()  # by_region


SYSTEM = """\
schema_version: 1
name: system
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {primitive: interval, size: [1 m], sides: {left: xmin, right: xmax}}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/s
      coefficients: {diffusion: 1 m^2/s, source: {expression: "0.1[1/s]*w"}}
    boundary_conditions: [{type: dirichlet, boundaries: [left, right], u: 0}]
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/s
      coefficients: {diffusion: 1 m^2/s, source: {expression: "0.1[1/s]*u"}}
    boundary_conditions: [{type: dirichlet, boundaries: [left, right], w: 0}]
studies:
  main: {steps: [{type: stationary}]}
"""


def test_coefficients_reading_another_field_order_the_solves(tmp_path: Path) -> None:
    path = tmp_path / "system.yaml"
    path.write_text(SYSTEM, encoding="utf-8")
    report = validate(path)
    assert report.ok, messages(report)
    study = report.model.studies[0]
    plan = report.model.solve_plan(study, study.steps[0])
    assert [[str(label) for label in group] for group in plan.groups] == [["u", "w"]]
    reads = [n for n in report.notes if "reads" in n.message]
    assert [n.message.strip() for n in reads] == [
        "u reads w from w (equation: source)",
        "w reads u from u (equation: source)",
    ]
    assert reads[0].location == ("physics", "u", "equation", "coefficients", "source")


PARTS = """\
schema_version: 1
name: parts
geometry:
  space: 2d
  regions: [gel, tissue]
  boundaries: [left, right]
  source:
    shapes:
      a: {{primitive: rectangle, size: [1 m, 0.5 m]}}
      b: {{primitive: rectangle, size: [1 m, 0.5 m], origin: [0 m, 0.5 m]}}
    regions: {{gel: a, tissue: b}}
    boundaries: {{left: [a.xmin, b.xmin], right: [a.xmax, b.xmax]}}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/s
      coefficients: {{diffusion: 1 m^2/s, source: {source}}}
{by_region}
    boundary_conditions: [{{type: dirichlet, boundaries: [left, right], u: 0}}]
  w:
    type: pde
    regions: [tissue]
    equation:
      form: coefficient
      field: w
      unit: 1
      source_unit: 1/s
      coefficients: {{diffusion: 1 m^2/s, absorption: 1 1/s}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

READS_W = '{expression: "0.1[1/s]*w"}'


def parts(tmp_path: Path, source: str, by_region: str = ""):  # type: ignore[no-untyped-def]
    path = tmp_path / "parts.yaml"
    path.write_text(PARTS.format(source=source, by_region=by_region), encoding="utf-8")
    return validate(path)


def test_a_coefficient_reading_a_field_outside_its_physics_is_located(tmp_path: Path) -> None:
    report = parts(tmp_path, READS_W)
    assert not report.ok
    [problem] = [p for p in report.problems if "reads w" in p.message]
    assert problem.message == (
        "physics u, equation: source reads w in gel, but w is solved by physics w only in tissue"
    )
    assert problem.location == ("physics", "u", "equation", "coefficients", "source")


def test_a_coefficient_by_region_reads_only_in_its_regions(tmp_path: Path) -> None:
    inside = f"      by_region: [{{regions: [tissue], coefficients: {{source: {READS_W}}}}}]"
    report = parts(tmp_path, "0 1/s", inside)
    assert report.ok, messages(report)
    outside = inside.replace("[tissue]", "[gel]")
    report = parts(tmp_path, "0 1/s", outside)
    [problem] = [p for p in report.problems if "reads w" in p.message]
    assert "source reads w in gel" in problem.message
    location = ("physics", "u", "equation", "by_region", 0, "coefficients", "source")
    assert problem.location == location


def test_a_coefficient_replaced_where_the_field_is_missing_is_accepted(tmp_path: Path) -> None:
    replaced = "      by_region: [{regions: [gel], coefficients: {source: 0 1/s}}]"
    report = parts(tmp_path, READS_W, replaced)
    assert report.ok, messages(report)


PERIODIC_CELL = """\
schema_version: 1
name: cell
geometry:
  space: 2d
  regions: [cell]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
constraints:
  cell_x: {{type: periodic, source: left, target: right, translation: [1 m, 0 m]}}
  cell_y: {{type: periodic, source: bottom, target: top, translation: [0 m, 1 m]}}
physics:
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: K
      source_unit: W/m^3
      coefficients: {{diffusion: 1 W/(m*K), source: 1 W/m^3{more}}}
studies:
  s: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize(
    ("more", "held"),
    [("", False), (", absorption: 0 W/(m^3*K)", False), (", absorption: 1 W/(m^3*K)", True)],
)
def test_an_absorption_fixes_the_level_of_a_cell_with_all_its_sides_periodic(
    tmp_path: Path, more: str, held: bool
) -> None:
    path = tmp_path / "cell.yaml"
    path.write_text(PERIODIC_CELL.format(more=more), encoding="utf-8")
    report = validate(path)
    refused = [m for m in messages(report) if "fixes the field only up to a constant" in m]
    assert bool(refused) is not held
    assert report.ok is held

from __future__ import annotations

from pathlib import Path

import pytest

from omphys_gui.model import validation
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.geometry import PreviewOutcome, PreviewProblem
from omphys_gui.model.outline import outline
from omphys_gui.model.validation import (
    Finding,
    Severity,
    ValidationResult,
    field_findings,
    findings_of,
    node_marks,
    validate,
    with_preview,
    worst,
)

CONDITION = ("physics", "tissue", "boundary_conditions", 0)


def bio(examples: Path) -> tuple[str, Path]:
    file = examples / "bio" / "muscle_slab" / "model.yaml"
    return file.read_text(encoding="utf-8"), file.parent


def test_a_valid_example(examples: Path) -> None:
    text, folder = bio(examples)
    result = validate(text, folder, "muscle_slab")
    assert result.ok, result.findings
    assert result.summary().startswith("valid (")


def test_an_error_is_located_at_its_key(examples: Path) -> None:
    text, folder = bio(examples)
    broken = text.replace("coefficient: 10 W/(m^2*K)", "coefficient: 10 K")
    result = validate(broken, folder)
    assert not result.ok
    error = result.errors[0]
    assert error.path == (*CONDITION, "heat_transfer_coefficient")
    assert error.line is not None
    assert "dimension" in error.message
    assert result.summary().startswith("1 error")


def test_a_syntax_error_has_a_line(examples: Path) -> None:
    result = validate("schema_version: 2\nname: [\n")
    assert result.errors[0].line in (2, 3)  # the reader stops at the end of the text
    assert result.errors[0].path == ()


def test_a_failing_check_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    import omphys.interfaces.api as api

    def explode(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("module bug")

    monkeypatch.setattr(api, "validate_text", explode)
    result = validation.validate("name: x\n")
    assert not result.ok
    assert "module bug" in result.failure
    assert result.summary().startswith("validation failed")


def test_node_marks_carry_the_worst_severity_upwards(examples: Path) -> None:
    text, _ = bio(examples)
    nodes = outline(ModelDocument(text).data)
    findings = [
        Finding(Severity.WARNING, "w", ("physics", "tissue", "parameters", "blood_density")),
        Finding(Severity.ERROR, "e", (*CONDITION, "heat_transfer_coefficient")),
        Finding(Severity.NOTE, "n", ("materials", "muscle")),
    ]
    marks = node_marks(findings, nodes)
    assert marks[CONDITION] is Severity.ERROR
    assert marks[("physics", "tissue")] is Severity.ERROR
    assert marks[("physics",)] is Severity.ERROR
    assert marks[()] is Severity.ERROR
    assert marks[("materials", "muscle")] is Severity.NOTE
    assert ("studies",) not in marks


def test_field_findings_and_worst() -> None:
    findings = [
        Finding(Severity.ERROR, "a", ("p", "x", "deep")),
        Finding(Severity.WARNING, "b", ("p", "y")),
        Finding(Severity.NOTE, "c", ("p",)),
    ]
    grouped = field_findings(findings, [("p", "x"), ("p", "y"), ("p", "z")])
    assert [f.message for f in grouped[("p", "x")]] == ["a"]
    assert [f.message for f in grouped[("p", "y")]] == ["b"]
    assert ("p", "z") not in grouped
    assert worst(grouped) is Severity.ERROR
    assert worst([]) is None
    assert ValidationResult(tuple(findings)).summary().startswith("1 error, 1 warning, 1 note")


def test_the_preview_adds_only_what_the_check_did_not_find() -> None:
    known = Finding(Severity.WARNING, "a tiny region", ("geometry",), 2)
    outcome = PreviewOutcome(
        None,
        (
            PreviewProblem("a tiny region", ("geometry", "source"), 5),
            PreviewProblem("side top does not exist", ("geometry", "source", "sides", "hot"), 9),
            PreviewProblem("Gmsh failed"),
        ),
    )
    lines = {("geometry", "source", "sides", "hot"): 11, ("geometry",): 2}
    found = with_preview((known,), outcome, lines.get)
    assert [(f.severity, f.message, f.line) for f in found] == [
        (Severity.ERROR, "side top does not exist", 11),  # the line of now, not 9
        (Severity.ERROR, "Gmsh failed", 2),
        (Severity.WARNING, "a tiny region", 2),
    ]
    assert with_preview((known,), None, lines.get) == (known,)


def test_a_message_writes_units_as_the_fields_do() -> None:
    problem = PreviewProblem("h must have the dimension of 'W/(m**2*K)', got 50 W/m^2", ("a",))
    expected = "h must have the dimension of 'W/(m^2*K)', got 50 W/m^2"
    (found,) = findings_of([problem], Severity.ERROR)
    assert found.message == expected
    outcome = PreviewOutcome(None, (problem,))
    assert with_preview((found,), outcome, {}.get) == (found,)  # the same problem, told once
    assert [f.message for f in with_preview((), outcome, {}.get)] == [expected]


PLATE = """schema_version: 1
name: plate
geometry:
  space: 3d
  regions: [box]
  boundaries: [hot, cold]
  source:
    shapes: {{box: {{primitive: box, size: [10 cm, 10 cm, 1 cm]}}}}
    regions: {{box: box}}
    boundaries: {{hot: box.xmax, cold: box.ymax}}
mesh: {{level: normal}}
materials: {materials}
studies: {studies}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [hot]}}
      - {{type: convection, boundaries: [cold], heat_transfer_coefficient: {value}}}
"""


@pytest.mark.parametrize("studies", ["{}", "{s: {steps: [{}]}}"])
def test_without_a_study_the_rest_of_the_model_is_checked_too(
    studies: str, tmp_path: Path
) -> None:
    text = PLATE.format(materials="{}", studies=studies, value="10 K")
    found = validate(text, tmp_path).findings
    assert found[0].path[0] == "studies"
    about = {item.path: item for item in found[1:]}
    conditions = ("physics", "heat", "boundary_conditions")
    assert "temperature" in about[*conditions, 0].message
    assert about[*conditions, 0].line == 18, "the line of the text that the user wrote"
    assert "10 K" in "".join(item.message for item in found), "a wrong value as well"
    filled = PLATE.format(
        materials="{}", studies=studies, value="10 W/(m^2*K), external_temperature: 20 degC"
    ).replace("[hot]", "[hot], temperature: 80 degC")
    lacking = validate(filled, tmp_path).findings[1:]
    assert lacking and all("no material" in item.message for item in lacking)


def test_a_study_that_is_not_there_makes_nothing_else_wrong(examples: Path) -> None:
    """What only some studies calculate (a value in time, a free body) is no mistake yet."""
    for file in sorted(examples.glob("*/*/model.yaml")):
        document = ModelDocument.open(file)
        document.set_value(("studies",), {})
        found = validate(document.text, file.parent).findings
        errors = [item.path for item in found if item.severity is Severity.ERROR]
        assert errors == [("studies",)], file


def test_a_preview_that_took_too_long_is_no_mistake_of_the_model() -> None:
    slow = PreviewProblem("the preview took longer than 300 s")
    (found,) = with_preview((), PreviewOutcome(None, (slow,), late=True), {}.get)
    assert found.severity is Severity.WARNING and validation.ValidationResult((found,)).ok
    (found,) = with_preview((), PreviewOutcome(None, (slow,)), {}.get)
    assert found.severity is Severity.ERROR

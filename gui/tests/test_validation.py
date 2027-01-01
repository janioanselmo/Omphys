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

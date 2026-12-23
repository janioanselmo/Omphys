"""One mistake in a model file gives one problem, and two mistakes still give two (RNF-11)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate_text

SLAB = Path(__file__).parents[4] / "examples" / "thermal" / "copper_slab" / "model.yaml"
CONDUCTIVITY = "{value: 401 W/(m*K), reference: incropera}"
PROPERTY = "materials.copper.properties.thermal_conductivity"


def _edit(*changes: tuple[str, str]) -> str:
    text = SLAB.read_text(encoding="utf-8")
    for old, new in changes:
        assert old in text, old
        text = text.replace(old, new, 1)
    return text


def _line_of(text: str, fragment: str) -> int:
    return next(i for i, line in enumerate(text.splitlines(), start=1) if fragment in line)


@pytest.mark.parametrize(
    ("old", "new", "field", "missing"),
    [
        ("  regions: [slab]\n", "  regoins: [slab]\n", "geometry.regoins", "regions"),
        ("    steps:\n", "    step:\n", "studies.warm_up.step", "steps"),
    ],
)
def test_a_misspelt_required_key_is_one_problem_at_the_key_written(
    old: str, new: str, field: str, missing: str
) -> None:
    text = _edit((old, new))
    [problem] = validate_text(text).problems
    assert problem.field == field
    assert problem.line == _line_of(text, new.rstrip())
    assert f"did you mean {missing}?" in problem.message
    assert problem.message.endswith(f"Required key missing: {missing}")


def test_a_typo_does_not_hide_another_key_that_is_missing() -> None:
    text = _edit(("  regions: [slab]\n", "  regoins: [slab]\n"), ("  space: 3d\n", ""))
    problems = {p.field: p for p in validate_text(text).problems}
    assert set(problems) == {"geometry.regoins", "geometry.space"}
    assert problems["geometry.space"].message == "Field required"
    assert problems["geometry.space"].line == _line_of(text, "geometry:")
    assert problems["geometry.regoins"].line == _line_of(text, "regoins:")


def test_an_unrelated_unknown_key_does_not_hide_the_missing_one() -> None:
    text = _edit(("  regions: [slab]\n", "  zzqx: [slab]\n"))
    problems = {p.field: p.message for p in validate_text(text).problems}
    assert set(problems) == {"geometry.zzqx", "geometry.regions"}
    assert problems["geometry.regions"] == "Field required"
    assert "Required key missing" not in problems["geometry.zzqx"]


def test_a_missing_key_of_another_block_is_kept() -> None:
    # ``regions`` is misspelt in the material and simply absent from the geometry.
    text = _edit(("  regions: [slab]\n", ""), ("    regions: slab\n", "    regoins: slab\n"))
    fields = {p.field for p in validate_text(text).problems}
    assert fields == {"geometry.regions", "materials.copper.regoins"}


def test_two_typos_of_one_required_key_are_two_problems() -> None:
    text = _edit(("  regions: [slab]\n", "  regoins: [slab]\n  regins: [slab]\n"))
    problems = validate_text(text).problems
    assert {p.field for p in problems} == {"geometry.regoins", "geometry.regins"}
    assert sum("Required key missing" in p.message for p in problems) == 1


@pytest.mark.parametrize(
    ("value", "field", "fragment"),
    [
        ("{valeu: 401 W/(m*K)}", f"{PROPERTY}.valeu", "did you mean value"),
        ("{value: 401 W/(m*K), refrence: a}", f"{PROPERTY}.refrence", "did you mean reference?"),
        ("{reference: incropera}", PROPERTY, "give exactly one of 'value'"),
        ("{table: {temperature: 3}}", f"{PROPERTY}.table.temperature", "valid list"),
        (
            "{principal: [1 W/(m*K), {valu: 2}]}",
            f"{PROPERTY}.principal[1].valu",
            "did you mean value?",
        ),
    ],
)
def test_a_wrong_property_block_shows_only_the_block_alternative(
    value: str, field: str, fragment: str
) -> None:
    text = _edit((CONDUCTIVITY, value))
    [problem] = validate_text(text).problems
    assert problem.field == field
    assert fragment in problem.message
    assert problem.line == _line_of(text, value)


def test_every_mistake_of_a_property_block_is_kept() -> None:
    text = _edit((CONDUCTIVITY, "{valeu: 1, refrence: a, table: {temperature: 3}}"))
    fields = {p.field for p in validate_text(text).problems}
    assert fields == {f"{PROPERTY}.{key}" for key in ("valeu", "refrence", "table.temperature")}


def test_a_value_that_fits_no_alternative_is_still_reported() -> None:
    text = _edit((CONDUCTIVITY, "[1, 2]"))
    messages = [p.message for p in validate_text(text).problems]
    assert "Input should be a valid string" in messages
    assert any("valid dictionary" in m for m in messages)


def test_a_material_named_as_a_type_is_not_taken_for_an_alternative() -> None:
    # ``str`` here is a key of the file (a material), not the text alternative of a value.
    text = _edit((CONDUCTIVITY, "{valeu: 1}"), ("materials:\n", "materials:\n  str: 3\n"))
    fields = {p.field for p in validate_text(text).problems}
    assert fields == {"materials.str", f"{PROPERTY}.valeu"}


def test_a_misspelt_key_of_a_sweep_range_is_one_problem() -> None:
    sweep = "parameters: {k: 1}\nsweep: {parameters: {k: {strat: 1, stop: 2, num: 3}}}\n"
    [problem] = validate_text(_edit(("mesh:\n", sweep + "mesh:\n"))).problems
    assert "did you mean start" in problem.message
    assert problem.message.endswith("Required key missing: start")

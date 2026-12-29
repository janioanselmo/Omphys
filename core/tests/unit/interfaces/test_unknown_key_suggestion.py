"""A misspelt key says what was meant: ``did you mean ...?`` at every level (RNF-11)."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate, validate_text

ROOT = Path(__file__).parents[4]
SLAB = ROOT / "examples" / "thermal" / "copper_slab" / "model.yaml"
PDE = ROOT / "examples" / "pde" / "manufactured" / "model.yaml"


def _edit(path: Path, old: str, new: str) -> str:
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    return text.replace(old, new, 1)


def _line_of(text: str, fragment: str) -> int:
    return next(i for i, line in enumerate(text.splitlines(), start=1) if fragment in line)


# (name, old, new, expected field, fragment on the expected line, message fragments)
CASES = [
    (
        "top level",
        "materials:\n",
        "materails:\n",
        "materails",
        "materails:",
        ["Extra inputs are not permitted", "did you mean materials?"],
    ),
    (
        "top level, only the case differs",
        "mesh:\n",
        "Mesh:\n",
        "Mesh",
        "Mesh:",
        ["did you mean mesh?"],
    ),
    (
        "mesh, a small block: its keys listed",
        "max_size: 5 mm",
        "max_sise: 5 mm",
        "mesh.max_sise",
        "max_sise: 5 mm",
        [
            "did you mean max_size",
            "Valid keys: level, max_size, min_size, geometric_order, cell_shape, refinements",
        ],
    ),
    (
        "geometry",
        "  regions: [slab]\n",
        "  regoins: [slab]\n",
        "geometry.regoins",
        "regoins: [slab]",
        ["did you mean regions?", "Valid keys: space, regions, boundaries"],
    ),
    (
        "physics",
        "    boundary_conditions:\n",
        "    boundary_condition:\n",
        "physics.heat.boundary_condition",
        "boundary_condition:",
        ["did you mean boundary_conditions?"],
    ),
    (
        "a step of a study (a member of a union)",
        "output_every: 12",
        "output_evry: 12",
        "studies.warm_up.steps[0].output_evry",
        "output_evry: 12",
        ["did you mean output_every?"],
    ),
    (
        "a study",
        "    steps:\n",
        "    step:\n",
        "studies.warm_up.step",
        "    step:",
        ["did you mean steps?", "Valid keys: steps, coupling_strategy"],
    ),
    (
        "a property of a material",
        "{value: 401 W/(m*K), reference: incropera}",
        "{value: 401 W/(m*K), refrence: incropera}",
        "materials.copper.properties.thermal_conductivity.refrence",
        "thermal_conductivity:",
        ["did you mean reference?"],
    ),
    (
        "a parameter of a boundary condition (the physics module's keys)",
        "external_temperature: 20 degC",
        "external_temprature: 20 degC",
        "physics.heat.boundary_conditions[1].external_temprature",
        "external_temprature: 20 degC",
        ["unknown parameters external_temprature", "did you mean external_temperature?"],
    ),
    (
        "a field of the initial values",
        "initial: {temperature: 20 degC}",
        "initial: {temperatur: 20 degC}",
        "physics.heat.initial.temperatur",
        "temperatur: 20 degC",
        ["did you mean temperature?"],
    ),
]


@pytest.mark.parametrize(
    ("old", "new", "field", "fragment", "expected"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_a_misspelt_key_suggests_the_close_ones(
    old: str, new: str, field: str, fragment: str, expected: list[str]
) -> None:
    text = _edit(SLAB, old, new)
    # A renamed required key also leaves that key missing: look at the unknown one.
    [problem] = [p for p in validate_text(text, origin="model.yaml").problems if p.field == field]
    assert problem.field == field
    assert problem.line == _line_of(text, fragment)
    assert problem.origin == "model.yaml"
    for part in expected:
        assert part in problem.message, problem.message


def test_a_key_far_from_every_valid_one_suggests_nothing() -> None:
    text = _edit(SLAB, "materials:\n", "zzqx:\n")
    [problem] = validate_text(text).problems
    assert problem.field == "zzqx"
    # The top level has many keys: neither a guess nor the whole list.
    assert problem.message == "Extra inputs are not permitted"


def test_a_small_block_lists_its_keys_without_a_close_one() -> None:
    text = _edit(SLAB, "max_size: 5 mm", "zzqx: 5 mm")
    [problem] = validate_text(text).problems
    assert "did you mean" not in problem.message
    keys = (
        "level, max_size, min_size, geometric_order, cell_shape, refinements, adaptive, optimize"
    )
    assert problem.message == f"Extra inputs are not permitted; valid keys: {keys}"


def test_the_module_equation_block_suggests_its_keys() -> None:
    text = PDE.read_text(encoding="utf-8")
    assert "      coefficients:\n" in text
    text = text.replace("      coefficients:\n", "      coeficients:\n", 1)
    messages = [p.message for p in validate_text(text, PDE.parent).problems]
    assert any("did you mean coefficients?" in m for m in messages), messages


def test_validate_and_validate_text_suggest_alike(tmp_path: Path) -> None:
    text = _edit(SLAB, "materials:\n", "materails:\n")
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    from_file = validate(path).problems
    assert from_file == validate_text(text, tmp_path, origin=str(path)).problems
    assert "did you mean materials?" in str(from_file[0])

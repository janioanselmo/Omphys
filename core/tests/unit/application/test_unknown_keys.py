"""The keys a block of the model file accepts, found along Pydantic's location (RNF-11)."""

from __future__ import annotations

from omphys.application.dto.keys import accepted_keys, error_message, unknown_key_message
from omphys.application.dto.schema import SweepDoc


def test_the_keys_of_the_top_level_and_of_nested_blocks() -> None:
    assert "materials" in accepted_keys(())
    sizes = ("level", "max_size", "min_size", "geometric_order", "cell_shape", "refinements")
    assert accepted_keys(("mesh",)) == (*sizes, "adaptive", "optimize")
    assert "boundary_conditions" in accepted_keys(("physics", "heat"))


def test_a_discriminated_step_is_found_by_its_tag() -> None:
    keys = accepted_keys(("studies", "main", "steps", 0, "transient"))
    assert "output_every" in keys
    assert "span" in keys


def test_a_class_named_by_its_validator_is_found() -> None:
    where = ("materials", "m", "properties", "k", "function-after[_value_or_table(), PropertyDoc]")
    assert "reference" in accepted_keys(where)


def test_aliases_are_the_keys_of_the_file() -> None:
    assert accepted_keys(("probes", "p", "line")) == ("from", "to", "points")


def test_a_mapping_of_names_or_an_unknown_place_has_no_fixed_keys() -> None:
    assert accepted_keys(("materials",)) == ()
    assert accepted_keys(("nowhere", "at", "all")) == ()
    message = "Extra inputs are not permitted"
    assert unknown_key_message(message, ("nowhere", "key")) == message


def test_other_errors_keep_their_message_and_other_roots_are_read() -> None:
    item = {"type": "missing", "loc": ("name",), "msg": "Field required"}
    assert error_message(item) == "Field required"
    extra = {"type": "extra_forbidden", "loc": ("combin",), "msg": "Extra inputs"}
    assert "did you mean combine?" in error_message(extra, SweepDoc)

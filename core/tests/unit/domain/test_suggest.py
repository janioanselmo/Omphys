"""``did you mean ...?`` for misspelt names (RNF-11): the helper and the domain's messages."""

from __future__ import annotations

import pytest

from omphys.domain.physics import (
    FieldVariable,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    check_parameters,
)
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnknownEntityError,
    close_names,
    did_you_mean,
)


def i(name: str) -> Identifier:
    return Identifier(name)


def test_close_names_are_the_similar_ones_best_first() -> None:
    assert close_names("materails", ["mesh", "materials", "physics"]) == ("materials",)
    assert close_names("max_sise", ["max_size", "min_size", "cell_shape"])[0] == "max_size"


def test_only_the_case_differing_gives_that_name_alone() -> None:
    assert close_names("Mesh", ["mesh", "Meshes", "physics"]) == ("mesh",)


def test_nothing_is_suggested_when_no_name_is_close() -> None:
    assert close_names("zzqx", ["mesh", "materials"]) == ()
    assert did_you_mean("zzqx", ["mesh", "materials"]) == ""
    assert did_you_mean("mesh", ["mesh"]) == ""  # the name itself is not a suggestion


def test_did_you_mean_reads_identifiers_and_caps_the_list() -> None:
    assert did_you_mean(i("temprature"), [i("temperature")]) == "did you mean temperature?"
    many = [f"name_{c}" for c in "abcdefg"]
    assert did_you_mean("name_z", many).count(",") == 2  # at most three names


def test_an_unknown_parameter_suggests_the_close_one() -> None:
    specs = (ParameterSpec(i("temperature"), "K"), ParameterSpec(i("h"), "W/(m^2*K)"))
    given = Parameters.of(
        {"temprature": Quantity.parse("1 K"), "h": Quantity.parse("1 W/(m^2*K)")}
    )
    with pytest.raises(
        InvariantViolationError,
        match="unknown parameters temprature; accepted: temperature, h; did you mean temperature",
    ):
        check_parameters(given, specs, context="ctx")


def test_several_unknown_parameters_name_each_suggestion() -> None:
    specs = (ParameterSpec(i("temperature"), "K"), ParameterSpec(i("pressure"), "Pa"))
    given = Parameters.of({"temprature": Quantity.parse("1 K"), "presure": Quantity.parse("1 Pa")})
    with pytest.raises(
        InvariantViolationError,
        match="did you mean pressure for presure; temperature for temprature\\?",
    ):
        check_parameters(given, specs, context="ctx")


def test_an_unknown_parameter_far_from_all_gets_no_guess() -> None:
    specs = (ParameterSpec(i("temperature"), "K"),)
    with pytest.raises(InvariantViolationError) as caught:
        check_parameters(Parameters.of({"zzqx": Quantity.parse("1 K")}), specs, context="ctx")
    assert "did you mean" not in str(caught.value)


def test_the_interface_suggests_options_parameters_and_fields() -> None:
    law = PhysicsOption(i("material_model"), ("plain", "fancy"), "plain")
    toy = PhysicsInterface(
        i("toy"),
        (FieldVariable(i("temperature"), "K"),),
        options=(law,),
        parameters=(ParameterSpec(i("arterial_temperature"), "K"),),
    )
    with pytest.raises(UnknownEntityError, match="did you mean material_model\\?"):
        toy.option("material_modle")
    with pytest.raises(UnknownEntityError, match="did you mean arterial_temperature\\?"):
        toy.parameter("arterial_temprature")
    with pytest.raises(UnknownEntityError, match="did you mean temperature\\?"):
        toy.variable("temprature")

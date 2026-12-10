"""A setup names its own field (ADR 0035): several setups of one physics, read by each other.

A toy physics with a renamable field stands in for ``species_transport``; a
fixed one for physics that keep their field's name.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports import SourceDocument
from omphys.application.use_cases import validate_model
from omphys.domain.expressions import Dependence
from omphys.domain.materials import Material, MaterialId
from omphys.domain.physics import (
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    SourceType,
)
from omphys.domain.shared import Identifier, InvariantViolationError, UnknownEntityError

i = Identifier

PRODUCTION = SourceType(
    i("production"),
    (
        ParameterSpec(
            i("rate"),
            "mol/(m**3*s)",
            varies_in=frozenset({Dependence.SPACE, Dependence.FIELD}),
        ),
    ),
)
SPECIES = PhysicsInterface(
    i("toy_species"),
    (FieldVariable(i("concentration"), "mol/m**3"),),
    source_types=(PRODUCTION,),
    renamable_field=True,
)
FIXED = PhysicsInterface(i("fixed_type"), (FieldVariable(i("v"), "V"),))


class Catalog:
    def names(self) -> tuple[str, ...]:
        return ("fixed_type", "toy_species")

    def get(self, name: str) -> PhysicsInterface:
        found = {"toy_species": SPECIES, "fixed_type": FIXED}.get(name)
        if found is None:
            raise UnknownEntityError(f"unknown physics type {name!r}")
        return found


class Library:
    def get(self, material_id: MaterialId) -> Material:
        raise UnknownEntityError(str(material_id))


class Reader:
    def __init__(self, data: Any) -> None:
        self.data = data

    def read(self, path: Path) -> SourceDocument:
        return SourceDocument(self.data, str(path), {})


def check(physics: dict[str, Any]):  # type: ignore[no-untyped-def]
    doc = {
        "schema_version": 1,
        "name": "m",
        "geometry": {"space": "2d", "regions": ["a"], "boundaries": ["wall"]},
        "physics": physics,
        "studies": {"s": {"steps": [{"type": "stationary"}]}},
    }
    return validate_model(Path("m.yaml"), Reader(doc), Catalog(), Library())


def reaction(field: str, reads: str) -> dict[str, Any]:
    """A species named ``field`` produced at a rate read from the species ``reads``."""
    rate = {"type": "production", "rate": {"expression": f"2[1/s]*{reads}"}}
    return {"type": "toy_species", "field": field, "sources": [rate]}


def test_two_setups_with_their_own_field_names_read_each_other() -> None:
    report = check({"a": reaction("c_a", "c_b"), "b": reaction("c_b", "c_a")})
    assert report.ok, [str(p) for p in report.problems]
    model = report.model
    assert [str(s.interface.variables[0].name) for s in model.physics] == ["c_a", "c_b"]
    assert [str(s.interface.name) for s in model.physics] == ["toy_species"] * 2
    assert model.physics[0].interface.variables[0].unit == "mol/m**3"
    assert [str(f.name) for f in model.physics[0].other_fields] == ["c_b"]


def test_a_setup_reads_its_own_renamed_field() -> None:
    report = check({"a": reaction("c_a", "c_a")})
    assert report.ok, [str(p) for p in report.problems]


def test_without_names_the_shared_field_is_ambiguous() -> None:
    plain = {"type": "toy_species"}
    report = check({"a": plain, "b": plain, "c": reaction("c_c", "concentration")})
    assert not report.ok
    assert any("ambiguous" in p.message for p in report.problems)


def test_the_default_name_stays_without_field() -> None:
    report = check({"a": {"type": "toy_species"}, "b": reaction("c_b", "concentration")})
    assert report.ok, [str(p) for p in report.problems]
    assert str(report.model.physics[0].interface.variables[0].name) == "concentration"


def test_initial_values_use_the_setup_s_name() -> None:
    setup = {"type": "toy_species", "field": "c_a", "initial": {"c_a": "1 mol/m^3"}}
    assert check({"a": setup}).ok
    wrong = {**setup, "initial": {"concentration": "1 mol/m^3"}}
    report = check({"a": wrong})
    assert not report.ok


@pytest.mark.parametrize("name", ["x", "t", "time", "pi", "exp", "diff", "1a", "c-a"])
def test_reserved_or_invalid_names_are_refused_at_the_key(name: str) -> None:
    report = check({"a": {"type": "toy_species", "field": name}})
    [problem] = report.problems
    assert problem.field == "physics.a.field"
    assert "not a valid name" in problem.message


def test_a_physics_that_keeps_its_name_refuses_field() -> None:
    report = check({"a": {"type": "fixed_type", "field": "w"}})
    [problem] = report.problems
    assert problem.field == "physics.a.field"
    assert "does not let a model rename its field" in problem.message


def test_only_a_physics_with_one_field_may_be_renamable() -> None:
    with pytest.raises(InvariantViolationError, match="one field"):
        PhysicsInterface(
            i("two"),
            (FieldVariable(i("p"), "Pa"), FieldVariable(i("q"), "K")),
            renamable_field=True,
        )


def test_with_field_keeps_everything_else() -> None:
    renamed = SPECIES.with_field("c_a")
    assert renamed.variables[0].name == i("c_a")
    assert renamed.source_types == SPECIES.source_types
    assert renamed.name == SPECIES.name and renamed.renamable_field

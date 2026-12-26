"""The ``constraints:`` block of the model file: periodic conditions (ADR 0052)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, ClassVar

import pytest

from omphys.application.use_cases.validate_model import ValidationReport, validate_model
from omphys.domain.expressions import Dependence
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldRank,
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    Placement,
    Rotation,
    SourceType,
)
from omphys.domain.shared import Identifier, UnknownEntityError

from .test_validate_model import TOY, FakeLibrary, FakeReader, base, messages, run


def i(name: str) -> Identifier:
    return Identifier(name)


def periodic(**changes: Any) -> dict[str, Any]:
    """The base model with two more boundaries tied by a translation along x."""
    data = base()
    data["geometry"]["boundaries"] = ["hot", "cold", "left", "right"]
    entry: dict[str, Any] = {
        "type": "periodic",
        "source": "left",
        "target": ["right"],
        "translation": ["1 cm", "0 m", "0 m"],
    }
    entry.update(changes)
    data["constraints"] = {"cell_x": {k: v for k, v in entry.items() if v is not None}}
    return data


def test_a_periodic_constraint() -> None:
    report = run(periodic())
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    [cell] = model.constraints
    assert cell.name == i("cell_x")
    assert cell.source == (i("left"),)
    assert cell.target == (i("right"),)
    assert cell.transform.apply((0.0, 0.2, 0.3)) == pytest.approx((0.01, 0.2, 0.3))
    assert model.constraints_of("heat") == (cell,)


def test_a_rotation_and_antiperiodic() -> None:
    rotation = {"angle": "30 deg", "center": ["0 m", "0 m", "0 m"], "axis": [0, 0, 1]}
    report = run(periodic(translation=None, rotation=rotation, antiperiodic=True, physics="heat"))
    assert report.ok, messages(report)
    assert report.model is not None
    [sector] = report.model.constraints
    assert isinstance(sector.transform, Rotation)
    assert sector.transform.angle.si_value == pytest.approx(0.5236, rel=1e-4)
    assert sector.scale == -1.0
    assert sector.physics == (i("heat"),)


def test_files_without_constraints_keep_their_meaning() -> None:
    report = run(base())
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.constraints == ()


def test_a_constraint_needs_no_solver_package() -> None:
    """``omphys validate`` does not import dolfinx_mpc (ADR 0052, decision 9)."""
    import sys

    report = run(periodic())
    assert report.ok, messages(report)
    assert "dolfinx_mpc" not in sys.modules


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"translation": None}, "give exactly one of translation and rotation"),
        (
            {"rotation": {"angle": "1 deg", "center": ["0 m", "0 m", "0 m"], "axis": [0, 0, 1]}},
            "give exactly one of translation and rotation",
        ),
        ({"type": "jump"}, "constraints.cell_x.type"),
        ({"source": "nowhere"}, "constraint cell_x: unknown boundary nowhere"),
        ({"target": ["left"]}, "left is both a source and a target"),
        ({"translation": ["1 cm", "0 m"]}, "the translation has 2 components"),
        ({"translation": ["1 s", "0 m", "0 m"]}, "must have the dimension"),
        ({"translation": ["0 m", "0 m", "0 m"]}, "the vector is zero"),
        ({"physics": ["flow"]}, "constraint cell_x: unknown physics flow"),
        (
            {"source": "hot"},
            "boundary hot is periodic in constraint cell_x; remove the condition",
        ),
        (
            {
                "translation": None,
                "rotation": {"angle": "30 deg", "center": ["0 m", "0 m", "0 m"]},
            },
            "needs an axis",
        ),
        (
            {"translation": None, "rotation": {"angle": "30 deg", "center": ["0 m", "0 m"]}},
            "the rotation center has 2 coordinates",
        ),
    ],
)
def test_constraint_problems(changes: dict[str, Any], message: str) -> None:
    assert message in messages(run(periodic(**changes)))


def test_a_boundary_follows_one_source() -> None:
    data = periodic()
    data["geometry"]["boundaries"].append("front")
    data["constraints"]["again"] = {
        "type": "periodic",
        "source": "front",
        "target": "right",
        "translation": ["0 m", "1 cm", "0 m"],
    }
    assert "right is already the target of constraint cell_x" in messages(run(data))


def test_an_interface_is_not_a_periodic_side() -> None:
    data = periodic(source="joint")
    data["geometry"]["regions"] = ["slab", "core"]
    data["geometry"]["interfaces"] = {"joint": {"between": ["slab", "core"]}}
    data["materials"]["copper"]["regions"] = ["slab", "core"]
    assert "joint is an interface" in messages(run(data))


def test_only_natural_conditions_are_refused_when_stationary() -> None:
    data = periodic()
    data["physics"]["heat"]["boundary_conditions"] = []
    found = messages(run(data))
    assert "no Dirichlet or Robin condition" in found
    assert "prescribe the field on a boundary (or at a point)" in found
    data["studies"] = {
        "main": {"steps": [{"type": "transient", "span": {"end": "10 s", "step": "1 s"}}]}
    }
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    report = run(data)
    assert report.ok, messages(report)  # a transient solve is definite


@pytest.mark.parametrize(
    ("space", "regions", "translation", "rotation", "message"),
    [
        ("1d", ["slab"], None, {"angle": "1 deg", "center": ["0 m", "0 m"]}, "rotation does not"),
        (
            "2d_axisymmetric",
            ["slab"],
            ["1 cm", "1 cm"],
            None,
            "along the axis (its r component zero)",
        ),
        (
            "2d_axisymmetric",
            ["slab"],
            None,
            {"angle": "1 deg", "center": ["0 m", "0 m"]},
            "rotation does not apply to a 2d_axisymmetric model",
        ),
    ],
)
def test_maps_that_do_not_fit_the_space(
    space: str,
    regions: list[str],
    translation: list[str] | None,
    rotation: dict[str, Any] | None,
    message: str,
) -> None:
    data = periodic(translation=translation, rotation=rotation)
    data["geometry"]["space"] = space
    data["geometry"]["regions"] = regions
    assert message in messages(run(data))


def test_an_axial_translation_on_an_axisymmetric_model() -> None:
    data = periodic(translation=["0 m", "1 cm"])
    data["geometry"]["space"] = "2d_axisymmetric"
    report = run(data)
    assert report.ok, messages(report)


class _VectorCatalog:
    VECTOR = replace(TOY, variables=(FieldVariable(i("temperature"), "K", rank=FieldRank.VECTOR),))

    def names(self) -> tuple[str, ...]:
        return ("toy_heat",)

    def get(self, name: str) -> PhysicsInterface:
        if name != "toy_heat":
            raise UnknownEntityError(name)
        return self.VECTOR


def test_a_rotation_of_a_vector_field() -> None:
    rotation = {"angle": "30 deg", "center": ["0 m", "0 m", "0 m"], "axis": [0, 0, 1]}
    data = periodic(translation=None, rotation=rotation)
    report = validate_model(Path("model.yaml"), FakeReader(data), _VectorCatalog(), FakeLibrary())
    assert report.ok, messages(report)
    shifted = validate_model(
        Path("model.yaml"), FakeReader(periodic()), _VectorCatalog(), FakeLibrary()
    )
    assert shifted.ok, messages(shifted)


@pytest.mark.parametrize(("angle", "ok"), [("60 deg", True), ("180 deg", False)])
def test_an_antiperiodic_constraint_needs_no_other_condition(angle: str, ok: bool) -> None:
    data = periodic(antiperiodic=True)
    data["physics"]["heat"]["boundary_conditions"] = []
    report = run(data)
    assert report.ok, messages(report)
    rotation = {"angle": angle, "center": ["0 m", "0 m", "0 m"], "axis": [0, 0, 1]}
    turned = periodic(translation=None, rotation=rotation, antiperiodic=True)
    turned["physics"]["heat"]["boundary_conditions"] = []
    vector = validate_model(Path("m.yaml"), FakeReader(turned), _VectorCatalog(), FakeLibrary())
    assert vector.ok is ok, messages(vector)  # a half-turn leaves rigid translations free


# -- coupled groups (PR 5) ----------------------------------------------------------------------

HEAT = replace(
    TOY,
    source_types=(
        SourceType(
            i("heat_source"),
            (
                ParameterSpec(
                    i("power_density"), "W/m**3", varies_in=frozenset({Dependence.FIELD})
                ),
            ),
        ),
    ),
)
POTENTIAL = replace(
    HEAT,
    name=i("toy_potential"),
    variables=(FieldVariable(i("potential"), "K"),),
    material_properties=(),
    quasi_static=True,
)


class _PairCatalog:
    """The toy heat and a second, quasi-static physics that may read its field."""

    TYPES: ClassVar[dict[str, PhysicsInterface]] = {
        "toy_heat": HEAT,
        "toy_potential": POTENTIAL,
    }

    def names(self) -> tuple[str, ...]:
        return tuple(self.TYPES)

    def get(self, name: str) -> PhysicsInterface:
        if name not in self.TYPES:
            raise UnknownEntityError(name)
        return self.TYPES[name]


def pair(strategy: str, **changes: Any) -> dict[str, Any]:
    """Two physics that read each other's fields, with periodic sides."""
    data = periodic(**changes)
    data["physics"]["heat"]["sources"] = [_source("potential")]
    data["physics"]["volt"] = {
        "type": "toy_potential",
        "boundary_conditions": [
            {"type": "temperature", "boundaries": ["hot"], "temperature": "1 K"}
        ],
        "sources": [_source("temperature")],
    }
    data["studies"] = {"main": {"steps": [{"type": "stationary", "coupling_strategy": strategy}]}}
    return data


def _source(field: str) -> dict[str, Any]:
    return {
        "type": "heat_source",
        "regions": "slab",
        "power_density": {"expression": f"1[W/(m^3*K)]*{field}"},
    }


def run_pair(data: dict[str, Any]) -> ValidationReport:
    return validate_model(Path("m.yaml"), FakeReader(data), _PairCatalog(), FakeLibrary())


def test_a_segregated_group_takes_constraints() -> None:
    report = run_pair(pair("segregated"))
    assert report.ok, messages(report)


@pytest.mark.parametrize("physics", [None, "heat"])
def test_a_monolithic_group_does_not_take_constraints_yet(physics: str | None) -> None:
    found = messages(run_pair(pair("monolithic", physics=physics)))
    assert "study main, step 1: physics heat, with the periodic constraint(s) cell_x" in found
    assert "use coupling_strategy: segregated" in found
    assert ("physics volt, with" in found) is (physics is None)


def test_the_strategy_of_physics_that_are_not_coupled_does_not_matter() -> None:
    data = pair("monolithic")
    del data["physics"]["volt"]["sources"]  # heat reads the potential, one way
    report = run_pair(data)
    assert report.ok, messages(report)


def test_each_physics_has_its_own_constraint_on_the_same_sides() -> None:
    """A potential that changes sign from cell to cell heats alike in each of them."""
    data = pair("segregated", physics="heat")
    data["constraints"]["sign"] = {
        **data["constraints"]["cell_x"],
        "physics": "volt",
        "antiperiodic": True,
    }
    report = run_pair(data)
    assert report.ok, messages(report)
    del data["constraints"]["sign"]["physics"]  # now on both physics
    found = messages(run_pair(data))
    assert "right is already the target of constraint cell_x" in found


def test_a_quasi_static_physics_needs_a_condition_in_a_transient_step_too() -> None:
    data = pair("segregated")
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    data["studies"]["main"]["steps"] = [
        {"type": "transient", "span": {"end": "10 s", "step": "1 s"}}
    ]
    report = run_pair(data)
    assert report.ok, messages(report)
    data["physics"]["heat"]["boundary_conditions"] = []  # it has a time derivative
    data["physics"]["volt"]["boundary_conditions"] = []
    found = messages(run_pair(data))
    assert "physics volt: with the periodic constraint(s) cell_x" in found
    assert "a quasi-static solve fixes the field only up to a constant" in found
    assert "physics heat: with the periodic" not in found


def test_a_physics_with_a_contact_does_not_take_constraints_yet() -> None:
    contact = BoundaryConditionType(
        i("resistance"), BoundaryConditionKind.CONTACT, (), placement=Placement.INTERFACE
    )

    class Catalog(_PairCatalog):
        TYPES: ClassVar[dict[str, PhysicsInterface]] = {
            "toy_heat": replace(
                TOY, boundary_condition_types=(*TOY.boundary_condition_types, contact)
            )
        }

    data = periodic()
    data["geometry"]["regions"] = ["slab", "core"]
    data["geometry"]["interfaces"] = {"joint": {"between": ["slab", "core"]}}
    data["materials"]["copper"]["regions"] = ["slab", "core"]
    data["physics"]["heat"]["boundary_conditions"].append(
        {"type": "resistance", "boundaries": ["joint"]}
    )
    report = validate_model(Path("m.yaml"), FakeReader(data), Catalog(), FakeLibrary())
    assert "constraint cell_x: physics heat has a contact condition" in messages(report)


def test_a_source_on_an_interface_does_not_go_with_constraints_yet() -> None:
    data = periodic()
    data["geometry"]["regions"] = ["slab", "core"]
    data["geometry"]["interfaces"] = {"joint": {"between": ["slab", "core"]}}
    data["materials"]["copper"]["regions"] = ["slab", "core"]
    source = {"type": "surface_heat_source", "boundaries": ["joint"], "heat_flux": "1 W/m^2"}
    fixed = {"type": "temperature", "boundaries": ["joint"], "temperature": "300 K"}
    data["physics"]["heat"]["boundary_conditions"].append(source)
    found = messages(run(data))
    assert "physics heat has a source or a flux on an interface inside it" in found
    data["physics"]["heat"]["boundary_conditions"][-1] = fixed  # a value there is fine
    assert "on an interface inside it" not in messages(run(data))

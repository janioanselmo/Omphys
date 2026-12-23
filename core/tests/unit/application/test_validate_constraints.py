"""The ``constraints:`` block of the model file: periodic conditions (ADR 0052)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from omphys.application.use_cases.validate_model import validate_model
from omphys.domain.physics import FieldRank, FieldVariable, PhysicsInterface, Rotation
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

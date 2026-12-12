"""Anisotropic material properties in the model file (ADR 0048): forms, checks, orientation."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto.convert import to_library_material
from omphys.application.dto.schema import MaterialFileDoc
from omphys.application.use_cases.run_model import anisotropic_entry
from omphys.application.use_cases.validate_model import validate_model
from omphys.domain.expressions import Expression
from omphys.domain.materials import (
    Angle2D,
    Axes3D,
    EulerZYX,
    Identity,
    PrincipalModel,
    TabulatedModel,
    TensorModel,
)
from omphys.domain.physics import ParameterSpec, PhysicsInterface
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity

from .test_validate_model import TOY, FakeLibrary, FakeReader, messages

ANISOTROPIC = replace(
    TOY,
    material_properties=(
        ParameterSpec(
            Identifier("thermal_conductivity"),
            "W/(m*K)",
            minimum=Quantity.of(0, "W/(m*K)"),
            tensor=True,
        ),
        ParameterSpec(Identifier("density"), "kg/m**3", required=False, needed_by_transient=True),
    ),
)


class Catalog:
    def names(self) -> tuple[str, ...]:
        return ("toy_heat",)

    def get(self, name: str) -> PhysicsInterface:
        return ANISOTROPIC


def model(space: str, conductivity: Any, **entry: Any) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "name": "plate",
        "geometry": {"space": space, "regions": ["plate"], "boundaries": ["hot", "cold"]},
        "materials": {
            "ply": {
                "regions": "plate",
                "properties": {"thermal_conductivity": conductivity},
                **entry,
            }
        },
        "physics": {
            "heat": {
                "type": "toy_heat",
                "boundary_conditions": [
                    {"type": "temperature", "boundaries": "hot", "temperature": "100 degC"}
                ],
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }


def run(data: Any):  # type: ignore[no-untyped-def]
    return validate_model(Path("model.yaml"), FakeReader(data), Catalog(), FakeLibrary())


def conductivity(report: Any) -> Any:
    assert report.ok, messages(report)
    material = report.model.material_of("plate")
    return material.get_property("thermal_conductivity").model


W = "W/(m*K)"


def test_a_full_tensor_in_2d() -> None:
    report = run(model("2d", {"tensor": [[f"12 {W}", f"3 {W}"], [f"3 {W}", f"8 {W}"]]}))
    found = conductivity(report)
    assert isinstance(found, TensorModel)
    assert found.matrix == ((12.0, 3.0), (3.0, 8.0))


def test_principal_values_with_an_angle_on_the_entry() -> None:
    data = model("2d", {"principal": [f"10 {W}", f"1 {W}"]}, orientation={"angle": "45 deg"})
    found = conductivity(run(data))
    assert isinstance(found, PrincipalModel)
    assert isinstance(found.orientation, Angle2D)
    assert found.orientation.angle == Quantity.of(45, "deg")


def test_a_property_orientation_overrides_the_entry() -> None:
    prop = {"principal": [f"10 {W}", f"1 {W}"], "orientation": {"angle": "10 deg"}}
    found = conductivity(run(model("2d", prop, orientation={"angle": "45 deg"})))
    assert isinstance(found.orientation, Angle2D)
    assert found.orientation.angle == Quantity.of(10, "deg")


def test_principal_values_without_orientation_are_aligned_with_the_axes() -> None:
    found = conductivity(run(model("3d", {"principal": [f"3 {W}", f"2 {W}", f"1 {W}"]})))
    assert isinstance(found.orientation, Identity)


def test_principal_values_in_any_scalar_form() -> None:
    prop = {
        "principal": [
            {"table": {"temperature": ["300 K", "400 K"], "value": [f"1 {W}", f"2 {W}"]}},
            {"expression": "1[W/(m*K)]*(1 + x/1[m])"},
            f"0.5 {W}",
        ]
    }
    found = conductivity(run(model("3d", prop)))
    assert isinstance(found.values[0], TabulatedModel)
    assert found.variables == (Identifier("temperature"),)


def test_3d_axes_with_expressions_and_euler_angles() -> None:
    axes = {"axes": {"e1": ["cos(atan2(y, x))", "sin(atan2(y, x))", 0], "e2": [0, 0, 1]}}
    prop = {"principal": [f"3 {W}", f"2 {W}", f"1 {W}"]}
    found = conductivity(run(model("3d", prop, orientation=axes)))
    assert isinstance(found.orientation, Axes3D)
    assert isinstance(found.orientation.e1[0], Expression)
    assert found.orientation.e2 == (0.0, 0.0, 1.0)
    euler = {"angles": ["30 deg", "0.1 rad", {"expression": "z/1[m]"}]}
    found = conductivity(run(model("3d", prop, orientation=euler)))
    assert isinstance(found.orientation, EulerZYX)
    assert isinstance(found.orientation.gamma, Expression)


def test_a_tensor_for_a_scalar_only_property_is_refused() -> None:
    data = model("2d", f"1 {W}")
    data["materials"]["ply"]["properties"]["density"] = {
        "tensor": [["1 kg/m^3", "0 kg/m^3"], ["0 kg/m^3", "1 kg/m^3"]]
    }
    assert (
        "density is given as a tensor, but physics heat (toy_heat) takes it only as a scalar"
        in (messages(run(data)))
    )


def test_a_tensor_in_1d_is_refused() -> None:
    report = run(model("1d", {"principal": [f"1 {W}", f"2 {W}"]}))
    assert "in 1D the property is a scalar" in messages(report)


@pytest.mark.parametrize(
    ("space", "prop", "expected"),
    [
        ("2d", {"principal": [f"1 {W}", f"2 {W}", f"3 {W}"]}, "needs 2 principal values"),
        ("3d", {"tensor": [[f"1 {W}", f"0 {W}"], [f"0 {W}", f"1 {W}"]]}, "needs 3 x 3 tensor"),
    ],
)
def test_the_shape_must_fit_the_space(space: str, prop: Any, expected: str) -> None:
    assert expected in messages(run(model(space, prop)))


def test_a_non_symmetric_tensor_is_refused() -> None:
    report = run(model("2d", {"tensor": [[f"1 {W}", f"0.5 {W}"], [f"0 {W}", f"1 {W}"]]}))
    assert "a tensor must be symmetric: entry (1, 2)" in messages(report)


def test_an_indefinite_tensor_is_refused() -> None:
    report = run(model("2d", {"tensor": [[f"1 {W}", f"2 {W}"], [f"2 {W}", f"1 {W}"]]}))
    text = messages(report)
    assert "an eigenvalue fails" in text
    assert "positive semi-definite" in text


def test_a_singular_tensor_is_allowed_where_the_scalar_may_be_zero() -> None:
    report = run(model("2d", {"tensor": [[f"1 {W}", f"1 {W}"], [f"1 {W}", f"1 {W}"]]}))
    assert report.ok, messages(report)


def test_a_principal_value_out_of_bounds_is_named() -> None:
    report = run(model("2d", {"principal": [f"1 {W}", f"-2 {W}"]}))
    assert "(principal value 2)" in messages(report)


def test_the_dimension_of_a_tensor_is_checked() -> None:
    report = run(model("2d", {"tensor": [["1 S/m", "0 S/m"], ["0 S/m", "1 S/m"]]}))
    assert "must have the dimension of 'W/(m*K)'" in messages(report)


def test_axisymmetric_accepts_r_z_theta_without_helical_terms() -> None:
    ok = {"tensor": [[f"2 {W}", f"1 {W}", f"0 {W}"], [f"1 {W}", f"3 {W}", f"0 {W}"]]}
    ok["tensor"].append([f"0 {W}", f"0 {W}", f"5 {W}"])
    assert run(model("2d_axisymmetric", ok)).ok
    helical = {
        "tensor": [
            [f"2 {W}", f"0 {W}", f"1 {W}"],
            [f"0 {W}", f"3 {W}", f"0 {W}"],
            [f"1 {W}", f"0 {W}", f"5 {W}"],
        ]
    }
    assert "helical" in messages(run(model("2d_axisymmetric", helical)))
    three = {"principal": [f"2 {W}", f"3 {W}", f"5 {W}"]}
    assert run(model("2d_axisymmetric", three, orientation={"angle": "20 deg"})).ok


def test_the_orientation_must_fit_the_space() -> None:
    prop = {"principal": [f"1 {W}", f"2 {W}"]}
    axes = {"axes": {"e1": [1, 0, 0], "e2": [0, 1, 0]}}
    assert "is given by an angle" in messages(run(model("2d", prop, orientation=axes)))
    prop3 = {"principal": [f"1 {W}", f"2 {W}", f"3 {W}"]}
    assert "is given by axes or angles" in messages(
        run(model("3d", prop3, orientation={"angle": "10 deg"}))
    )


def test_an_orientation_may_read_only_space() -> None:
    prop = {"principal": [f"1 {W}", f"2 {W}"]}
    timed = {"angle": {"expression": "t/1[s]"}}
    assert "may vary only in space" in messages(run(model("2d", prop, orientation=timed)))
    field = {"angle": {"expression": "temperature/1[K]"}}
    assert "materials.ply.orientation: column 1: unknown variable 'temperature'" in messages(
        run(model("2d", prop, orientation=field))
    )
    metres = {"angle": {"expression": "x"}}
    assert "must be dimensionless" in messages(run(model("2d", prop, orientation=metres)))


def test_non_orthogonal_axes_are_reported_at_the_orientation() -> None:
    prop = {"principal": [f"1 {W}", f"2 {W}", f"3 {W}"]}
    axes = {"axes": {"e1": [1, 0, 0], "e2": [1, 1, 0]}}
    report = run(model("3d", prop, orientation=axes))
    assert "must be orthogonal" in messages(report)


def test_an_entry_orientation_needs_principal_properties() -> None:
    report = run(model("2d", f"1 {W}", orientation={"angle": "10 deg"}))
    assert "it has none" in messages(report)


def test_orientation_needs_principal_values_in_the_property() -> None:
    prop = {
        "tensor": [[f"1 {W}", f"0 {W}"], [f"0 {W}", f"1 {W}"]],
        "orientation": {"angle": "1 deg"},
    }
    assert "'orientation' places 'principal' values" in messages(run(model("2d", prop)))


def test_one_form_only() -> None:
    prop = {"value": f"1 {W}", "principal": [f"1 {W}", f"2 {W}"]}
    assert "'tensor' or 'principal'" in messages(run(model("2d", prop)))
    data = model("2d", {"principal": [f"1 {W}", f"2 {W}"]})
    data["materials"]["ply"]["orientation"] = {"angle": "1 deg", "angles": ["1 deg"] * 3}
    assert "give exactly one of 'angle'" in messages(run(data))


def library_file(prop: dict[str, Any]) -> MaterialFileDoc:
    return MaterialFileDoc(
        schema_version=1,
        id="composites/ud",
        name="UD ply",
        properties={
            "thermal_conductivity": {
                **prop,
                "reference": "book",
                "valid_for": {"temperature": ("273 K", "373 K")},
            }
        },
        references={"book": {"citation": "Handbook."}},
    )


def test_a_library_gives_principal_values_without_orientation() -> None:
    material = to_library_material(library_file({"principal": [f"5 {W}", f"0.5 {W}"]}))
    assert isinstance(material.get_property("thermal_conductivity").model, PrincipalModel)
    with pytest.raises(InvariantViolationError, match="belong to the model"):
        to_library_material(
            library_file({"principal": [f"5 {W}", f"1 {W}"], "orientation": {"angle": "1 deg"}})
        )
    with pytest.raises(InvariantViolationError, match="belong to the model"):
        to_library_material(library_file({"tensor": [[f"1 {W}", f"0 {W}"], [f"0 {W}", f"1 {W}"]]}))


def test_the_manifest_lists_anisotropic_properties() -> None:
    data = model("2d", {"principal": [f"10 {W}", f"1 {W}"]}, orientation={"angle": "90 deg"})
    report = run(data)
    assert report.ok, messages(report)
    entry = anisotropic_entry(report.model)["ply"]["thermal_conductivity"]
    assert entry["regions"] == ["plate"]
    assert entry["orientation"] == {"angle_rad": pytest.approx(math.pi / 2)}
    assert entry["matrix_si"][0][0] == pytest.approx(1.0)
    assert entry["matrix_si"][1][1] == pytest.approx(10.0)
    assert anisotropic_entry(run(model("2d", f"1 {W}")).model) == {}

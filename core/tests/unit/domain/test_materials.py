import pytest

from omphys.domain.materials import (
    ConstantModel,
    Extrapolation,
    Material,
    MaterialId,
    MaterialLibrary,
    Property,
    Reference,
    TabulatedModel,
    ValidityRange,
)
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)

T = Identifier("temperature")


def q(text: str) -> Quantity:
    return Quantity.parse(text)


def ref(key: str = "handbook", **kw: object) -> Reference:
    return Reference(Identifier(key), kw.pop("citation", "Author, Title, 2020."), **kw)  # type: ignore[arg-type]


def constant(name: str, text: str, reference: str = "handbook") -> Property:
    return Property(Identifier(name), ConstantModel(q(text)), Identifier(reference))


def copper(**overrides: object) -> Material:
    fields: dict[str, object] = {
        "id": MaterialId("metals/copper"),
        "name": "Copper",
        "properties": (
            constant("thermal_conductivity", "401 W/(m*K)"),
            constant("density", "8960 kg/m**3"),
        ),
        "references": (ref(),),
    }
    fields.update(overrides)
    return Material(**fields)  # type: ignore[arg-type]


def table(**overrides: object) -> TabulatedModel:
    fields: dict[str, object] = {
        "variable": T,
        "points": (q("300 K"), q("400 K"), q("600 K")),
        "values": (q("400 W/(m*K)"), q("390 W/(m*K)"), q("370 W/(m*K)")),
    }
    fields.update(overrides)
    return TabulatedModel(**fields)  # type: ignore[arg-type]


# ----------------------------------------------------------------- Reference


def test_reference_link_prefers_doi() -> None:
    assert ref(doi="10.1000/xyz123", url="https://a.org").link == "https://doi.org/10.1000/xyz123"
    assert ref(url="https://a.org/b").link == "https://a.org/b"
    assert ref().link is None


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"citation": "  "}, "needs a citation"),
        ({"doi": "doi:10.1000/x"}, "invalid DOI"),
        ({"doi": "10.10/x"}, "invalid DOI"),
        ({"url": "ftp://a.org"}, "invalid URL"),
    ],
)
def test_reference_rejects_bad_fields(kw: dict[str, object], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        ref(**kw)


# ----------------------------------------------------------------- ValidityRange


def test_validity_range_contains_bounds() -> None:
    valid = ValidityRange(T, q("0 degC"), q("100 degC"))
    assert valid.contains(q("273.15 K"))
    assert valid.contains(q("100 degC"))
    assert not valid.contains(q("101 degC"))


def test_validity_range_checks_dimensions() -> None:
    with pytest.raises(UnitError, match="different dimensions"):
        ValidityRange(T, q("0 K"), q("1 m"))
    with pytest.raises(UnitError, match="cannot compare"):
        ValidityRange(T, q("0 K"), q("1 K")).contains(q("1 m"))


def test_validity_range_order() -> None:
    with pytest.raises(InvariantViolationError, match="exceeds maximum"):
        ValidityRange(T, q("10 K"), q("1 K"))


# ----------------------------------------------------------------- Models


def test_constant_model() -> None:
    model = ConstantModel(q("401 W/(m*K)"))
    assert model.si_unit == "kg*m/K/s**3"
    assert model.variables == ()


def test_table_interpolates_linearly() -> None:
    model = table()
    assert model.variables == (T,)
    assert model.si_unit == "kg*m/K/s**3"
    assert model.evaluate(q("300 K")).si_value == pytest.approx(400)
    assert model.evaluate(q("350 K")).si_value == pytest.approx(395)
    assert model.evaluate(q("400 K")).si_value == pytest.approx(390)
    assert model.evaluate(q("500 K")).si_value == pytest.approx(380)
    assert model.evaluate(q("600 K")).si_value == pytest.approx(370)
    assert model.evaluate(q("76.85 degC")).si_value == pytest.approx(395)


def test_table_constant_extrapolation() -> None:
    model = table()
    assert model.evaluate(q("200 K")).si_value == pytest.approx(400)
    assert model.evaluate(q("900 K")).si_value == pytest.approx(370)


def test_table_error_extrapolation() -> None:
    model = table(extrapolation=Extrapolation.ERROR)
    with pytest.raises(InvariantViolationError, match="outside the table"):
        model.evaluate(q("900 K"))


def test_table_evaluate_checks_dimension() -> None:
    with pytest.raises(UnitError, match="cannot evaluate"):
        table().evaluate(q("1 m"))


@pytest.mark.parametrize(
    ("overrides", "error", "message"),
    [
        ({"points": (q("300 K"),), "values": (q("1 W"),)}, InvariantViolationError, "two points"),
        ({"values": (q("1 W"), q("2 W"))}, InvariantViolationError, "3 points but 2 values"),
        (
            {"points": (q("300 K"), q("300 K"), q("400 K"))},
            InvariantViolationError,
            "strictly increasing",
        ),
        ({"points": (q("400 K"), q("300 K"), q("500 K"))}, InvariantViolationError, "increasing"),
        ({"points": (q("300 K"), q("1 m"), q("500 K"))}, UnitError, "points .* mix"),
        ({"values": (q("1 W"), q("2 W"), q("3 m"))}, UnitError, "values .* mix"),
    ],
)
def test_table_invariants(overrides: dict[str, object], error: type, message: str) -> None:
    with pytest.raises(error, match=message):
        table(**overrides)


def test_table_stores_tuples() -> None:
    model = table(points=[q("1 K"), q("2 K")], values=[q("1 W"), q("2 W")])
    assert isinstance(model.points, tuple)
    assert isinstance(model.values, tuple)


# ----------------------------------------------------------------- Property


def test_property_out_of_range() -> None:
    prop = Property(
        Identifier("thermal_conductivity"),
        table(),
        Identifier("handbook"),
        valid_for=[ValidityRange(T, q("250 K"), q("700 K"))],
    )
    assert prop.si_unit == "kg*m/K/s**3"
    assert isinstance(prop.valid_for, tuple)
    assert prop.out_of_range({T: q("500 K")}) == ()
    assert prop.out_of_range({T: q("800 K")}) == prop.valid_for
    assert prop.out_of_range({Identifier("pressure"): q("1 bar")}) == ()


def test_property_one_range_per_variable() -> None:
    with pytest.raises(InvariantViolationError, match="more than one validity range"):
        Property(
            Identifier("k"),
            table(),
            Identifier("handbook"),
            valid_for=(
                ValidityRange(T, q("1 K"), q("2 K")),
                ValidityRange(T, q("3 K"), q("4 K")),
            ),
        )


# ----------------------------------------------------------------- MaterialId


@pytest.mark.parametrize("value", ["metals/copper", "bio/liver", "water", "a/b/c"])
def test_material_id_accepts_paths(value: str) -> None:
    assert str(MaterialId(value)) == value


@pytest.mark.parametrize("value", ["", "/copper", "metals/", "metals//copper", "metals/co pper"])
def test_material_id_rejects_bad_paths(value: str) -> None:
    with pytest.raises(InvariantViolationError, match="invalid material id"):
        MaterialId(value)


# ----------------------------------------------------------------- Material


def test_material_lookups() -> None:
    material = copper()
    assert material.property_names == (Identifier("thermal_conductivity"), Identifier("density"))
    assert material.has_property("density")
    assert not material.has_property("viscosity")
    assert material.get_property("density").model == ConstantModel(q("8960 kg/m**3"))
    assert material.get_reference("handbook").citation == "Author, Title, 2020."


def test_unknown_property_lists_available() -> None:
    with pytest.raises(UnknownEntityError, match="no property 'viscosity'; it has: thermal_co"):
        copper().get_property("viscosity")


def test_unknown_reference() -> None:
    with pytest.raises(UnknownEntityError, match="no reference 'other'"):
        copper().get_reference("other")


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"name": " "}, "needs a name"),
        (
            {"properties": (constant("density", "1 kg/m**3"), constant("density", "2 kg/m**3"))},
            "repeats properties: density",
        ),
        ({"references": (ref(), ref())}, "repeats reference keys: handbook"),
        (
            {"properties": (constant("density", "1 kg/m**3", reference="missing"),)},
            "cites missing references: density -> missing",
        ),
    ],
)
def test_material_invariants(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(InvariantViolationError, match=message):
        copper(**overrides)


def test_with_overrides_replaces_and_adds() -> None:
    original = copper()
    changed = original.with_overrides(
        [
            constant("density", "8900 kg/m**3", reference="measured"),
            constant("heat_capacity", "385 J/(kg*K)"),
        ],
        references=[ref("measured", citation="Lab report, 2026.")],
    )
    assert changed.get_property("density").model == ConstantModel(q("8900 kg/m**3"))
    assert changed.property_names == (
        Identifier("thermal_conductivity"),
        Identifier("density"),
        Identifier("heat_capacity"),
    )
    assert changed.get_reference("measured").citation == "Lab report, 2026."
    assert original.get_property("density").model == ConstantModel(q("8960 kg/m**3"))


def test_with_overrides_replaces_reference_and_validates() -> None:
    changed = copper().with_overrides([], references=[ref(citation="New edition, 2024.")])
    assert changed.get_reference("handbook").citation == "New edition, 2024."
    with pytest.raises(InvariantViolationError, match="missing references"):
        copper().with_overrides([constant("density", "1 kg/m**3", reference="nowhere")])


# ----------------------------------------------------------------- MaterialLibrary


def test_library_get() -> None:
    water = copper(id=MaterialId("fluids/water"), name="Water")
    library = MaterialLibrary((copper(), water))
    assert len(library) == 2
    assert library.ids == (MaterialId("fluids/water"), MaterialId("metals/copper"))
    assert library.get("metals/copper").name == "Copper"
    assert library.get(MaterialId("fluids/water")).name == "Water"
    assert "metals/copper" in library
    assert MaterialId("fluids/water") in library
    assert "metals/iron" not in library
    assert 42 not in library


def test_library_suggests_close_ids() -> None:
    library = MaterialLibrary([copper()])
    with pytest.raises(UnknownEntityError, match="did you mean metals/copper"):
        library.get("metals/coper")
    with pytest.raises(UnknownEntityError, match=r"unknown material 'zzz'$"):
        library.get("zzz")


def test_library_rejects_repeated_ids() -> None:
    with pytest.raises(InvariantViolationError, match="repeats ids: metals/copper"):
        MaterialLibrary((copper(), copper()))


def test_empty_library() -> None:
    assert len(MaterialLibrary()) == 0

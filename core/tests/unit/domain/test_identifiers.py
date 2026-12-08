import pytest

from omphys.domain.shared import MAX_IDENTIFIER_LENGTH, Identifier, InvariantViolationError


@pytest.mark.parametrize("name", ["wire", "Copper_Wire", "inlet-1", "body.face3", "x"])
def test_accepts_valid_names(name: str) -> None:
    assert str(Identifier(name)) == name


@pytest.mark.parametrize("name", ["", "1wire", "_wire", "copper wire", "fio-ç", "a/b", "a:b"])
def test_rejects_invalid_names(name: str) -> None:
    with pytest.raises(InvariantViolationError, match="invalid identifier"):
        Identifier(name)


def test_rejects_long_names() -> None:
    assert Identifier("a" * MAX_IDENTIFIER_LENGTH)
    with pytest.raises(InvariantViolationError, match="longer than"):
        Identifier("a" * (MAX_IDENTIFIER_LENGTH + 1))


def test_is_case_sensitive_value_object() -> None:
    assert Identifier("wire") == Identifier("wire")
    assert Identifier("wire") != Identifier("Wire")
    assert len({Identifier("wire"), Identifier("wire")}) == 1
    assert sorted([Identifier("b"), Identifier("a")]) == [Identifier("a"), Identifier("b")]


def test_is_immutable() -> None:
    identifier = Identifier("wire")
    with pytest.raises(AttributeError):
        identifier.value = "other"  # type: ignore[misc]

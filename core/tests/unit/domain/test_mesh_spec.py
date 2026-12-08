import pytest

from omphys.domain.geometry import CellShape, MeshSize, MeshSpec
from omphys.domain.shared import InvariantViolationError, Quantity, UnitError


def test_mesh_size_in_meters() -> None:
    assert MeshSize.parse("2 mm").meters == pytest.approx(0.002)
    assert MeshSize(Quantity.of(1, "cm")).meters == pytest.approx(0.01)


def test_mesh_size_must_be_a_length() -> None:
    with pytest.raises(UnitError, match="mesh size must have the dimension"):
        MeshSize.parse("2 s")


@pytest.mark.parametrize("text", ["0 m", "-1 mm"])
def test_mesh_size_must_be_positive(text: str) -> None:
    with pytest.raises(InvariantViolationError, match="positive"):
        MeshSize.parse(text)


def test_default_spec() -> None:
    spec = MeshSpec()
    assert spec.max_size is None
    assert spec.min_size is None
    assert spec.geometric_order == 1
    assert spec.cell_shape is CellShape.SIMPLEX


def test_full_spec() -> None:
    spec = MeshSpec(
        max_size=MeshSize.parse("5 mm"),
        min_size=MeshSize.parse("0.5 mm"),
        geometric_order=2,
        cell_shape=CellShape.HYPERCUBE,
    )
    assert spec.max_size is not None
    assert spec.max_size.meters == pytest.approx(0.005)


def test_equal_min_and_max_sizes_are_allowed() -> None:
    assert MeshSpec(max_size=MeshSize.parse("1 mm"), min_size=MeshSize.parse("0.1 cm"))


def test_min_size_must_not_exceed_max_size() -> None:
    with pytest.raises(InvariantViolationError, match="must not exceed"):
        MeshSpec(max_size=MeshSize.parse("1 mm"), min_size=MeshSize.parse("2 mm"))


@pytest.mark.parametrize("order", [0, 3, True, 1.0])
def test_rejects_unsupported_geometric_order(order: object) -> None:
    with pytest.raises(InvariantViolationError, match="geometric_order"):
        MeshSpec(geometric_order=order)  # type: ignore[arg-type]


def test_cell_shape_from_model_file_value() -> None:
    assert CellShape("hypercube") is CellShape.HYPERCUBE

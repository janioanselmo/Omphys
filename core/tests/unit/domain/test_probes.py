"""Probes (ADR 0019): point and line probes and their checks in the model."""

import pytest

from omphys.domain.geometry import Geometry, Region, Space
from omphys.domain.model import ModelValidationError, SimulationModel
from omphys.domain.physics import FieldVariable, PhysicsInterface, PhysicsSetup
from omphys.domain.results import LineProbe, PointProbe
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, UnitError
from omphys.domain.study import Stationary, Study

TOY = PhysicsInterface(
    name=Identifier("toy"), variables=(FieldVariable(Identifier("temperature"), "K"),)
)


def model(space: Space = Space.SOLID, **overrides: object) -> SimulationModel:
    fields: dict[str, object] = {
        "name": Identifier("m"),
        "geometry": Geometry(space, regions=(Region(Identifier("body")),)),
        "materials": (),
        "physics": (PhysicsSetup(Identifier("heat"), TOY),),
        "studies": (Study(Identifier("main"), (Stationary(),)),),
    }
    fields.update(overrides)
    return SimulationModel(**fields)  # type: ignore[arg-type]


def q(*texts: str) -> tuple[Quantity, ...]:
    return tuple(Quantity.parse(t) for t in texts)


def point(name: str, *texts: str) -> PointProbe:
    return PointProbe(Identifier(name), q(*texts))


def test_point_probe_in_metres() -> None:
    probe = point("centre", "10 mm", "1 cm", "0.005 m")
    assert probe.kind == "point"
    assert probe.dimension == 3
    assert probe.points == (pytest.approx((0.01, 0.01, 0.005)),)


def test_point_probe_needs_lengths() -> None:
    with pytest.raises(UnitError, match="probe centre point coordinate"):
        point("centre", "10 mm", "1 K")
    with pytest.raises(UnitError):
        PointProbe(Identifier("centre"), (Quantity.dimensionless(1.0),))


@pytest.mark.parametrize("count", [0, 4])
def test_point_probe_needs_one_to_three_coordinates(count: int) -> None:
    with pytest.raises(InvariantViolationError, match="1 to 3 coordinates"):
        point("p", *["1 mm"] * count)


def test_line_probe_points_are_equally_spaced_with_exact_ends() -> None:
    probe = LineProbe(Identifier("line"), q("0 mm", "25 mm"), q("100 mm", "25 mm"), 101)
    assert probe.kind == "line"
    assert probe.dimension == 2
    points = probe.points
    assert len(points) == 101
    assert points[0] == (0.0, 0.025)
    assert points[-1] == (0.1, 0.025)
    assert points[50] == pytest.approx((0.05, 0.025))
    odd = LineProbe(Identifier("odd"), q("0.1 m"), q("0.3 m"), 3)
    assert odd.points[-1] == (0.3,)  # not 0.1 + (0.3 - 0.1)


@pytest.mark.parametrize("count", [1, 0, -2, 2.0, True])
def test_line_probe_needs_two_points(count: object) -> None:
    with pytest.raises(InvariantViolationError, match="at least 2 points"):
        LineProbe(Identifier("line"), q("0 m"), q("1 m"), count)  # type: ignore[arg-type]


def test_line_probe_ends() -> None:
    with pytest.raises(InvariantViolationError, match="have 2 and 1 coordinates"):
        LineProbe(Identifier("line"), q("0 m", "0 m"), q("1 m"), 5)
    with pytest.raises(InvariantViolationError, match="same point"):
        LineProbe(Identifier("line"), q("1 m"), q("100 cm"), 5)
    with pytest.raises(UnitError, match="line end coordinate"):
        LineProbe(Identifier("line"), q("0 m"), q("1 s"), 5)


def test_model_keeps_its_probes() -> None:
    probes = (point("a", "1 mm", "2 mm", "3 mm"),)
    assert model(probes=list(probes)).probes == probes
    assert model().probes == ()


def test_model_rejects_repeated_probe_names() -> None:
    with pytest.raises(ModelValidationError) as info:
        model(probes=(point("a", "1 mm", "2 mm", "3 mm"), point("a", "0 m", "0 m", "0 m")))
    assert info.value.problems == ("repeated probe names: a",)
    assert info.value.paths == (("probes",),)


def test_model_checks_probe_coordinates_against_the_space() -> None:
    line = LineProbe(Identifier("l"), q("0 m", "0 m"), q("1 m", "0 m"), 3)
    with pytest.raises(ModelValidationError) as info:
        model(probes=(point("p", "1 mm"), line))
    assert info.value.problems == (
        "probe p: a 3d model needs 3 coordinate(s) (x, y, z), got 1",
        "probe l: a 3d model needs 3 coordinate(s) (x, y, z), got 2",
    )
    assert info.value.paths == (("probes", "p", "point"), ("probes", "l", "line"))


def test_axisymmetric_probe_needs_a_positive_radius() -> None:
    ok = model(Space.AXISYMMETRIC, probes=(point("axis", "0 m", "1 m"),))
    assert ok.probes[0].points == ((0.0, 1.0),)
    line = LineProbe(Identifier("l"), q("-1 mm", "0 m"), q("1 mm", "0 m"), 3)
    with pytest.raises(ModelValidationError) as info:
        model(Space.AXISYMMETRIC, probes=(line,))
    assert info.value.problems == ("probe l: the radius r must not be negative",)
    assert info.value.paths == (("probes", "l", "line"),)


def test_a_line_of_many_points_is_checked_without_making_them() -> None:
    """It used to fill the memory in the check of an axisymmetric model."""
    line = LineProbe(Identifier("l"), q("0 m", "0 m"), q("1 m", "0 m"), 10**12)
    assert model(Space.AXISYMMETRIC, probes=(line,)).probes == (line,)
    assert line.ends == ((0.0, 0.0), (1.0, 0.0))

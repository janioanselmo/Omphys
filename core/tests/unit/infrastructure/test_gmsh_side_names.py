"""Sides of shapes and names of CAD entities, without Gmsh."""

from __future__ import annotations

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.infrastructure.gmsh.cad import refuse_unmatched
from omphys.infrastructure.gmsh.csg import Shape

SHAPES = [
    Shape("interval", (1.0,), (2.0,)),
    Shape("rectangle", (1.0, 2.0), (3.0, 4.0)),
    Shape("box", (1.0, 2.0, 3.0), (4.0, 5.0, 6.0)),
    Shape("disk", (1.0, 2.0), radius=3.0, inner_radius=1.0),
    Shape("disk", (0.0, 2.0), radius=3.0, half=True),
    Shape("disk", (0.0, 2.0), radius=3.0, inner_radius=1.0, half=True),
    Shape("sphere", (1.0, 2.0, 3.0), radius=3.0, inner_radius=1.0),
    *(
        Shape("cylinder", (1.0, 2.0, 3.0), radius=3.0, inner_radius=1.0, height=5.0, axis=axis)
        for axis in range(3)
    ),
]


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: f"{s.kind}-{s.axis}-{s.half}")
def test_points_of_a_side_lie_on_it(shape: Shape) -> None:
    fractions = (0.0, 0.2, 0.5, 0.7, 1.0)
    for side in shape.sides:
        points = {shape.side_point(side, u, v) for u in fractions for v in fractions}
        assert all(shape.on_side(side, point, 1e-9) for point in points), side
        assert len(points) >= (1 if shape.kind == "interval" else 4), side


def test_a_name_of_a_list_that_matches_nothing_is_refused() -> None:
    labels = ["Shapes/part/top", "bottom", ""]
    where = ("geometry", "source", "boundaries", "hot")
    refuse_unmatched(["top", "bottom"], labels, where)
    refuse_unmatched(["neither"], labels, where)  # the caller says what there is instead
    with pytest.raises(SimulationError, match="nothing here is named topp") as caught:
        refuse_unmatched(["bottom", "topp"], labels, where)
    assert caught.value.location == where

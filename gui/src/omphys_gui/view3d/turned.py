"""An axisymmetric result as a body: its section turned about the axis (no Qt, no plotter).

The mesh of an axisymmetric model is one half of a section, with x the radius and y along the
axis. Nothing is computed here: each value is repeated at the angles where the model says that
it is the same. The section itself stays where it is, at an angle of zero, so what is read or
marked on it needs no other place.
"""

from __future__ import annotations

import math
from itertools import pairwise
from typing import Any, Literal

Whole = Literal["mirror", "turn"]

FACES: dict[str, tuple[float, float]] = {"mirror": (0.0, 180.0), "turn": (0.0, 270.0)}
"""The angles, in degrees, at which the section is seen: with its mirror image, or the two
faces of a body with a quarter taken out."""

STEP = 3.0
"""Angle between two rings of the body, in degrees: a circle is then 0.04 % too small at most."""

FINE_CELLS = 200_000
"""Up to how many cells the curved ones are drawn finer."""


NEAR = 1e-7
"""Places this near, in sizes of the section, are the same."""


def turn(vectors: Any, angle: float) -> Any:
    """Return vectors or places, of two or three components, turned about y by degrees."""
    import numpy as np

    array = np.asarray(vectors, dtype=float)
    turned = np.pad(array, ((0, 0), (0, 3 - array.shape[1])))
    if angle:
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        if angle == 180.0:
            c, s = -1.0, 0.0  # else the mirror image would leave its plane
        across, out = turned[:, 0].copy(), turned[:, 2].copy()
        turned[:, 0], turned[:, 2] = c * across + s * out, c * out - s * across
        turned += 0.0  # no -0.0, which is another place for VTK
    return turned


def _is_vector(array: Any) -> bool:
    return array.ndim == 2 and array.shape[1] in (2, 3)


def copies(mesh: Any, whole: Whole) -> Any:
    """Return what lies in the section, at each angle where the section is seen.

    Parameters
    ----------
    mesh : pyvista.DataSet
        The section, or lines in it.
    whole : {"mirror", "turn"}
        Which body.
    """
    import numpy as np
    import pyvista as pv

    made = []
    for angle in FACES[whole]:
        copy = mesh.copy(deep=False)
        copy.SetPoints(pv.vtk_points(turn(mesh.points, angle)))  # its own, not those of the mesh
        for data in (copy.point_data, copy.cell_data):
            for name in list(data):
                array = np.asarray(data[name])
                if _is_vector(array):
                    data[name] = turn(array, angle)
        made.append(copy)
    if isinstance(mesh, pv.PolyData):
        return made[0].append_polydata(made[1])
    return made[0].merge(made[1], merge_points=False)


def body(mesh: Any) -> Any:
    """Return the skin of the section turned by 270 degrees: two faces, and rings between them.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The section, not deformed; its arrays go along, the vectors turned.

    Returns
    -------
    pyvista.PolyData
        In triangles. The quarter that is missing is that of x and z both positive.
    """
    import numpy as np
    import pyvista as pv
    from vtkmodules.vtkFiltersGeometry import vtkDataSetSurfaceFilter

    outer = vtkDataSetSurfaceFilter()
    outer.SetNonlinearSubdivisionLevel(2 if mesh.n_cells <= FINE_CELLS else 1)
    outer.SetInputData(mesh)
    outer.Update()
    section: Any = pv.wrap(outer.GetOutput()).triangulate()
    faces = section.regular_faces
    count = section.n_points
    points = np.array(section.points, dtype=float)
    axis = np.abs(points[:, 0]) <= NEAR * _size(points)
    points[axis, 0] = 0.0  # else the rings round it would have a size, of round-off
    edges, cells = _sides(points, faces)
    ring, place = np.unique(edges, return_inverse=True)
    place = place.reshape(edges.shape)
    steps = round(FACES["turn"][1] / STEP)

    # The section, the rings between, the section again.
    angles = [STEP * n for n in range(steps + 1)]
    chosen = [np.arange(count), *([ring] * (steps - 1)), np.arange(count)]
    first = [0, *(count + n * len(ring) for n in range(steps))]
    at = [edges, *(place + start for start in first[1:-1]), edges + first[-1]]

    def along(array: Any) -> Any:
        if _is_vector(array):
            return np.vstack([turn(array[c], a) for c, a in zip(chosen, angles, strict=True)])
        return np.concatenate([array[c] for c in chosen])

    walls = [_wall(before, after) for before, after in pairwise(at)]
    # An edge with an end on the axis makes one triangle and not two.
    real = np.concatenate((~axis[edges[:, 0]], ~axis[edges[:, 1]]))
    walls, cells = [wall[real] for wall in walls], np.tile(cells, 2)[real]
    # Seen from outside: the first face from +z, the last from +x.
    corners = np.vstack([faces, faces[:, ::-1] + first[-1], *walls])
    made = pv.PolyData(
        along(points), faces=np.column_stack((np.full(len(corners), 3), corners)).ravel()
    )
    for name in section.point_data:
        made.point_data[name] = along(np.asarray(section.point_data[name]))
    own = np.concatenate([np.arange(len(faces))] * 2 + [cells] * steps)
    turns = np.concatenate(
        [np.zeros(len(faces)), np.full(len(faces), angles[-1])]
        + [np.full(len(cells), (n + 0.5) * STEP) for n in range(steps)]
    )
    for name in section.cell_data:
        array = np.asarray(section.cell_data[name])[own]
        if _is_vector(array):
            still, array = array, np.zeros((len(array), 3))
            for angle in np.unique(turns):
                here = turns == angle
                array[here] = turn(still[here], float(angle))
        made.cell_data[name] = array
    return made


def _size(points: Any) -> float:
    import numpy as np

    return float(np.ptp(points, axis=0).max()) or 1.0


def _sides(points: Any, faces: Any) -> tuple[Any, Any]:
    """Return the outer edges of a section, but those on the axis, and the triangle of each.

    By their places and not by their points: a field that jumps has points of its own in each
    cell.
    """
    import numpy as np

    fine = NEAR * _size(points)
    rounded = np.round((points - points.min(axis=0)) / fine).astype(np.int64)
    _, same = np.unique(rounded, axis=0, return_inverse=True)
    edges = np.vstack([faces[:, [a, b]] for a, b in ((0, 1), (1, 2), (2, 0))])
    cells = np.tile(np.arange(len(faces)), 3)
    _, which, many = np.unique(
        np.sort(same.reshape(-1)[edges], axis=1), axis=0, return_inverse=True, return_counts=True
    )
    outer = many[which.reshape(-1)] == 1
    outer &= (np.abs(points[edges][:, :, 0]) > fine).any(axis=1)
    return edges[outer], cells[outer]


def _wall(before: Any, after: Any) -> Any:
    """Return the triangles between an edge and itself a step later (two for each edge)."""
    import numpy as np

    return np.vstack(
        (
            np.column_stack((before[:, 1], before[:, 0], after[:, 0])),
            np.column_stack((before[:, 1], after[:, 0], after[:, 1])),
        )
    )


def in_section(drawn: Any) -> Any:
    """Return what is drawn with each point where its value comes from: in the section."""
    import numpy as np
    import pyvista as pv

    folded = drawn.copy(deep=False)
    points = np.asarray(drawn.points, dtype=float)
    places = (np.hypot(points[:, 0], points[:, 2]), points[:, 1], np.zeros(len(points)))
    folded.SetPoints(pv.vtk_points(np.column_stack(places)))  # not those of what is drawn
    return folded

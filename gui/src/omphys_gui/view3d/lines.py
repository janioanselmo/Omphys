"""Streamlines of a vector field, and lines or surfaces where a field has one value (no Qt).

Both are found in the geometry as it was built and carry the point data of the mesh, so they are
coloured and deformed as the rest of the picture. Neither needs a plotter.
"""

from __future__ import annotations

import math
from typing import Any

SEEDS = {2: 14, 3: 8}
"""Streamlines are started at the middles of so many boxes along the longest side."""

LONGEST = 3.0
"""Length at which a streamline ends, in diagonals: one that closes would go on for ever."""

APART = 0.7
"""Nearest that a streamline may start to another, in those boxes."""

LONGEST_STEP = 0.15
"""In sizes of a cell: a streamline ends within one step of the side it reaches."""

MOST_STEPS = 8000

FLOW = "omphys_flow"
"""Point array with the direction to follow, its largest size 1."""


def equal_levels(low: float, high: float, count: int, shift: float = 0.0) -> tuple[float, ...]:
    """Return ``count`` values that part a range evenly, without its ends.

    None for a field that is the same everywhere: its round-off would be drawn. ``shift`` is how
    far the zero of the unit is from that of the quantity (273.15 in degC).
    """
    if not high - low > 1e-9 * max(abs(low + shift), abs(high + shift)):
        return ()
    step = (high - low) / (count + 1)
    return tuple(low + step * place for place in range(1, count + 1))


def equal_values(mesh: Any, array: str, levels: tuple[float, ...]) -> Any:
    """Return where a scalar has each of the values.

    Parameters
    ----------
    mesh : pyvista.DataSet
        The mesh, cut or not: a solid gives surfaces, a flat one lines.
    array : str
        The scalar, at the points or in the cells (then taken to the points first).
    levels : tuple of float
        The values.

    Returns
    -------
    pyvista.PolyData
        Empty when no value is met.
    """
    import pyvista as pv

    if not levels or not mesh.n_cells:
        return pv.PolyData()
    if array not in mesh.point_data:
        mesh = mesh.cell_data_to_point_data()
    return mesh.contour(isosurfaces=list(levels), scalars=array, compute_normals=False)


def _starts(bounds: Any, box: float) -> Any:
    """Return the middles of the boxes of side ``box`` that fill the bounds."""
    import numpy as np

    along = []
    for low, high in zip(bounds[::2], bounds[1::2], strict=True):
        count = max(1, round((high - low) / box))
        along.append(low + (high - low) * (np.arange(count) + 0.5) / count)
    return np.stack(np.meshgrid(*along, indexing="ij"), axis=-1).reshape(-1, 3)


def streamlines(mesh: Any, array: str, plane: tuple[int, float] | None = None) -> Any:
    """Return lines that follow a vector field from side to side, evenly spread.

    A line is started in each box of a grid over the geometry and followed both ways, with the
    step adapted to the error; the longest are kept first, and one that starts where another
    already passes is left out.

    Parameters
    ----------
    mesh : pyvista.UnstructuredGrid
        The whole geometry.
    array : str
        The vector field, at the points or in the cells (then taken to the points first).
    plane : tuple of int and float, optional
        Axis and position (m) of a plane: only the lines that cross it are wanted.

    Returns
    -------
    pyvista.PolyData
        Empty where the field is zero or, in a flat geometry, goes across it.
    """
    import numpy as np
    import pyvista as pv

    bounds = list(mesh.bounds)
    flat = bounds[4] == bounds[5]
    if array not in mesh.point_data:
        mesh = mesh.cell_data_to_point_data()
    found = np.nan_to_num(np.asarray(mesh.point_data[array], dtype=float))
    if found.ndim != 2:
        return pv.PolyData()
    flow = np.zeros((mesh.n_points, 3))
    across = min(found.shape[1], 2 if flat else 3)
    flow[:, :across] = found[:, :across]
    largest = float(np.linalg.norm(flow, axis=1).max(initial=0.0))
    if largest <= 0.0 or not math.isfinite(largest):
        return pv.PolyData()
    mesh = mesh.copy(deep=False)
    mesh.point_data[FLOW] = flow / largest
    sides = [bounds[2 * a + 1] - bounds[2 * a] for a in range(3)]
    box = max(sides) / SEEDS[2 if flat else 3]
    where = list(bounds)
    if plane is not None:
        where[2 * plane[0]] = where[2 * plane[0] + 1] = plane[1]
    lines = _followed(mesh, _starts(where, box), LONGEST * mesh.length, flat=flat)
    return _spread(lines, APART * box)


def _followed(mesh: Any, starts: Any, longest: float, *, flat: bool) -> Any:
    """Follow :data:`FLOW` both ways from each start; those outside the geometry give nothing."""
    import pyvista as pv
    from vtkmodules.vtkCommonDataModel import vtkDataObject
    from vtkmodules.vtkFiltersFlowPaths import vtkStreamTracer

    tracer = vtkStreamTracer()  # PyVista's own names for its settings change between versions
    tracer.SetInputDataObject(0, mesh)
    tracer.SetSourceData(pv.PolyData(starts))
    tracer.SetInputArrayToProcess(0, 0, 0, vtkDataObject.FIELD_ASSOCIATION_POINTS, FLOW)
    # By the cells, not by their points: a field that jumps has points of its own in each cell.
    if hasattr(tracer, "SetCellLocatorToStaticCellLocator"):  # its name since VTK 9.7
        tracer.SetCellLocatorToStaticCellLocator()
    else:
        tracer.SetInterpolatorTypeToCellLocator()
    tracer.SetIntegratorTypeToRungeKutta45()
    tracer.SetIntegrationDirectionToBoth()
    tracer.SetSurfaceStreamlines(flat)
    tracer.SetIntegrationStepUnit(vtkStreamTracer.CELL_LENGTH_UNIT)
    tracer.SetInitialIntegrationStep(0.1)
    tracer.SetMinimumIntegrationStep(0.01)
    tracer.SetMaximumIntegrationStep(LONGEST_STEP)
    tracer.SetMaximumError(1e-6)
    tracer.SetMaximumNumberOfSteps(MOST_STEPS)
    tracer.SetMaximumPropagation(longest)
    tracer.SetTerminalSpeed(1e-6)
    tracer.SetComputeVorticity(False)
    tracer.Update()
    return pv.wrap(tracer.GetOutput())


def _spread(lines: Any, apart: float) -> Any:
    """Return the lines, but not one that starts where a longer one passes."""
    import numpy as np
    import pyvista as pv

    if not lines.n_cells:
        return pv.PolyData()
    # Each start has one piece for each way; they go together.
    offsets = np.asarray(lines.GetLines().GetOffsetsArray())
    order = np.asarray(lines.GetLines().GetConnectivityArray())
    points = np.asarray(lines.points)
    pieces: dict[int, list[Any]] = {}
    for cell, seed in enumerate(np.asarray(lines.cell_data["SeedIds"]).tolist()):
        pieces.setdefault(seed, []).append(order[offsets[cell] : offsets[cell + 1]])
    lengths = {
        seed: sum(
            float(np.linalg.norm(np.diff(points[piece], axis=0), axis=1).sum()) for piece in own
        )
        for seed, own in pieces.items()
    }
    # Those of one length are taken in the order of their starts, whatever the round-off.
    left = sorted(pieces, key=lambda seed: (-round(lengths[seed] / apart, 3), seed))
    kept: list[Any] = []
    while left:
        kept += pieces[left[0]]
        passed = points[np.concatenate(pieces[left[0]])]
        left = [
            seed
            for seed in left[1:]
            if np.square(passed - points[pieces[seed][0][0]]).sum(axis=1).min() > apart**2
        ]
    spread = pv.PolyData(points, lines=np.concatenate([[len(one), *one] for one in kept]))
    for name in lines.point_data:
        spread.point_data[name] = lines.point_data[name]
    return spread.clean(point_merging=False)  # without the points of the lines left out

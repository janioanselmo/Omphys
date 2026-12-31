"""What a geometry of known extent says of the model, before it is built.

``omphys validate`` knows the extent of the geometries that the model file describes, and not of
those in a file.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass

from omphys.application.ports.documents import Location
from omphys.application.ports.simulation import SimulationError
from omphys.application.use_cases.mesh_levels import many_cells_warning
from omphys.domain.model import SimulationModel
from omphys.domain.results import PointProbe

HOPELESS_CELLS = 100_000_000
"""Cells above which the validation warns; a run warns of fewer, once the geometry is built."""

SLACK = 1e-6
"""How far outside a probe may be, relative to the diagonal: it is then taken for on the edge."""


@dataclass(frozen=True, slots=True)
class Extent:
    """Where a geometry lies.

    Parameters
    ----------
    low, high : tuple of float
        Corners, in m, of a box that has all of it; one value per coordinate.
    measure : float, optional
        Its length, area or volume, in m, m^2 or m^3, when it is known.
    """

    low: tuple[float, ...]
    high: tuple[float, ...]
    measure: float | None = None


def outside_probes(model: SimulationModel, extent: Extent) -> Iterator[SimulationError]:
    """Give an error for each end of a probe outside the box of the geometry.

    A run refuses it too, once the mesh is made. A probe in a hole, or beside a round side,
    is left to the run.
    """
    slack = SLACK * math.dist(extent.low, extent.high)
    axes = model.geometry.space.coordinates
    for probe in model.probes:
        where: Location = ("probes", str(probe.name), probe.kind)
        places = [where] if isinstance(probe, PointProbe) else [(*where, "from"), (*where, "to")]
        for place, point in zip(places, probe.ends, strict=True):
            for index, value in enumerate(point):
                low, high = extent.low[index], extent.high[index]
                if low - slack <= value <= high + slack:
                    continue
                msg = (
                    f"{axes[index]} = {value:.6g} m is outside the geometry, which goes from "
                    f"{low:.6g} m to {high:.6g} m along {axes[index]}"
                )
                yield SimulationError(msg, (*place, index))
                break


def hopeless_mesh(
    model: SimulationModel, extent: Extent, cells_per_measure: float
) -> SimulationError | None:
    """Return the warning of a ``mesh.max_size`` far too small for the geometry, if it is.

    Parameters
    ----------
    model : SimulationModel
        The model.
    extent : Extent
        The extent of its geometry.
    cells_per_measure : float
        Cells that the mesher puts in the measure ``size ** dimension``.
    """
    size = model.mesh.max_size
    if size is None or not extent.measure:
        return None
    dimension = model.geometry.space.dimension
    logarithm = math.log10(extent.measure) - dimension * math.log10(size.meters)
    cells = round(cells_per_measure * 10 ** min(logarithm, 30.0))
    if cells <= HOPELESS_CELLS:
        return None
    return SimulationError(str(many_cells_warning(cells, level=False)), ("mesh", "max_size"))

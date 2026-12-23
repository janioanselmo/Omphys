"""Matching meshes on the two sides of a periodic constraint (ADR 0052, decision 7).

Gmsh's ``mesh.setPeriodic`` copies the mesh of each source entity onto the
target entity the constraint's map sends it to, so the nodes of the two sides
pair one to one and every constrained degree of freedom has a single master.
It is called before ``generate``, once the named boundaries are known.
Gmsh is passed in by the caller (infrastructure rule: imported lazily there).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Affine, Translation


def _mapped(affine: Affine, point: Sequence[float]) -> tuple[float, float, float]:
    x, y, z = (float(c) for c in point[:3])
    return (
        affine[0] * x + affine[1] * y + affine[2] * z + affine[3],
        affine[4] * x + affine[5] * y + affine[6] * z + affine[7],
        affine[8] * x + affine[9] * y + affine[10] * z + affine[11],
    )


def _centre(gmsh: Any, dim: int, tag: int) -> tuple[float, float, float]:
    if dim == 0:
        x, y, z = gmsh.model.getValue(0, tag, [])
    else:
        x, y, z = gmsh.model.occ.getCenterOfMass(dim, tag)
    return (float(x), float(y), float(z))


def set_periodic(
    gmsh: Any,
    model: SimulationModel,
    dimension: int,
    entities: Mapping[str, Sequence[int]],
    tolerance: float,
) -> None:
    """Make the meshes of the source and target sides of every constraint match.

    Parameters
    ----------
    gmsh : module
        The Gmsh module, with the model built and synchronised.
    model : SimulationModel
        Its ``constraints`` name the sides.
    dimension : int
        Dimension of the cells; the sides have one less. Nothing is done in
        1D, where the sides are single points and always match.
    entities : mapping of str to sequence of int
        The Gmsh entity tags of each named boundary.
    tolerance : float
        Largest distance, in m, between a mapped source centre and its target centre.

    Raises
    ------
    SimulationError
        If a target entity is not the image of a source entity under the map
        (the message gives the largest gap), or a side has no entities.
    """
    if dimension < 2:
        return
    dim = dimension - 1
    for constraint in model.constraints:
        where = ("constraints", str(constraint.name))
        what = "translation" if isinstance(constraint.transform, Translation) else "rotation"
        sources = [tag for name in constraint.source for tag in entities.get(str(name), ())]
        targets = [tag for name in constraint.target for tag in entities.get(str(name), ())]
        if not sources or not targets:
            msg = (
                f"constraint {constraint.name}: the {'source' if not sources else 'target'} "
                "boundaries have no faces in geometry.source.sides"
            )
            raise SimulationError(msg, where)
        affine = constraint.transform.affine()
        images = {tag: _mapped(affine, _centre(gmsh, dim, tag)) for tag in sources}
        paired_targets: list[int] = []
        paired_sources: list[int] = []
        largest = 0.0
        for target in targets:
            centre = _centre(gmsh, dim, target)
            gaps = {tag: math.dist(image, centre) for tag, image in images.items()}
            source = min(gaps, key=gaps.__getitem__)
            if gaps[source] > tolerance:
                largest = max(largest, gaps[source])
                continue
            paired_targets.append(target)
            paired_sources.append(source)
        if len(paired_targets) < len(targets):
            msg = (
                f"constraint {constraint.name}: the {what} does not map "
                f"{', '.join(map(str, constraint.source))} onto "
                f"{', '.join(map(str, constraint.target))}; largest gap {largest:.6g} m"
            )
            raise SimulationError(msg, where)
        gmsh.model.mesh.setPeriodic(dim, paired_targets, paired_sources, list(affine))

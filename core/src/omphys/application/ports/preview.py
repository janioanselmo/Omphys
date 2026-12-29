"""Ports for the geometry preview: a named tessellation without the FEM engine (ADR 0036 §6)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from omphys.domain.model import SimulationModel

NO_TAG = 0
"""Value of the ``region``, ``boundary`` and ``interface`` cell data of a cell that has none."""


@dataclass(frozen=True, slots=True)
class FaceSides:
    """The sides of shapes that hold a face (2D: edge; 1D: point) of the geometry (ADR 0066).

    A side is written as a boundary of ``geometry.source`` names it, ``plate.xmax``.

    Parameters
    ----------
    entity : int
        The face's tag, as in :attr:`GeometryPreview.entity`.
    sides : tuple of str
        The sides that hold the whole face; any of them, alone, names it.
    regions : tuple of str
        The region the face bounds, or the two it lies between, in declaration order.
    size : float
        Its area in m² (2D: its length in m; 1D: 1).
    partial : tuple of str, optional
        The sides that hold only part of the face.
    joint : bool, optional
        Whether no side holds the whole face but the ``partial`` ones do together, as when a
        union merges aligned faces: a boundary that lists them all takes the face.
    """

    entity: int
    sides: tuple[str, ...]
    regions: tuple[str, ...]
    size: float
    partial: tuple[str, ...] = ()
    joint: bool = False

    @property
    def interface(self) -> bool:
        """Whether the face lies between two regions: an interface, which no boundary takes."""
        return len(self.regions) > 1


@dataclass(frozen=True, slots=True)
class GeometryPreview:
    """A coarse tessellation of a model's geometry, with the names the solver uses.

    In 3D the cells are the triangles of the faces of the geometry (its
    surface and the faces between regions); in 2D, the triangles of the
    regions and the segments of their edges; in 1D, the segments of the
    regions and their end points. Every cell carries the physical tags of
    :attr:`region_tags`, :attr:`boundary_tags` and :attr:`interface_tags`,
    which are the solver's (:class:`~omphys.application.ports.simulation.MeshedGeometry`).

    Parameters
    ----------
    dimension : int
        Dimension of the model's regions (1, 2 or 3).
    points : tuple of (float, float, float)
        Coordinates of the points, in m (``z`` is 0 in 2D, ``y`` and ``z`` in 1D).
    cells : tuple of tuple of int
        Points of each cell: one (a point), two (a segment) or three (a triangle).
    cell_dimension : tuple of int
        Dimension of the geometry entity each cell lies on (0, 1 or 2).
    entity : tuple of int
        Tag of that entity in the geometry source: the CAD face (2D: the
        face or the edge) a picked cell belongs to; for a mesh file, the mesh
        entity of the boundary element, or 0 for an outer facet without one.
    region : tuple of int
        Region tag of each cell: its own region for a cell of the regions'
        dimension; for a facet, the region it bounds (the one with the lower
        tag between two regions); :data:`NO_TAG` for none.
    boundary : tuple of int
        Outer boundary tag of each cell, or :data:`NO_TAG`.
    interface : tuple of int
        Interface tag of each cell, or :data:`NO_TAG`.
    region_tags, boundary_tags, interface_tags : Mapping of str to int
        Tag of each region, outer boundary and interface, by name.
    report : Mapping of str to Any, optional
        How the source was mapped to regions and boundaries (RF-31), as in a run. Also
        ``estimated_cells``, about how many cells the sizes given by hand ask for; or, with the
        full mesh, ``mesh``: its ``cells`` and their ``quality``.
    faces : tuple of FaceSides, optional
        For shapes combined by booleans (``geometry.source.shapes``), the sides that hold each
        face, by entity: every outer face, named by a boundary or not, and those between two
        regions. Empty for the other sources.
    unused : Mapping of str to tuple of int, optional
        For the same source, the shapes that no region uses, by name, each with the entities
        of its cells (3D: its faces; 2D: the face; 1D: the segment). These cells have
        no region, no boundary and no interface, are not in ``faces``, and a run has none of
        them; in 1D and 2D the shape's own edges and end points are not listed.
    """

    dimension: int
    points: tuple[tuple[float, float, float], ...]
    cells: tuple[tuple[int, ...], ...]
    cell_dimension: tuple[int, ...]
    entity: tuple[int, ...]
    region: tuple[int, ...]
    boundary: tuple[int, ...]
    interface: tuple[int, ...]
    region_tags: Mapping[str, int]
    boundary_tags: Mapping[str, int]
    interface_tags: Mapping[str, int] = field(default_factory=dict)
    report: Mapping[str, Any] = field(default_factory=dict)
    faces: tuple[FaceSides, ...] = ()
    unused: Mapping[str, tuple[int, ...]] = field(default_factory=dict)

    def names(self, kind: str) -> dict[str, int]:
        """Count the cells of each region, boundary or interface, by name.

        Parameters
        ----------
        kind : str
            ``"region"``, ``"boundary"`` or ``"interface"``.

        Returns
        -------
        dict of str to int
            Every name of that kind, in declaration order, with its cell count
            (0 when no cell carries it).
        """
        tags: Mapping[str, int]
        values: tuple[int, ...]
        if kind == "region":
            tags, values = self.region_tags, self.region
        elif kind == "boundary":
            tags, values = self.boundary_tags, self.boundary
        elif kind == "interface":
            tags, values = self.interface_tags, self.interface
        else:
            msg = f"kind must be region, boundary or interface, not {kind!r}"
            raise ValueError(msg)
        if kind == "region":
            # In 1D and 2D, count the regions' own cells, not the facets that bound them.
            top = min(self.dimension, 2)
            values = tuple(v for v, d in zip(values, self.cell_dimension, strict=True) if d == top)
        return {name: values.count(tag) for name, tag in tags.items()}


class GeometryPreviewer(Protocol):
    """Builds a model's geometry with the solver's names, without meshing it for the solver."""

    def preview(
        self,
        model: SimulationModel,
        source: Mapping[str, Any] | None,
        base_dir: Path,
        *,
        full_mesh: bool = False,
    ) -> GeometryPreview:
        """Tessellate the geometry.

        Parameters
        ----------
        model : SimulationModel
            The validated model.
        source : Mapping or None
            The ``geometry.source`` section of the model file.
        base_dir : Path
            Folder of the model file, for relative paths.
        full_mesh : bool, optional
            Give the cells that a run would have, in place of a coarse tessellation.

        Raises
        ------
        SimulationError
            If the geometry cannot be built, as the solver's mesher would.
        """
        ...


class PreviewWriter(Protocol):
    """Writes a geometry preview to a file."""

    def write(self, preview: GeometryPreview, path: Path) -> None:
        """Write ``preview`` to ``path``, creating its folder.

        Raises
        ------
        OSError
            If the file cannot be written.
        """
        ...

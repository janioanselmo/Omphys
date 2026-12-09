"""Radiating surfaces: facets (triangles in 3D, segments in 2D) grouped into patches.

A patch is the unit of the radiosity balance (ADR 0022, §1): one facet, a group of
facets of a target size, or a whole named boundary. View factors are computed facet to
facet and summed into patches.

Orientation carries the side that radiates: in 3D the right-hand normal of
``(v0, v1, v2)`` points into the cavity; in 2D the normal points to the **left** of the
direction ``v0 → v1`` (an enclosure listed counterclockwise radiates inwards). Coordinates
are in metres; on a 2D axisymmetric model they are ``(r, z)`` with ``r >= 0``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike, NDArray

FloatArray = NDArray[np.float64]
IntArray = NDArray[np.int64]
BoolArray = NDArray[np.bool_]


def _frozen(array: NDArray[np.generic]) -> NDArray[np.generic]:
    """Read-only copy of an array, so a frozen value object stays frozen."""
    out = np.array(array, copy=True)
    out.flags.writeable = False
    return out


@dataclass(frozen=True, slots=True, eq=False)
class SurfaceMesh:
    """Facets of the radiating surfaces and the patch each one belongs to.

    Parameters
    ----------
    vertices : ndarray, shape (n_vertices, dim)
        Vertex coordinates, m. ``dim`` is 3 (facets are triangles) or 2 (facets are
        segments: infinitely long strips on a planar model, rings of revolution on an
        axisymmetric one).
    facets : ndarray of int, shape (n_facets, dim)
        Vertex indices of each facet, oriented as the module docstring says.
    patches : ndarray of int, shape (n_facets,)
        Patch index of each facet; the indices are ``0 .. n_patches - 1``, all used.

    Raises
    ------
    ValueError
        On a shape mismatch, an index out of range, a non-finite coordinate, a facet of
        zero size, or patch indices that are not ``0 .. n_patches - 1``.
    """

    vertices: FloatArray
    facets: IntArray
    patches: IntArray

    def __post_init__(self) -> None:
        """Check the arrays and freeze them."""
        vertices = np.asarray(self.vertices, dtype=np.float64)
        facets = np.asarray(self.facets, dtype=np.int64)
        patches = np.asarray(self.patches, dtype=np.int64)
        if vertices.ndim != 2 or vertices.shape[1] not in (2, 3):
            raise ValueError("vertices must have shape (n, 2) or (n, 3)")
        dim = vertices.shape[1]
        if facets.ndim != 2 or facets.shape[1] != dim or facets.shape[0] == 0:
            raise ValueError(f"facets must have shape (n, {dim}) with n >= 1 in {dim}D")
        if patches.shape != (facets.shape[0],):
            raise ValueError("patches must give one patch index per facet")
        if not np.all(np.isfinite(vertices)):
            raise ValueError("vertex coordinates must be finite")
        if facets.min() < 0 or facets.max() >= vertices.shape[0]:
            raise ValueError("a facet refers to a vertex that does not exist")
        n_patches = int(patches.max()) + 1
        if patches.min() < 0 or np.unique(patches).size != n_patches:
            raise ValueError("patch indices must be 0 .. n_patches - 1, every one used")
        object.__setattr__(self, "vertices", _frozen(vertices))
        object.__setattr__(self, "facets", _frozen(facets))
        object.__setattr__(self, "patches", _frozen(patches))
        scale = max(float(np.ptp(vertices[facets], axis=(0, 1)).max()), 1e-300)
        if np.any(self.facet_areas <= 1e-14 * scale ** (dim - 1)):
            raise ValueError("a facet has zero size (repeated or collinear vertices)")

    @classmethod
    def from_facets(
        cls, vertices: ArrayLike, facets: ArrayLike, patches: ArrayLike | None = None
    ) -> SurfaceMesh:
        """Build a mesh, splitting quadrilaterals into two triangles of the same patch.

        Parameters
        ----------
        vertices : array_like, shape (n_vertices, dim)
            Vertex coordinates, m.
        facets : array_like of int, shape (n_facets, k)
            ``k = 2`` (segments, 2D), 3 (triangles) or 4 (quadrilaterals, split along
            the diagonal ``v0 v2``; planar quadrilaterals are assumed).
        patches : array_like of int, shape (n_facets,), optional
            Patch of each given facet; by default every given facet is its own patch.

        Returns
        -------
        SurfaceMesh
        """
        cells = np.asarray(facets, dtype=np.int64)
        groups = (
            np.arange(cells.shape[0], dtype=np.int64)
            if patches is None
            else np.asarray(patches, dtype=np.int64)
        )
        if cells.ndim == 2 and cells.shape[1] == 4:
            cells = np.concatenate([cells[:, [0, 1, 2]], cells[:, [0, 2, 3]]])
            groups = np.concatenate([groups, groups])
        return cls(np.asarray(vertices, dtype=np.float64), cells, groups)

    @property
    def dim(self) -> int:
        """Space dimension of the coordinates (2 or 3)."""
        return int(self.vertices.shape[1])

    @property
    def n_facets(self) -> int:
        """Number of facets."""
        return int(self.facets.shape[0])

    @property
    def n_patches(self) -> int:
        """Number of patches."""
        return int(self.patches.max()) + 1

    @property
    def facet_coordinates(self) -> FloatArray:
        """Vertex coordinates of each facet, shape ``(n_facets, dim, dim)``, m."""
        return np.asarray(self.vertices[self.facets], dtype=np.float64)

    @property
    def facet_areas(self) -> FloatArray:
        """Area of each triangle (m²) or length of each segment (m)."""
        return facet_sizes(self.facet_coordinates)

    @property
    def facet_normals(self) -> FloatArray:
        """Unit normal of each facet, towards the radiating side, shape ``(n_facets, dim)``."""
        return facet_normals(self.facet_coordinates)

    @property
    def patch_areas(self) -> FloatArray:
        """Area (m²) or length (m) of each patch: the sum over its facets."""
        out = np.zeros(self.n_patches)
        np.add.at(out, self.patches, self.facet_areas)
        return out


def facet_sizes(coords: FloatArray) -> FloatArray:
    """Areas of triangles ``(n, 3, 3)`` or lengths of segments ``(n, 2, 2)``."""
    if coords.shape[-1] == 3:
        cross = np.cross(coords[:, 1] - coords[:, 0], coords[:, 2] - coords[:, 0])
        return np.asarray(0.5 * np.linalg.norm(cross, axis=-1), dtype=np.float64)
    return np.asarray(np.linalg.norm(coords[:, 1] - coords[:, 0], axis=-1), dtype=np.float64)


def facet_normals(coords: FloatArray) -> FloatArray:
    """Return the unit normals of triangles (right-hand rule) or segments (left of ``v0 → v1``)."""
    if coords.shape[-1] == 3:
        normal = np.cross(coords[:, 1] - coords[:, 0], coords[:, 2] - coords[:, 0])
    else:
        tangent = coords[:, 1] - coords[:, 0]
        normal = np.stack([-tangent[:, 1], tangent[:, 0]], axis=-1)
    length = np.linalg.norm(normal, axis=-1, keepdims=True)
    return np.asarray(normal / length, dtype=np.float64)


@dataclass(frozen=True, slots=True, eq=False)
class RevolvedSurface:
    """A 2D axisymmetric surface revolved into a virtual 3D surface (ADR 0022, answer 6).

    Attributes
    ----------
    mesh : SurfaceMesh
        The 3D surface; its patches are those of the 2D mesh (a segment's patch becomes
        the ring of revolution of the segment's patch).
    sector : ndarray of int, shape (n_facets,)
        Azimuthal sector of each 3D facet, ``0 .. sectors - 1``.
    sectors : int
        Number of azimuthal sectors.
    """

    mesh: SurfaceMesh
    sector: IntArray
    sectors: int


def revolve(mesh: SurfaceMesh, sectors: int) -> RevolvedSurface:
    """Revolve an axisymmetric ``(r, z)`` surface about the z axis into triangles.

    Each segment becomes ``sectors`` quadrilaterals between the azimuths
    ``2π k / sectors``, each split into two triangles (one where an end lies on the axis).
    The 3D normal is the 2D normal turned with the azimuth.

    Parameters
    ----------
    mesh : SurfaceMesh
        2D mesh with coordinates ``(r, z)`` in metres, ``r >= 0``.
    sectors : int
        Number of azimuthal sectors (at least 3).

    Returns
    -------
    RevolvedSurface

    Raises
    ------
    ValueError
        If the mesh is not 2D, a radius is negative, a segment lies on the axis or
        ``sectors < 3``.
    """
    if mesh.dim != 2:
        raise ValueError("only a 2D (r, z) mesh can be revolved")
    if sectors < 3:
        raise ValueError("sectors must be at least 3")
    coords = mesh.facet_coordinates
    scale = float(np.ptp(mesh.vertices, axis=0).max())
    if coords[..., 0].min() < -1e-12 * scale:
        raise ValueError("a radius is negative: axisymmetric coordinates are (r, z), r >= 0")
    r = np.maximum(coords[..., 0], 0.0)
    if np.any(r.max(axis=1) <= 1e-12 * scale):
        raise ValueError("a segment lies on the axis (r = 0): it has no area")
    normal2 = mesh.facet_normals
    phi = 2.0 * np.pi * np.arange(sectors + 1) / sectors
    cos, sin = np.cos(phi), np.sin(phi)
    cos[-1], sin[-1] = 1.0, 0.0  # close the ring exactly

    def ring(end: int, k: int) -> FloatArray:
        return np.stack(
            [r[:, end] * cos[k], r[:, end] * sin[k], coords[:, end, 1]], axis=-1
        ).astype(np.float64)

    tris: list[FloatArray] = []
    patch: list[IntArray] = []
    sector: list[IntArray] = []
    for k in range(sectors):
        a0, b0, a1, b1 = ring(0, k), ring(1, k), ring(0, k + 1), ring(1, k + 1)
        mid = 0.5 * (phi[k] + phi[k + 1])
        expected = np.stack(
            [normal2[:, 0] * np.cos(mid), normal2[:, 0] * np.sin(mid), normal2[:, 1]], axis=-1
        )
        for tri in (np.stack([a0, b0, b1], axis=1), np.stack([a0, b1, a1], axis=1)):
            keep = facet_sizes(tri) > 1e-14 * scale**2
            tri = tri[keep]
            normal3 = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            flip = np.einsum("nd,nd->n", normal3, expected[keep]) < 0.0
            tri[flip] = tri[flip][:, [0, 2, 1]]
            tris.append(tri)
            patch.append(mesh.patches[keep])
            sector.append(np.full(int(keep.sum()), k, dtype=np.int64))
    all_tris = np.concatenate(tris)
    n = all_tris.shape[0]
    revolved = SurfaceMesh(
        all_tris.reshape(-1, 3),
        np.arange(3 * n, dtype=np.int64).reshape(n, 3),
        np.concatenate(patch),
    )
    return RevolvedSurface(revolved, np.concatenate(sector), sectors)

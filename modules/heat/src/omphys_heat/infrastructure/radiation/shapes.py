"""Simple radiating surfaces for verification: rectangles, disks, boxes, spheres, polylines.

Every builder returns a :class:`~omphys_heat.infrastructure.radiation.surfaces.SurfaceMesh`
with one patch per facet unless stated; :func:`merge` joins surfaces, one patch per
surface (a lumped enclosure) or keeping their patches. Lengths in metres.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike

from omphys_heat.infrastructure.radiation.surfaces import FloatArray, SurfaceMesh


def rectangle(origin: ArrayLike, u: ArrayLike, v: ArrayLike, nu: int, nv: int) -> SurfaceMesh:
    """Parallelogram ``origin + s u + t v`` (``0 <= s, t <= 1``), ``nu x nv`` cells of 2 triangles.

    The radiating side is ``u x v``.
    """
    o, a, b = (np.asarray(x, dtype=np.float64) for x in (origin, u, v))
    s, t = np.meshgrid(np.linspace(0, 1, nu + 1), np.linspace(0, 1, nv + 1), indexing="ij")
    vertices = o + s.reshape(-1, 1) * a + t.reshape(-1, 1) * b
    idx = np.arange((nu + 1) * (nv + 1)).reshape(nu + 1, nv + 1)
    p0, p1, p2, p3 = idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]
    quads = np.stack([p0, p1, p2, p3], axis=-1).reshape(-1, 4)
    tris = np.concatenate([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]])
    return SurfaceMesh(vertices, tris, np.arange(tris.shape[0]))


def disk(
    centre: ArrayLike, radius: float, sides: int, rings: int, facing_up: bool = True
) -> SurfaceMesh:
    """Regular polygon with ``sides`` sides in the plane ``z = centre[2]``, in ``rings`` rings.

    The radiating side is ``+z`` when ``facing_up``, ``-z`` otherwise. The polygon's area
    is ``(sides / 2π) sin(2π / sides)`` times the circle's.
    """
    c = np.asarray(centre, dtype=np.float64)
    phi = 2 * np.pi * np.arange(sides) / sides
    vertices = [c]
    for k in range(1, rings + 1):
        r = radius * k / rings
        vertices += list(c + np.stack([r * np.cos(phi), r * np.sin(phi), 0 * phi], axis=-1))
    tris = []
    for k in range(rings):
        inner = [0] * sides if k == 0 else [1 + (k - 1) * sides + i for i in range(sides)]
        outer = [1 + k * sides + i for i in range(sides)]
        for i in range(sides):
            i1 = (i + 1) % sides
            tris.append([inner[i], outer[i], outer[i1]])
            if k > 0:
                tris.append([inner[i], outer[i1], inner[i1]])
    cells = np.array(tris)
    if not facing_up:
        cells = cells[:, [0, 2, 1]]
    return SurfaceMesh(np.array(vertices), cells, np.arange(cells.shape[0]))


def box(lengths: ArrayLike, cells: int, inward: bool = True) -> SurfaceMesh:
    """Build the faces of the box ``[0, a] x [0, b] x [0, c]``, one patch per face.

    ``cells x cells`` cells of two triangles per face.

    Patches: 0 ``x = 0``, 1 ``x = a``, 2 ``y = 0``, 3 ``y = b``, 4 ``z = 0``, 5 ``z = c``.
    Radiating side inwards (an enclosure) or outwards.
    """
    a, b, c = (float(x) for x in np.asarray(lengths, dtype=np.float64))
    o = np.zeros(3)
    ex, ey, ez = np.array([a, 0, 0]), np.array([0, b, 0]), np.array([0, 0, c])
    faces = [
        rectangle(o, ey, ez, cells, cells),  # x = 0, normal +x
        rectangle(o + ex, ez, ey, cells, cells),  # x = a, normal -x
        rectangle(o, ez, ex, cells, cells),  # y = 0, normal +y
        rectangle(o + ey, ex, ez, cells, cells),  # y = b, normal -y
        rectangle(o, ex, ey, cells, cells),  # z = 0, normal +z
        rectangle(o + ez, ey, ex, cells, cells),  # z = c, normal -z
    ]
    mesh = merge(*faces)
    if inward:
        return mesh
    return SurfaceMesh(mesh.vertices, mesh.facets[:, [0, 2, 1]], mesh.patches)


def sphere(radius: float, subdivisions: int, inward: bool = False) -> SurfaceMesh:
    """Icosphere: an icosahedron subdivided ``subdivisions`` times, projected on the sphere.

    Centred at the origin; one patch per facet; radiating side outwards unless ``inward``.
    """
    t = (1 + 5**0.5) / 2
    verts = [
        [-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0],
        [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t],
        [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1],
    ]  # fmt: skip
    faces = [
        [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
        [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
        [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
        [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1],
    ]  # fmt: skip
    points: list[FloatArray] = [np.array(p, dtype=np.float64) for p in verts]
    for _ in range(subdivisions):
        cache: dict[tuple[int, int], int] = {}

        def middle(i: int, j: int, cache: dict[tuple[int, int], int] = cache) -> int:
            key = (min(i, j), max(i, j))
            if key not in cache:
                cache[key] = len(points)
                points.append((points[i] + points[j]) / 2)
            return cache[key]

        refined = []
        for a, b, c in faces:
            ab, bc, ca = middle(a, b), middle(b, c), middle(c, a)
            refined += [[a, ab, ca], [b, bc, ab], [c, ca, bc], [ab, bc, ca]]
        faces = refined
    xyz = np.array(points)
    xyz = radius * xyz / np.linalg.norm(xyz, axis=1, keepdims=True)
    cells = np.array(faces)
    if inward:
        cells = cells[:, [0, 2, 1]]
    return SurfaceMesh(xyz, cells, np.arange(cells.shape[0]))


def polyline(points: ArrayLike, divisions: int, closed: bool = False) -> SurfaceMesh:
    """2D polyline through ``points``, each side cut into ``divisions`` segments.

    One patch per side (not per segment). Radiating side to the left of the direction
    of travel.
    """
    p = np.asarray(points, dtype=np.float64)
    if closed:
        p = np.concatenate([p, p[:1]])
    s = np.linspace(0, 1, divisions + 1)[:-1]
    vertices = [p[k] + si * (p[k + 1] - p[k]) for k in range(len(p) - 1) for si in s]
    vertices.append(p[-1])
    n = len(vertices) - 1
    cells = np.stack([np.arange(n), np.arange(1, n + 1)], axis=-1)
    if closed:
        vertices.pop()
        cells[-1, 1] = 0
    return SurfaceMesh(np.array(vertices), cells, np.arange(n) // divisions)


def merge(*meshes: SurfaceMesh, lumped: bool = True) -> SurfaceMesh:
    """Join surfaces: one patch per surface (``lumped``) or keeping each one's patches."""
    vertices, facets, patches = [], [], []
    v_off = p_off = 0
    for k, m in enumerate(meshes):
        vertices.append(m.vertices)
        facets.append(m.facets + v_off)
        patches.append(np.full(m.n_facets, k) if lumped else m.patches + p_off)
        v_off += m.vertices.shape[0]
        p_off += m.n_patches
    return SurfaceMesh(np.concatenate(vertices), np.concatenate(facets), np.concatenate(patches))

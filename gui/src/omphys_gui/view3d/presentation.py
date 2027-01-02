"""The presentation look of the pictures and videos that are saved (no Qt).

A solid stands over a dark floor, in a pool of light, with its shadow under it, and its colours
get a gentle shade. The shade is what costs: a colour that is darkened is no longer the one of
the bar. So it only darkens, by :data:`DARKEST` at most, and has no highlight, which would be
white; and the colour bar shows each colour both in the light and in the shade. Read against the
colours in the light alone, a value moves by at most :data:`SHIFT` of the range
(``gui/tests/test_presentation.py`` measures it). What is flat, a 2D geometry or a slice, has no
shape to show and gets no light: its colours are exactly those of the bar.

Where a displacement is nearly zero, the body is drawn as metal, and so is that end of the bar.
What the metal reflects is never brighter than the bar shows it (:data:`GLINT`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import cache
from typing import Any

from omphys_gui.model.results import ResultField
from omphys_gui.view3d.paint import DARK, Paint

GROUND = Paint("#041f1d", "#eef2ee", DARK.names)
"""The colours of the look: a deep green, and an ink that is nearly white."""

EDGE = "#9fd6cc"
"""The edges of the body."""

DARKEST = 0.78
"""What the shade leaves of a colour where no light falls."""

SHIFT = 0.09
"""How far, in parts of the range, the shade moves a value read on the colour bar, at most."""

LIGHTS = ((0.0, 0.24, 0.97, 0.8), (0.9, 0.44, 0.08, 0.4), (-0.51, 0.86, -0.09, 0.4))
"""Where each light comes from (right, up and towards the eye) and how strong it is."""

WARM = ("#241056", "#57106e", "#8f2469", "#c73e4c", "#ee6a24", "#fba40a", "#f9d648", "#fdffb4")
"""The colours of a temperature, from the least to the largest."""

COOL = ("#1c4a68", "#14708a", "#129a8a", "#62c17a", "#d9e05c", "#ffc43d", "#ff8a2a")
"""The colours of any other field."""

MOVED = ("#2a8f96", "#1fa08f", "#6fc870", "#dfe058", "#ffc13a", "#ff7d26")
"""The colours of a displacement, over the metal."""

METAL = (0.80, 0.84, 0.84)
"""The colour of the metal."""

METAL_SEEN = (0.66, 0.70, 0.70)
"""What it looks like on the whole, under these lights: the end of the bar."""

METAL_UNDER = 0.24
"""The part of the range from which there is no metal left."""

SMOOTH_UNDER = 30.0
"""Faces that meet at less than this angle, in degrees, are the same rounded surface."""

VIEW_ANGLE = 24.0
"""Of the camera, in degrees: a long lens, that hardly bends a body."""

FILLED = 0.9
"""The part of the free room that the body takes."""

HEAD = 0.07
"""The part of the height, at the top, that is left to the text."""

USUAL = 45.0, math.degrees(math.atan(math.sqrt(0.5)))
"""The usual point of view: how far around and how high, in degrees."""

WORTH = 1.2
"""How much larger the body must get for the picture to leave the usual point of view."""

STANDING = 0.9
"""How near an axis is to what is up in the picture (1 is the same) for a body to stand on it."""

GLOW = (13, 51, 47)
"""The light on the floor, in its middle, added to the ground (red, green and blue of 255)."""

FLOOR_PIXELS = 1024
FLOOR_SIZE = 1.3
"""Half the side of the floor, in diagonals of the body."""

SHADOW = 0.85
"""How dark the shadow is."""

GLINT = 0.5
"""The brightest light that the metal reflects. With more, a flat face that reflects the boxes of
light is white, a colour that the bar does not have: with this it stays between the two edges of
the end of the bar, :data:`METAL_SEEN` and its shade."""

FLOOR_ACTOR = "omphys-floor"
METAL_ACTOR = "omphys-metal"
OVER_ACTOR = "omphys-over-metal"
FINE_CELLS = 200_000
"""Up to how many cells the curved ones are drawn finer."""

_CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))


# ---------------------------------------------------------------------- colours
def tells_displacement(field: ResultField, component: int | None) -> bool:
    """Return whether zero is where a field has nothing to tell: how much a body moves."""
    return field.vector and component is None and (field.modes or field.warps)


@cache
def colours(field_unit: str, *, moved: bool) -> Any:
    """Return the 256 colours of a field (red, green, blue and how much hides the metal).

    Parameters
    ----------
    field_unit : str
        Its SI unit: a temperature has colours of its own.
    moved : bool
        Whether metal shows where it is nearly zero (:func:`tells_displacement`).
    """
    import numpy as np
    from matplotlib.colors import LinearSegmentedColormap

    stops = MOVED if moved else WARM if field_unit == "K" else COOL
    places = np.linspace(0.0, 1.0, 256)
    table = LinearSegmentedColormap.from_list("omphys", stops)(places)
    if moved:
        table[:, 3] = np.clip((places - 0.02) / (METAL_UNDER - 0.02), 0.0, 1.0) ** 0.8
    return table


def seen_colours(table: Any) -> Any:
    """Return the colours in the light as they are seen, over the metal: those of the bar."""
    import numpy as np

    cover = table[:, 3:]
    return table[:, :3] * cover + np.array(METAL_SEEN) * (1.0 - cover)


def lookup(table: Any, limits: tuple[float, float]) -> Any:
    """Return the VTK table of these colours between two values."""
    import vtk  # type: ignore[import-untyped]

    made = vtk.vtkLookupTable()
    made.SetNumberOfTableValues(len(table))
    made.SetTableRange(*limits)
    for place, colour in enumerate(table):
        made.SetTableValue(place, *map(float, colour))
    return made


@cache
def full_light() -> float:
    """Return the most light that a face can get from :data:`LIGHTS`."""
    import numpy as np

    lights = np.array([one[:3] for one in LIGHTS])
    lights /= np.linalg.norm(lights, axis=1)[:, None]
    faces = _around(4000)
    faces = faces[faces[:, 2] > 0.0]  # those the eye sees
    shares = np.array([one[3] for one in LIGHTS])
    return float((np.clip(faces @ lights.T, 0.0, None) @ shares).max())


def _around(count: int) -> Any:
    """Return directions spread evenly over a sphere."""
    import numpy as np

    turns = np.arange(count) + 0.5
    high = 1.0 - 2.0 * turns / count
    around = math.pi * (1.0 + math.sqrt(5.0)) * turns
    flat = np.sqrt(1.0 - high**2)
    return np.column_stack((flat * np.cos(around), flat * np.sin(around), high))


# ---------------------------------------------------------------------- the body
class Skin:
    """The surface of a mesh in triangles, each with corners of its own.

    So a field that jumps from cell to cell keeps its jumps, while the light runs smoothly over
    a rounded surface.

    Parameters
    ----------
    mesh : pyvista.DataSet
        The body, not deformed.
    colour, movement : str
        Its arrays: the scalars it is coloured by, and the displacement if it has one.
    before : Skin, optional
        The one of the picture before: of the same body, it saves finding the shape again.
    """

    def __init__(self, mesh: Any, colour: str, movement: str, before: Skin | None = None) -> None:
        import numpy as np
        import pyvista as pv
        from vtkmodules.vtkFiltersGeometry import vtkDataSetSurfaceFilter

        bare = mesh.copy(deep=False)
        for data in (bare.point_data, bare.cell_data):
            for name in [n for n in data if n not in (colour, movement)]:
                del data[name]
        outer = vtkDataSetSurfaceFilter()
        outer.SetNonlinearSubdivisionLevel(2 if mesh.n_cells <= FINE_CELLS else 1)
        outer.SetInputData(bare)
        outer.Update()
        surface: Any = pv.wrap(outer.GetOutput()).triangulate()
        self.surface: Any = None
        """Its triangles, where they are now; ``None`` for a line in space, that has none."""
        if surface.GetNumberOfPolys() == 0:
            return
        corners = surface.regular_faces.ravel()
        self._places: Any
        self._still = np.asarray(surface.points, dtype=float)[corners]
        self._movement = None
        if movement in surface.point_data:
            self._movement = np.asarray(surface.point_data[movement], dtype=float)[corners]
        self._shaded: tuple[Any, Any] | None = None  # the corners, and which way they face
        if (
            before is not None
            and before.surface is not None
            and np.array_equal(before._still, self._still)
        ):
            self._places, self._shaded = before._places, before._shaded
        else:
            fine = 1e-7 * (surface.length or 1.0)
            rounded = np.round((self._still - self._still.min(axis=0)) / fine).astype(np.int64)
            _, places = np.unique(rounded, axis=0, return_inverse=True)
            self._places = places.reshape(-1)
        made = pv.PolyData(self._still.copy(), faces=_faces(np.arange(len(corners))))
        if colour in surface.point_data:
            made.point_data[colour] = np.asarray(surface.point_data[colour])[corners]
        else:
            made.point_data[colour] = np.repeat(np.asarray(surface.cell_data[colour]), 3)
        self.surface = made
        self.move(0.0)

    def points(self, scale: float) -> Any:
        """Return the corners moved by ``scale`` times the displacement."""
        if self._movement is None or not scale:
            return self._still
        return self._still + scale * self._movement

    def move(self, scale: float) -> None:
        """Deform it by ``scale`` times the displacement."""
        import numpy as np
        import pyvista as pv

        points = self.points(scale)
        if self._shaded is None or not np.array_equal(self._shaded[0], points):
            joined = np.zeros((self._places.max() + 1, 3))
            joined[self._places] = points
            smooth: Any = pv.PolyData(joined, faces=_faces(self._places)).compute_normals(
                cell_normals=False,
                split_vertices=True,
                feature_angle=SMOOTH_UNDER,
                consistent_normals=False,
            )
            normals = np.asarray(smooth.point_data["Normals"])[smooth.regular_faces.ravel()]
            self._shaded = points, normals
        self.surface.points = points
        self.surface.point_data["Normals"] = self._shaded[1]
        self.surface.GetPointData().SetActiveNormals("Normals")


def _faces(corners: Any) -> Any:
    import numpy as np

    return np.column_stack((np.full(len(corners) // 3, 3), corners.reshape(-1, 3))).ravel()


# ---------------------------------------------------------------------- the point of view
@dataclass(frozen=True, slots=True)
class Eye:
    """A point of view.

    Parameters
    ----------
    towards : numpy.ndarray
        The direction from the body to the camera.
    up : numpy.ndarray
        What is up in the picture, at right angles to ``towards``.
    """

    towards: Any
    up: Any

    @classmethod
    def at(cls, around: float, high: float, *, y_up: bool = False) -> Eye:
        """Return the point of view ``around`` z from x and ``high`` over the floor, degrees.

        With ``y_up`` the floor is under y, and it goes around that from z.
        """
        import numpy as np

        a, h = math.radians(around), math.radians(high)
        x, y, z = np.roll(np.eye(3), 1, axis=0) if y_up else np.eye(3)
        out = math.cos(a) * x + math.sin(a) * y
        return cls(math.cos(h) * out + math.sin(h) * z, math.cos(h) * z - math.sin(h) * out)

    @classmethod
    def of(cls, camera: Any) -> Eye:
        """Return the point of view of a camera."""
        import numpy as np

        towards = np.asarray(camera.position, float) - np.asarray(camera.focal_point, float)
        towards /= np.linalg.norm(towards)
        up = np.asarray(camera.up, dtype=float)
        up = up - (up @ towards) * towards
        return cls(towards, up / np.linalg.norm(up))

    @property
    def right(self) -> Any:
        """The direction to the right in the picture."""
        import numpy as np

        return np.cross(self.up, self.towards)

    def seen(self, points: Any) -> tuple[Any, Any, Any]:
        """Return the places of points to the right, up and towards the eye."""
        return points @ self.right, points @ self.up, points @ self.towards

    def direction(self, right: float, up: float, towards: float) -> Any:
        """Return a direction given as it is seen."""
        return right * self.right + up * self.up + towards * self.towards


def upright(eye: Eye, axis: int = 2) -> Any:
    """Return what is up for a body: the direction at right angles to its floor.

    That of ``axis``, however high the camera is: from over 45 degrees another one is nearer to
    what is up in the picture. Another axis only for a body that is seen standing on it.
    """
    import numpy as np

    if eye.up[axis] * eye.towards[axis] <= 0.0:  # not seen from over that floor
        other = int(np.abs(eye.up).argmax())
        if abs(eye.up[other]) > STANDING:
            axis = other
    found = np.zeros(3)
    found[axis] = math.copysign(1.0, eye.up[axis])
    return found


def distance(eye: Eye, points: Any, room: tuple[float, float]) -> tuple[float, float, float]:
    """Return how far a camera must be for points to fill a picture, and what it looks at.

    Parameters
    ----------
    eye : Eye
        Where it looks from.
    points : numpy.ndarray
        What must be in the picture.
    room : tuple of float
        Half the width and half the height that they may take, in half heights of the picture.

    Returns
    -------
    tuple of float
        How far along :attr:`Eye.towards`, from the origin; and the place looked at, to the
        right and up.
    """
    right, up, near = eye.seen(points)
    slope = math.tan(math.radians(VIEW_ANGLE) / 2.0)
    far, looks = -math.inf, []
    for place, half in ((right, room[0] * slope), (up, room[1] * slope)):
        one, other = float((near + place / half).max()), float((near - place / half).max())
        far = max(far, (one + other) / 2.0)
        looks.append((one - other) / 2.0 * half)
    far = max(far, float(near.max()) + 1e-6)
    for axis, place in enumerate((right, up)):  # in the middle, where there is room left
        for _ in range(8):
            seen = (place - looks[axis]) / (far - near)
            looks[axis] += float(seen.max() + seen.min()) / 2.0 * float((far - near).mean())
    return far, looks[0], looks[1]


def extremes(points: Any) -> Any:
    """Return the few points of a body that say how much room it takes."""
    import numpy as np

    return points[np.unique([int((points @ way).argmax()) for way in _around(400)])]


def best_eye(points: Any, room: tuple[float, float], *, y_up: bool = False) -> Eye:
    """Return where to look from, so that a body fills a picture of this shape.

    The usual point of view, unless another one that shows the same three sides makes the body
    larger by :data:`WORTH`.
    """
    few = extremes(points)

    def size(eye: Eye) -> float:
        right, up, _ = eye.seen(few)
        return min(
            room[0] / max(float(right.max() - right.min()), 1e-300),
            room[1] / max(float(up.max() - up.min()), 1e-300),
        )

    usual = Eye.at(*USUAL, y_up=y_up)
    ways = ((a, h) for a in range(15, 76, 5) for h in range(20, 61, 5))
    best = max((Eye.at(a, h, y_up=y_up) for a, h in ways), key=size)
    return best if size(best) > WORTH * size(usual) else usual


# ---------------------------------------------------------------------- the light of a studio
def surroundings() -> Any:
    """Return the picture that the metal reflects: two boxes of light, a rim and a faint sky.

    All around, in linear light: longitudes across, from -180 to 180 degrees, and latitudes
    down, from 90 to -90.
    """
    import numpy as np

    rows, columns = np.mgrid[0:256, 0:512]
    high, around = 90.0 - 180.0 * (rows + 0.5) / 256, 360.0 * (columns + 0.5) / 512 - 180.0
    picture = (0.10 + 0.16 * np.clip((high + 20.0) / 110.0, 0.0, 1.0))[..., None]
    picture = picture * np.array([0.85, 1.0, 0.98])
    for at, up, wide, tall, strength, colour in (
        (-60, 48, 34, 16, 4.2, (1.0, 0.97, 0.92)),
        (70, 30, 14, 34, 1.8, (0.85, 0.97, 1.0)),
        (165, 25, 40, 9, 2.6, (0.9, 1.0, 0.97)),
    ):
        aside = np.abs((around - at + 180.0) % 360.0 - 180.0)
        box = 1.0 / (1.0 + np.exp((aside - wide) / 2.5))
        box = box / (1.0 + np.exp((np.abs(high - up) - tall) / 2.5))
        picture = picture + (strength * box)[..., None] * np.array(colour)
    return picture.astype(np.float32)


def _surroundings_texture(most: float) -> Any:
    import numpy as np
    import pyvista as pv

    picture = np.minimum(surroundings(), most)
    grid = pv.ImageData(dimensions=(picture.shape[1], picture.shape[0], 1))
    grid.point_data["light"] = picture[::-1].reshape(-1, 3)
    grid.set_active_scalars("light")
    texture: Any = pv.Texture(  # type: ignore[no-untyped-call]
        grid
    )
    texture.SetColorModeToDirectScalars()
    texture.MipmapOn()
    texture.InterpolateOn()
    return texture


class Studio:
    """The body, the lights, the floor and the camera of the look, in a plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw; it must have no lights of its own that matter: they are taken away.
    """

    def __init__(self, plotter: Any) -> None:
        self.plotter = plotter
        self.skin: Skin | None = None
        self.ready = False
        """Whether the camera, the lights and the floor are in their places."""
        self.swings = False
        """Whether the body goes as far to the other side: a mode shape."""
        self.glass = False
        """Whether only what is inside the body is drawn: its shadow is then a faint one."""
        self.turned = False
        """Whether it is a section turned about its axis: y is then up."""
        self.margin = 1.0
        """The part of the usual room that the body takes, less than 1 to leave some around it."""
        self.head = HEAD
        """The part of the height, at the top, that is left free."""
        self.arc = 0.0
        """How far the camera goes around the body, in degrees, half of it to each side."""
        self._start: tuple[Any, Any, Any, Any, Any] | None = None
        self.reach: Any = None
        """Other points that must be in the picture: where the body goes later."""
        self._floor: tuple[Any, Any, Any, float] | None = None
        self._thrown: tuple[Any, bool] | None = None
        """The body whose shadow is on the floor."""
        self._parts: list[Any] = []

    @property
    def axis(self) -> int:
        """The axis at right angles to the floor: z, or y for a section turned about it."""
        return 1 if self.turned else 2

    def draw(self, table: Any, limits: tuple[float, float], colour: str, name: str) -> None:
        """Draw the body in the colours of its field, over metal where they let it show."""
        import numpy as np

        assert self.skin is not None
        values = np.asarray(self.skin.surface[colour]).reshape(-1, 3).max(axis=1)
        low, high = limits
        hidden = float(np.argmax(table[:, 3] >= 1.0)) / (len(table) - 1)
        bare = values < low + hidden * (high - low)
        self._parts = []
        if not bare.all():
            whole = np.array(table)
            whole[:, 3] = 1.0  # else VTK takes all of it for glass
            self._values(self._part(~bare), whole, limits, colour, name)
        if bare.any():
            metal = self.plotter.add_mesh(
                self._part(bare),
                color=METAL,
                pbr=True,
                metallic=1.0,
                roughness=0.24,
                name=METAL_ACTOR,
                reset_camera=False,
                show_scalar_bar=False,
            )
            metal.mapper.ScalarVisibilityOff()
            over = self._values(self._part(bare), table, limits, colour, OVER_ACTOR)
            over.ForceTranslucentOn()
            over.mapper.SetResolveCoincidentTopologyToPolygonOffset()
            over.mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-1.0, -1.0)

    def _part(self, chosen: Any) -> Any:
        """Return some of the triangles of the skin; they move with it."""
        import numpy as np
        import pyvista as pv

        assert self.skin is not None
        corners = np.arange(3 * len(chosen)).reshape(-1, 3)[chosen]
        part = pv.PolyData(self.skin.surface.points, faces=_faces(corners.ravel()))
        for array in self.skin.surface.point_data:
            part.point_data[array] = self.skin.surface.point_data[array]
        part.GetPointData().SetActiveNormals("Normals")
        self._parts.append(part)
        return part

    def _values(
        self, part: Any, table: Any, limits: tuple[float, float], colour: str, name: str
    ) -> Any:
        actor = self.plotter.add_mesh(
            part, scalars=colour, name=name, reset_camera=False, show_scalar_bar=False
        )
        actor.mapper.SetLookupTable(lookup(table, limits))
        actor.mapper.UseLookupTableScalarRangeOn()
        actor.mapper.InterpolateScalarsBeforeMappingOn()
        light(actor)
        return actor

    def place(self, points: Any, room: tuple[float, float], *, choose: bool) -> None:
        """Bring the camera to where a body fills the room.

        Parameters
        ----------
        points : numpy.ndarray
            The body, wherever it goes.
        room : tuple of float
            As in :func:`distance`.
        choose : bool
            Whether to choose where to look from, or keep that of the camera.
        """
        camera = self.plotter.camera
        eye = best_eye(points, room, y_up=self.turned) if choose else Eye.of(camera)
        points = self._seen_around(points, eye)
        far, right, up = distance(eye, points, room)
        deep = float(eye.seen(points)[2].mean())
        camera.view_angle = VIEW_ANGLE
        camera.position = tuple(eye.direction(right, up, far))
        camera.focal_point = tuple(eye.direction(right, up, deep))
        camera.up = tuple(eye.up)

    def _seen_around(self, points: Any, eye: Eye) -> Any:
        """Return the points as the camera sees them from all along its arc.

        A camera that goes one way around a body sees it turn the other way.
        """
        import numpy as np

        if not self.arc:
            return points
        axis, middle = upright(eye, self.axis), _middle(points)
        few = extremes(points)
        count = 2 * math.ceil(self.arc / 6.0) + 1
        ways = np.linspace(-self.arc / 2.0, self.arc / 2.0, count)
        return np.vstack([_turned(few - middle, axis, way) + middle for way in ways])

    def settle(self, points: Any) -> None:
        """Take the point of view of the camera as the middle of its arc around a body."""
        import numpy as np

        camera = self.plotter.camera
        self._start = (
            np.asarray(camera.position, dtype=float),
            np.asarray(camera.focal_point, dtype=float),
            np.asarray(camera.up, dtype=float),
            upright(Eye.of(camera), self.axis),
            _middle(points),
        )

    def go(self, angle: float) -> None:
        """Bring the camera so many degrees around the body; the light and the floor stay."""
        assert self._start is not None
        position, focal, up, axis, middle = self._start
        camera = self.plotter.camera
        camera.position = tuple(_turned(position - middle, axis, angle) + middle)
        camera.focal_point = tuple(_turned(focal - middle, axis, angle) + middle)
        camera.up = tuple(_turned(up, axis, angle))

    def light(self) -> None:
        """Put the lights where the camera, now in its place, wants them."""
        import pyvista as pv

        self.plotter.remove_all_lights()
        eye = Eye.of(self.plotter.camera)
        for right, up, towards, strength in LIGHTS:
            self.plotter.add_light(
                pv.Light(
                    position=tuple(eye.direction(right, up, towards)),
                    focal_point=(0.0, 0.0, 0.0),
                    intensity=strength,
                    light_type="scene light",
                    positional=False,
                )
            )
        if self.plotter.renderer.actors.get(METAL_ACTOR) is not None:
            renderer = self.plotter.renderer
            self.plotter.set_environment_texture(_surroundings_texture(GLINT))
            renderer.UseSphericalHarmonicsOff()
            renderer.SetEnvironmentUp(*eye.direction(0.0, 1.0, 0.0))
            renderer.SetEnvironmentRight(*eye.direction(1.0, 0.0, 0.0))

    def lay_floor(self, points: Any) -> None:
        """Lay a floor under a body, if the camera looks down on it.

        Parameters
        ----------
        points : numpy.ndarray
            The body, wherever it goes.
        """
        import numpy as np
        import pyvista as pv

        self._floor = None
        eye = Eye.of(self.plotter.camera)
        up = upright(eye, self.axis)
        if self.skin is None or self.skin.surface is None or eye.towards @ up < 0.15:
            return  # nothing to throw a shadow, or seen from the side or from below
        low, high = points.min(axis=0), points.max(axis=0)
        middle, size = (low + high) / 2.0, float(np.linalg.norm(high - low))
        across = np.roll(up, 1)
        along = np.cross(up, across)
        half = FLOOR_SIZE * size
        centre = middle + (float((points @ up).min()) - 0.01 * size - middle @ up) * up
        corners = np.array([centre + half * (a * across + b * along) for a, b in _CORNERS])
        plane = pv.PolyData(corners, faces=[4, 0, 1, 2, 3])
        plane.active_texture_coordinates = np.array(_CORNERS) / 2.0 + 0.5
        self._floor = centre, across, along, half
        self.plotter.add_mesh(
            plane,
            texture=self._painted(),
            lighting=False,
            name=FLOOR_ACTOR,
            reset_camera=False,
            pickable=False,
        )

    def moved(self) -> None:
        """Bring the shadow to where the body is now."""
        import numpy as np

        if self._floor is None or self.skin is None or self.skin.surface is None:
            return
        if self._thrown is not None:
            points, glass = self._thrown
            if glass == self.glass and np.array_equal(points, self.skin.surface.points):
                return  # its shadow stays too
        if self.plotter.renderer.actors.get(FLOOR_ACTOR) is not None:
            self.plotter.renderer.actors[FLOOR_ACTOR].SetTexture(self._painted())

    def swing(self, scale: float) -> None:
        """Deform the body, and its shadow, by ``scale`` times the displacement."""
        if self.skin is None or self.skin.surface is None:
            return
        self.skin.move(scale)
        for part in self._parts:
            part.points = self.skin.surface.points
            part.point_data["Normals"] = self.skin.surface.point_data["Normals"]
            part.GetPointData().SetActiveNormals("Normals")
        self.moved()

    def _painted(self) -> Any:
        """Return the picture on the floor: the light that fades out, and the shadow in it."""
        import numpy as np
        import pyvista as pv
        from PIL import Image, ImageDraw, ImageFilter

        assert self._floor is not None and self.skin is not None
        self._thrown = np.array(self.skin.surface.points), self.glass
        centre, across, along, half = self._floor
        size = FLOOR_PIXELS
        corners = np.asarray(self.skin.surface.points, dtype=float) - centre
        places = np.column_stack((corners @ across, -(corners @ along))) / half
        places = (size * (places / 2.0 + 0.5)).reshape(-1, 6)
        image = Image.new("L", (size, size), 0)
        draw = ImageDraw.Draw(image)
        for corner in places.tolist():
            draw.polygon(corner, fill=255)
        near = np.asarray(image.filter(ImageFilter.GaussianBlur(0.012 * size)), dtype=float)
        wide = np.asarray(image.filter(ImageFilter.GaussianBlur(0.04 * size)), dtype=float)
        dark = (0.3 if self.glass else 1.0) * SHADOW * (0.55 * near + 0.45 * wide) / 255.0
        ticks = (np.arange(size) + 0.5) / size * 2.0 - 1.0
        light = np.clip(1.0 - np.hypot(ticks[:, None], ticks[None]), 0.0, 1.0)
        light = light * light * (3.0 - 2.0 * light)
        paper = np.array([int(GROUND.paper[i : i + 2], 16) for i in (1, 3, 5)], dtype=float)
        painted = paper + light[..., None] * np.array(GLOW, dtype=float)
        painted *= 1.0 - (dark * np.minimum(1.0, 2.2 * light))[..., None]
        # The same grain in every picture: without it the light would fade out in steps.
        grain = np.random.default_rng(1).random((size, size, 1)) * np.minimum(
            1.0, 400.0 * light[..., None]
        )
        texture: Any = pv.Texture(  # type: ignore[no-untyped-call]
            np.floor(painted + grain).astype(np.uint8)
        )
        texture.InterpolateOn()
        return texture


def _middle(points: Any) -> Any:
    return (points.min(axis=0) + points.max(axis=0)) / 2.0


def _turned(places: Any, axis: Any, angle: float) -> Any:
    """Return places turned about an axis through the origin, by degrees."""
    import numpy as np

    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    along = np.multiply.outer(places @ axis, axis)
    return c * places + s * np.cross(axis, places) + (1.0 - c) * along


def light(actor: Any) -> None:
    """Shade what an actor draws: from the whole of its colours to :data:`DARKEST` of them."""
    look = actor.GetProperty()
    look.LightingOn()
    look.SetInterpolationToPhong()
    look.SetAmbient(DARKEST)
    look.SetDiffuse((1.0 - DARKEST) / full_light())
    look.SetSpecular(0.0)

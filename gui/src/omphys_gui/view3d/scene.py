"""Draw a geometry preview with PyVista and pick its cells (no Qt).

:func:`grid` turns a :class:`~omphys_gui.model.geometry.Preview` into a VTK unstructured grid
with the cell data ``region``, ``boundary``, ``interface``, ``entity`` and ``dimension``;
:class:`Scene` shows it in a plotter (an off-screen ``pyvista.Plotter`` or the GUI's
``pyvistaqt.QtInteractor``) coloured by region, boundary or interface, highlights cells and
finds the cell under a point of the window (``vtkCellPicker``). A shape that no region uses is
an actor of its own, translucent, so what is behind it still shows. Hidden cells are not
drawn nor picked, and hide nothing.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from omphys_gui.model.geometry import NO_TAG, Preview, Seen
from omphys_gui.view3d.paint import LIGHT, Paint
from omphys_gui.view3d.results import VIEW_ANGLE, outline

COLOR_BY = ("regions", "materials", "boundaries", "interfaces")
"""What the cells can be coloured by; :meth:`Scene.show_materials` gives the materials."""

UNNAMED_COLOR = "gray"
HIGHLIGHT_COLOR = "magenta"
HIGHLIGHT_OPACITY = 0.45
"""Of the colour laid on what is chosen in 3D, so that the shape and its own colour still show."""
AMBIENT = 0.55
"""The light on a face turned away, so that its colour is still told; the rest shows the shape."""
EDGE_OPACITY = 0.3
"""Of the lines of the mesh, so that the colour of a region shows also through a fine one."""
MESH_EDGE_OPACITY = 0.6
"""Of the same lines where the cells of a run are what is shown (ADR 0075)."""
UNUSED_COLOR = "orange"
UNUSED_OPACITY = 0.35
ROOM = 0.8
"""Of the height of the window, what a flat geometry takes: the rest is for the symbols."""
MESH_ACTOR = "omphys-preview"
UNUSED_ACTOR = "omphys-unused-shapes"
CELLS_ACTOR = "omphys-cells"
OUTLINE_ACTOR = "omphys-preview-outline"
HIGHLIGHT_ACTOR = "omphys-highlight"
HIGHLIGHT_LINE_ACTOR = "omphys-highlight-line"
HINT_ACTOR = "omphys-hint"
FAINT_ACTOR = "omphys-see-through"
FAINT_LINES_ACTOR = "omphys-see-through-lines"
FAINT_OPACITY = 0.18
"""Of a see-through region: what is inside is seen, and its own shape still is."""
NAMES_ACTOR = "omphys-material-labels"  # PyVista puts the end itself
NAME_PX = 15
"""The height of the letters of the material written on a region."""
NAMES_APART = 0.3
"""Of the size of a region, how far from each other its names are written at least."""
CATCH_PX = 10
"""A click this near a side of a flat geometry takes the side: a line is hard to hit."""

_VTK_CELL = {1: 1, 2: 3, 3: 5}  # points of a cell -> VTK_VERTEX, VTK_LINE, VTK_TRIANGLE


def grid(preview: Preview) -> Any:
    """Return the preview as a ``pyvista.UnstructuredGrid`` with its tags as cell data."""
    import numpy as np
    import pyvista as pv

    connectivity: list[int] = []
    for cell in preview.cells:
        connectivity.extend((len(cell), *cell))
    types = np.array([_VTK_CELL[len(cell)] for cell in preview.cells], dtype=np.uint8)
    mesh = pv.UnstructuredGrid(
        np.array(connectivity, dtype=np.int64), types, np.array(preview.points, dtype=float)
    )
    for name, column in (
        ("region", preview.region),
        ("boundary", preview.boundary),
        ("interface", preview.interface),
        ("entity", preview.entity),
        ("dimension", preview.cell_dimension),
    ):
        mesh.cell_data[name] = np.array(column, dtype=np.int32)
    return mesh


def material_order(materials: Mapping[str, str]) -> dict[str, int]:
    """Return the place of each material among the colours."""
    return {name: place for place, name in enumerate(dict.fromkeys(materials.values()))}


def colours(
    preview: Preview,
    by: str,
    materials: Mapping[str, str] | None = None,
    region: Sequence[int] = (),
) -> Any:
    """Return one value per cell for colouring: the name's index, NaN for a cell without one.

    ``region`` is the tag of the region each cell is drawn as, where it is not its own
    (:class:`~omphys_gui.model.geometry.Seen`).
    """
    import numpy as np

    if by == "materials":
        places = material_order(materials or {})
        of = {
            preview.region_tags[region]: float(places[name])
            for region, name in (materials or {}).items()
            if region in preview.region_tags
        }
        return np.array([of.get(tag, np.nan) for tag in region or preview.region])
    order = {tag: i for i, tag in enumerate(sorted(preview.tags(by).values()))}
    column = region if region and by == "regions" else preview.column(by)
    return np.array([float(order[t]) if t != NO_TAG and t in order else np.nan for t in column])


def name_spots(
    preview: Preview, region: str, hidden: Collection[int] = (), drawn: Sequence[int] = ()
) -> list[int]:
    """Return cells of a region where its name can be written.

    In a solid the one nearest to its middle as seen from each end of the axes, so that some are
    in sight from every side; one alone in the others, where nothing is behind anything.
    ``drawn`` is the region that each cell is drawn as, where it is not its own.
    """
    import numpy as np

    tag, own = preview.region_tags.get(region), min(preview.dimension, 2)
    cells = [
        cell
        for cell, of in enumerate(drawn or preview.region)
        if of == tag and preview.cell_dimension[cell] == own and cell not in hidden
    ]
    if not cells:
        return []
    corners = np.array(preview.points, dtype=float)[[preview.cells[cell] for cell in cells]]
    middles = corners.mean(axis=1)
    centre = (middles.min(axis=0) + middles.max(axis=0)) / 2
    away = middles - centre
    if preview.dimension < 3:
        return [cells[int(np.linalg.norm(away, axis=1).argmin())]]
    low, high = preview.bounds(preview.cells_named("regions", region))
    apart = NAMES_APART * float(np.linalg.norm(np.subtract(high, low)))
    found: list[int] = []
    for axis in (2, 0, 1):
        aside = np.linalg.norm(np.delete(away, axis, axis=1), axis=1)
        for way in (1, -1):
            spot = int((way * away[:, axis] - aside).argmax())
            if all(np.linalg.norm(middles[spot] - middles[other]) > apart for other in found):
                found.append(spot)
    return [cells[spot] for spot in found]


class Scene:
    """A preview drawn in a PyVista plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw: ``pyvista.Plotter(off_screen=True)`` or a ``QtInteractor``.
    paint : Paint, optional
        The colours; those of a light background when omitted.
    mesh_lines : bool, optional
        Whether to draw the lines of the cells of a 3D body.
    side_width : float, optional
        Width, in pixels, of the sides of a flat geometry.
    """

    def __init__(
        self,
        plotter: Any,
        paint: Paint = LIGHT,
        *,
        mesh_lines: bool = True,
        side_width: float = 4,
    ) -> None:
        self.plotter = plotter
        self.paint = paint
        self.mesh_lines = mesh_lines
        self.side_width = side_width
        plotter.set_background(paint.paper)
        self.preview: Preview | None = None
        self.mesh: Any = None
        self.color_by = "regions"
        self.materials: Mapping[str, str] = {}
        """What each region is made of, by the name to show; one without a material is not in."""
        self.highlighted: tuple[int, ...] = ()
        self._actor: Any = None
        self._faint: Any = None  # the actor of what is see-through
        self._unused: Any = None  # the actor of the shapes in no region
        self._cells: tuple[int, ...] = ()  # the preview's cell of each cell of _actor
        self._unused_cells: tuple[int, ...] = ()
        self._take(Seen((), (), (), ()))
        self.hinted: tuple[int, ...] = ()
        self._sides: Any = None  # of the cells drawn: their places, and the ends of each

    def show(
        self, preview: Preview, color_by: str | None = None, seen: Seen | None = None
    ) -> None:
        """Draw a preview (replacing the one shown), coloured by ``color_by``."""
        before = self.mesh.bounds if self.preview is not None else None
        flat = self.preview is not None and self.preview.dimension < 3
        self.preview = preview
        self._take(seen or Seen((), (), (), ()))
        self.mesh = grid(preview)
        if color_by is not None:
            self.color_by = color_by
        self._draw()
        bounds = self.mesh.bounds
        size = max(b - a for a, b in zip(bounds[::2], bounds[1::2], strict=True))
        if before is None or any(
            abs(a - b) > 1e-3 * size for a, b in zip(before, bounds, strict=True)
        ):  # else the zoom stays: something changed inside the body
            if preview.dimension == 3 and (before is None or flat):
                self.plotter.view_isometric()
            self._see_all()
        self.highlight(())

    def frame(self) -> None:
        """See all of the geometry, in 3D from where it is seen now."""
        if self.preview is not None:
            self._see_all()
            self.plotter.render()

    def _see_all(self) -> None:
        assert self.preview is not None
        self.plotter.camera.SetViewAngle(VIEW_ANGLE)
        if self.preview.dimension < 3:
            self.plotter.view_xy()
        self.plotter.reset_camera()
        if self.preview.dimension < 3:  # in 3D it leaves room by itself
            self.plotter.camera.zoom(ROOM)

    def repaint(self, paint: Paint) -> None:
        """Draw with other colours."""
        if paint == self.paint:
            return
        self.paint = paint
        self.plotter.set_background(paint.paper)
        if self.preview is not None:
            self._draw()
            self.highlight(self.highlighted)

    def recolor(self, color_by: str) -> None:
        """Colour the cells by one of :data:`COLOR_BY`."""
        self.color_by = color_by
        if self.preview is not None:
            self._draw()
            self.highlight(self.highlighted)

    def show_materials(self, materials: Mapping[str, str]) -> None:
        """Take what each region is made of, and draw it where that is what the colours say."""
        if dict(materials) == self.materials:
            return
        self.materials = dict(materials)
        if self.color_by == "materials":
            self.recolor(self.color_by)

    def hide(self, cells: Sequence[int]) -> None:
        """Leave these cells out of the drawing, and draw again those left out before."""
        self.show_seen(Seen(tuple(cells), (), (), ()))

    def show_seen(self, seen: Seen) -> None:
        """Draw only what is seen, some of it see-through."""
        self._take(seen)
        if self.preview is not None:
            self._draw()
            self.highlight(self.highlighted)

    def _take(self, seen: Seen) -> None:
        self._seen = seen
        self._hidden = frozenset(seen.hidden)

    def _draw(self) -> None:
        assert self.preview is not None
        seen = self._seen
        values = colours(self.preview, self.color_by, self.materials, seen.region)
        values %= len(self.paint.names)
        mesh = self.mesh.copy(deep=False)
        mesh.cell_data["colour"] = values
        unused = set(self.preview.cells_unused())
        self._unused_cells = tuple(sorted(unused - self._hidden))
        apart = unused | self._hidden | set(seen.faint)
        self._cells = tuple(i for i in range(len(self.preview.cells)) if i not in apart)
        self._actor = self._unused = self._sides = self._faint = None
        self.hinted = ()
        self.plotter.remove_actor(HINT_ACTOR, render=False)
        self.plotter.remove_actor(MESH_ACTOR, render=False)
        self.plotter.remove_actor(UNUSED_ACTOR, render=False)
        self.plotter.remove_actor(OUTLINE_ACTOR, render=False)
        self.plotter.remove_actor(CELLS_ACTOR, render=False)
        self.plotter.remove_actor(NAMES_ACTOR, render=False)
        self.plotter.remove_actor(FAINT_ACTOR, render=False)
        self.plotter.remove_actor(FAINT_LINES_ACTOR, render=False)
        if self._cells:  # PyVista takes no empty mesh
            self._actor = self._draw_named(mesh, whole=not apart)
            if self.preview.dimension == 3:
                self._draw_outline(mesh)
            elif self.preview.is_mesh and self.mesh_lines:
                self._draw_cells(mesh)
            if self.color_by == "materials":
                self._write_materials()
        if seen.faint:
            self._draw_faint(mesh)
        if self._unused_cells:
            self._unused = self.plotter.add_mesh(
                mesh.extract_cells(list(self._unused_cells)),
                color=UNUSED_COLOR,
                opacity=UNUSED_OPACITY,
                show_edges=self.preview.dimension == 3,
                edge_color=UNUSED_COLOR,
                line_width=4,
                name=UNUSED_ACTOR,
                reset_camera=False,
            )
        self.mesh = mesh

    def _write_materials(self) -> None:
        """Write on each region what it is made of: the colour alone would not say it to all."""
        import numpy as np

        assert self.preview is not None
        points = np.array(self.preview.points, dtype=float)
        places, names = [], []
        out = {*self._hidden, *self._seen.faint, *self._seen.inner}
        for region, name in self.materials.items():
            for cell in name_spots(self.preview, region, out, self._seen.region):
                places.append(points[list(self.preview.cells[cell])].mean(axis=0))
                names.append(name)
        if not places:
            return
        self.plotter.add_point_labels(
            np.array(places),
            names,
            font_size=NAME_PX,
            text_color=self.paint.ink,
            shape="rounded_rect",
            shape_color=self.paint.paper,
            shape_opacity=0.85,
            show_points=False,
            tolerance=0.01,  # the place is on the face itself, which must not hide it
            always_visible=self.preview.dimension < 3,  # else a name behind the body shows too
            pickable=False,
            name=NAMES_ACTOR.removesuffix("-labels"),
            reset_camera=False,
            render=False,
        )

    def _draw_named(self, mesh: Any, *, whole: bool) -> Any:
        """Draw the cells of the regions and their faces."""
        assert self.preview is not None
        return self.plotter.add_mesh(
            mesh if whole else mesh.extract_cells(list(self._cells)),
            scalars="colour",
            cmap=list(self.paint.names),
            clim=(-0.5, len(self.paint.names) - 0.5),  # the colour of a name is that of its place
            nan_color=UNNAMED_COLOR,
            lighting=self.preview.dimension == 3,  # flat shapes have the colours as they are
            ambient=AMBIENT,
            diffuse=1 - AMBIENT,
            show_scalar_bar=False,
            show_edges=self.mesh_lines and self.preview.dimension == 3,
            edge_color=self.paint.ink,
            edge_opacity=MESH_EDGE_OPACITY if self.preview.is_mesh else EDGE_OPACITY,
            line_width=1 if self.preview.dimension == 3 else self.side_width,
            point_size=10,
            render_points_as_spheres=True,
            name=MESH_ACTOR,
            reset_camera=False,
        )

    def _draw_faint(self, mesh: Any) -> None:
        """Draw what is see-through: its colour, pale, and its edges. A click goes through it."""
        part = mesh.extract_cells(list(self._seen.faint))
        self._faint = self.plotter.add_mesh(
            part,
            scalars="colour",
            cmap=list(self.paint.names),
            clim=(-0.5, len(self.paint.names) - 0.5),
            nan_color=UNNAMED_COLOR,
            opacity=FAINT_OPACITY,
            ambient=1.0,
            diffuse=0.0,
            show_scalar_bar=False,
            pickable=False,
            name=FAINT_ACTOR,
            reset_camera=False,
        )
        edges = outline(part)
        if edges.n_points:
            self.plotter.add_mesh(
                edges,
                color=self.paint.ink,
                opacity=0.5,
                line_width=1,
                pickable=False,
                name=FAINT_LINES_ACTOR,
                reset_camera=False,
            )

    def _draw_outline(self, mesh: Any) -> None:
        """Draw the edges of the shapes, which the faint lines of the mesh leave to be seen."""
        edges = outline(mesh.extract_cells(list(self._cells)))
        if edges.n_points:
            self.plotter.add_mesh(
                edges,
                color=self.paint.ink,
                line_width=2,
                pickable=False,
                name=OUTLINE_ACTOR,
                reset_camera=False,
            )

    def _draw_cells(self, mesh: Any) -> None:
        """Draw the cells of a plane shape by their edges, and those of an interval by its nodes.

        The edges of a surface without light, ``show_edges``, are not seen.
        """
        assert self.preview is not None
        points = self.preview.dimension == 1
        shapes = mesh.extract_cells(list(self._cells))
        self.plotter.add_mesh(
            shapes.extract_points(range(shapes.n_points), include_cells=False)
            if points
            else shapes.extract_all_edges(),
            color=self.paint.ink,
            opacity=1.0 if points else MESH_EDGE_OPACITY,
            line_width=1,
            point_size=7,
            render_points_as_spheres=points,
            pickable=False,
            name=CELLS_ACTOR,
            reset_camera=False,
        )

    def show_mesh_lines(self, on: bool) -> None:
        """Draw the lines of the cells, or only the shapes."""
        if on == self.mesh_lines:
            return
        self.mesh_lines = on
        if self.preview is not None:
            self._draw()
            self.highlight(self.highlighted)

    def highlight(self, cells: Sequence[int]) -> None:
        """Colour some cells (a picked face, the cells of a name); none to clear.

        In 3D a colour that lets the shape through and a wide line round it, not the lines of
        its mesh: those are not what was chosen.
        """
        self.highlighted = tuple(cells)
        self.plotter.remove_actor(HIGHLIGHT_ACTOR, render=False)
        self.plotter.remove_actor(HIGHLIGHT_LINE_ACTOR, render=False)
        if self.mesh is not None and self.preview is not None and self.highlighted:
            solid = self.preview.dimension == 3
            actor = self.plotter.add_mesh(
                self.mesh.extract_cells(list(self.highlighted)),
                color=HIGHLIGHT_COLOR,
                opacity=HIGHLIGHT_OPACITY if solid else 1.0,
                ambient=1.0,
                diffuse=0.0,
                line_width=5,
                point_size=14,
                pickable=False,
                name=HIGHLIGHT_ACTOR,
                reset_camera=False,
            )
            if solid:
                mapper = actor.GetMapper()  # it lies in the face it colours
                mapper.SetResolveCoincidentTopologyToPolygonOffset()
                mapper.SetRelativeCoincidentTopologyPolygonOffsetParameters(-1, -2)
                self._draw_line_round(self.highlighted)
        self.plotter.render()

    def _draw_line_round(self, cells: Sequence[int]) -> None:
        """Draw the wide line round what is chosen, over the other lines there."""
        actor = self.plotter.add_mesh(
            self.contour(cells),
            color=HIGHLIGHT_COLOR,
            line_width=5,
            pickable=False,
            name=HIGHLIGHT_LINE_ACTOR,
            reset_camera=False,
        )
        mapper = actor.GetMapper()
        mapper.SetResolveCoincidentTopologyToPolygonOffset()
        mapper.SetRelativeCoincidentTopologyLineOffsetParameters(-1, -16)

    def hint(self, cells: Sequence[int]) -> None:
        """Show with a wide pale line what a click would take; none to clear."""
        cells = tuple(cells)
        if cells == self.hinted or self.mesh is None:
            return
        self.hinted = cells
        self.plotter.remove_actor(HINT_ACTOR, render=False)
        if cells:
            self.plotter.add_mesh(
                self.mesh.extract_cells(list(cells)),
                color=HIGHLIGHT_COLOR,
                opacity=0.45,
                line_width=2.5 * self.side_width,
                point_size=20,
                pickable=False,
                name=HINT_ACTOR,
                reset_camera=False,
            )
        self.plotter.render()

    def contour(self, cells: Sequence[int]) -> Any:
        """Return the lines that draw some cells: the edges of a body, or all of a round one."""
        assert self.preview is not None
        part = self.mesh.extract_cells(list(cells))
        flat = self.preview.dimension < 3
        lines = part.extract_all_edges() if flat else outline(part)
        if not flat and not lines.n_cells:
            lines = part.extract_all_edges()
        return lines

    def side_near(self, x: float, y: float, reach: float = CATCH_PX) -> int | None:
        """Return the cell of the side nearest to a point of the window, within ``reach`` pixels.

        Only a flat geometry has one: in 3D a face is not hard to hit, and may be hidden.
        """
        import numpy as np

        preview = self.preview
        if preview is None or preview.dimension > 2 or self._actor is None:
            return None
        if self._sides is None:
            cells = [i for i in self._cells if preview.cell_dimension[i] == preview.dimension - 1]
            ends = [(preview.cells[i][0], preview.cells[i][-1]) for i in cells]
            self._sides = (cells, np.array(ends, dtype=int).reshape(-1, 2))
        cells, ends = self._sides
        if not cells:
            return None
        screen = self._on_screen()
        if screen is None:
            return None
        start, along = screen[ends[:, 0]], screen[ends[:, 1]] - screen[ends[:, 0]]
        length = np.maximum((along**2).sum(axis=1), 1e-12)
        there = np.clip((((x, y) - start) * along).sum(axis=1) / length, 0, 1)
        away = np.hypot(*(start + there[:, None] * along - (x, y)).T)
        nearest = int(away.argmin())
        return cells[nearest] if away[nearest] <= reach else None

    def pick_at(self, x: float, y: float) -> int | None:
        """Return the preview cell under a point of the window (VTK display coordinates)."""
        if self._actor is None and self._unused is None:
            return None
        import vtk  # type: ignore[import-untyped]

        picker = vtk.vtkCellPicker()
        picker.SetTolerance(0.005)
        picker.PickFromListOn()
        if self._actor is not None:
            picker.AddPickList(self._actor)
        if self._unused is not None:
            picker.AddPickList(self._unused)
        if not picker.Pick(x, y, 0, self.plotter.renderer):
            return None
        cell = int(picker.GetCellId())
        spare = self._unused is not None and picker.GetActor() is self._unused
        cells = self._unused_cells if spare else self._cells
        return cells[cell] if 0 <= cell < len(cells) else None

    def facets_in(self, x0: float, y0: float, x1: float, y1: float) -> tuple[int, ...]:
        """Return the faces (2D: edges) seen wholly inside a rectangle of the window.

        A face counts when all its points are in the rectangle and some of it is not hidden
        behind another, as a click picks only what is seen. The corners are display
        coordinates; the answer is the entities, sorted. Shapes that no region uses, and hidden
        or see-through cells, are left out and hide nothing.
        """
        preview = self.preview
        if preview is None or self._actor is None:
            return ()
        screen = self._on_screen()
        if screen is None:  # nothing on the screen, and VTK cannot select there
            return ()
        x, y = screen.T
        inside = (x >= min(x0, x1)) & (x <= max(x0, x1)) & (y >= min(y0, y1)) & (y <= max(y0, y1))
        facets: dict[int, list[int]] = {}
        drawn = set(self._cells)
        for i, dimension in enumerate(preview.cell_dimension):
            if dimension == preview.dimension - 1 and i in drawn:
                facets.setdefault(preview.entity[i], []).append(i)
        whole = {
            entity: cells
            for entity, cells in facets.items()
            if all(inside[p] for i in cells for p in preview.cells[i])
        }
        if preview.dimension == 3 and whole:
            seen = self._cells_seen(x0, y0, x1, y1)
            whole = {entity: cells for entity, cells in whole.items() if seen & set(cells)}
        return tuple(sorted(whole))

    def _on_screen(self) -> Any:
        """Return where the points of the preview show in the window; ``None`` without pixels."""
        import numpy as np

        assert self.preview is not None
        renderer = self.plotter.renderer
        width, height = renderer.GetSize()
        if width < 1 or height < 1:
            return None
        matrix = renderer.GetActiveCamera().GetCompositeProjectionTransformMatrix(
            renderer.GetTiledAspectRatio(), -1, 1
        )
        projection = np.array([[matrix.GetElement(i, j) for j in range(4)] for i in range(4)])
        points = np.array(self.preview.points, float)
        clip = np.column_stack([points, np.ones(len(points))]) @ projection.T
        left, bottom = renderer.GetOrigin()
        x = left + (clip[:, 0] / clip[:, 3] + 1) / 2 * width
        y = bottom + (clip[:, 1] / clip[:, 3] + 1) / 2 * height
        return np.column_stack([x, y])

    def _cells_seen(self, x0: float, y0: float, x1: float, y1: float) -> set[int]:
        """Return the cells with a pixel in a rectangle of the window."""
        import vtk

        renderer = self.plotter.renderer
        width, height = self.plotter.render_window.GetSize()
        selector = vtk.vtkHardwareSelector()
        selector.SetRenderer(renderer)
        selector.SetFieldAssociation(vtk.vtkDataObject.FIELD_ASSOCIATION_CELLS)
        selector.SetArea(
            max(int(min(x0, x1)), 0),
            max(int(min(y0, y1)), 0),
            min(int(max(x0, x1)), width - 1),
            min(int(max(y0, y1)), height - 1),
        )
        pale = [actor for actor in (self._unused, self._faint) if actor is not None]
        for actor in pale:
            actor.VisibilityOff()  # else it hides what is behind it
        try:
            selection = selector.Select()
        finally:
            for actor in pale:
                actor.VisibilityOn()
        cells: set[int] = set()
        for i in range(selection.GetNumberOfNodes()):
            node = selection.GetNode(i)
            if node.GetProperties().Get(vtk.vtkSelectionNode.PROP()) is self._actor:
                ids = node.GetSelectionList()
                found = (int(ids.GetValue(j)) for j in range(ids.GetNumberOfTuples()))
                cells.update(self._cells[i] for i in found)
        return cells

    def display_point(self, point: Sequence[float]) -> tuple[float, float]:
        """Return where a point of the model shows in the window (display coordinates)."""
        renderer = self.plotter.renderer
        renderer.SetWorldPoint(float(point[0]), float(point[1]), float(point[2]), 1.0)
        renderer.WorldToDisplay()
        x, y, _ = renderer.GetDisplayPoint()
        return float(x), float(y)

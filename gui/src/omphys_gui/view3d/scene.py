"""Draw a geometry preview with PyVista and pick its cells (no Qt).

:func:`grid` turns a :class:`~omphys_gui.model.geometry.Preview` into a VTK unstructured grid
with the cell data ``region``, ``boundary``, ``interface``, ``entity`` and ``dimension``;
:class:`Scene` shows it in a plotter (an off-screen ``pyvista.Plotter`` or the GUI's
``pyvistaqt.QtInteractor``) coloured by region, boundary or interface, highlights cells and
finds the cell under a point of the window (``vtkCellPicker``).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from omphys_gui.model.geometry import NO_TAG, Preview

COLOR_BY = ("regions", "boundaries", "interfaces")
"""What the cells can be coloured by."""

UNNAMED_COLOR = "lightgray"
HIGHLIGHT_COLOR = "magenta"
MESH_ACTOR = "omphys-preview"
HIGHLIGHT_ACTOR = "omphys-highlight"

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


def colours(preview: Preview, by: str) -> Any:
    """Return one value per cell for colouring: the name's index, NaN for a cell without one."""
    import numpy as np

    order = {tag: i for i, tag in enumerate(sorted(preview.tags(by).values()))}
    return np.array(
        [float(order[t]) if t != NO_TAG and t in order else np.nan for t in preview.column(by)]
    )


class Scene:
    """A preview drawn in a PyVista plotter.

    Parameters
    ----------
    plotter : pyvista.BasePlotter
        Where to draw: ``pyvista.Plotter(off_screen=True)`` or a ``QtInteractor``.
    """

    def __init__(self, plotter: Any) -> None:
        self.plotter = plotter
        self.preview: Preview | None = None
        self.mesh: Any = None
        self.color_by = "regions"
        self.highlighted: tuple[int, ...] = ()
        self._actor: Any = None

    def show(self, preview: Preview, color_by: str | None = None) -> None:
        """Draw a preview (replacing the one shown), coloured by ``color_by``."""
        first = self.preview is None
        self.preview = preview
        self.mesh = grid(preview)
        if color_by is not None:
            self.color_by = color_by
        self._draw()
        if preview.dimension < 3:
            self.plotter.view_xy()
        elif first:
            self.plotter.view_isometric()
        self.plotter.reset_camera()
        self.highlight(())

    def recolor(self, color_by: str) -> None:
        """Colour the cells by ``regions``, ``boundaries`` or ``interfaces``."""
        self.color_by = color_by
        if self.preview is not None:
            self._draw()
            self.highlight(self.highlighted)

    def _draw(self) -> None:
        assert self.preview is not None
        values = colours(self.preview, self.color_by)
        mesh = self.mesh.copy(deep=False)
        mesh.cell_data["colour"] = values
        named = len(self.preview.tags(self.color_by))
        self._actor = self.plotter.add_mesh(
            mesh,
            scalars="colour",
            cmap="tab10" if named <= 10 else "tab20",
            clim=(0, max(named - 1, 1)),
            nan_color=UNNAMED_COLOR,
            show_scalar_bar=False,
            show_edges=self.preview.dimension == 3,
            edge_color="dimgray",
            line_width=4,
            point_size=10,
            render_points_as_spheres=True,
            name=MESH_ACTOR,
            reset_camera=False,
        )
        self.mesh = mesh

    def highlight(self, cells: Sequence[int]) -> None:
        """Outline some cells (a picked face, the cells of a name); none to clear."""
        self.highlighted = tuple(cells)
        self.plotter.remove_actor(HIGHLIGHT_ACTOR, render=False)
        if self.mesh is not None and self.highlighted:
            part = self.mesh.extract_cells(list(self.highlighted))
            self.plotter.add_mesh(
                part,
                color=HIGHLIGHT_COLOR,
                style="wireframe" if self.preview and self.preview.dimension == 3 else "surface",
                line_width=5,
                point_size=14,
                pickable=False,
                name=HIGHLIGHT_ACTOR,
                reset_camera=False,
            )
        self.plotter.render()

    def pick_at(self, x: float, y: float) -> int | None:
        """Return the preview cell under a point of the window (VTK display coordinates)."""
        if self._actor is None:
            return None
        import vtk  # type: ignore[import-untyped]

        picker = vtk.vtkCellPicker()
        picker.SetTolerance(0.005)
        picker.PickFromListOn()
        picker.AddPickList(self._actor)
        if not picker.Pick(x, y, 0, self.plotter.renderer):
            return None
        cell = int(picker.GetCellId())
        return cell if cell >= 0 else None

    def display_point(self, point: Sequence[float]) -> tuple[float, float]:
        """Return where a point of the model shows in the window (display coordinates)."""
        renderer = self.plotter.renderer
        renderer.SetWorldPoint(float(point[0]), float(point[1]), float(point[2]), 1.0)
        renderer.WorldToDisplay()
        x, y, _ = renderer.GetDisplayPoint()
        return float(x), float(y)

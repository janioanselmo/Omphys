"""``PreviewWriter`` adapter: a geometry preview as a VTK unstructured grid (``.vtu``).

The file is VTK XML in ASCII, written without VTK, readable by ParaView and
PyVista (``pyvista.read``). Cell data: ``dimension`` (of the geometry entity
the cell lies on), ``entity`` (its tag, the CAD face to pick), ``region``,
``boundary`` and ``interface`` (the solver's physical tags; 0 for none).
Field data maps the tags to names: ``region_names`` with ``region_tags``, and
the same for ``boundary`` and ``interface``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from xml.sax.saxutils import quoteattr

from omphys.application.ports.preview import GeometryPreview

VTK_CELL_TYPES = {1: 1, 2: 3, 3: 5}
"""VTK cell type of a cell of 1, 2 or 3 points: vertex, line, triangle."""


def _join(values: Iterable[object]) -> str:
    return " ".join(str(v) for v in values)


def _array(
    kind: str, name: str, values: Iterable[object], components: int = 1, tuples: int | None = None
) -> str:
    extra = f' NumberOfComponents="{components}"' if components > 1 else ""
    if tuples is not None:  # field data arrays must give their length
        extra += f' NumberOfTuples="{tuples}"'
    return (
        f'<DataArray type="{kind}" Name={quoteattr(name)}{extra} format="ascii">'
        f"{_join(values)}</DataArray>"
    )


def _strings(name: str, values: list[str]) -> str:
    """Return a VTK string array in ASCII: the bytes of each string, each string ended by a 0."""
    codes = [byte for value in values for byte in (*value.encode("utf-8"), 0)]
    return (
        f'<DataArray type="String" Name={quoteattr(name)} NumberOfTuples="{len(values)}" '
        f'format="ascii">{_join(codes)}</DataArray>'
    )


def _names(kind: str, tags: Mapping[str, int]) -> list[str]:
    if not tags:
        return []
    return [
        _strings(f"{kind}_names", list(tags)),
        _array("Int32", f"{kind}_tags", tags.values(), tuples=len(tags)),
    ]


def preview_vtu(preview: GeometryPreview) -> str:
    """Return the VTK XML text of a geometry preview."""
    offsets = []
    end = 0
    for cell in preview.cells:
        end += len(cell)
        offsets.append(end)
    cell_data = [
        _array("Int32", "dimension", preview.cell_dimension),
        _array("Int32", "entity", preview.entity),
        _array("Int32", "region", preview.region),
        _array("Int32", "boundary", preview.boundary),
        _array("Int32", "interface", preview.interface),
    ]
    field_data = [
        *_names("region", preview.region_tags),
        *_names("boundary", preview.boundary_tags),
        *_names("interface", preview.interface_tags),
    ]
    lines = [
        '<?xml version="1.0"?>',
        '<VTKFile type="UnstructuredGrid" version="1.0" byte_order="LittleEndian" '
        'header_type="UInt64">',
        "<UnstructuredGrid>",
        "<FieldData>",
        *field_data,
        "</FieldData>",
        f'<Piece NumberOfPoints="{len(preview.points)}" NumberOfCells="{len(preview.cells)}">',
        "<Points>",
        _array("Float64", "Points", (repr(x) for p in preview.points for x in p), 3),
        "</Points>",
        "<Cells>",
        _array("Int64", "connectivity", (i for c in preview.cells for i in c)),
        _array("Int64", "offsets", offsets),
        _array("UInt8", "types", (VTK_CELL_TYPES[len(c)] for c in preview.cells)),
        "</Cells>",
        '<CellData Scalars="region">',
        *cell_data,
        "</CellData>",
        "</Piece>",
        "</UnstructuredGrid>",
        "</VTKFile>",
    ]
    return "\n".join(lines) + "\n"


class VtuPreviewWriter:
    """Write a geometry preview as a ``.vtu`` file (VTK XML, ASCII)."""

    def write(self, preview: GeometryPreview, path: Path) -> None:
        """Write ``preview`` to ``path``, creating its folder.

        Raises
        ------
        OSError
            If the file cannot be written.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(preview_vtu(preview), encoding="utf-8")

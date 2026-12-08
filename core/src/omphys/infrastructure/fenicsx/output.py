"""Write solved fields: XDMF for every viewer and, for high-order fields, VTX without loss.

XDMF holds only fields of the mesh's geometry degree (P1 on a linear mesh): a
field of another degree is interpolated into that space before it is written,
so the file keeps its values at the mesh nodes and loses the higher-order part
between them. A Lagrange field of a higher degree than the geometry (P2 on a
linear mesh) is also written to a VTX file (ADIOS2, ``<stem>.bp``, a folder)
at its own degree, at the same instants. If this dolfinx has no ADIOS2, the
VTX file is skipped and :attr:`FieldOutput.note` says so.

dolfinx is imported lazily.
"""

from __future__ import annotations

from pathlib import Path
from types import TracebackType
from typing import Any, Self

LAGRANGE_FAMILIES = frozenset({"P", "Q", "DQ"})
"""basix family names of (continuous or discontinuous) Lagrange elements, which VTX writes."""

VTX_SKIPPED = (
    "dolfinx was built without ADIOS2: high-order fields were written only to XDMF, "
    "interpolated to the mesh nodes (no lossless .bp file)"
)
"""Note given when a field needs a VTX file and ADIOS2 is not available."""


def writes_lossless(family: str, degree: int, geometry_degree: int) -> bool:
    """Whether a field also goes to a VTX file at its own degree.

    Parameters
    ----------
    family : str
        basix family name of the field's element (``"P"`` for Lagrange).
    degree : int
        Polynomial degree of the field's element.
    geometry_degree : int
        Degree of the mesh geometry (1 on a linear mesh).

    Returns
    -------
    bool
        ``True`` for a Lagrange field of a higher degree than the geometry,
        which XDMF can hold only interpolated to the mesh nodes.
    """
    return family in LAGRANGE_FAMILIES and degree > geometry_degree


def output_files(directory: Path, stem: str, lossless: bool) -> tuple[Path, ...]:
    """Files written for one field: the XDMF file, its HDF5 data and, if lossless, the VTX folder.

    Parameters
    ----------
    directory : Path
        Results folder.
    stem : str
        File name without suffix, such as ``main_heat``.
    lossless : bool
        Whether a VTX file (``<stem>.bp``) is written too.
    """
    files = (directory / f"{stem}.xdmf", directory / f"{stem}.h5")
    return (*files, directory / f"{stem}.bp") if lossless else files


class FieldOutput:
    """Write one field (one physics in one step) at one or more instants.

    Use it as a context manager on every MPI process (the writers are
    collective): it opens the XDMF file and writes the mesh on entry, and
    closes the files on exit. Each :meth:`write` adds an instant to every
    file.

    Parameters
    ----------
    directory : Path
        Results folder; it must exist.
    stem : str
        File name without suffix.
    space : dolfinx.fem.FunctionSpace
        Space of the fields that will be written.
    name : str
        Name of the field in the files.
    """

    def __init__(self, directory: Path, stem: str, space: Any, name: str) -> None:
        import dolfinx

        mesh = space.mesh
        element = space.ufl_element()
        geometry_degree = mesh.geometry.cmaps[0].degree
        lossless = writes_lossless(
            element.family_name, element.embedded_superdegree, geometry_degree
        )
        self.note: str | None = None
        """Why the VTX file was skipped, or ``None``."""
        if lossless and not dolfinx.has_adios2:
            lossless = False
            self.note = VTX_SKIPPED
        self.files = output_files(directory, stem, lossless)
        """The files written, in the order XDMF, HDF5 and, if any, VTX."""
        self._space = space
        self._name = name
        self._nodal = _nodal_function(space, name, geometry_degree)
        self._lossless = lossless
        self._xdmf: Any = None
        self._vtx: Any = None
        self._vtx_field: Any = None

    def __enter__(self) -> Self:
        """Open the files and write the mesh."""
        from dolfinx import fem
        from dolfinx.io import XDMFFile

        mesh = self._space.mesh
        self._xdmf = XDMFFile(mesh.comm, str(self.files[0]), "w")
        self._xdmf.write_mesh(mesh)
        if self._lossless:
            from dolfinx.io import VTXWriter

            self._vtx_field = fem.Function(self._space, name=self._name)
            self._vtx = VTXWriter(mesh.comm, str(self.files[2]), [self._vtx_field])
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the files."""
        if self._vtx is not None:
            self._vtx.close()
        if self._xdmf is not None:
            self._xdmf.close()

    def write(self, field: Any, at: float = 0.0) -> None:
        """Write ``field`` (a function of the space given) at time ``at`` in s."""
        if self._vtx is not None:
            self._vtx_field.x.array[:] = field.x.array
            self._vtx.write(at)
        if self._nodal is not None:
            self._nodal.interpolate(field)
            field = self._nodal
        self._xdmf.write_function(field, at)


def _nodal_function(space: Any, name: str, geometry_degree: int) -> Any | None:
    """Return a function to write fields of ``space`` in XDMF, or ``None`` if not needed.

    XDMF needs a Lagrange field of the same degree as the mesh geometry. For
    any other space, return a function of that degree on the same mesh (and
    with the same value shape), into which the fields are interpolated.
    """
    from dolfinx import fem

    element = space.ufl_element()
    if element.embedded_superdegree == geometry_degree and not element.discontinuous:
        return None
    shape = tuple(element.reference_value_shape)
    target = fem.functionspace(
        space.mesh,
        ("Lagrange", geometry_degree, shape) if shape else ("Lagrange", geometry_degree),
    )
    return fem.Function(target, name=name)

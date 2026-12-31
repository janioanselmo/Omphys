"""Write solved fields: XDMF and/or VTK for every viewer and, for high-order fields, VTX.

The model's ``output.formats`` choose XDMF (``<stem>.xdmf`` + ``<stem>.h5``,
the default) and VTK (``<stem>.pvd``, see :func:`vtk_files`); with none
(``formats: []``) the writers open no file and :meth:`FieldOutput.write` only
counts the instant, so probes and region series still follow it. Both hold only
fields of the mesh's geometry degree (P1 on a linear mesh): a field of another
degree is interpolated into that space before it is written, so the files keep
its values at the mesh nodes and lose the higher-order part between them. A
Lagrange field of a higher degree than the geometry (P2 on a linear mesh) is
also written to a VTX file (ADIOS2, ``<stem>.bp``, a folder) at its own degree,
at the same instants, when XDMF is among the formats (the VTX file goes with
XDMF; VTK alone is meant for FreeCAD, which reads neither). If this dolfinx has
no ADIOS2, the VTX file is skipped and :attr:`FieldOutput.note` says so.

A discontinuous Lagrange field (a derived field such as a current density,
:mod:`omphys.infrastructure.fenicsx.derived`) keeps its jumps: XDMF holds it as
cell values (DG0 as it is, a higher degree at each cell's midpoint, and then
also in the VTX file at its own degree), VTK as a discontinuous field of the
geometry's degree (each cell its own nodal values, as point data, which FreeCAD
reads).

A field computed from several others where it is read (ADR 0079) is written with its own value at
each place a file holds: the node, or the cell's midpoint.

A field in H(curl) or H(div) (Nédélec or Raviart-Thomas elements: an electric field) has a
continuous tangential or normal component only, and its degrees of freedom are moments, not
values. None of the three formats takes such an element, and nodal values shared between
cells would smear its jump. It is copied into discontinuous Lagrange of its own degree
(:func:`broken_copy`) and written as any other discontinuous field. On straight cells the copy
is exact; on curved ones the field is not a polynomial, the copy interpolates it, and
:attr:`FieldOutput.note` says so.

dolfinx is imported lazily.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from omphys.domain.results import OutputFormat
from omphys.infrastructure.fenicsx.combination import Combination
from omphys.infrastructure.fenicsx.solved_field import SeenValues

DEFAULT_FORMATS = (OutputFormat.XDMF,)
"""Formats written when the model does not choose: XDMF alone."""

LAGRANGE_FAMILIES = frozenset({"P", "Q", "DQ"})
"""basix family names of (continuous or discontinuous) Lagrange elements, which VTX writes."""

VTX_SKIPPED = (
    "dolfinx was built without ADIOS2: high-order fields were written only to XDMF, "
    "interpolated to the mesh nodes (no lossless .bp file)"
)
"""Note given when a field needs a VTX file and ADIOS2 is not available."""


CURVED_COPY = (
    "{name}: on curved cells the files hold it interpolated in each cell (probes and integrals "
    "read the field itself)"
)
"""Note given when an H(curl) or H(div) field is written on curved cells."""


def writes_lossless(
    family: str, degree: int, geometry_degree: int, discontinuous: bool = False
) -> bool:
    """Whether a field also goes to a VTX file at its own degree.

    Parameters
    ----------
    family : str
        basix family name of the field's element (``"P"`` for Lagrange).
    degree : int
        Polynomial degree of the field's element.
    geometry_degree : int
        Degree of the mesh geometry (1 on a linear mesh).
    discontinuous : bool, optional
        Whether the element is discontinuous Lagrange. ``False`` by default.

    Returns
    -------
    bool
        ``True`` for a Lagrange field of a higher degree than the geometry,
        which XDMF can hold only interpolated to the mesh nodes, and for a
        discontinuous Lagrange field of degree 1 or more, which XDMF holds only
        as cell values.
    """
    if family not in LAGRANGE_FAMILIES:
        return False
    return degree > geometry_degree or (discontinuous and degree >= 1)


def is_piola_mapped(space: Any) -> bool:
    """Whether the fields of a space are vectors mapped with the cell: H(curl) or H(div).

    Their degrees of freedom are not values at points, and only one component is continuous
    between cells.
    """
    from ufl.pullback import ContravariantPiola, CovariantPiola

    return isinstance(space.ufl_element().pullback, ContravariantPiola | CovariantPiola)


def broken_copy(space: Any, name: str) -> Any | None:
    """Return a function to hold the point values of the fields of ``space``, or ``None``.

    For an H(curl) or H(div) space, a discontinuous Lagrange vector of the same degree, into
    which the fields are interpolated: exactly on straight cells. ``None`` for any other
    space, whose fields need no copy.
    """
    from dolfinx import fem

    if not is_piola_mapped(space):
        return None
    element = space.ufl_element()
    shape = (space.mesh.geometry.dim,)
    target = fem.functionspace(space.mesh, ("DG", element.embedded_superdegree, shape))
    return fem.Function(target, name=name)


def value_range(function: Any) -> tuple[float, float]:
    """Smallest and largest value of a field at its nodes, over its components. Collective.

    For an H(curl) or H(div) field, at the nodes of its :func:`broken_copy`. A process may own
    no degree of freedom (a mesh of a few cells): the identities keep the reduction collective.
    """
    from mpi4py import MPI

    copy = broken_copy(function.function_space, function.name)
    if copy is not None:
        copy.interpolate(function)
        function = copy
    space = function.function_space
    owned = space.dofmap.index_map.size_local * space.dofmap.index_map_bs  # values are unrolled
    local = function.x.array[:owned]
    comm = space.mesh.comm
    low = comm.allreduce(float(local.min(initial=float("inf"))), op=MPI.MIN)
    high = comm.allreduce(float(local.max(initial=float("-inf"))), op=MPI.MAX)
    return low, high


def vtk_files(directory: Path, stem: str, instants: int, processes: int = 1) -> tuple[Path, ...]:
    """Files of a VTK output, as dolfinx's ``VTKFile`` names them.

    The collection ``<stem>.pvd`` lists, for each instant ``k`` (from 0), a
    parallel grid ``<stem>{k:06d}.pvtu`` (also in serial) whose pieces are
    ``<stem>_p{rank}_{k:06d}.vtu``, one per MPI process.

    Parameters
    ----------
    directory : Path
        Results folder.
    stem : str
        File name without suffix, such as ``main_heat``.
    instants : int
        Instants written so far.
    processes : int, optional
        MPI processes that wrote them.

    Returns
    -------
    tuple of Path
        The ``.pvd`` file, then each instant's ``.pvtu`` file and its pieces.
    """
    files = [directory / f"{stem}.pvd"]
    for k in range(instants):
        files.append(directory / f"{stem}{k:06d}.pvtu")
        files.extend(directory / f"{stem}_p{rank}_{k:06d}.vtu" for rank in range(processes))
    return tuple(files)


def output_files(
    directory: Path,
    stem: str,
    lossless: bool,
    formats: tuple[OutputFormat, ...] = DEFAULT_FORMATS,
    instants: int = 0,
    processes: int = 1,
) -> tuple[Path, ...]:
    """Files written for one field, in the order XDMF, HDF5, VTX, then VTK (:func:`vtk_files`).

    Parameters
    ----------
    directory : Path
        Results folder.
    stem : str
        File name without suffix, such as ``main_heat``.
    lossless : bool
        Whether the field needs a VTX file (``<stem>.bp``); it is written only
        with XDMF.
    formats : tuple of OutputFormat, optional
        Formats chosen in the model; XDMF alone by default.
    instants : int, optional
        Instants written so far (only the VTK files depend on it).
    processes : int, optional
        MPI processes writing (only the VTK files depend on it).
    """
    files: list[Path] = []
    if OutputFormat.XDMF in formats:
        files += [directory / f"{stem}.xdmf", directory / f"{stem}.h5"]
    if lossless and OutputFormat.XDMF in formats:
        files.append(directory / f"{stem}.bp")
    if OutputFormat.VTK in formats:
        files += vtk_files(directory, stem, instants, processes)
    return tuple(files)


def mode_file(
    directory: Path, stem: str, formats: tuple[OutputFormat, ...] = DEFAULT_FORMATS
) -> Path | None:
    """File that holds the mode shapes of an eigenvalue step, for the manifest.

    ``<stem>.xdmf`` with XDMF among the formats, else ``<stem>.pvd`` with VTK,
    else ``None`` (``output.formats: []`` writes no field files).
    """
    if OutputFormat.XDMF in formats:
        return directory / f"{stem}.xdmf"
    if OutputFormat.VTK in formats:
        return directory / f"{stem}.pvd"
    return None


class FieldOutput:
    """Write one field (one physics in one step) at one or more instants.

    Use it as a context manager on every MPI process (the writers are
    collective): it opens the files (and writes the mesh to XDMF) on entry,
    and closes them on exit. Each :meth:`write` adds an instant to every
    file; VTK writes a new ``.pvtu`` file and its pieces per instant, and the
    mesh with each.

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
    formats : tuple of OutputFormat, optional
        Formats chosen in the model; XDMF alone by default.
    """

    def __init__(
        self,
        directory: Path,
        stem: str,
        space: Any,
        name: str,
        formats: tuple[OutputFormat, ...] = DEFAULT_FORMATS,
    ) -> None:
        import dolfinx

        mesh = space.mesh
        self._copy = broken_copy(space, name)
        if self._copy is not None:
            space = self._copy.function_space
        element = space.ufl_element()
        geometry_degree = mesh.geometry.cmaps[0].degree
        lossless = OutputFormat.XDMF in formats and writes_lossless(
            element.family_name,
            element.embedded_superdegree,
            geometry_degree,
            element.discontinuous,
        )
        self.note: str | None = None
        """Why the VTX file was skipped or the files are not exact, or ``None``."""
        if self._copy is not None and geometry_degree > 1 and formats:
            self.note = CURVED_COPY.format(name=name)
        if lossless and not dolfinx.has_adios2:
            lossless = False
            self.note = VTX_SKIPPED if self.note is None else f"{self.note}; {VTX_SKIPPED}"
        self._directory = directory
        self._stem = stem
        self._formats = formats
        self._instants = 0
        self.seen = SeenValues()
        """What the field was at the instants written (ADR 0086)."""
        self._space = space
        self._name = name
        self._nodal = _nodal_function(space, name, geometry_degree)
        self._cellwise = (
            _nodal_function(space, name, geometry_degree, for_xdmf=True)
            if element.discontinuous
            else self._nodal
        )
        self._lossless = lossless
        self._xdmf: Any = None
        self._vtx: Any = None
        self._vtx_field: Any = None
        self._vtk: Any = None

    @property
    def files(self) -> tuple[Path, ...]:
        """The files written so far, in the order of :func:`output_files`."""
        return output_files(
            self._directory,
            self._stem,
            self._lossless,
            self._formats,
            self._instants,
            self._space.mesh.comm.size,
        )

    def __enter__(self) -> Self:
        """Open the files and write the mesh."""
        from dolfinx import fem
        from dolfinx.io import VTKFile, XDMFFile

        mesh = self._space.mesh
        base = str(self._directory / self._stem)
        if OutputFormat.XDMF in self._formats:
            self._xdmf = XDMFFile(mesh.comm, f"{base}.xdmf", "w")
            self._xdmf.write_mesh(mesh)
        if self._lossless:
            from dolfinx.io import VTXWriter

            self._vtx_field = fem.Function(self._space, name=self._name)
            self._vtx = VTXWriter(mesh.comm, f"{base}.bp", [self._vtx_field])
        if OutputFormat.VTK in self._formats:
            self._vtk = VTKFile(mesh.comm, f"{base}.pvd", "w")
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the files."""
        if self._vtk is not None:
            self._vtk.close()
        if self._vtx is not None:
            self._vtx.close()
        if self._xdmf is not None:
            self._xdmf.close()

    def write(self, field: Any, at: float = 0.0, combination: Combination | None = None) -> None:
        """Write ``field`` (a function of the space given) at time ``at`` in s.

        With a ``combination`` (ADR 0079), whose values at the nodes ``field`` holds, a file that
        needs other places gets the combined values there, not ``field`` interpolated.
        """
        if combination is None and self._copy is None:
            self.seen.add([field])
        fill = _interpolate if combination is None else _combine(combination)
        if self._copy is not None and self._formats:
            self._copy.interpolate(field)
            field = self._copy
        if self._vtx is not None:
            self._vtx_field.x.array[:] = field.x.array
            self._vtx.write(at)
        if self._xdmf is not None:
            written = field
            if self._cellwise is not None:
                fill(self._cellwise, field)
                written = self._cellwise
            self._xdmf.write_function(written, at)
        if self._vtk is not None:
            written = field
            if self._nodal is not None:
                fill(self._nodal, field)
                written = self._nodal
            self._vtk.write_function(written, at)
        self._instants += 1


def _interpolate(target: Any, field: Any) -> None:
    """Interpolate ``field`` into ``target``."""
    target.interpolate(field)


def _combine(combination: Combination) -> Callable[[Any, Any], None]:
    """Return a function that sets a target to the combined values at its nodes."""

    def fill(target: Any, field: Any) -> None:
        del field
        combination.interpolate_into(target)

    return fill


def _nodal_function(
    space: Any, name: str, geometry_degree: int, for_xdmf: bool = False
) -> Any | None:
    """Return a function to write fields of ``space`` in VTK (or XDMF), or ``None`` if not needed.

    Both formats get a Lagrange field of the same degree as the mesh geometry:
    for any other continuous space, return a function of that degree on the
    same mesh (and with the same value shape), into which the fields are
    interpolated. A discontinuous Lagrange field keeps its jumps: VTK gets it
    as discontinuous Lagrange of the geometry's degree; XDMF, which holds
    discontinuous fields only cell by cell, as DG0 (the value at each cell's
    midpoint), unless it is DG0 already.
    """
    from dolfinx import fem

    element = space.ufl_element()
    shape = tuple(element.reference_value_shape)
    if element.discontinuous:
        family, target_degree = "DG", 0 if for_xdmf else geometry_degree
    else:
        family, target_degree = "Lagrange", geometry_degree
    if element.embedded_superdegree == target_degree:
        return None
    target = fem.functionspace(
        space.mesh, (family, target_degree, shape) if shape else (family, target_degree)
    )
    return fem.Function(target, name=name)


class BrokenFieldOutput:
    """Write a field that jumps across contact interfaces: one function per continuity group.

    ADR 0020, J2. XDMF holds one continuous field per file, so with XDMF each
    group is written to its own file, on its sub-mesh: ``<stem>_<group>.xdmf``
    (and ``.bp`` for high-order fields, as :class:`FieldOutput` does), where
    ``<group>`` is the name of the group's first region. Opened together in a
    viewer they show the jump. With VTK the groups go together into one file
    ``<stem>.pvd`` on the whole mesh, as a discontinuous Lagrange field of the
    geometry's degree (each cell keeps its own nodal values, so the jump shows).

    Parameters
    ----------
    directory : Path
        Results folder; it must exist.
    stem : str
        File name without suffix.
    spaces : sequence
        dolfinx spaces of the groups, on their sub-meshes.
    groups : tuple of str
        Name of each group, used in the XDMF file names.
    cells : sequence of (array, array)
        For each group, its sub-mesh cells and their parent cells.
    mesh : dolfinx.mesh.Mesh
        The whole (parent) mesh.
    name : str
        Name of the field in the files.
    formats : tuple of OutputFormat, optional
        Formats chosen in the model; XDMF alone by default.
    """

    def __init__(
        self,
        directory: Path,
        stem: str,
        spaces: Any,
        groups: tuple[str, ...],
        cells: Any,
        mesh: Any,
        name: str,
        formats: tuple[OutputFormat, ...] = DEFAULT_FORMATS,
    ) -> None:
        self._directory = directory
        self._stem = stem
        self._group_names = groups
        self._formats = formats
        self._cells = cells
        self._mesh = mesh
        self._name = name
        self._shape = tuple(spaces[0].ufl_element().reference_value_shape)
        self._instants = 0
        self.seen = SeenValues()
        """What the field was at the instants written, over all its groups (ADR 0086)."""
        self.seen.parents = [parents for _, parents in cells]
        self._outputs = (
            [
                FieldOutput(directory, f"{stem}_{group}", space, name, (OutputFormat.XDMF,))
                for space, group in zip(spaces, groups, strict=True)
            ]
            if OutputFormat.XDMF in formats
            else []
        )
        self._vtk: Any = None
        self._broken: Any = None

    @property
    def note(self) -> str | None:
        """Why a VTX file was skipped, or ``None``."""
        return next((o.note for o in self._outputs if o.note is not None), None)

    @property
    def files(self) -> tuple[Path, ...]:
        """The files written so far: each group's XDMF files, then the VTK files."""
        files: list[Path] = []
        for output in self._outputs:
            files += output.files
        if OutputFormat.VTK in self._formats:
            files += vtk_files(self._directory, self._stem, self._instants, self._mesh.comm.size)
        return tuple(files)

    def __enter__(self) -> Self:
        """Open the files."""
        from dolfinx import fem
        from dolfinx.io import VTKFile

        for output in self._outputs:
            output.__enter__()
        if OutputFormat.VTK in self._formats:
            degree = self._mesh.geometry.cmaps[0].degree
            self._broken = fem.Function(
                fem.functionspace(self._mesh, ("DG", degree, self._shape)), name=self._name
            )
            self._vtk = VTKFile(self._mesh.comm, str(self._directory / f"{self._stem}.pvd"), "w")
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Close the files."""
        if self._vtk is not None:
            self._vtk.close()
        for output in self._outputs:
            output.__exit__(kind, error, traceback)

    def write(self, fields: Any, at: float = 0.0) -> None:
        """Write the groups' functions (in the order of the spaces) at time ``at`` in s."""
        self.seen.add(fields)
        for output, field in zip(self._outputs, fields, strict=bool(self._outputs)):
            output.write(field, at)  # no XDMF outputs when the model asks for VTK only
        if self._vtk is not None:
            for field, (sub_cells, parent_cells) in zip(fields, self._cells, strict=True):
                self._broken.interpolate(field, cells0=sub_cells, cells1=parent_cells)
            self._vtk.write_function(self._broken, at)
        self._instants += 1

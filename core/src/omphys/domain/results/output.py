"""Field output: the file formats the solved fields are written in.

The solver writes every field it solves, in every study step, at the instants
of the step, in each format listed in the model (``output.formats``). The
default is XDMF alone. Where the files go is not part of the model: it is a
run setting (``omphys run -o``).

``region_aggregates`` (ADR 0039) asks for the minimum, maximum and mean of scalar
fields over each region of their physics, recorded in the run manifest.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from omphys.domain.shared import InvariantViolationError

ALL_FIELDS = "all"
"""``region_aggregates`` value that asks for every scalar field (ADR 0039)."""


class OutputFormat(Enum):
    """A file format for the solved fields.

    Attributes
    ----------
    XDMF
        XDMF with HDF5 data (``<stem>.xdmf`` + ``<stem>.h5``), for ParaView and
        most viewers.
    VTK
        VTK XML: a ParaView collection ``<stem>.pvd`` that lists one parallel
        unstructured grid (``.pvtu``, with one ``.vtu`` piece per MPI process)
        per instant; FreeCAD FEM reads it (ADR 0021).
    """

    XDMF = "xdmf"
    VTK = "vtk"


@dataclass(frozen=True, slots=True)
class OutputSettings:
    """How the solved fields are written.

    Parameters
    ----------
    formats : tuple of OutputFormat, optional
        File formats, in the order given; at least one, no repeats. XDMF
        alone by default.
    acceleration : bool, optional
        Also write the acceleration of fields solved with inertia (second order
        in time, ADR 0028), in ``<stem>_acceleration`` files next to the field
        and its velocity; off by default.
    region_aggregates : tuple of str, optional
        Names of the scalar fields (solved or derived, e.g. ``temperature``,
        ``electric_field_norm``) whose minimum, maximum and mean over each region
        of their physics, and over all of them, go to the run manifest (ADR
        0039); :data:`ALL_FIELDS` alone asks for every scalar field. None by
        default.

    Raises
    ------
    InvariantViolationError
        If there is no format or one repeats, or a field repeats in
        ``region_aggregates``.
    """

    formats: tuple[OutputFormat, ...] = (OutputFormat.XDMF,)
    acceleration: bool = False
    region_aggregates: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "formats", tuple(self.formats))
        object.__setattr__(self, "region_aggregates", tuple(self.region_aggregates))
        if len(set(self.region_aggregates)) != len(self.region_aggregates):
            msg = "output.region_aggregates repeats a field"
            raise InvariantViolationError(msg)
        if not self.formats:
            msg = "output needs at least one format"
            raise InvariantViolationError(msg)
        seen: list[OutputFormat] = []
        for item in self.formats:
            if item in seen:
                msg = f"output repeats the format {item.value}"
                raise InvariantViolationError(msg)
            seen.append(item)

    def writes(self, kind: OutputFormat) -> bool:
        """Whether the fields are written in format ``kind``."""
        return kind in self.formats

    def aggregates(self, field: str) -> bool:
        """Whether the region aggregates of the scalar field ``field`` are asked for."""
        return ALL_FIELDS in self.region_aggregates or field in self.region_aggregates

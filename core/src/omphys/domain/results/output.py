"""Field output: the file formats the solved fields are written in.

The solver writes every field it solves, in every study step, at the instants
of the step, in each format listed in the model (``output.formats``). The
default is XDMF alone. Where the files go is not part of the model: it is a
run setting (``omphys run -o``).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from omphys.domain.shared import InvariantViolationError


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

    Raises
    ------
    InvariantViolationError
        If there is no format or one repeats.
    """

    formats: tuple[OutputFormat, ...] = (OutputFormat.XDMF,)
    acceleration: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "formats", tuple(self.formats))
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

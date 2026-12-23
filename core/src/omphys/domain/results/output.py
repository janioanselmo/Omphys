"""Field output: the file formats the solved fields are written in.

The solver writes every field it solves, in every study step, at the instants
of the step, in each format listed in the model (``output.formats``). The
default is XDMF alone. Where the files go is not part of the model: it is a
run setting (``omphys run -o``).

``region_aggregates`` (ADR 0040) asks for the minimum, maximum and mean of scalar
fields over each region of their physics, recorded in the run manifest; those of
the solved fields at every instant written, to a CSV file (ADR 0041).
``region_integrals`` (ADR 0041) asks for the integral, the mean, the largest or
the smallest value of an expression over regions, at the same instants.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from omphys.domain.expressions import Expression
from omphys.domain.shared import Identifier, InvariantViolationError

ALL_FIELDS = "all"
"""``region_aggregates`` value that asks for every scalar field (ADR 0040)."""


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


class IntegralOperation(Enum):
    """What a region integral reports (ADR 0041).

    Attributes
    ----------
    INTEGRAL
        The integral of the expression over the region (weighted by 2 pi r on
        axisymmetric models).
    MEAN
        The integral divided by the measure of the region.
    MAX
        The largest value of the expression at the Lagrange points of every cell
        of the region (:attr:`RegionIntegral.points_degree`).
    MIN
        The smallest value, at the same points.
    """

    INTEGRAL = "integral"
    MEAN = "mean"
    MAX = "max"
    MIN = "min"

    @property
    def extreme(self) -> bool:
        """Whether the operation is a pointwise extreme (``max`` or ``min``)."""
        return self in (IntegralOperation.MAX, IntegralOperation.MIN)


@dataclass(frozen=True, slots=True)
class RegionIntegral:
    """An expression integrated over regions at every output instant (ADR 0041).

    Parameters
    ----------
    name : Identifier
        Name of the quantity in the run manifest and the CSV file.
    expression : Expression
        Scalar; may read coordinates, ``t``, the fields of every physics and
        their gradients (``norm(grad(V))``).
    regions : tuple of Identifier, optional
        Regions reported one by one and in total; every region of the physics
        when empty.
    physics : Identifier or None, optional
        Physics at whose output instants the integral is evaluated, with the
        fields it sees; when ``None``, the only physics whose fields the
        expression reads (the model checks that there is one).
    operation : IntegralOperation, optional
        The integral (default), the mean, the largest or the smallest value.
    points_degree : int or None, optional
        For ``max`` and ``min`` only: the expression is evaluated, cell by cell,
        at the interpolation points of a discontinuous Lagrange element of this
        degree (0: the centroid; 1: the vertices; 2: the vertices and the edge
        midpoints), so that a value on a face between two regions is taken from
        the cells of the region asked for. ``None`` (default): the degree of the
        physics' field.

    Raises
    ------
    InvariantViolationError
        If a region repeats, or ``points_degree`` is negative or given with an
        operation other than ``max`` or ``min``.
    """

    name: Identifier
    expression: Expression
    regions: tuple[Identifier, ...] = ()
    physics: Identifier | None = None
    operation: IntegralOperation = IntegralOperation.INTEGRAL
    points_degree: int | None = None

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "regions", tuple(self.regions))
        if len(set(self.regions)) != len(self.regions):
            msg = f"region integral {self.name}: a region repeats"
            raise InvariantViolationError(msg)
        if self.points_degree is not None:
            if not self.operation.extreme:
                msg = (
                    f"region integral {self.name}: points_degree applies only to "
                    "operation max or min"
                )
                raise InvariantViolationError(msg)
            if self.points_degree < 0:
                msg = f"region integral {self.name}: points_degree must be 0 or more"
                raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class OutputSettings:
    """How the solved fields are written.

    Parameters
    ----------
    formats : tuple of OutputFormat, optional
        File formats, in the order given, no repeats. XDMF alone by default;
        empty for a run that writes no field files (probes, region series,
        region integrals and the manifest are still written).
    acceleration : bool, optional
        Also write the acceleration of fields solved with inertia (second order
        in time, ADR 0028), in ``<stem>_acceleration`` files next to the field
        and its velocity; off by default.
    region_aggregates : tuple of str, optional
        Names of the scalar fields (solved or derived, e.g. ``temperature``,
        ``electric_field_norm``) whose minimum, maximum and mean over each region
        of their physics, and over all of them, go to the run manifest (ADR
        0040); :data:`ALL_FIELDS` alone asks for every scalar field. None by
        default.
    region_integrals : tuple of RegionIntegral, optional
        Expressions integrated over regions at every output instant (ADR 0041);
        unique names. None by default.
    boundary_series : bool, optional
        Also give the boundary quantities (flows, reactions, forces) of transient steps
        at every output instant, not only at the end of the step; off by default (each
        instant costs an assembly per boundary).

    Raises
    ------
    InvariantViolationError
        If a format repeats, or a field repeats in
        ``region_aggregates``, or a name in ``region_integrals``.
    """

    formats: tuple[OutputFormat, ...] = (OutputFormat.XDMF,)
    acceleration: bool = False
    region_aggregates: tuple[str, ...] = ()
    region_integrals: tuple[RegionIntegral, ...] = ()
    boundary_series: bool = False

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "formats", tuple(self.formats))
        object.__setattr__(self, "region_aggregates", tuple(self.region_aggregates))
        object.__setattr__(self, "region_integrals", tuple(self.region_integrals))
        names = [item.name for item in self.region_integrals]
        if len(set(names)) != len(names):
            msg = "output.region_integrals repeats a name"
            raise InvariantViolationError(msg)
        if len(set(self.region_aggregates)) != len(self.region_aggregates):
            msg = "output.region_aggregates repeats a field"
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

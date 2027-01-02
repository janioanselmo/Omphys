"""Results context: what to measure and export.

:class:`PointProbe` and :class:`LineProbe` sample the solved fields (ADR 0019);
:class:`OutputSettings` says in which file formats (:class:`OutputFormat`) the
fields are written.
Planned: ``ResultSet``, ``DerivedQuantity``, ``FieldSnapshot``.
"""

from omphys.domain.results.output import (
    BoundaryIntegral,
    IntegralOperation,
    OutputFormat,
    OutputSettings,
    RegionIntegral,
)
from omphys.domain.results.probes import MIN_LINE_POINTS, LineProbe, Point, PointProbe, Probe

__all__ = [
    "MIN_LINE_POINTS",
    "BoundaryIntegral",
    "IntegralOperation",
    "LineProbe",
    "OutputFormat",
    "OutputSettings",
    "Point",
    "PointProbe",
    "Probe",
    "RegionIntegral",
]

"""Results context: what to measure and export.

:class:`PointProbe` and :class:`LineProbe` sample the solved fields (ADR 0019).
Planned: ``ResultSet``, ``DerivedQuantity``, ``FieldSnapshot``, ``ExportFormat``.
"""

from omphys.domain.results.probes import MIN_LINE_POINTS, LineProbe, Point, PointProbe, Probe

__all__ = ["MIN_LINE_POINTS", "LineProbe", "Point", "PointProbe", "Probe"]

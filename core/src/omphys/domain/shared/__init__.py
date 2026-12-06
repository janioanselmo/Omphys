"""Shared kernel used by every bounded context.

Planned for phase 1: ``Quantity`` (value + unit, converted to SI at the
domain boundary, ADR 0005), identifiers and domain events.
"""

from omphys.domain.shared.errors import DomainError, InvariantViolationError

__all__ = ["DomainError", "InvariantViolationError"]

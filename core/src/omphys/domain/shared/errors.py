"""Domain error hierarchy."""


class DomainError(Exception):
    """Base class for every error raised by the domain layer."""


class InvariantViolationError(DomainError):
    """Raised when an entity or value object would be created in an invalid state."""


class UnitError(DomainError):
    """Raised when a unit is unknown, malformed or has the wrong dimension."""


class UnknownEntityError(DomainError):
    """Raised when a model refers to something that does not exist (a region, a material...)."""

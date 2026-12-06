"""Domain error hierarchy."""


class DomainError(Exception):
    """Base class for every error raised by the domain layer."""


class InvariantViolationError(DomainError):
    """Raised when an entity or value object would be created in an invalid state."""

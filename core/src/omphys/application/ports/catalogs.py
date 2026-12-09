"""Ports for finding physics interfaces, coupling interfaces and materials."""

from __future__ import annotations

from typing import Protocol

from omphys.domain.coupling import CouplingInterface
from omphys.domain.materials import Material, MaterialId
from omphys.domain.physics import PhysicsInterface


class PhysicsCatalog(Protocol):
    """The physics interfaces available to this installation (ADR 0012)."""

    def names(self) -> tuple[str, ...]:
        """Return the names of every available physics, sorted."""
        ...

    def get(self, name: str) -> PhysicsInterface:
        """Return a physics interface by name.

        Raises
        ------
        UnknownEntityError
            If no installed module provides it; the message lists the available ones.
        """
        ...


class CouplingCatalog(Protocol):
    """The coupling interfaces available to this installation (ADR 0018)."""

    def names(self) -> tuple[str, ...]:
        """Return the names of every available coupling, sorted."""
        ...

    def get(self, name: str) -> CouplingInterface:
        """Return a coupling interface by name.

        Raises
        ------
        UnknownEntityError
            If no installed module provides it; the message lists the available ones.
        """
        ...


class MaterialRepository(Protocol):
    """A material library."""

    def get(self, material_id: MaterialId) -> Material:
        """Return a material by id.

        Raises
        ------
        UnknownEntityError
            If the library has no such material.
        DocumentError
            If the material file is malformed.
        omphys.domain.shared.DomainError
            If the material file describes an invalid material.
        """
        ...

"""Ports for finding physics interfaces, coupling interfaces and materials."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from omphys.application.ports.documents import SourceDocument
from omphys.domain.cosimulation import CoSimulationType
from omphys.domain.coupling import CouplingInterface
from omphys.domain.materials import Material, MaterialId
from omphys.domain.physics import ConfigurablePhysics, PhysicsInterface, PropertyLaw


class PhysicsCatalog(Protocol):
    """The physics interfaces available to this installation (ADR 0012).

    A physics configured by the model (a user-written PDE, ADR 0026) is a
    :class:`ConfigurablePhysics`; the conversion builds its interface from the
    model's ``equation`` block.
    """

    def names(self) -> tuple[str, ...]:
        """Return the names of every available physics, sorted."""
        ...

    def get(self, name: str) -> PhysicsInterface | ConfigurablePhysics:
        """Return a physics interface, or a physics configured by the model, by name.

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


class CoSimulationCatalog(Protocol):
    """The kinds of co-simulation available to this installation (ADR 0053).

    Coupling modules publish them, so the catalog of the couplings is usually this one too
    (the conversion of a model asks it when the model has a ``co_simulation`` block).
    """

    def cosimulation_names(self) -> tuple[str, ...]:
        """Return the names of every available kind of co-simulation, sorted."""
        ...

    def cosimulation(self, name: str) -> CoSimulationType:
        """Return a kind of co-simulation by name.

        Raises
        ------
        UnknownEntityError
            If no installed module provides it; the message lists the available ones.
        """
        ...


@dataclass(frozen=True, slots=True)
class CouplingFile:
    """A file of data for a coupling, parsed, and the hash of its bytes."""

    document: SourceDocument
    sha256: str


class CouplingFileReader(Protocol):
    """Reads the files of data that couplings name (ADR 0064).

    Usually the catalog of the couplings is this one too (the conversion of a model asks it
    when a coupling has a data file).
    """

    def coupling_file(self, name: str) -> CouplingFile:
        """Read a file by the name the model gives, relative to the model's folder.

        Raises
        ------
        DocumentError
            If the file is missing or malformed.
        """
        ...


class PropertyLawCatalog(Protocol):
    """The laws of material properties available to this installation (ADR 0068).

    Usually the catalog of the physics is this one too (the conversion of a model asks it
    when a property has a ``model``).
    """

    def property_law(self, name: str) -> PropertyLaw:
        """Return a law by name.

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


class TraceableMaterials(MaterialRepository, Protocol):
    """A material library that says where each material came from."""

    def origin(self, material_id: MaterialId) -> str | None:
        """Return where a material got with :meth:`get` came from (its file).

        ``None`` for a material this library did not give, such as one written in the model.
        """
        ...

    def sha256(self, material_id: MaterialId) -> str | None:
        """Return the hash of the file named by :meth:`origin`, as it was when it was read."""
        ...

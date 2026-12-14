"""Materials and material libraries."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace

from omphys.domain.materials.property import Property
from omphys.domain.materials.reference import Reference
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    UnknownEntityError,
    did_you_mean,
)


def _repeated(items: Iterable[object]) -> list[str]:
    return sorted(str(item) for item, count in Counter(items).items() if count > 1)


@dataclass(frozen=True, slots=True, order=True)
class MaterialId:
    """Library path of a material, such as ``metals/copper`` or ``bio/liver``.

    Parameters
    ----------
    value : str
        One or more identifiers joined by ``/``.

    Raises
    ------
    InvariantViolationError
        If any segment is not a valid :class:`Identifier`.
    """

    value: str

    def __post_init__(self) -> None:
        """Validate the invariants."""
        try:
            for segment in self.value.split("/"):
                Identifier(segment)
        except InvariantViolationError as error:
            msg = f"invalid material id {self.value!r}: use identifiers joined by '/'"
            raise InvariantViolationError(msg) from error

    def __str__(self) -> str:
        """Return the bare path."""
        return self.value


@dataclass(frozen=True, slots=True)
class Material:
    """A material and its properties, each traceable to a reference (RF-07, RNF-04).

    Parameters
    ----------
    id : MaterialId
        Library path (e.g. ``metals/copper``).
    name : str
        Human-readable name.
    properties : tuple of Property
        Unique property names.
    references : tuple of Reference
        Unique keys; every property's reference must be here.
    description : str, optional
        One line.

    Raises
    ------
    InvariantViolationError
        If the name is empty, names or keys repeat, or a property cites a
        missing reference.
    """

    id: MaterialId
    name: str
    properties: tuple[Property, ...]
    references: tuple[Reference, ...]
    description: str = ""

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "properties", tuple(self.properties))
        object.__setattr__(self, "references", tuple(self.references))
        if not self.name.strip():
            msg = f"material {self.id} needs a name"
            raise InvariantViolationError(msg)
        if repeated := _repeated(p.name for p in self.properties):
            msg = f"material {self.id} repeats properties: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if repeated := _repeated(r.key for r in self.references):
            msg = f"material {self.id} repeats reference keys: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        keys = {r.key for r in self.references}
        missing = sorted(
            f"{p.name} -> {p.reference}" for p in self.properties if p.reference not in keys
        )
        if missing:
            msg = f"material {self.id} cites missing references: {', '.join(missing)}"
            raise InvariantViolationError(msg)

    @property
    def property_names(self) -> tuple[Identifier, ...]:
        """Property names, in declaration order."""
        return tuple(p.name for p in self.properties)

    def has_property(self, name: Identifier | str) -> bool:
        """Whether the material defines the property."""
        return Identifier(str(name)) in self.property_names

    def get_property(self, name: Identifier | str) -> Property:
        """Return the property called ``name``.

        Raises
        ------
        UnknownEntityError
            If the material lacks it; the message lists what it has.
        """
        wanted = Identifier(str(name))
        for prop in self.properties:
            if prop.name == wanted:
                return prop
        available = ", ".join(str(n) for n in self.property_names) or "(none)"
        msg = f"material {self.id} has no property {str(wanted)!r}; it has: {available}"
        if hint := did_you_mean(wanted, self.property_names):
            msg += f"; {hint}"
        raise UnknownEntityError(msg)

    def get_reference(self, key: Identifier | str) -> Reference:
        """Return the reference with this key.

        Raises
        ------
        UnknownEntityError
            If there is no such reference.
        """
        wanted = Identifier(str(key))
        for ref in self.references:
            if ref.key == wanted:
                return ref
        msg = f"material {self.id} has no reference {str(wanted)!r}"
        raise UnknownEntityError(msg)

    def with_overrides(
        self, properties: Iterable[Property], references: Iterable[Reference] = ()
    ) -> Material:
        """Return a copy with properties replaced or added (RF-09).

        Parameters
        ----------
        properties : iterable of Property
            Properties that replace those with the same name, or are added.
        references : iterable of Reference, optional
            References the new properties cite. A key already in the material
            is replaced.

        Returns
        -------
        Material
            A new material; ``self`` is unchanged.
        """
        new_props = {p.name: p for p in properties}
        new_refs = {r.key: r for r in references}
        merged_props = [new_props.pop(p.name, p) for p in self.properties]
        merged_refs = [new_refs.pop(r.key, r) for r in self.references]
        return replace(
            self,
            properties=(*merged_props, *new_props.values()),
            references=(*merged_refs, *new_refs.values()),
        )


@dataclass(frozen=True, slots=True)
class MaterialLibrary:
    """A set of materials addressed by id.

    Parameters
    ----------
    materials : tuple of Material
        Unique ids.

    Raises
    ------
    InvariantViolationError
        If two materials share an id.
    """

    materials: tuple[Material, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        object.__setattr__(self, "materials", tuple(self.materials))
        if repeated := _repeated(m.id for m in self.materials):
            msg = f"material library repeats ids: {', '.join(repeated)}"
            raise InvariantViolationError(msg)

    @property
    def ids(self) -> tuple[MaterialId, ...]:
        """Material ids, sorted."""
        return tuple(sorted(m.id for m in self.materials))

    def __contains__(self, material_id: object) -> bool:
        """Whether the library has a material with this id (``MaterialId`` or ``str``)."""
        if not isinstance(material_id, MaterialId | str):
            return False
        return any(str(m.id) == str(material_id) for m in self.materials)

    def __len__(self) -> int:
        """Return the number of materials."""
        return len(self.materials)

    def get(self, material_id: MaterialId | str) -> Material:
        """Return the material with this id.

        Raises
        ------
        UnknownEntityError
            If there is no such material; the message suggests close ids.
        """
        wanted = str(material_id)
        for material in self.materials:
            if str(material.id) == wanted:
                return material
        hint = f"; {found}" if (found := did_you_mean(wanted, self.ids)) else ""
        msg = f"unknown material {wanted!r}{hint}"
        raise UnknownEntityError(msg)

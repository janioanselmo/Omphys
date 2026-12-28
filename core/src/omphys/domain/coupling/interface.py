"""Couplings between physics: what a coupling module offers and how a model sets it up (ADR 0018).

A coupling module publishes a :class:`CouplingInterface` (entry-point group
``omphys.couplings``): its roles, bound to physics by the fields they solve
(not by physics type, answer 3 of ADR 0018), the roles whose equations it
writes into and the fields it reads. A model binds the roles to its physics
labels in a :class:`CouplingSetup`. Dependences on other physics through
material tables and expressions need no coupling entry (answer 2); only
coupling *terms* (the Joule source) do.

A role may take several physics, as many as the model binds, each under a key the
model writes (``physics: {species: {A: c_a, B: c_b}}``), and a role may be left
out (ADR 0064, note of 2026-12-26). Each bound physics fills a :class:`RoleSlot`:
``heat``, or ``species.A`` in a role of several. A coupling may read a file of data
(:class:`CouplingDataFile`) and check a whole setup by rules of its own.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from omphys.domain.physics import (
    FieldVariable,
    Finding,
    Parameters,
    ParameterSpec,
    PhysicsInterface,
    check_parameters,
)
from omphys.domain.physics.discretization import SettingsReader
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, did_you_mean
from omphys.domain.shared.titles import check_synonyms, check_title

if TYPE_CHECKING:
    from omphys.domain.model import SimulationModel
    from omphys.domain.study import Step


def _repeated(items: Iterable[object]) -> list[str]:
    return sorted(str(item) for item, count in Counter(items).items() if count > 1)


def _listing(names: Iterable[object]) -> str:
    return ", ".join(str(name) for name in names) or "(none)"


@dataclass(frozen=True, slots=True)
class CouplingRole:
    """A part a physics plays in a coupling, defined by the fields it must solve.

    Parameters
    ----------
    name : Identifier
        Role name, used in the model file (``electric``, ``heat``).
    fields : tuple of FieldVariable
        Fields the bound physics must solve, by name and dimension
        (``electric_potential`` in V); at least one, unique names.
    material_properties : tuple of ParameterSpec, optional
        Material properties the coupling reads in the regions of this role
        (``electrical_conductivity`` in S/m); unique names.
    residual_unit : str or None, optional
        For a role the coupling writes into: the unit of the residual its
        terms add to, per unit volume (``W/m^3`` for heat; ADR 0026, section 6).
        Required for written roles.
    physics_types : tuple of Identifier, optional
        Physics types the role accepts; empty (the default) accepts any
        physics that solves the fields.
    several : bool, optional
        Whether the role takes one or more physics, each under a key the model
        writes, instead of exactly one. Such a role has one field, and a physics
        solves it with a field of its dimension *whatever the name*: several
        physics of one model name their fields differently (ADR 0035).
    optional : bool, optional
        Whether a model may leave the role out.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    hint : str, optional
        Which physics plays the role, said after the refusal of one that does not solve its
        fields; for a field that few physics solve.

    Raises
    ------
    InvariantViolationError
        If there is no field, a name repeats, a property is an identifier, or
        a role of several physics has more than one field.
    UnitError
        If ``residual_unit`` or a field unit is unknown.
    """

    name: Identifier
    fields: tuple[FieldVariable, ...]
    material_properties: tuple[ParameterSpec, ...] = ()
    residual_unit: str | None = None
    physics_types: tuple[Identifier, ...] = ()
    several: bool = False
    optional: bool = False
    title: str = ""
    hint: str = ""

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"coupling role {self.name}")
        for attr in ("fields", "material_properties", "physics_types"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        if not self.fields:
            msg = f"coupling role {self.name} needs at least one field"
            raise InvariantViolationError(msg)
        if repeated := _repeated(f.name for f in self.fields):
            msg = f"coupling role {self.name} repeats fields: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if repeated := _repeated(p.name for p in self.material_properties):
            msg = f"coupling role {self.name} repeats material properties: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if any(p.is_identifier for p in self.material_properties):
            msg = f"coupling role {self.name}: a material property must be a quantity"
            raise InvariantViolationError(msg)
        if self.several and len(self.fields) != 1:
            msg = f"coupling role {self.name} takes several physics, so it has one field"
            raise InvariantViolationError(msg)
        if self.residual_unit is not None:
            Quantity.of(1, self.residual_unit)  # raises UnitError if unknown

    def field(self, name: Identifier | str) -> FieldVariable:
        """Return a field of the role by name.

        Raises
        ------
        InvariantViolationError
            If the role has no such field.
        """
        for variable in self.fields:
            if str(variable.name) == str(name):
                return variable
        msg = (
            f"coupling role {self.name} has no field {str(name)!r}; "
            f"fields: {_listing(f.name for f in self.fields)}"
        )
        msg += _hint(name, (f.name for f in self.fields))
        raise InvariantViolationError(msg)

    def solved_by(self, field: FieldVariable, interface: PhysicsInterface) -> FieldVariable | None:
        """Return the variable of a physics that plays a field of the role, or ``None``.

        The one with the field's name, whose dimension the model compares; in a role
        of several physics the only one with the field's dimension.
        """
        if not self.several:
            return next((v for v in interface.variables if v.name == field.name), None)
        found = [v for v in interface.variables if v.dimension == field.dimension]
        return found[0] if len(found) == 1 else None


@dataclass(frozen=True, slots=True)
class RoleField:
    """A field of a role, as a coupling reads it: ``electric.electric_potential``.

    Parameters
    ----------
    role : Identifier
        Role name.
    field : Identifier
        Field name, one of the role's fields.
    """

    role: Identifier
    field: Identifier

    def __str__(self) -> str:
        """Return ``role.field``."""
        return f"{self.role}.{self.field}"


@dataclass(frozen=True, slots=True)
class RoleSlot:
    """A physics bound to a role: the whole role, or one of its several physics.

    Parameters
    ----------
    role : CouplingRole
        The role.
    physics : Identifier
        Label of the bound physics.
    key : str or None, optional
        In a role of several physics, the key the model gives this one.
    """

    role: CouplingRole
    physics: Identifier
    key: str | None = None

    @property
    def name(self) -> str:
        """The role's name, with the key after a dot in a role of several physics."""
        return str(self.role.name) if self.key is None else f"{self.role.name}.{self.key}"


@dataclass(frozen=True, slots=True)
class CouplingDataFile:
    """The file of data a coupling reads, named by the model (ADR 0064).

    Parameters
    ----------
    parameter : Identifier
        Key of the coupling's entry in the model file that names the file.
    read : SettingsReader
        Turns the parsed file (mappings, lists, texts and numbers) into an immutable
        object, raising :class:`~omphys.domain.physics.SettingsError` with the path of
        the value at fault. The object is opaque to the core; it may be a
        :class:`RecordedData`.
    description : str, optional
        One line.
    """

    parameter: Identifier
    read: SettingsReader
    description: str = ""


@runtime_checkable
class RecordedData(Protocol):
    """The content of a data file that describes itself for the run manifest."""

    def record(self) -> dict[str, object]:
        """Return plain JSON data (texts, numbers, lists, mappings)."""
        ...


@dataclass(frozen=True, slots=True)
class CouplingData:
    """A data file as read for one setup.

    Parameters
    ----------
    file : str
        The file, as the model names it.
    sha256 : str
        Hash of its bytes, in hexadecimal.
    content : object
        What :attr:`CouplingDataFile.read` made of it.
    """

    file: str
    sha256: str
    content: object


CouplingRule = Callable[["CouplingSetup"], Iterable[Finding]]
"""A check of a whole setup: its bindings, its data and its parameters together.

The model puts the coupling's label in front of the message and locates the path under the
coupling's entry; errors make the model invalid.
"""

CouplingModelRule = Callable[["SimulationModel", "CouplingSetup", "Step"], Iterable[Finding]]
"""A check of a setup against the whole model, for a study step that solves one of its targets.

What :data:`~omphys.domain.physics.ModelRule` is for a physics: called only when nothing else
is wrong with the model, with paths that start at the root of the file.
"""


@dataclass(frozen=True, slots=True)
class CouplingInterface:
    """Declarative description of a coupling, published by a coupling module (ADR 0018).

    Parameters
    ----------
    name : Identifier
        Coupling type, used in the model file (``joule_heating``) and in the
        entry points (``omphys.couplings``, ``omphys.fenicsx.couplings``).
    roles : tuple of CouplingRole
        At least one; unique names.
    writes : tuple of Identifier
        Roles whose equations the coupling adds terms to; at least one, each a
        role with a ``residual_unit``.
    reads : tuple of RoleField
        Fields of the roles the terms read (``electric.electric_potential``);
        a written role needs the physics bound to every role it reads. In a role
        of several physics the field of each one is read.
    parameters : tuple of ParameterSpec, optional
        The coupling's own parameters, if any; unique names.
    description : str, optional
        One line.
    data_file : CouplingDataFile, optional
        The file of data the coupling needs, if any.
    rules : tuple of CouplingRule, optional
        Checks of a whole setup.
    model_rules : tuple of CouplingModelRule, optional
        Checks of a setup against the materials, conditions and regions of the model, one
        call per study step that solves a physics the coupling writes into. The terms raise
        what they return, so ``omphys validate`` and the solver say the same.
    supports_contact : bool or None, optional
        Whether the terms take a bound physics whose field jumps on an interface (a
        contact, ADR 0020), as the attribute of the same name of the coupling's FEniCSx terms
        says. ``False``: the validation refuses such a physics solved in a coupled group.
        ``None`` (the default), not declared: only the run refuses it, if the terms do not
        take it. A vector field that jumps is refused unless ``True``.
    adaptive_mesh : bool, optional
        Whether the error estimate of ``mesh.adaptive`` (ADR 0062) was verified for the
        physics it couples; ``False`` (the default): an adaptive mesh is refused.
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    synonyms : tuple of str, optional
        Other words that find it in a search, in lowercase (``voltage`` for a potential).

    Raises
    ------
    InvariantViolationError
        If a role repeats, ``writes`` or ``reads`` name an unknown role or
        field, a written role lacks a residual unit, or a parameter repeats.
    """

    name: Identifier
    roles: tuple[CouplingRole, ...]
    writes: tuple[Identifier, ...]
    reads: tuple[RoleField, ...] = ()
    parameters: tuple[ParameterSpec, ...] = ()
    description: str = ""
    data_file: CouplingDataFile | None = None
    rules: tuple[CouplingRule, ...] = ()
    supports_contact: bool | None = None
    model_rules: tuple[CouplingModelRule, ...] = ()
    adaptive_mesh: bool = False
    title: str = ""
    synonyms: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"coupling {self.name}")
        object.__setattr__(self, "synonyms", tuple(self.synonyms))
        check_synonyms(self.synonyms, f"coupling {self.name}", str(self.name), self.title)
        for attr in ("roles", "writes", "reads", "parameters", "rules", "model_rules"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        if not self.roles:
            msg = f"coupling {self.name} needs at least one role"
            raise InvariantViolationError(msg)
        if repeated := _repeated(r.name for r in self.roles):
            msg = f"coupling {self.name} repeats roles: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if repeated := _repeated(p.name for p in self.parameters):
            msg = f"coupling {self.name} repeats parameters: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if self.data_file and any(p.name == self.data_file.parameter for p in self.parameters):
            msg = f"coupling {self.name}: {self.data_file.parameter} is its data file"
            raise InvariantViolationError(msg)
        if not self.writes:
            msg = f"coupling {self.name} must write into at least one role"
            raise InvariantViolationError(msg)
        for name in self.writes:
            role = self.role(name)
            if role.residual_unit is None:
                msg = (
                    f"coupling {self.name}: role {name} receives terms, so it must declare "
                    "the unit of its residual (residual_unit)"
                )
                raise InvariantViolationError(msg)
        for read in self.reads:
            self.role(read.role).field(read.field)

    def role(self, name: Identifier | str) -> CouplingRole:
        """Return a role by name.

        Raises
        ------
        InvariantViolationError
            If the coupling has no such role.
        """
        for role in self.roles:
            if str(role.name) == str(name):
                return role
        msg = (
            f"coupling {self.name} has no role {str(name)!r}; "
            f"roles: {_listing(r.name for r in self.roles)}"
        )
        msg += _hint(name, (r.name for r in self.roles))
        raise InvariantViolationError(msg)


@dataclass(frozen=True, slots=True)
class CouplingSetup:
    """A coupling as configured in a model: which physics plays each role.

    Everything that can be checked against the :class:`CouplingInterface` is
    checked here; the physics, regions and materials are checked by the model.

    Parameters
    ----------
    label : Identifier
        Name of this coupling in the model (``joule``).
    interface : CouplingInterface
        The coupling being set up.
    bindings : tuple of (Identifier, Identifier)
        Each role that takes one physics and the label of the physics bound to it;
        every such role exactly once, unless it is optional.
    regions : tuple of Identifier, optional
        Where the coupling acts, no repeats; empty (the default) means where
        every bound physics applies.
    parameters : Parameters, optional
        Values of the interface's parameters.
    members : tuple of (Identifier, str, Identifier), optional
        For the roles that take several physics: role, key and physics label; each
        key once in its role.
    data : CouplingData, optional
        The data file, for an interface that has one.

    Raises
    ------
    InvariantViolationError
        If a role is unknown, missing or bound twice, a physics is bound twice,
        a region repeats, the data file is missing, or a parameter is missing,
        unknown or out of bounds.
    UnitError
        If a parameter has the wrong dimension.
    """

    label: Identifier
    interface: CouplingInterface
    bindings: tuple[tuple[Identifier, Identifier], ...]
    regions: tuple[Identifier, ...] = ()
    parameters: Parameters = field(default_factory=Parameters)
    members: tuple[tuple[Identifier, str, Identifier], ...] = ()
    data: CouplingData | None = None

    def __post_init__(self) -> None:
        """Validate the setup against its interface."""
        for attr in ("bindings", "regions", "members"):
            object.__setattr__(self, attr, tuple(getattr(self, attr)))
        where = f"coupling {self.label}"
        self._check_roles(where)
        labels = [slot.physics for slot in self.slots]
        if repeated := _repeated(labels):
            places = [slot.name for slot in self.slots if str(slot.physics) in repeated]
            msg = (
                f"{where} binds physics {', '.join(repeated)} to more than one role: "
                f"{', '.join(places)}"
            )
            raise InvariantViolationError(msg)
        if repeated := _repeated(self.regions):
            msg = f"{where} lists regions more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        wanted = self.interface.data_file
        if (wanted is None) != (self.data is None):
            msg = (
                f"{where}: {self.interface.name} reads no data file"
                if wanted is None
                else f"{where}: missing {wanted.parameter}, the file it reads"
            )
            raise InvariantViolationError(msg)
        check_parameters(self.parameters, self.interface.parameters, context=where)

    def _check_roles(self, where: str) -> None:
        """Every role known, bound in its own way, once, and none missing."""
        roles = [role for role, _ in self.bindings]
        grouped = [role for role, _, _ in self.members]
        known = {role.name: role for role in self.interface.roles}
        unknown = [r for r in dict.fromkeys((*roles, *grouped)) if r not in known]
        if unknown:
            msg = (
                f"{where}: {self.interface.name} has no role {_listing(unknown)}; "
                f"roles: {_listing(known)}"
            )
            if len(unknown) == 1:
                msg += _hint(unknown[0], known)
            raise InvariantViolationError(msg)
        for role in roles:
            if known[role].several:
                msg = (
                    f"{where}: role {role} takes several physics, each under its name: "
                    f"{role}: {{name: physics label, ...}}"
                )
                raise InvariantViolationError(msg)
        for role in grouped:
            if not known[role].several:
                msg = f"{where}: role {role} takes one physics, not several"
                raise InvariantViolationError(msg)
        if repeated := _repeated(roles):
            msg = f"{where} binds roles more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        if repeated := _repeated(f"{role}.{key}" for role, key, _ in self.members):
            msg = f"{where} binds more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        missing = [
            role.name
            for role in self.interface.roles
            if not role.optional and role.name not in roles and role.name not in grouped
        ]
        if missing:
            msg = f"{where}: role {_listing(missing)} is not bound to a physics"
            raise InvariantViolationError(msg)

    @property
    def slots(self) -> tuple[RoleSlot, ...]:
        """Every bound physics with its role, in the order of the interface's roles."""
        found: list[RoleSlot] = []
        for role in self.interface.roles:
            found += [RoleSlot(role, label) for name, label in self.bindings if name == role.name]
            found += [
                RoleSlot(role, label, key)
                for name, key, label in self.members
                if name == role.name
            ]
        return tuple(found)

    def members_of(self, role: Identifier | str) -> dict[str, Identifier]:
        """Return the physics labels of a role of several physics, by key."""
        return {key: label for name, key, label in self.members if str(name) == str(role)}

    def binds(self, role: Identifier | str) -> bool:
        """Whether some physics is bound to a role."""
        return any(str(slot.role.name) == str(role) for slot in self.slots)

    def physics_of(self, role: Identifier | str) -> Identifier:
        """Return the label of the physics bound to a role, or to a slot (``species.A``).

        Raises
        ------
        InvariantViolationError
            If the coupling has no such role, or it is not bound.
        """
        for slot in self.slots:
            if slot.name == str(role):
                return slot.physics
        msg = f"coupling {self.label} has no role {str(role)!r}"
        raise InvariantViolationError(msg)

    @property
    def physics(self) -> tuple[Identifier, ...]:
        """Labels of the bound physics, in the order of the interface's roles."""
        return tuple(slot.physics for slot in self.slots)

    @property
    def written_slots(self) -> tuple[RoleSlot, ...]:
        """The bound physics whose equations the coupling writes into, by role of ``writes``."""
        return tuple(
            slot for name in self.interface.writes for slot in self.slots if slot.role.name == name
        )

    @property
    def targets(self) -> tuple[Identifier, ...]:
        """Labels of the physics whose equations the coupling writes into."""
        return tuple(slot.physics for slot in self.written_slots)

    def findings(self) -> tuple[Finding, ...]:
        """Return what the interface's rules find in this setup."""
        return tuple(finding for rule in self.interface.rules for finding in rule(self))


def _hint(wanted: object, valid: Iterable[object]) -> str:
    """``; did you mean ...?`` when a valid name is close to the one written (RNF-11)."""
    hint = did_you_mean(wanted, valid)
    return f"; {hint}" if hint else ""

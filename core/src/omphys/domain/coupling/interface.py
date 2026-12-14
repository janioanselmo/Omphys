"""Couplings between physics: what a coupling module offers and how a model sets it up (ADR 0018).

A coupling module publishes a :class:`CouplingInterface` (entry-point group
``omphys.couplings``): its roles, bound to physics by the fields they solve
(not by physics type, answer 3 of ADR 0018), the roles whose equations it
writes into and the fields it reads. A model binds the roles to its physics
labels in a :class:`CouplingSetup`. Dependences on other physics through
material tables and expressions need no coupling entry (answer 2); only
coupling *terms* (the Joule source) do.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from omphys.domain.physics import FieldVariable, Parameters, ParameterSpec, check_parameters
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity, did_you_mean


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

    Raises
    ------
    InvariantViolationError
        If there is no field, a name repeats, or a property is an identifier.
    UnitError
        If ``residual_unit`` or a field unit is unknown.
    """

    name: Identifier
    fields: tuple[FieldVariable, ...]
    material_properties: tuple[ParameterSpec, ...] = ()
    residual_unit: str | None = None
    physics_types: tuple[Identifier, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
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
        a written role needs the physics bound to every role it reads.
    parameters : tuple of ParameterSpec, optional
        The coupling's own parameters, if any; unique names.
    description : str, optional
        One line.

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

    def __post_init__(self) -> None:
        """Validate the invariants."""
        for attr in ("roles", "writes", "reads", "parameters"):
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
        Each role of the interface and the label of the physics bound to it;
        every role exactly once, no physics in two roles.
    regions : tuple of Identifier, optional
        Where the coupling acts, no repeats; empty (the default) means where
        every bound physics applies.
    parameters : Parameters, optional
        Values of the interface's parameters.

    Raises
    ------
    InvariantViolationError
        If a role is unknown, missing or bound twice, a physics is bound to two
        roles, a region repeats, or a parameter is missing, unknown or out of
        bounds.
    UnitError
        If a parameter has the wrong dimension.
    """

    label: Identifier
    interface: CouplingInterface
    bindings: tuple[tuple[Identifier, Identifier], ...]
    regions: tuple[Identifier, ...] = ()
    parameters: Parameters = field(default_factory=Parameters)

    def __post_init__(self) -> None:
        """Validate the setup against its interface."""
        object.__setattr__(self, "bindings", tuple(self.bindings))
        object.__setattr__(self, "regions", tuple(self.regions))
        where = f"coupling {self.label}"
        roles = [role for role, _ in self.bindings]
        unknown = [r for r in roles if r not in {x.name for x in self.interface.roles}]
        if unknown:
            msg = (
                f"{where}: {self.interface.name} has no role {_listing(unknown)}; "
                f"roles: {_listing(r.name for r in self.interface.roles)}"
            )
            if len(unknown) == 1:
                msg += _hint(unknown[0], (r.name for r in self.interface.roles))
            raise InvariantViolationError(msg)
        if repeated := _repeated(roles):
            msg = f"{where} binds roles more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        missing = [r.name for r in self.interface.roles if r.name not in roles]
        if missing:
            msg = f"{where}: role {_listing(missing)} is not bound to a physics"
            raise InvariantViolationError(msg)
        if repeated := _repeated(label for _, label in self.bindings):
            msg = f"{where} binds physics {', '.join(repeated)} to more than one role"
            raise InvariantViolationError(msg)
        if repeated := _repeated(self.regions):
            msg = f"{where} lists regions more than once: {', '.join(repeated)}"
            raise InvariantViolationError(msg)
        check_parameters(self.parameters, self.interface.parameters, context=where)

    def physics_of(self, role: Identifier | str) -> Identifier:
        """Return the label of the physics bound to a role.

        Raises
        ------
        InvariantViolationError
            If the coupling has no such role.
        """
        for name, label in self.bindings:
            if str(name) == str(role):
                return label
        msg = f"coupling {self.label} has no role {str(role)!r}"
        raise InvariantViolationError(msg)

    @property
    def physics(self) -> tuple[Identifier, ...]:
        """Labels of the bound physics, in the order of the interface's roles."""
        return tuple(self.physics_of(role.name) for role in self.interface.roles)

    @property
    def targets(self) -> tuple[Identifier, ...]:
        """Labels of the physics whose equations the coupling writes into."""
        return tuple(self.physics_of(role) for role in self.interface.writes)


def _hint(wanted: object, valid: Iterable[object]) -> str:
    """``; did you mean ...?`` when a valid name is close to the one written (RNF-11)."""
    hint = did_you_mean(wanted, valid)
    return f"; {hint}" if hint else ""

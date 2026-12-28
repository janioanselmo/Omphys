"""Field variables solved by a physics, and their initial values."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import Enum

from omphys.domain.expressions import Dependence, Expression, Variable
from omphys.domain.shared import (
    Dimension,
    Identifier,
    InvariantViolationError,
    Quantity,
    UnknownEntityError,
    did_you_mean,
    si_symbol,
)
from omphys.domain.shared.quantity import si_unit_of, unit_dimension
from omphys.domain.shared.titles import check_title

RIGID = "rigid"
"""Flag of a mode at zero frequency that is a motion of the whole body."""

TIME_ORDERS = (0, 1, 2)
"""Orders of the highest time derivative a field may have (ADR 0028)."""


class FieldRank(Enum):
    """Tensor rank of a field.

    Attributes
    ----------
    SCALAR
        One value per point (temperature, electric potential).
    VECTOR
        One vector per point (displacement, velocity).
    """

    SCALAR = "scalar"
    VECTOR = "vector"


@dataclass(frozen=True, slots=True)
class FieldVariable:
    """A field a physics solves for.

    Parameters
    ----------
    name : Identifier
        Field name (e.g. ``temperature``), also used in outputs.
    unit : str
        Any unit with the field's dimension (e.g. ``"K"``).
    rank : FieldRank, optional
        Scalar (default) or vector.
    description : str, optional
        One line.
    initial_varies_in : frozenset of Dependence, optional
        What an initial value given as an expression or a table may depend on
        (ADR 0015); empty by default: only constants.
    time_order : int, optional
        Order of the highest time derivative of the field in its equation
        (ADR 0028): 1 (the default) for a diffusion-type field such as a
        temperature, whose ``mass`` form multiplies ``du/dt`` and whose
        eigenvalue steps give decay rates in 1/s; 2 for an inertial field such
        as a displacement, whose ``mass`` form multiplies ``d2u/dt2`` and whose
        eigenfrequency steps give natural frequencies in Hz; 0 for an algebraic
        field, without a time derivative of its own, solved together with an
        evolving one (the pressure of an incompressible flow, ADR 0033): it needs
        no initial value.
    rate_name : Identifier, optional
        Name of the field's first time derivative as an initial value of a
        second-order field (ADR 0028), e.g. ``velocity`` for a displacement;
        ``<name>_rate`` when not given. Only for ``time_order`` 2.
    divergence_free : bool, optional
        Whether the equations of a vector field make its divergence zero (the
        velocity of an incompressible flow). The discrete field is so only weakly,
        so a physics that is carried by it leaves out terms with its divergence
        instead of adding the discrete error (ADR 0063).
    title : str, optional
        What a person reads for ``name``; made from it when empty.
    zero_mode : str, optional
        What a mode of the field at zero frequency is, one word, the flag it gets (ADR 0051):
        ``"rigid"`` by default, a motion of the whole body; ``"static"`` for an electrostatic
        field.

    Raises
    ------
    UnitError
        If ``unit`` is unknown.
    InvariantViolationError
        If ``time_order`` is not 0, 1 or 2, a first-order field names a rate, or a
        scalar field is said to be divergence-free.
    """

    name: Identifier
    unit: str
    rank: FieldRank = FieldRank.SCALAR
    description: str = ""
    initial_varies_in: frozenset[Dependence] = field(default_factory=frozenset)
    time_order: int = 1
    rate_name: Identifier | None = None
    divergence_free: bool = False
    title: str = ""
    zero_mode: str = RIGID

    def __post_init__(self) -> None:
        """Validate the invariants."""
        check_title(self.title, f"field {self.name}")
        if not self.zero_mode.isidentifier():
            msg = f"field {self.name}: zero_mode must be one word, got {self.zero_mode!r}"
            raise InvariantViolationError(msg)
        object.__setattr__(self, "initial_varies_in", frozenset(self.initial_varies_in))
        Quantity.of(1, self.unit)  # raises UnitError if the unit is unknown
        if type(self.time_order) is not int or self.time_order not in TIME_ORDERS:
            msg = f"field {self.name}: time_order must be 0, 1 or 2, got {self.time_order!r}"
            raise InvariantViolationError(msg)
        if self.rate_name is not None and self.time_order != 2:
            msg = f"field {self.name}: only a second-order field has an initial rate"
            raise InvariantViolationError(msg)
        if self.divergence_free and self.rank is not FieldRank.VECTOR:
            msg = f"field {self.name}: only a vector field can be divergence-free"
            raise InvariantViolationError(msg)

    @property
    def rate(self) -> Identifier | None:
        """Name of the initial first time derivative (``velocity``), for second-order fields.

        ``None`` for a first-order field, whose rate follows from its equation.
        """
        if self.time_order != 2:
            return None
        return self.rate_name or Identifier(f"{self.name}_rate")

    @property
    def si_unit(self) -> str:
        """SI base unit of the field (``"kg*m**2/A/s**3"``), the form the code compares."""
        return si_unit_of(self.unit)

    @property
    def si_symbol(self) -> str:
        """SI unit of the field by the name of the derived unit (``"V"``), for outputs.

        See :func:`~omphys.domain.shared.units.si_symbol`; the values stay in SI.
        """
        return si_symbol(self.unit)

    @property
    def dimension(self) -> Dimension:
        """Dimension of the field."""
        return unit_dimension(self.unit)


COMPONENTS = ("x", "y", "z", "r")
"""Names a component of a vector initial value may carry (``displacement_x``): the coordinate
names of every space; which apply depends on the model's space."""


def vector_components(
    variables: Iterable[FieldVariable], coordinates: Iterable[str]
) -> tuple[FieldVariable, ...]:
    """Return the components of the vector fields, as scalar fields (ADR 0063).

    ``<field>_<coordinate>`` for each vector field and each coordinate of the
    model's space, in the order of the coordinates (``velocity_x``,
    ``velocity_y``; ``velocity_r``, ``velocity_z`` on axisymmetric models). They
    are names under which the expressions of the other physics read the field,
    not fields that are solved.
    """
    names = tuple(coordinates)
    return tuple(
        FieldVariable(
            Identifier(f"{variable.name}_{name}"),
            variable.unit,
            description=f"Component of {variable.name} along {name}.",
        )
        for variable in variables
        if variable.rank is FieldRank.VECTOR
        for name in names
    )


def components_read(
    values: Mapping[str, object], fields: Iterable[FieldVariable]
) -> tuple[FieldVariable, tuple[str, ...]] | None:
    """Return the vector field that values given by coordinate read as it is (ADR 0063).

    Parameters
    ----------
    values : mapping of str to object
        Parameter values by the coordinate they are along, e.g. the components of a
        velocity.
    fields : iterable of FieldVariable
        The fields of the other physics.

    Returns
    -------
    tuple of (FieldVariable, tuple of str) or None
        The first vector field of which a value is exactly the component along its own
        coordinate (``x: velocity_x``), and the coordinates where that holds; ``None``
        without one. An expression that does more than name the component does not count.
    """
    names = {
        coordinate: value.root.name
        for coordinate, value in values.items()
        if isinstance(value, Expression) and isinstance(value.root, Variable)
    }
    for variable in fields:
        if variable.rank is not FieldRank.VECTOR:
            continue
        along = tuple(c for c, name in names.items() if name == f"{variable.name}_{c}")
        if along:
            return variable, along
    return None


def divergence_text(degree: int, field: str, carrier: int, consequence: str) -> str | None:
    """Say that a carried field has too high a degree for its velocity (ADR 0063).

    The velocity of an incompressible flow of degree k (Taylor-Hood) has a divergence
    orthogonal to the polynomials of degree k - 1 only, those of its pressure. A field of
    at most that degree keeps both its global balance and a constant state exactly; one of a
    higher degree keeps one of them.

    Parameters
    ----------
    degree : int
        Degree of the carried field.
    field : str
        Name of the velocity.
    carrier : int
        Degree of the velocity.
    consequence : str
        What is then only approximate.

    Returns
    -------
    str or None
        ``None`` when the degree is low enough.
    """
    if degree < carrier:
        return None
    return (
        f"elements of degree {degree} carried by a {field} of degree {carrier}, whose "
        f"divergence is zero only against degree {carrier - 1}: {consequence}; degree "
        f"{carrier - 1} here, or {degree + 1} for the {field}, makes it exact"
    )


@dataclass(frozen=True, slots=True)
class InitialTarget:
    """What an initial value sets: a field or its rate, whole or one component (ADR 0028).

    Parameters
    ----------
    name : Identifier
        The name the value is given under (``displacement``, ``velocity_z``).
    variable : FieldVariable
        The field it belongs to.
    rate : bool, optional
        Whether it is the field's first time derivative (a second-order field's
        velocity), in the field's unit per second.
    component : str, optional
        The coordinate name of one component of a vector field; ``None`` for
        the whole field (every component, for a vector).
    """

    name: Identifier
    variable: FieldVariable
    rate: bool = False
    component: str | None = None

    @property
    def unit(self) -> str:
        """Unit of the value: the field's, or the field's per second for a rate."""
        return f"({self.variable.unit})/s" if self.rate else self.variable.unit

    @property
    def initial_varies_in(self) -> frozenset[Dependence]:
        """What an expression may depend on: as for the field (ADR 0015)."""
        return self.variable.initial_varies_in

    @property
    def quantity(self) -> tuple[Identifier, bool]:
        """The field and whether it is the rate: what whole and component values share."""
        return self.variable.name, self.rate


def initial_target(variables: tuple[FieldVariable, ...], name: Identifier | str) -> InitialTarget:
    """Resolve an initial value's name against the fields of a physics.

    ``<field>`` sets a field (every component of a vector), ``<field>_<axis>`` one
    component of a vector field (``axis`` one of :data:`COMPONENTS`), and for a
    second-order field its :attr:`FieldVariable.rate` (``velocity``,
    ``velocity_<axis>``) sets the initial first time derivative (ADR 0028).

    Raises
    ------
    UnknownEntityError
        If the name sets none of these.
    """
    wanted = str(name)
    for variable in variables:
        bases = [(str(variable.name), False)]
        if variable.rate is not None:
            bases.append((str(variable.rate), True))
        for base, rate in bases:
            if wanted == base:
                return InitialTarget(Identifier(wanted), variable, rate)
            axis = wanted.removeprefix(f"{base}_")
            if variable.rank is FieldRank.VECTOR and axis != wanted and axis in COMPONENTS:
                return InitialTarget(Identifier(wanted), variable, rate, axis)
    accepted = []
    for variable in variables:
        for named in (variable.name, variable.rate):
            if named is None:
                continue
            accepted.append(str(named))
            if variable.rank is FieldRank.VECTOR:
                accepted.append(f"{named}_<{'|'.join(COMPONENTS)}>")
    msg = f"no field {wanted!r}: initial values are given for " + ", ".join(accepted)
    if hint := did_you_mean(wanted, accepted):
        msg += f"; {hint}"
    raise UnknownEntityError(msg)


@dataclass(frozen=True, slots=True)
class InitialCondition:
    """Initial value of a field, for transient studies.

    Parameters
    ----------
    variable : Identifier
        Name of the field.
    value : Quantity or Expression
        Initial value; a temperature in °C is absolute here (37 °C → 310.15 K).
        An expression or a table is accepted where the field's
        ``initial_varies_in`` allows it (ADR 0015).
    """

    variable: Identifier
    value: Quantity | Expression

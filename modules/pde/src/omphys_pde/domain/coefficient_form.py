r"""A scalar PDE in coefficient or general form, written in the model file (ADR 0026).

For one scalar field :math:`u` (unit :math:`[u]`, the model's ``unit``) the
physics solves, in its regions,

.. math::

    e_a \frac{\partial^2 u}{\partial t^2} + d_a \frac{\partial u}{\partial t}
    + \nabla \cdot (-c \nabla u - \alpha u + \gamma) + \beta \cdot \nabla u + a u = f

with every term in the equation's unit :math:`[f]` (``source_unit``), so the
unit of each coefficient follows from the two (the coefficient form's usual rule, ADR 0026 U2):

==========================  ======  =====================  =========
Key                         Symbol  Unit                   Shape
==========================  ======  =====================  =========
``mass``                    e_a     [f]·s²/[u]             scalar
``damping``                 d_a     [f]·s/[u]              scalar
``diffusion``               c       [f]·m²/[u]             scalar, diagonal or matrix
``conservative_convection`` alpha      [f]·m/[u]              vector
``conservative_source``     gamma      [f]·m                  vector
``convection``              β       [f]·m/[u]              vector
``absorption``              a       [f]/[u]                scalar
``source``                  f       [f]                    scalar
==========================  ======  =====================  =========

The **general form** (``form: general``) writes the flux and the source
directly, as expressions of :math:`x, t, u` and :math:`\nabla u` (``diff``),
with an optional conserved quantity :math:`S(u)` whose rate is the time term:

.. math::

    e_a \frac{\partial^2 u}{\partial t^2} + d_a \frac{\partial u}{\partial t}
    + \frac{\partial S(u)}{\partial t} + \nabla \cdot \Gamma = F

==========================  ======  =====================  =========
Key                         Symbol  Unit                   Shape
==========================  ======  =====================  =========
``mass``                    e_a     [f]·s²/[u]             scalar
``damping``                 d_a     [f]·s/[u]              scalar
``flux``                    Gamma   [f]·m                  vector
``source``                  F       [f]                    scalar
``storage``                 S       [f]·s                  scalar
==========================  ======  =====================  =========

The **weak form** (``form: weak``, ADR 0026 section 9) writes the integrand
directly, in the usual weak-form sign convention: the contributions sum to zero,

.. math::

    \sum \int_\Omega W \, dx + \sum \int_{\Gamma} W_b \, ds = 0,

with ``test(u)`` the test function (dimension :math:`[u]`), so a domain
contribution ``weak`` has the unit :math:`[f] \cdot [u]` and a boundary one (the
condition ``weak_contribution``) :math:`[f] \cdot \text{m} \cdot [u]`. Each
additive term must hold the test function exactly once (the expression checker
proves it, ADR 0015 note). The time terms are not written in ``weak``: they
are ``damping``, ``storage`` (and ``mass``) under ``coefficients:``, with the
meaning they have in the general form. ``by_region`` is not available.

``storage`` may depend on space and on the physics' own field (not on time,
not on ``diff``, not on other physics' fields); it is the conservative way to
write a time term that depends on the field (ADR 0024's ``storage``: the time
scheme takes :math:`(S(u^{n+1}) - S(u^n)) / \Delta t`). In both forms the
coefficients sit under ``coefficients:`` (and ``by_region``).

Boundary conditions: ``dirichlet`` (:math:`u = r`, the parameter is named after
the field) and ``flux``, :math:`-\mathbf{n} \cdot \Gamma = g - q u` with
:math:`\Gamma = -c \nabla u - \alpha u + \gamma` (``flux`` :math:`g` in [f]·m,
an *inward* flux, and ``absorption`` :math:`q` in [f]·m/[u]). A boundary
without a condition has zero flux.

Coefficients (except ``storage``) may read the fields of other physics and
their derivatives, ``diff(T, x)``: a system of equations is several ``pde``
physics reading one another's fields, which the model groups and solves
segregated or monolithic (ADR 0018; ADR 0026, PR 7).

``configure`` reads the ``equation`` block into a :class:`CoefficientForm` (the
specification the FEniCSx formulation reads) and generates the physics
interface; constants are checked here, expressions by a rule of the interface
(they may read the fields of other physics, known only to the setup). Pure
Python: never imports the FEM engine.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from omphys.domain.expressions import (
    COORDINATES,
    FUNCTIONS,
    TIME,
    Call,
    Dependence,
    Expression,
    Node,
    Variable,
    is_zero,
)
from omphys.domain.expressions.nodes import children
from omphys.domain.geometry import Space
from omphys.domain.model import SimulationModel
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    ConfigurablePhysics,
    ConfiguredPhysics,
    EquationBlock,
    EquationValue,
    FieldVariable,
    Finding,
    ParameterSpec,
    ParameterValue,
    PhysicsInterface,
    PhysicsSetup,
    Placement,
    SettingsError,
    Severity,
    ValuePath,
)
from omphys.domain.shared import (
    DomainError,
    Identifier,
    InvariantViolationError,
    Quantity,
    did_you_mean,
    si_symbol,
)
from omphys.domain.study import Buckling, Eigenfrequency, Prestress, Step, Transient

NAME = Identifier("pde")
"""Physics type of the module."""

FLOWS = (Identifier("flow"),)
"""The boundary flow of every ``pde`` physics, whatever its field."""

FORMS = ("coefficient", "general", "weak")
"""Forms a model may write (ADR 0026; ``weak`` from PR 8)."""

KEYS = ("form", "field", "unit", "source_unit", "coefficients", "by_region", "weak")
"""Keys of the ``equation`` block (all forms)."""

FORM_KEYS = {
    "coefficient": ("form", "field", "unit", "source_unit", "coefficients", "by_region"),
    "general": ("form", "field", "unit", "source_unit", "coefficients", "by_region"),
    "weak": ("form", "field", "unit", "source_unit", "weak", "coefficients"),
}
"""Keys of the ``equation`` block, by form."""

RESERVED = frozenset({*COORDINATES, TIME, "pi", "test", "diff", *FUNCTIONS})
"""Names a field may not take: coordinates, time, constants and function names."""

SPACE = frozenset({Dependence.SPACE})
SPACE_TIME = frozenset({Dependence.SPACE, Dependence.TIME})
ANY = frozenset({Dependence.SPACE, Dependence.TIME, Dependence.FIELD})
SPACE_FIELD = frozenset({Dependence.SPACE, Dependence.FIELD})

DEGREES = (1, 2, 3)
"""Lagrange degrees offered; each is verified by MMS (ADR 0017)."""


@dataclass(frozen=True, slots=True)
class Coefficient:
    """What a coefficient of the coefficient form is.

    Parameters
    ----------
    name : str
        Key in the model file.
    symbol : str
        The coefficient form's usual symbol, shown in messages and documentation.
    shape : str
        ``scalar``, ``vector`` (one entry per coordinate) or ``tensor``
        (a scalar, a diagonal list or a full matrix).
    length : str
        Power of the metre and second multiplying ``[f]`` (e.g. ``m**2``), ``1`` if none.
    per_field : bool
        Whether the unit is divided by ``[u]`` (the term multiplies the field).
    varies_in : frozenset of Dependence
        What an expression may depend on.
    description : str
        One line.
    """

    name: str
    symbol: str
    shape: str
    length: str
    per_field: bool
    varies_in: frozenset[Dependence]
    description: str

    @property
    def formula(self) -> str:
        """The unit as a rule, e.g. ``source_unit * m**2 / unit``."""
        text = "source_unit"
        if self.length != "1":
            text += f" * {self.length}"
        if self.per_field:
            text += " / unit"
        return text


COEFFICIENTS = (
    Coefficient("mass", "e_a", "scalar", "s**2", True, SPACE, "Mass: multiplies d²u/dt²."),
    Coefficient("damping", "d_a", "scalar", "s", True, SPACE, "Damping: multiplies du/dt."),
    Coefficient("diffusion", "c", "tensor", "m**2", True, ANY, "Diffusion: flux -c grad u."),
    Coefficient("conservative_convection", "alpha", "vector", "m", True, ANY, "Flux -alpha u."),
    Coefficient("conservative_source", "gamma", "vector", "m", False, ANY, "Flux +gamma."),
    Coefficient("convection", "beta", "vector", "m", True, ANY, "Term beta . grad u."),
    Coefficient("absorption", "a", "scalar", "1", True, ANY, "Term a u."),
    Coefficient("source", "f", "scalar", "1", False, ANY, "Right-hand side f."),
)
BY_NAME = {c.name: c for c in COEFFICIENTS}
"""Coefficients of the coefficient form, by name."""

GENERAL = (
    COEFFICIENTS[0],
    COEFFICIENTS[1],
    Coefficient("flux", "Gamma", "vector", "m", False, ANY, "Flux Gamma: the term div Gamma."),
    Coefficient("source", "F", "scalar", "1", False, ANY, "Right-hand side F."),
    Coefficient(
        "storage", "S", "scalar", "s", False, SPACE_FIELD, "Stored quantity: the term dS/dt."
    ),
)
"""Coefficients of the general form (ADR 0026, PR 6)."""

WEAK = Coefficient(
    "weak", "W", "scalar", "1", False, ANY, "Weak contribution W: the terms sum to zero."
)
"""A domain contribution of the weak form; its unit is ``source_unit * unit`` (ADR 0026)."""

TABLES = {
    "coefficient": {c.name: c for c in COEFFICIENTS},
    "general": {c.name: c for c in GENERAL},
    "weak": {c.name: c for c in (GENERAL[0], GENERAL[1], GENERAL[4])},
}
"""Coefficients by form and name (the weak form keeps only the time terms)."""

SPATIAL = {
    "coefficient": ("diffusion", "conservative_convection"),
    "general": ("flux",),
    "weak": (),
}
"""Coefficients of which at least one must act on every region (well-posedness), by form."""

type CoefficientValue = (
    ParameterValue | tuple[ParameterValue, ...] | tuple[tuple[ParameterValue, ...], ...]
)
"""A scalar, a vector (one value per coordinate) or a matrix (rows)."""


def _si(unit: str) -> str:
    """SI base unit of ``unit`` as a difference (so ``degC`` is ``K``); ``1`` if dimensionless."""
    return Quantity.of(1, unit, difference=True).si_unit or "1"


@dataclass(frozen=True, slots=True)
class Coefficients:
    """Coefficients by name; omitted ones are zero.

    Parameters
    ----------
    entries : tuple of (str, CoefficientValue)
        Values by coefficient name, in the order of the file.
    """

    entries: tuple[tuple[str, CoefficientValue], ...] = ()

    def get(self, name: str) -> CoefficientValue | None:
        """Return a coefficient, or ``None`` if it was not given."""
        return next((value for key, value in self.entries if key == name), None)

    def __contains__(self, name: object) -> bool:
        """Whether the coefficient was given."""
        return any(key == name for key, _ in self.entries)

    def merged(self, overrides: Coefficients) -> Coefficients:
        """Return these coefficients with those of ``overrides`` replacing them."""
        names = {key for key, _ in overrides.entries}
        kept = tuple((k, v) for k, v in self.entries if k not in names)
        return Coefficients(kept + overrides.entries)


@dataclass(frozen=True, slots=True)
class RegionCoefficients:
    """Coefficients that replace those of the equation on some regions (``by_region``).

    Parameters
    ----------
    regions : tuple of Identifier
        Where they apply.
    coefficients : Coefficients
        The replacements; the other coefficients keep the equation's values.
    """

    regions: tuple[Identifier, ...]
    coefficients: Coefficients


@dataclass(frozen=True, slots=True)
class CoefficientForm:
    """The specification of a ``pde`` physics, in coefficient or general form.

    Parameters
    ----------
    field : Identifier
        Name of the unknown.
    unit : str
        Unit of the field, ``[u]``.
    source_unit : str
        Unit of every term of the equation, ``[f]``.
    coefficients : Coefficients
        Coefficients of the equation.
    by_region : tuple of RegionCoefficients, optional
        Replacements on some regions; a region appears at most once.
    form : str, optional
        ``coefficient`` (the default), ``general`` or ``weak``: which
        coefficients exist.
    weak : tuple of Expression, optional
        The domain contributions of the weak form, in the usual sign
        convention (they sum to zero with the boundary ones).
    """

    field: Identifier
    unit: str
    source_unit: str
    coefficients: Coefficients
    by_region: tuple[RegionCoefficients, ...] = ()
    form: str = "coefficient"
    weak: tuple[Expression, ...] = ()

    @property
    def table(self) -> dict[str, Coefficient]:
        """The coefficients of this form, by name."""
        return TABLES[self.form]

    def info(self, name: str) -> Coefficient:
        """Return what a coefficient (or ``weak``) is."""
        return WEAK if name == "weak" else self.table[name]

    def unit_of(self, name: str) -> str:
        """Return the unit of a coefficient in SI base units (``m**2/s`` for a diffusivity).

        ``weak`` (a domain contribution of the weak form) has ``source_unit * unit``.
        """
        if name == "weak":
            return f"({_si(self.source_unit)})*({_si(self.unit)})"
        info = self.table[name]
        unit = f"({_si(self.source_unit)})*{info.length}"
        return f"{unit}/({_si(self.unit)})" if info.per_field else unit

    @property
    def condition_flux_unit(self) -> str:
        """Unit of the boundary flux ``g``: ``[f]·m``."""
        return f"({_si(self.source_unit)})*m"

    @property
    def condition_weak_unit(self) -> str:
        """Unit of a boundary weak contribution: ``[f]·m·[u]``."""
        return f"({_si(self.source_unit)})*m*({_si(self.unit)})"

    @property
    def condition_absorption_unit(self) -> str:
        """Unit of the boundary absorption ``q``: ``[f]·m/[u]``."""
        return f"({_si(self.source_unit)})*m/({_si(self.unit)})"

    def flow_unit(self, measure_unit: str) -> str:
        """SI unit of the boundary flow, ``[f]·m`` times the boundary measure (m², m or 1).

        Written with the named SI units for the run manifest (``W/m``, not
        ``kg*m/s**3``; :func:`~omphys.domain.shared.si_symbol`); ``1`` if dimensionless.
        """
        return si_symbol(f"({_si(self.source_unit)})*m*{measure_unit}") or "1"

    def given(self, name: str) -> bool:
        """Whether a coefficient is given anywhere (equation or ``by_region``)."""
        return name in self.coefficients or any(
            name in entry.coefficients for entry in self.by_region
        )

    @property
    def inertial(self) -> bool:
        """Whether ``mass`` (e_a) is given and not a constant zero (a second-order field)."""
        return any(
            name == "mass" and not (isinstance(value, Quantity) and value.si_value == 0)
            for _, name, value in self.values()
        )

    @property
    def symmetric(self) -> bool:
        """Whether the spatial terms surely come from an energy, in every region.

        ``diffusion`` is then a symmetric matrix, and ``convection`` and
        ``conservative_convection`` are the same.
        """
        merged = [self.coefficients.merged(entry.coefficients) for entry in self.by_region]
        for given in (self.coefficients, *merged):
            matrix = given.get("diffusion")
            if isinstance(matrix, tuple) and isinstance(matrix[0], tuple):
                size = range(len(matrix))
                if any(not _alike(matrix[i][j], matrix[j][i]) for i in size for j in range(i)):
                    return False
            one, other = (_flat(given.get(n) or ()) for n in CONVECTIONS)
            size = range(max(len(one), len(other)))
            if any(not _alike(*(v[i] if v else None for v in (one, other))) for i in size):
                return False
        return True

    def separated(self) -> tuple[tuple[str, CoefficientForm], ...]:
        """Return the equation term by term, for ``omphys verify --per-term`` (ADR 0026).

        ``diffusion`` alone first, then ``diffusion`` with each other spatial
        coefficient (the diffusion keeps every variant well posed); ``mass``
        and ``damping`` are left out (a verification is stationary). Empty
        without ``diffusion``, with ``by_region`` entries, when diffusion is
        the only term, or in the general form (its flux is one expression).
        """
        diffusion = self.coefficients.get("diffusion")
        if self.form != "coefficient" or diffusion is None or self.by_region:
            return ()
        others = [
            (name, value)
            for name, value in self.coefficients.entries
            if name not in ("diffusion", "mass", "damping")
        ]
        if not others:
            return ()
        base: tuple[tuple[str, CoefficientValue], ...] = (("diffusion", diffusion),)
        variants = [("diffusion", replace(self, coefficients=Coefficients(base)))]
        for item in others:
            variants.append((item[0], replace(self, coefficients=Coefficients((*base, item)))))
        return tuple(variants)

    def record(self, setup: PhysicsSetup) -> dict[str, object]:
        """Return the equation as solved, for the run manifest (ADR 0026, section 7).

        Every coefficient as written, with its symbol, its SI unit and the
        form its term goes to: ``a`` (bilinear, assembled once), ``L``
        (right-hand side), ``m`` (the mass form: of ``mass`` when it is
        given and not zero, else of ``damping``), ``c`` (``damping`` next to
        ``mass``, in transient steps), ``N``
        (Newton's residual: the coefficient reads the field, or a bilinear
        one reads time), ``storage`` (the stored quantity of the general form,
        and ``damping`` with it: the time scheme differences
        :math:`d_a u + S(u)`, ADR 0024) or ``none`` (a zero ``mass``, or the
        ``storage`` of a second-order equation, not solved);
        the same for the terms of the ``flux`` conditions; and whether the
        problem is linear (no ``N`` term).
        """
        found: list[str] = []

        def term(value: object, unit: str, where: str) -> dict[str, object]:
            found.append(where)
            return {"value": _written(value), "unit": _si(unit), "term": where}

        def entries(coefficients: Coefficients) -> dict[str, object]:
            return {
                name: {
                    "symbol": self.table[name].symbol,
                    **term(value, self.unit_of(name), self.destination(name, value)),
                }
                for name, value in coefficients.entries
            }

        conditions: list[dict[str, object]] = []
        weak_conditions: list[dict[str, object]] = []
        own = str(self.field)
        for index, bc in enumerate(setup.boundary_conditions):
            if str(bc.type) == "weak_contribution":
                value = bc.parameters.value("contribution")
                weak_conditions.append(
                    {
                        "index": index,
                        "boundaries": [str(b) for b in bc.boundaries],
                        **term(value, self.condition_weak_unit, weak_destination(value, own)),
                    }
                )
            if str(bc.type) != "flux":
                continue
            entry: dict[str, object] = {
                "index": index,
                "boundaries": [str(b) for b in bc.boundaries],
            }
            for name, unit, bilinear in (
                ("flux", self.condition_flux_unit, False),
                ("absorption", self.condition_absorption_unit, True),
            ):
                if name in bc.parameters:
                    value = bc.parameters.value(name)
                    where = destination(value, str(self.field), bilinear=bilinear)
                    entry[name] = term(value, unit, where)
            conditions.append(entry)
        record: dict[str, object] = {
            "form": self.form,
            "field": str(self.field),
            "unit": self.unit,
            "source_unit": self.source_unit,
            "coefficients": entries(self.coefficients),
        }
        if self.form == "weak":
            record["weak"] = [
                term(e, self.unit_of("weak"), weak_destination(e, own)) for e in self.weak
            ]
            if weak_conditions:
                record["weak_conditions"] = weak_conditions
        if self.by_region:
            record["by_region"] = [
                {"regions": [str(r) for r in e.regions], "coefficients": entries(e.coefficients)}
                for e in self.by_region
            ]
        if conditions:
            record["flux_conditions"] = conditions
        record["linear"] = "N" not in found
        return record

    def destination(self, name: str, value: CoefficientValue) -> str:
        """Return where its term goes: ``a``, ``L``, ``m``, ``c``, ``N``, ``storage``, ``none``."""
        if name == "mass":
            return "m" if self.inertial else "none"
        if name in ("damping", "storage") and self.inertial:
            return "c" if name == "damping" else "none"
        if name == "storage" or (name == "damping" and self.given("storage")):
            return "storage"
        if name == "damping":
            return "m"
        return destination(value, str(self.field), bilinear=self.table[name].per_field)

    def values(self) -> Iterator[tuple[ValuePath, str, ParameterValue]]:
        """Every scalar value: its path under the setup, its coefficient and the value."""
        groups: list[tuple[ValuePath, Coefficients]] = [
            (("equation", "coefficients"), self.coefficients)
        ]
        groups += [
            (("equation", "by_region", index, "coefficients"), entry.coefficients)
            for index, entry in enumerate(self.by_region)
        ]
        for base, coefficients in groups:
            for name, value in coefficients.entries:
                yield from _scalars((*base, name), name, value)
        for index, expression in enumerate(self.weak):
            yield ("equation", "weak", index), "weak", expression

    def equation_values(self) -> Iterator[tuple[ValuePath, str, ParameterValue]]:
        """Return :meth:`values`, from which the model orders the solves (ADR 0018)."""
        return self.values()

    def value_regions(
        self, path: ValuePath, regions: tuple[Identifier, ...]
    ) -> tuple[Identifier, ...]:
        """Return the regions where the value at ``path`` (from :meth:`values`) acts.

        A ``by_region`` entry's value acts in the entry's regions; an
        equation's coefficient in the physics' ``regions`` except those whose
        ``by_region`` entry replaces it. The model checks that a field read by
        the value is solved there (ADR 0025, rule 3).
        """
        if len(path) > 2 and path[1] == "by_region":
            entry = self.by_region[int(path[2])]
            return tuple(r for r in regions if r in entry.regions)
        if len(path) > 1 and path[1] == "weak":
            return regions
        name = str(path[2]) if len(path) > 2 else ""
        replaced = {r for e in self.by_region if name in e.coefficients for r in e.regions}
        return tuple(r for r in regions if r not in replaced)


def _flat(value: object) -> list[object]:
    if isinstance(value, tuple):
        return [s for item in value for s in _flat(item)]
    return [value]


def destination(value: object, field: str, *, bilinear: bool) -> str:
    """Return where a term goes: ``N`` if its coefficient reads ``field`` (or, bilinear, time).

    Otherwise ``a`` for a term that multiplies the field and ``L`` for one
    that does not. ``value`` is a scalar, vector or matrix of values. The
    backend assembles ``a`` once, so a bilinear term varying in time goes to
    Newton's residual too.
    """
    expressions = [s for s in _flat(value) if isinstance(s, Expression)]
    if any(field in e.fields for e in expressions):
        return "N"
    if bilinear and any(Dependence.TIME in e.depends_on() for e in expressions):
        return "N"
    return "a" if bilinear else "L"


def weak_destination(value: object, field: str) -> str:
    """Return where a weak contribution goes: ``N`` if it reads ``field``, else ``L``.

    No linearity analysis in the field: a contribution that reads it is
    solved by Newton's method (one iteration if it is linear), ADR 0026 note.
    """
    return "N" if isinstance(value, Expression) and field in value.fields else "L"


def reads_value(expression: Expression, field: str) -> bool:
    """Whether ``expression`` reads ``field`` itself, not only through ``grad`` or ``diff``."""
    stack: list[Node] = [expression.root]
    while stack:
        node = stack.pop()
        if isinstance(node, Variable) and node.name == field:
            return True
        if isinstance(node, Call) and node.function == "grad":
            continue
        stack.extend(children(node))
    return False


def _written(value: object) -> object:
    """Return a value as written: its text, or nested lists of texts."""
    if isinstance(value, tuple):
        return [_written(item) for item in value]
    return str(value)


def _scalars(
    path: ValuePath, name: str, value: CoefficientValue
) -> Iterator[tuple[ValuePath, str, ParameterValue]]:
    if isinstance(value, tuple):
        for index, item in enumerate(value):
            yield from _scalars((*path, index), name, item)
    else:
        yield path, name, value


def spec_of(form: CoefficientForm, name: str) -> ParameterSpec:
    """Return the parameter specification of a coefficient (its unit and dependences)."""
    info = form.info(name)
    return ParameterSpec(
        Identifier(name),
        form.unit_of(name),
        description=info.description,
        varies_in=info.varies_in,
    )


# --------------------------------------------------------------------------- reading


def _text(node: EquationValue | None, path: ValuePath, what: str) -> str:
    if node is None:
        msg = f"{what} is required"
        raise SettingsError(msg, path)
    if not isinstance(node, str):
        msg = f"{what} must be a text, got {node!r}"
        raise SettingsError(msg, path)
    return node


def _unit(node: EquationValue | None, path: ValuePath, what: str) -> str:
    if isinstance(node, int | float) and not isinstance(node, bool) and node == 1:
        return "1"
    text = _text(node, path, f"{what} (a unit, or 1 for a dimensionless one)")
    try:
        Quantity.of(1, text)
    except DomainError as error:
        msg = f"{what}: {error}"
        raise SettingsError(msg, path) from error
    return text


def _scalar(node: EquationValue, path: ValuePath, info: Coefficient) -> ParameterValue:
    if isinstance(node, Expression):
        return node
    if isinstance(node, str):
        try:
            return Quantity.parse(node)
        except DomainError as error:
            msg = f"{info.name} ({info.symbol}): {error}"
            raise SettingsError(msg, path) from error
    if isinstance(node, int | float) and not isinstance(node, bool):
        return Quantity.dimensionless(node)
    msg = (
        f"{info.name} ({info.symbol}) must be a value, such as '1 {info.formula}', "
        f"{{expression: ...}} or {{table: ...}}, got a {type(node).__name__}"
    )
    raise SettingsError(msg, path)


def _coefficient(node: EquationValue, path: ValuePath, info: Coefficient, n: int) -> object:
    if info.shape == "scalar":
        return _scalar(node, path, info)
    if info.shape == "vector":
        if not isinstance(node, tuple) or len(node) != n:
            msg = f"{info.name} ({info.symbol}) is a vector: give a list of {n} values"
            raise SettingsError(msg, path)
        return tuple(_scalar(item, (*path, i), info) for i, item in enumerate(node))
    if not isinstance(node, tuple):  # tensor: a scalar
        return _scalar(node, path, info)
    if len(node) == n and all(not isinstance(item, tuple) for item in node):
        return tuple(_scalar(item, (*path, i), info) for i, item in enumerate(node))
    if len(node) == n and all(isinstance(row, tuple) and len(row) == n for row in node):
        return tuple(
            tuple(_scalar(item, (*path, i, j), info) for j, item in enumerate(row))
            for i, row in enumerate(node)
            if isinstance(row, tuple)
        )
    msg = (
        f"{info.name} ({info.symbol}) must be a scalar, a list of {n} values (a diagonal "
        f"matrix) or a list of {n} lists of {n} values (a full matrix)"
    )
    raise SettingsError(msg, path)


def _check_constants(form: CoefficientForm, path: ValuePath, coefficients: Coefficients) -> None:
    for name, value in coefficients.entries:
        info = form.table[name]
        spec = spec_of(form, name)
        for where, _, scalar in _scalars((*path, name), name, value):
            if isinstance(scalar, Expression):
                continue  # checked by a rule, with the fields of the other physics
            if not scalar.has_dimension_of(spec.unit):
                msg = (
                    f"{name} ({info.symbol}) must have the dimension of {_si(spec.unit)} "
                    f"({info.formula}), got {scalar}"
                )
                raise SettingsError(msg, where)
        _check_positive(info, value, (*path, name))


def _check_positive(info: Coefficient, value: object, path: ValuePath) -> None:
    """Check that a constant diffusion is positive (definite, on a matrix's symmetric part)."""
    if info.name != "diffusion":
        return
    if isinstance(value, Quantity):
        matrix = [[value.si_value]]
    elif isinstance(value, tuple) and all(isinstance(v, Quantity) for v in value):
        matrix = [
            [v.si_value if i == j else 0.0 for j in range(len(value))]
            for i, v in enumerate(value)
            if isinstance(v, Quantity)
        ]
    elif isinstance(value, tuple) and all(
        isinstance(row, tuple) and all(isinstance(v, Quantity) for v in row) for row in value
    ):
        matrix = [[v.si_value for v in row if isinstance(v, Quantity)] for row in value]
    else:
        return  # an expression somewhere: checked when solving
    n = len(matrix)
    symmetric = [[(matrix[i][j] + matrix[j][i]) / 2 for j in range(n)] for i in range(n)]
    if not _positive_definite(symmetric):
        msg = (
            "diffusion (c) must be positive (positive definite for a matrix, on its "
            "symmetric part)"
        )
        raise SettingsError(msg, path)


def _positive_definite(matrix: list[list[float]]) -> bool:
    """Cholesky test of a small symmetric matrix."""
    n = len(matrix)
    low = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            total = matrix[i][j] - sum(low[i][k] * low[j][k] for k in range(j))
            if i == j:
                if total <= 0:
                    return False
                low[i][i] = total**0.5
            else:
                low[i][j] = total / low[j][j]
    return True


def _coefficients(
    node: EquationValue | None, path: ValuePath, space: Space, form: str
) -> Coefficients:
    if node is None:
        return Coefficients()
    if not isinstance(node, EquationBlock):
        msg = "coefficients must be a block of name: value"
        raise SettingsError(msg, path)
    entries: list[tuple[str, CoefficientValue]] = []
    n = len(space.coordinates)
    table = TABLES[form]
    for name in node.keys:
        info = table.get(name)
        if info is None:
            known = ", ".join(f"{c.name} ({c.symbol})" for c in table.values())
            msg = f"unknown coefficient {name!r}; coefficients of the {form} form: {known}"
            if hint := did_you_mean(name, table):
                msg += f"; {hint}"
            raise SettingsError(msg, (*path, name))
        value = node.get(name)
        assert value is not None
        entries.append((name, _coefficient(value, (*path, name), info, n)))  # type: ignore[arg-type]
    return Coefficients(tuple(entries))


def _by_region(
    node: EquationValue | None, space: Space, form: str
) -> tuple[tuple[RegionCoefficients, ...], tuple[tuple[Identifier, ValuePath], ...]]:
    if node is None:
        return (), ()
    path: ValuePath = ("by_region",)
    if not isinstance(node, tuple):
        msg = "by_region must be a list of {regions: [...], coefficients: {...}}"
        raise SettingsError(msg, path)
    entries: list[RegionCoefficients] = []
    named: list[tuple[Identifier, ValuePath]] = []
    seen: set[Identifier] = set()
    for index, item in enumerate(node):
        where = (*path, index)
        if not isinstance(item, EquationBlock):
            msg = "each by_region entry is a block {regions: [...], coefficients: {...}}"
            raise SettingsError(msg, where)
        for key in item.keys:
            if key not in ("regions", "coefficients"):
                msg = f"unknown key {key!r}; by_region entries take regions and coefficients"
                raise SettingsError(msg, (*where, key))
        raw = item.get("regions")
        names = raw if isinstance(raw, tuple) else (raw,)
        if raw is None or not names or not all(isinstance(r, str) for r in names):
            msg = "regions must be a region name or a list of them"
            raise SettingsError(msg, (*where, "regions"))
        try:
            regions = tuple(Identifier(str(r)) for r in names)
        except InvariantViolationError as error:
            raise SettingsError(str(error), (*where, "regions")) from error
        if again := sorted(str(r) for r in regions if r in seen):
            msg = f"region {', '.join(again)} is already in another by_region entry"
            raise SettingsError(msg, (*where, "regions"))
        seen.update(regions)
        named += [(r, ("equation", *where, "regions")) for r in regions]
        coefficients = _coefficients(
            item.get("coefficients"), (*where, "coefficients"), space, form
        )
        entries.append(RegionCoefficients(regions, coefficients))
    return tuple(entries), tuple(named)


def _weak(node: EquationValue | None) -> tuple[Expression, ...]:
    """Read the ``weak`` list: domain contributions, each an ``{expression: ...}``."""
    path: ValuePath = ("weak",)
    if node is None:
        msg = (
            "the weak form needs weak: a list of contributions, such as "
            '[{expression: "-inner(grad(u), grad(test(u)))"}]'
        )
        raise SettingsError(msg, path)
    items = node if isinstance(node, tuple) else (node,)
    if not items:
        raise SettingsError("weak needs at least one contribution", path)
    found: list[Expression] = []
    for index, item in enumerate(items):
        where = (*path, index) if isinstance(node, tuple) else path
        if not isinstance(item, Expression) or item.table is not None:
            msg = (
                "a weak contribution is an expression with the test function, written "
                '{expression: "... test(u) ..."}'
            )
            raise SettingsError(msg, where)
        found.append(item)
    return tuple(found)


def configure(equation: EquationBlock, space: Space) -> ConfiguredPhysics:
    """Read an ``equation`` block (coefficient or general form) and build the physics.

    Raises
    ------
    SettingsError
        With the path inside the block of the first problem found.
    """
    for key in equation.keys:
        if key not in KEYS:
            msg = f"unknown key {key!r}; the equation takes: {', '.join(KEYS)}"
            if hint := did_you_mean(key, KEYS):
                msg += f"; {hint}"
            raise SettingsError(msg, (key,))
    form_name = _text(equation.get("form"), ("form",), "form")
    if form_name not in FORMS:
        msg = f"form {form_name!r} is not available; forms: {', '.join(FORMS)}"
        raise SettingsError(msg, ("form",))
    for key in equation.keys:
        if key not in FORM_KEYS[form_name]:
            allowed = ", ".join(FORM_KEYS[form_name])
            msg = f"{key} is not a key of the {form_name} form; it takes: {allowed}"
            if hint := did_you_mean(key, FORM_KEYS[form_name]):
                msg += f"; {hint}"
            raise SettingsError(msg, (key,))
    name = _text(equation.get("field"), ("field",), "field (the unknown's name)")
    try:
        field = Identifier(name)
    except InvariantViolationError as error:
        raise SettingsError(str(error), ("field",)) from error
    if name in RESERVED or not name.isidentifier():
        msg = (
            f"field {name!r} is not a valid name for an expression variable (letters, digits "
            "and _, not a coordinate, t, pi or a function name)"
        )
        raise SettingsError(msg, ("field",))
    unit = _unit(equation.get("unit"), ("unit",), "unit")
    source_unit = _unit(equation.get("source_unit"), ("source_unit",), "source_unit")
    coefficients = _coefficients(equation.get("coefficients"), ("coefficients",), space, form_name)
    by_region, named = _by_region(equation.get("by_region"), space, form_name)
    weak = _weak(equation.get("weak")) if form_name == "weak" else ()
    form = CoefficientForm(field, unit, source_unit, coefficients, by_region, form_name, weak)
    _check_constants(form, ("coefficients",), coefficients)
    for index, entry in enumerate(by_region):
        _check_constants(form, ("by_region", index, "coefficients"), entry.coefficients)
    return ConfiguredPhysics(interface(form), form, named)


def interface(form: CoefficientForm) -> PhysicsInterface:
    """Generate the physics interface of an equation."""
    field = str(form.field)
    inertial = form.inertial
    timed = inertial or any(form.given(name) for name in ("damping", "storage"))
    return PhysicsInterface(
        name=NAME,
        boundary_flows=FLOWS,
        adaptive_mesh=True,
        adaptive_transient=True,
        description=f"PDE in {form.form} form for {field} [{form.unit}].",
        variables=(
            FieldVariable(
                form.field,
                form.unit,
                description="The unknown of the user's equation.",
                initial_varies_in=SPACE,
                time_order=2 if inertial else 1,
            ),
        ),
        boundary_condition_types=(
            BoundaryConditionType(
                Identifier("dirichlet"),
                BoundaryConditionKind.DIRICHLET,
                (
                    ParameterSpec(
                        form.field,
                        form.unit,
                        description="Prescribed value r.",
                        varies_in=SPACE_TIME,
                    ),
                ),
                description=f"Fixed {field}: u = r.",
                placement=Placement.ANY,
                synonyms=("fixed value", "prescribed"),
            ),
            BoundaryConditionType(
                Identifier("flux"),
                BoundaryConditionKind.ROBIN,
                (
                    ParameterSpec(
                        Identifier("flux"),
                        form.condition_flux_unit,
                        required=False,
                        description="Inward flux g.",
                        varies_in=ANY,
                    ),
                    ParameterSpec(
                        Identifier("absorption"),
                        form.condition_absorption_unit,
                        required=False,
                        description="Boundary absorption q.",
                        varies_in=ANY,
                    ),
                ),
                description="Flux through the boundary: -n . Gamma = g - q u.",
                placement=Placement.OUTER,
                synonyms=("neumann", "robin"),
            ),
            *_weak_condition(form),
        ),
        degrees=DEGREES,
        quasi_static=not timed,
        rules=(_expressions_rule, _well_posed_rule, _flux_rule, _general_rule),
        step_rules=(_second_order_rule, _buckling_rule, symmetry_rule),
        model_rules=(inertia_rule, prestress_rule, damped_modes_rule),
        residual_unit=form.source_unit,
        holds_level=_absorbs(form),
        level_advice="a dirichlet condition, or an absorption on a boundary or in the equation",
        buckling=True,  # of an equation that reads its field: _buckling_rule
        area="mathematics",
    )


def _absorbs(form: CoefficientForm) -> bool:
    """Whether a term in the value of the field fixes its level without a condition."""
    own = str(form.field)
    if form.form == "weak":  # a term in the field itself (not only its gradient) holds it
        return any(reads_value(w, own) for w in form.weak)
    if form.form == "general":  # a source that reads the field may hold it
        return any(
            name == "source" and isinstance(value, Expression) and own in value.fields
            for _, name, value in form.values()
        )
    return any(
        name == "absorption" and not (isinstance(value, Quantity) and value.si_value == 0)
        for _, name, value in form.values()
    )


def _weak_condition(form: CoefficientForm) -> tuple[BoundaryConditionType, ...]:
    """Return the ``weak_contribution`` condition of the weak form (none for other forms)."""
    if form.form != "weak":
        return ()
    field = str(form.field)
    return (
        BoundaryConditionType(
            Identifier("weak_contribution"),
            BoundaryConditionKind.ROBIN,
            (
                ParameterSpec(
                    Identifier("contribution"),
                    form.condition_weak_unit,
                    description=f"Boundary contribution W_b, linear in test({field}).",
                    varies_in=ANY,
                    tests=(field,),
                    derivatives=(field,),
                ),
            ),
            description="A term of the weak form integrated over the boundary.",
            placement=Placement.OUTER,
            synonyms=("custom",),
        ),
    )


# --------------------------------------------------------------------------- rules


def _form(setup: PhysicsSetup) -> CoefficientForm:
    assert isinstance(setup.specification, CoefficientForm)
    return setup.specification


def _expressions_rule(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Check each coefficient given as an expression or table (dimension, dependences).

    A coefficient may read ``diff`` of the physics' own field and of the field
    of any other physics of the model (cross-diffusion, chemotaxis, a drift
    along a temperature gradient: ADR 0026, PR 7, which lifts ADR 0018's "no
    gradients of other fields" for the coefficients of a ``pde``). ``storage``
    reads no derivative (ADR 0024 differences ``S(u)`` alone).
    """
    form = _form(setup)
    base = setup.scope(space.coordinates)
    own = str(form.field)
    others = tuple(name for name, _ in base.fields if name != own)
    scope = replace(base, derivatives=(own, *others))
    weak = replace(scope, tests=(own,))
    for path, name, value in form.values():
        if not isinstance(value, Expression):
            continue
        info = form.info(name)
        if name == "weak":
            try:
                spec_of(form, name).check(value, scope=weak)
            except DomainError as error:
                yield Finding(f"weak contribution (W, source_unit * unit): {error}", path)
            continue
        try:
            spec_of(form, name).check(value, scope=base if name == "storage" else scope)
        except DomainError as error:
            hint = ""
            if name in ("damping", "mass") and Dependence.FIELD in value.depends_on():
                hint = (
                    "; a time term that depends on the field is written as a storage S(u) in "
                    "the general form, d S(u)/dt (ADR 0026)"
                )
            yield Finding(f"{name} ({info.symbol}, {info.formula}): {error}{hint}", path)


def _well_posed_rule(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Require a spatial term on every region; give notes on ``mass`` and a floating solution."""
    del space
    form = _form(setup)
    names = SPATIAL[form.form]
    own = str(form.field)
    spatial = any(name in form.coefficients for name in names)
    if form.form == "weak":
        spatial = any(own in w.fields for w in form.weak)
        if not spatial:
            yield Finding(
                f"no weak contribution reads the field {own}: the equation has no operator "
                f"acting on it; add a term such as -inner(grad({own}), grad(test({own})))*...",
                ("equation", "weak"),
            )
    elif not spatial:
        covered = {
            r
            for entry in form.by_region
            if any(name in entry.coefficients for name in names)
            for r in entry.regions
        }
        if not setup.regions or not set(setup.regions) <= covered:
            needed = (
                "flux (Gamma)"
                if form.form == "general"
                else "diffusion (c) or conservative_convection (alpha)"
            )
            yield Finding(
                f"the equation needs {needed} on every region of the physics",
                ("equation", "coefficients"),
            )
    if form.inertial:
        yield Finding(
            "mass (e_a) is ignored in stationary steps; transient steps (generalized-alpha, "
            "ADR 0028) and eigenfrequency steps use it",
            ("equation",),
            Severity.NOTE,
        )
    fixed = any(str(bc.type) == "dirichlet" for bc in setup.boundary_conditions)
    held = any("absorption" in bc.parameters for bc in setup.boundary_conditions)
    held = held or any(
        isinstance(c := bc.parameters.value("contribution"), Expression) and reads_value(c, own)
        for bc in setup.boundary_conditions
        if str(bc.type) == "weak_contribution" and "contribution" in bc.parameters
    )
    if setup.interface.quasi_static and not (fixed or held or _absorbs(form)):
        yield Finding(
            "no dirichlet condition, no boundary absorption and no absorption (a, a source F "
            "or a weak term that reads the field): the solution is determined only up to a "
            "constant",
            ("equation",),
            Severity.WARNING,
        )


def _second_order_rule(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse what steps do not solve next to ``mass`` (e_a): ADR 0026, ADR 0028, ADR 0051."""
    form = _form(setup)
    if not form.inertial:
        return
    if isinstance(step, Transient):
        if setup.quasi_static:
            yield Finding(
                "dynamics: quasi_static leaves out damping (d_a) too; remove mass (e_a) from the "
                "equation instead (ADR 0026)",
                ("dynamics",),
            )
        for path, name, value in form.values():
            if name == "mass" and isinstance(value, Quantity) and value.si_value < 0:
                yield Finding("mass (e_a) must not be negative in a transient step", path)
        refused: tuple[str, ...] = ("storage",)
        message = (
            "a transient step does not solve storage (S) next to mass (e_a) yet (ADR 0026); use "
            "damping (d_a)"
        )
    elif isinstance(step, Eigenfrequency):
        refused = ("storage",)
        message = (
            "an eigenfrequency step does not take storage (S) next to mass (e_a) (ADR 0051); use "
            "damping (d_a)"
        )
    else:
        return
    paths = {
        path[: path.index("coefficients") + 2] for path, n, _ in form.values() if n in refused
    }
    for path in sorted(paths, key=str):
        yield Finding(message, path)


def prestress_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse ``prestress: previous`` where the solver has no tangent to take (ADR 0051).

    It has one when a term is solved by Newton's method: a coefficient or a condition reads the
    field, or a term of the stiffness reads time or a state or global variable.
    """
    form = _form(setup)
    if not (
        isinstance(step, Eigenfrequency)
        and step.prestress is Prestress.PREVIOUS
        and form.inertial
        and not _reads_own_field(setup)
    ):
        return
    moving = {str(s.name) for s in model.state_variables}
    moving |= {str(g.name) for g in model.global_variables}
    stiffness = [
        value
        for _, name, value in form.values()
        if name != "weak" and form.destination(name, value) in ("a", "N")
    ]
    stiffness += [
        bc.parameters.value("absorption")
        for bc in setup.boundary_conditions
        if str(bc.type) == "flux" and "absorption" in bc.parameters
    ]
    for value in stiffness:
        if destination(value, str(form.field), bilinear=True) == "N":
            return
        if isinstance(value, Expression) and moving.intersection(map(str, value.fields)):
            return
    yield Finding(
        f"no coefficient or condition reads {form.field}, so the previous solution does not "
        "change its modes: leave out prestress: previous (ADR 0051)",
        ("physics", str(setup.label), "equation"),
    )


def damped_modes_rule(
    model: SimulationModel, setup: PhysicsSetup, step: Step
) -> Iterator[Finding]:
    """Refuse what the damped modes of ``mass`` with ``damping`` do not take (ADR 0051).

    What needs the assembled matrices is refused by the solver.
    """
    form = _form(setup)
    if not (isinstance(step, Eigenfrequency) and form.inertial and form.given("damping")):
        return
    base: ValuePath = ("physics", str(setup.label), "equation")
    without = "; without damping (d_a) the step gives the undamped modes and takes it (ADR 0051)"
    if model.constraints_of(str(setup.label)):
        yield Finding(f"damped modes do not take periodic constraints yet{without}", base)
    if setup.damping is not None:
        yield Finding(
            "damped modes take the damping coefficient (d_a) only, not a Rayleigh damping next "
            "to it; write it all in the coefficient (ADR 0051)",
            ("physics", str(setup.label), "damping"),
        )
    wrong, prefix, solver = (
        ("pep_", "eps_", "EPS") if step.around.si_value else ("eps_", "pep_", "PEP")
    )
    if names := [name for name, _ in step.eigensolver.options if name.startswith(wrong)]:
        near = "around a frequency" if step.around.si_value else "of smallest |lambda|"
        yield Finding(
            f"damped modes {near} are solved by SLEPc's {solver}, which has no option "
            f"{', '.join(names)}; its options start with {prefix} (ADR 0051)",
            base,
        )
    for path, name, value in form.values():
        if name in ("mass", "damping") and isinstance(value, Quantity) and value.si_value < 0:
            symbol = "e_a" if name == "mass" else "d_a"
            yield Finding(
                f"{name} ({symbol}) must not be negative in a step of damped modes (ADR 0051)",
                ("physics", str(setup.label), *path),
            )


def inertia_rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse the transient steps with ``mass`` that are not solved or not verified yet.

    A region without ``mass`` has no acceleration; a co-simulation is not verified.
    """
    form = _form(setup)
    if not form.inertial or not isinstance(step, Transient):
        return
    base = ("physics", str(setup.label), "equation")
    massive = {
        region
        for path, name, value in form.values()
        if name == "mass" and not (isinstance(value, Quantity) and value.si_value == 0)
        for region in form.value_regions(path, model.regions_of(setup))
    }
    if without := [str(r) for r in model.regions_of(setup) if r not in massive]:
        yield Finding(
            f"a transient step needs mass (e_a) on every region of the physics, and there is none "
            f"in {', '.join(without)} (ADR 0026)",
            base,
        )
    if model.co_simulation is not None:
        yield Finding(
            "a co-simulation of an equation with mass (e_a) is not available yet (ADR 0053)", base
        )


def _reads_own_field(setup: PhysicsSetup) -> bool:
    """Whether a coefficient or a condition reads the field of the equation."""
    form = _form(setup)
    conditions = (v.value for v in setup.values() if v.path[0] == "boundary_conditions")
    values = (*(value for _, _, value in form.values()), *conditions)
    return any(destination(value, str(form.field), bilinear=False) != "L" for value in values)


def _buckling_rule(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse a buckling step of a linear equation: its stiffness ignores the load (ADR 0051)."""
    if not isinstance(step, Buckling):
        return
    if not _reads_own_field(setup):
        yield Finding(
            f"a buckling step needs a stiffness that changes with the load, and no coefficient "
            f"or condition reads {_form(setup).field} (ADR 0051)",
            ("equation",),
        )


def symmetry_rule(setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
    """Refuse convection where the operator must be symmetric (ADR 0051).

    ``-alpha u . grad v`` and ``beta . grad u v`` are symmetric together only when ``alpha``
    and ``beta`` are equal. Said when they surely differ; the solver measures the assembled
    matrix for the rest (a coefficient that reads the field, two different expressions).
    """
    if not isinstance(step, (Eigenfrequency, Buckling)):
        return
    form = _form(setup)
    names = CONVECTIONS
    pieces: list[tuple[ValuePath, Coefficients]] = [
        (("equation", "by_region", index, "coefficients"), entry.coefficients)
        for index, entry in enumerate(form.by_region)
        if any(name in entry.coefficients for name in names)
    ]
    if not pieces:  # else the entries may replace the equation's own values everywhere
        pieces = [(("equation", "coefficients"), form.coefficients)]
    kind = "a buckling" if isinstance(step, Buckling) else "an eigenfrequency"
    for base, coefficients in pieces:
        merged = form.coefficients.merged(coefficients)
        beta, alpha = (merged.get(name) for name in names)
        if _surely_differ(beta, alpha, str(form.field)):
            given = next((n for n in names if n in coefficients), names[0])
            yield Finding(
                f"{kind} step needs a symmetric operator, and it is not symmetric with a "
                "convection that conservative_convection does not equal (ADR 0051); an "
                "eigenvalue step takes it (decay rates)",
                (*base, given),
            )


CONVECTIONS = ("convection", "conservative_convection")


def _null(part: object) -> bool:
    """Whether a scalar is left out or a constant zero."""
    if isinstance(part, Expression):
        return is_zero(part)
    return part is None or (isinstance(part, Quantity) and part.si_value == 0)


def _alike(one: object, other: object) -> bool:
    """Whether two scalars are surely the same."""
    if isinstance(one, Quantity) and isinstance(other, Quantity):
        return one.si_value == other.si_value
    return one == other or (_null(one) and _null(other))


def _surely_differ(
    one: CoefficientValue | None, other: CoefficientValue | None, field: str
) -> bool:
    """Whether two vectors differ in a component whatever their variables are."""
    size = max(len(_flat(one or ())), len(_flat(other or ())))

    def parts(value: CoefficientValue | None) -> list[object]:
        return _flat(value) if value is not None else [None] * size

    def differ(a: object, b: object) -> bool:
        if isinstance(a, Quantity) and isinstance(b, Quantity):
            return a.si_value != b.si_value
        if _null(a) == _null(b):
            return False
        given = b if _null(a) else a
        return not (isinstance(given, Expression) and field in given.fields)

    return any(differ(a, b) for a, b in zip(parts(one), parts(other), strict=True))


def _general_rule(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """General form: the flux reads the field; the storage reads only the field (ADR 0026, PR 6).

    A flux that does not read the physics' field leaves the field without a
    spatial operator (the problem is singular). A storage that reads another
    physics' field would change in time with it, which the time scheme does
    not difference (it replaces only the own field by its old value); one that
    does not read the field has no time derivative at all.
    """
    del space
    form = _form(setup)
    if form.form == "coefficient":
        return
    own = str(form.field)
    groups: list[tuple[ValuePath, Coefficients]] = [
        (("equation", "coefficients"), form.coefficients)
    ]
    groups += [
        (("equation", "by_region", index, "coefficients"), entry.coefficients)
        for index, entry in enumerate(form.by_region)
    ]
    for base, coefficients in groups:
        flux = coefficients.get("flux")
        if flux is not None:
            reads = [s for s in _flat(flux) if isinstance(s, Expression) and own in s.fields]
            if not reads:
                yield Finding(
                    f"flux (Gamma) must read the field {own}, as in -c*diff({own}, x): a flux "
                    f"that does not depend on {own} leaves it without a spatial operator",
                    (*base, "flux"),
                )
        storage = coefficients.get("storage")
        if storage is None:
            continue
        assert not isinstance(storage, tuple)
        fields = set(storage.fields) if isinstance(storage, Expression) else set()
        if others := sorted(fields - {own}):
            yield Finding(
                f"storage (S) may read only the field {own} of its own physics, not "
                f"{', '.join(others)}: the time scheme differences S({own}) alone (ADR 0024)",
                (*base, "storage"),
            )
        elif own not in fields:
            yield Finding(
                f"storage (S) does not read the field {own}: its time derivative is zero",
                (*base, "storage"),
                Severity.WARNING,
            )


def _flux_rule(setup: PhysicsSetup, space: Space) -> Iterator[Finding]:
    """Require a flux, an absorption or both in a flux condition."""
    del space
    for index, bc in enumerate(setup.boundary_conditions):
        if str(bc.type) == "flux" and not len(bc.parameters):
            yield Finding(
                "a flux condition needs flux (g), absorption (q) or both; a boundary without "
                "a condition already has zero flux",
                ("boundary_conditions", index),
            )


PDE = ConfigurablePhysics(
    NAME,
    configure,
    description=(
        "A scalar PDE written in the model file, in coefficient, general or weak form (ADR 0026)."
    ),
    boundary_flows=FLOWS,
    title="Equation (PDE)",
    area="mathematics",
    synonyms=("poisson", "laplace", "custom"),
)
"""Published in the ``omphys.physics`` entry-point group."""

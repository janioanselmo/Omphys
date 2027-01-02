"""Conversion of model and material documents into domain objects.

Every problem is collected with its location in the document, so that a user
sees all of them at once, each pointing to a field (RNF-11).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import partial
from typing import Any, TypeVar

from pydantic import ValidationError

from omphys.application.dto.keys import error_message
from omphys.application.dto.quantities import quantity as quantity
from omphys.application.dto.schema import (
    AdaptiveDoc,
    BoundaryConditionDoc,
    BoundaryIntegralDoc,
    BucklingDoc,
    CoSimulationInterfaceDoc,
    CouplingDoc,
    CouplingSettingsDoc,
    DiscretizationDoc,
    EigenfrequencyDoc,
    EigenSolverDoc,
    EigenvalueDoc,
    EventDoc,
    ExpressionDoc,
    ExternalFieldDoc,
    GeometryDoc,
    GeometryOnlyDoc,
    GlobalVariableDoc,
    InterfaceDoc,
    MaterialDoc,
    MaterialFileDoc,
    MeshDoc,
    MeshRefinementDoc,
    ModelDoc,
    OrientationDoc,
    OutputDoc,
    PeriodicConstraintDoc,
    PhysicsDoc,
    PrincipalValueDoc,
    ProbeDoc,
    PropertyDoc,
    QuantityText,
    RayleighDoc,
    ReferenceDoc,
    RegionIntegralDoc,
    SolverDoc,
    SourceDoc,
    StateVariableDoc,
    StationaryDoc,
    StudyDoc,
    TableDoc,
    TransientDoc,
    VerificationDoc,
)
from omphys.application.dto.selectors import mesh_source_errors
from omphys.application.ports.catalogs import (
    CouplingCatalog,
    CouplingFile,
    MaterialRepository,
    PhysicsCatalog,
)
from omphys.application.ports.documents import DocumentError, Location, dotted
from omphys.domain.cosimulation import (
    CoSimulation,
    CoSimulationInterface,
    CoSimulationType,
    ExternalField,
)
from omphys.domain.coupling import CouplingData, CouplingInterface, CouplingSetup
from omphys.domain.expressions import (
    COORDINATES,
    Expression,
    ExpressionError,
    ExpressionWarning,
    Interpolation,
    Scope,
    Table,
    check,
    constant_value,
)
from omphys.domain.geometry import (
    AdaptiveRefinement,
    Boundary,
    CellShape,
    Geometry,
    MeshBox,
    MeshLevel,
    MeshRefinement,
    MeshSize,
    MeshSpec,
    Region,
    Space,
)
from omphys.domain.materials import (
    Angle2D,
    Axes3D,
    ConstantModel,
    EulerZYX,
    ExpressionModel,
    Extrapolation,
    Identity,
    LawUse,
    Material,
    MaterialId,
    Orientation,
    PrincipalModel,
    Property,
    PropertyModel,
    Reference,
    ScalarModel,
    TabulatedModel,
    TensorModel,
    ValidityRange,
)
from omphys.domain.model import MaterialAssignment, ModelValidationError, SimulationModel
from omphys.domain.physics import (
    MATERIAL_TEMPERATURE,
    Aggregate,
    Body,
    BoundaryCondition,
    ConfigurablePhysics,
    ConfiguredPhysics,
    Discretization,
    Dynamics,
    EquationBlock,
    EquationValue,
    Event,
    EventTimes,
    FieldVariable,
    GlobalVariable,
    InitialCondition,
    ParameterInput,
    Parameters,
    ParameterSpec,
    ParameterValue,
    PeriodicConstraint,
    PhysicsInterface,
    PhysicsSetup,
    PropertyLaw,
    RayleighDamping,
    Rotation,
    SettingsError,
    Severity,
    Source,
    StateCoupling,
    StateScheme,
    StateVariableSpec,
    Translation,
    check_initial_value,
    check_parameters,
    material_temperature_spec,
    vector_components,
)
from omphys.domain.results import (
    BoundaryIntegral,
    IntegralOperation,
    LineProbe,
    OutputFormat,
    OutputSettings,
    PointProbe,
    Probe,
    RegionIntegral,
)
from omphys.domain.shared import (
    Dimension,
    DomainError,
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)
from omphys.domain.study import (
    AdaptiveStepping,
    BlockSolver,
    Buckling,
    CouplingAcceleration,
    CouplingSettings,
    CouplingStrategy,
    Eigenfrequency,
    EigenSolverSettings,
    Eigenvalue,
    FieldSplitSettings,
    FieldSplitType,
    LinearSolver,
    LineSearch,
    Normalization,
    Prestress,
    SolverSettings,
    Stationary,
    Step,
    Study,
    TimeScheme,
    TimeSpan,
    Transient,
)
from omphys.domain.verification import ManufacturedSolution

T = TypeVar("T")

MODEL_REFERENCE_KEY = "model"
"""Reference key given to property values written in a model without a reference."""

MAX_LINE_POINTS = 1_000_000
"""Most points of a line probe in a file; each is a row of a table at every instant written."""


@dataclass(frozen=True, slots=True)
class Problem:
    """One problem found in a document.

    Parameters
    ----------
    message : str
        What is wrong.
    location : Location, optional
        Where in the document; empty for problems of the model as a whole.
    line : int or None, optional
        1-based line in the file, when known.
    origin : str, optional
        File name.
    column : int or None, optional
        1-based column inside an expression, when the problem is in one.
    excerpt : str, optional
        The expression and a line of carets under the problem (two lines).
    """

    message: str
    location: Location = ()
    line: int | None = None
    origin: str = ""
    column: int | None = None
    excerpt: str = ""

    @classmethod
    def of(cls, error: Exception, location: Location = ()) -> Problem:
        """Make a problem from an error, keeping the column of expression errors."""
        if isinstance(error, ExpressionError):
            return cls(error.message, location, column=error.column, excerpt=error.excerpt)
        return cls(str(error), location)

    @classmethod
    def warning(cls, warning: ExpressionWarning, location: Location) -> Problem:
        """Make a problem that does not stop the model from an expression warning."""
        return cls(warning.message, location, column=warning.column, excerpt=warning.excerpt)

    @property
    def field(self) -> str:
        """Location as a dotted path, e.g. ``physics.heat.boundary_conditions[0]``."""
        return dotted(self.location)

    def __str__(self) -> str:
        """Return ``file:line: field: column N: message``, leaving out what is unknown.

        For problems inside an expression, the expression follows on the next
        line, with a caret under the column.
        """
        where = self.origin
        if self.line is not None:
            where += f":{self.line}"
        column = f"column {self.column}" if self.column is not None else ""
        parts = [p for p in (where, self.field, column) if p]
        text = ": ".join([*parts, self.message])
        if self.excerpt:
            text += "".join(f"\n    {line}" for line in self.excerpt.splitlines())
        return text


def _option(
    name: str, value: bool | str, interface: PhysicsInterface | None, label: str
) -> tuple[Identifier, str] | None:
    """Read one entry of a physics' ``options`` block (ADR 0034): a known option and choice.

    An unquoted ``true`` or ``false`` is the choice of that name.
    """
    if interface is None:
        return None
    key = Identifier(name)
    choice = _option_text(value)
    interface.option(key).check(choice, context=f"physics {label}")
    return key, choice


def _body(name: str, regions: list[str]) -> Body:
    """Read one entry of a physics' ``bodies`` block (ADR 0049)."""
    return Body(Identifier(name), tuple(Identifier(r) for r in regions))


def _rayleigh(doc: RayleighDoc) -> RayleighDamping:
    """Convert Rayleigh damping: the two coefficients, or two (frequency, ratio) pairs.

    Raises
    ------
    InvariantViolationError
        If both forms or neither are given, or the pairs are not two.
    """
    coefficients = doc.mass is not None or doc.stiffness is not None
    if coefficients == (doc.ratios is not None):
        msg = "rayleigh damping takes mass and stiffness coefficients, or two ratios"
        raise InvariantViolationError(msg)
    if doc.ratios is not None:
        if len(doc.ratios) != 2:
            msg = f"rayleigh damping takes two ratios, got {len(doc.ratios)}"
            raise InvariantViolationError(msg)
        first, second = ((quantity(r.frequency), r.ratio) for r in doc.ratios)
        return RayleighDamping.from_ratios(first, second)
    mass = quantity(doc.mass) if doc.mass is not None else Quantity.of(0.0, "1/s")
    stiffness = quantity(doc.stiffness) if doc.stiffness is not None else Quantity.of(0.0, "s")
    return RayleighDamping(mass, stiffness)


def to_table(doc: TableDoc) -> Table:
    """Convert a table value (ADR 0015)."""
    table = dict(doc.table)
    values = table.pop("value", None)
    if values is None or len(table) != 1:
        msg = (
            "a table needs exactly one variable and a 'value' list, "
            "e.g. {time: [0 s, 60 s], value: [0 W/m^3, 1 MW/m^3]}"
        )
        raise InvariantViolationError(msg)
    ((variable, points),) = table.items()
    return Table(
        variable,
        tuple(quantity(p) for p in points),
        tuple(quantity(v) for v in values),
        Interpolation(doc.interpolation),
        Extrapolation(doc.extrapolation),
    )


def parameter_value(name: str, value: Any) -> ParameterValue:
    """Read a parameter or initial value: a constant, ``{expression: ...}`` or ``{table: ...}``.

    A plain string is always a constant (``"300 K"``); expressions need the
    explicit form (ADR 0015, answer 2).

    Raises
    ------
    UnitError
        If a constant cannot be read.
    ExpressionError
        If an expression is malformed (with its column).
    InvariantViolationError
        If the value has another shape, or a table is malformed.
    """
    if isinstance(value, dict):
        root: type[ExpressionDoc | TableDoc] = ExpressionDoc if "expression" in value else TableDoc
        try:
            if "expression" in value:
                return Expression.parse(ExpressionDoc.model_validate(value).expression)
            if "table" in value:
                return Expression.tabulated(to_table(TableDoc.model_validate(value)))
        except ValidationError as error:
            details = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'value'}: {error_message(e, root)}"
                for e in error.errors()
            )
            msg = f"parameter {name}: {details}"
            raise InvariantViolationError(msg) from error
    if isinstance(value, bool) or not isinstance(value, str | int | float):
        msg = (
            f"parameter {name}: expected a value with a unit, such as '5 mm', "
            f"{{expression: '...'}} or {{table: ...}}, got {value!r}"
        )
        raise UnitError(msg)
    return quantity(value)


def identifier_value(name: str, value: Any) -> Identifier:
    """Read the value of an identifier parameter: a name, such as ``oven`` (ADR 0022).

    Raises
    ------
    InvariantViolationError
        If the value is not text, or not a valid name.
    """
    if not isinstance(value, str):
        msg = (
            f"parameter {name}: expected a name (letters, digits, _ - .; starting with a "
            f"letter), got {value!r}"
        )
        raise InvariantViolationError(msg)
    try:
        return Identifier(value)
    except InvariantViolationError as error:
        msg = f"parameter {name}: {error}"
        raise InvariantViolationError(msg) from error


# --------------------------------------------------------------------------- materials


def to_reference(key: str, doc: ReferenceDoc) -> Reference:
    """Convert a reference document."""
    return Reference(Identifier(key), doc.citation, doc.doi, doc.url)


def to_property_model(doc: PropertyDoc) -> PropertyModel:
    """Convert the value, table, expression, tensor or principal values of a property document."""
    if doc.tensor is not None:  # ADR 0048
        return TensorModel(
            tuple(tuple(ConstantModel(quantity(c)) for c in row) for row in doc.tensor)
        )
    if doc.principal is not None:
        values = tuple(
            _scalar_model(v if isinstance(v, PrincipalValueDoc) else PrincipalValueDoc(value=v))
            for v in doc.principal
        )
        try:
            orientation = (
                Identity() if doc.orientation is None else to_orientation(doc.orientation)
            )
        except SettingsError as error:  # an angle: the path is that of the property
            raise SettingsError(str(error), ("orientation", *error.path)) from error
        return PrincipalModel(values, orientation)
    return _scalar_model(doc)


def _scalar_model(doc: PropertyDoc | PrincipalValueDoc) -> ScalarModel:
    """Convert a constant ``value``, a ``table`` or an ``expression``."""
    if isinstance(doc, PropertyDoc) and doc.model is not None:
        msg = "a 'model' is read in a model file only, not in a material library file (ADR 0068)"
        raise InvariantViolationError(msg)
    if doc.value is not None:
        return ConstantModel(quantity(doc.value))
    if doc.expression is not None:  # ADR 0045
        return ExpressionModel(Expression.parse(doc.expression))
    table = dict(doc.table or {})
    values = table.pop("value", None)
    if values is None or len(table) != 1:
        msg = (
            "a table needs exactly one variable and a 'value' list, "
            "e.g. {temperature: [...], value: [...]}"
        )
        raise InvariantViolationError(msg)
    ((variable, points),) = table.items()
    return TabulatedModel(
        Identifier(variable),
        tuple(quantity(p) for p in points),
        tuple(quantity(v) for v in values),
        Extrapolation(doc.extrapolation),
    )


def to_orientation(doc: OrientationDoc) -> Orientation:
    """Convert an orientation (ADR 0048): an angle (2D), two axes or three angles (3D).

    Raises
    ------
    DomainError
        If a value is neither a quantity nor an expression, ``angles`` does not
        have three items, or constant axes are zero or not orthogonal.
    """
    if doc.angle is not None:
        return Angle2D(_angle(doc.angle, ("angle",)))
    if doc.axes is not None:
        return Axes3D(
            tuple(_component(c) for c in doc.axes.e1),
            tuple(_component(c) for c in doc.axes.e2),
        )
    angles = doc.angles or []
    if len(angles) != 3:
        msg = f"'angles' needs three angles [alpha, beta, gamma] (Z-Y'-X''), got {len(angles)}"
        raise InvariantViolationError(msg)
    alpha, beta, gamma = (_angle(a, ("angles", i)) for i, a in enumerate(angles))
    return EulerZYX(alpha, beta, gamma)


def _angle(value: QuantityText | ExpressionDoc, path: Location) -> Quantity | Expression:
    """Read an angle, at ``path`` of its block: a quantity (``"30 deg"``) or an expression, in rad.

    Raises
    ------
    SettingsError
        If it is a number without a unit (ADR 0091).
    """
    if isinstance(value, ExpressionDoc):
        text = value.expression
    else:
        try:
            angle = quantity(value)
        except DomainError:
            if not isinstance(value, str):
                raise
            text = value
        else:
            if angle.is_dimensionless:
                number = f"{angle.si_value:g}"
                msg = (
                    f"{number} has no unit: an angle needs one, as in {number} deg or {number} "
                    "rad; one calculated in radians is an expression, {expression: 2*pi/6}"
                )
                raise SettingsError(msg, path)
            return angle
    expression = Expression.parse(text)
    folded = constant_value(expression)
    return expression if folded is None else Quantity.dimensionless(folded)


def constant_angle(value: QuantityText | ExpressionDoc) -> Quantity:
    """Read an angle that is the same everywhere, as that of a rotation.

    Raises
    ------
    SettingsError
        If it has no unit, or is an expression of the coordinates (ADR 0091).
    """
    angle = _angle(value, ("angle",))
    if isinstance(angle, Expression):
        msg = f"the angle must be a constant, such as '30 deg', got {angle}"
        raise SettingsError(msg, ("angle",))
    return angle


def _component(value: float | str) -> float | Expression:
    """Read a component of a direction: a number, or an expression of the coordinates."""
    if not isinstance(value, str):
        return float(value)
    expression = Expression.parse(value)
    folded = constant_value(expression)
    return expression if folded is None else folded


def to_property(name: str, doc: PropertyDoc, *, default_reference: str) -> Property:
    """Convert a property document; ``default_reference`` is used when it cites none."""
    return Property(
        Identifier(name),
        to_property_model(doc),
        Identifier(doc.reference or default_reference),
        tuple(
            ValidityRange(Identifier(variable), quantity(low), quantity(high))
            for variable, (low, high) in doc.valid_for.items()
        ),
    )


def to_library_material(doc: MaterialFileDoc) -> Material:
    """Convert a material library file, enforcing RNF-04.

    Every property must cite a reference and give a validity range; an
    anisotropic one is given by principal values without orientation (ADR 0048).

    Raises
    ------
    DomainError
        If the material is invalid or a property lacks a reference or a range.
    """
    for name, prop in doc.properties.items():
        if prop.tensor is not None or prop.orientation is not None:
            msg = (
                f"property {name}: a library gives an anisotropic property by its 'principal' "
                "values in the material's own axes; 'tensor' and 'orientation' belong to the "
                "model, which places the material (ADR 0048)"
            )
            raise InvariantViolationError(msg)
        if prop.reference is None:
            msg = f"property {name} must cite a reference (RNF-04)"
            raise InvariantViolationError(msg)
        if not prop.valid_for:
            msg = f"property {name} must give a validity range in 'valid_for' (RNF-04)"
            raise InvariantViolationError(msg)
    return Material(
        MaterialId(doc.id),
        doc.name,
        tuple(to_property(n, p, default_reference="") for n, p in doc.properties.items()),
        tuple(to_reference(k, r) for k, r in doc.references.items()),
        doc.description,
    )


# --------------------------------------------------------------------------- model


class _NoCouplings:
    """The coupling catalog of an installation without coupling modules."""

    def names(self) -> tuple[str, ...]:
        return ()

    def get(self, name: str) -> CouplingInterface:
        msg = f"unknown coupling type {name!r}; installed: (none installed)"
        raise UnknownEntityError(msg)


class _Converter:
    """Converts one model document, collecting problems instead of stopping at the first."""

    def __init__(
        self,
        catalog: PhysicsCatalog,
        materials: MaterialRepository,
        couplings: CouplingCatalog | None = None,
    ) -> None:
        self.catalog = catalog
        self.materials = materials
        self.couplings: CouplingCatalog = couplings or _NoCouplings()
        self.problems: list[Problem] = []
        self.warnings: list[Problem] = []
        self.notes: list[Problem] = []
        self.coordinates: tuple[str, ...] = COORDINATES
        self.space: Space | None = None
        self.interfaces: dict[str, PhysicsInterface] = {}
        """Interface of each physics label whose type is known (for the fields of the others)."""
        self.configured: dict[str, ConfiguredPhysics] = {}
        """What each configurable physics made of its ``equation`` block (ADR 0026)."""
        self.state_fields: dict[str, FieldVariable] = {}
        """The state variables (ADR 0042) as fields expressions may read, by name."""
        self.external: dict[str, Dimension] = {}
        """Dimension of each field another program gives (ADR 0053), by name."""

    def other_fields(self, label: str) -> tuple[FieldVariable, ...]:
        """Fields of the other physics of the model, which expressions may read (ADR 0018).

        The first physics that solves a name gives its unit; names of the
        physics' own fields are left out. The components of a vector field
        (``velocity_x``) come after the fields, which keep their name if one is
        called the same (ADR 0063).
        """
        own = self.interfaces.get(label)
        names = {v.name for v in own.variables} if own else set()
        if own:
            names |= {c.name for c in vector_components(own.variables, self.coordinates)}
        found: dict[Identifier, FieldVariable] = {}
        for other, interface in self.interfaces.items():
            if other == label:
                continue
            for variable in interface.variables:
                if variable.name not in names:
                    found.setdefault(variable.name, variable)
        for variable in self.state_fields.values():  # every physics may (ADR 0042, 0043)
            if variable.name not in names:
                found.setdefault(variable.name, variable)
        for other, interface in self.interfaces.items():
            if other == label:
                continue
            for component in vector_components(interface.variables, self.coordinates):
                if component.name not in names:
                    found.setdefault(component.name, component)
        return tuple(found.values())

    def scope_of(self, interface: PhysicsInterface | None, label: str) -> Scope:
        """Variables the expressions of a physics may use: its fields and the others'."""
        if interface is None:
            return Scope(self.coordinates)
        fields = {str(f.name): f.dimension for f in self.other_fields(label)}
        fields.update({str(v.name): v.dimension for v in interface.variables})
        return Scope.of(fields, self.coordinates)

    def attempt(self, location: Location, build: Callable[..., T], *args: Any) -> T | None:
        try:
            return build(*args)
        except SettingsError as error:  # inside a block of settings: down to its key
            self.problems.append(Problem.of(error, (*location, *error.path)))
            return None
        except (DomainError, DocumentError) as error:
            self.problems.append(Problem.of(error, location))
            return None

    def warn(self, location: Location, value: Any, scope: Scope) -> None:
        """Record the warnings of an expression that passed its checks."""
        if isinstance(value, Expression):
            try:
                checked = check(value, scope)
            except DomainError:
                return  # already reported
            self.warnings.extend(Problem.warning(w, location) for w in checked.warnings)

    def model(self, doc: ModelDoc) -> SimulationModel | None:
        self.space = Space(doc.geometry.space)
        self.coordinates = self.space.coordinates
        name = self.attempt(("name",), lambda: Identifier(doc.name))
        geometry = self.geometry(doc.geometry)
        mesh = self.mesh(doc.mesh, doc.geometry)
        assignments = [self.material(label, m, doc.name) for label, m in doc.materials.items()]
        for key, state in doc.state_variables.items():  # fields for the scopes (ADR 0042)
            variable = self.attempt(
                ("state_variables", key, "unit"),
                lambda n=key, u=state.unit: FieldVariable(Identifier(n), u),
            )
            if variable is not None:
                self.state_fields[key] = variable
        for key, value in doc.global_variables.items():  # read like fields (ADR 0043)
            variable = self.attempt(
                ("global_variables", key, "unit"),
                lambda n=key, u=value.unit: FieldVariable(Identifier(n), u),
            )
            if variable is not None:
                self.state_fields.setdefault(key, variable)
        shared = self.co_simulation(doc)  # its external fields, for the conditions
        for label, p in doc.physics.items():
            try:
                found = self.catalog.get(p.type)
            except DomainError:
                continue  # reported by :meth:`physics`
            if isinstance(found, ConfigurablePhysics):
                configured = self.configure(label, p, found)
                if configured is not None:
                    self.configured[label] = configured
                    self.interfaces[label] = configured.interface
            elif p.field is None:
                self.interfaces[label] = found
            else:  # a field named by the setup (ADR 0035)
                renamed = self.attempt(("physics", label, "field"), found.with_field, p.field)
                if renamed is not None:
                    self.interfaces[label] = renamed
        for label, p in doc.physics.items():
            self.name_source_states(label, p)
        physics = [self.physics(label, p) for label, p in doc.physics.items()]
        couplings = [self.coupling(label, c) for label, c in doc.couplings.items()]
        studies = [self.study(label, s) for label, s in doc.studies.items()]
        probes = [self.probe(label, p) for label, p in doc.probes.items()]
        states = [self.state_variable(name, d) for name, d in doc.state_variables.items()]
        globals_ = [
            self.attempt(("global_variables", k), _global_variable, k, d)
            for k, d in doc.global_variables.items()
        ]
        events = [self.event(k, d) for k, d in doc.events.items()]
        constraints = [self.constraint(k, d) for k, d in doc.constraints.items()]
        output = self.attempt(("output", "formats"), _output, doc.output)
        integrals = [
            self.region_integral(name, i) for name, i in doc.output.region_integrals.items()
        ]
        faces = [
            self.boundary_integral(name, i) for name, i in doc.output.boundary_integrals.items()
        ]
        if output is not None:
            output = self.attempt(
                ("output",),
                _with_integrals,
                output,
                tuple(i for i in integrals if i is not None),
                tuple(i for i in faces if i is not None),
            )
        if self.problems:
            return None
        assert name is not None and geometry is not None and mesh is not None
        assert output is not None
        try:
            model = SimulationModel(
                name=name,
                geometry=geometry,
                materials=tuple(a for a in assignments if a is not None),
                physics=tuple(p for p in physics if p is not None),
                studies=tuple(s for s in studies if s is not None),
                mesh=mesh,
                description=doc.description,
                probes=tuple(p for p in probes if p is not None),
                output=output,
                couplings=tuple(c for c in couplings if c is not None),
                state_variables=tuple(s for s in states if s is not None),
                global_variables=tuple(g for g in globals_ if g is not None),
                events=tuple(e for e in events if e is not None),
                constraints=tuple(c for c in constraints if c is not None),
                co_simulation=shared,
            )
        except ModelValidationError as error:
            self.problems.extend(
                Problem(message, path)
                for message, path in zip(error.problems, error.paths, strict=True)
            )
            return None
        for finding in model.findings():
            if finding.severity is Severity.WARNING:
                self.warnings.append(Problem(finding.message, finding.path))
            elif finding.severity is Severity.NOTE:
                self.notes.append(Problem(finding.message, finding.path))
        self.notes.extend(subdomain_notes(model))
        self.notes.extend(solve_order_notes(model))
        return self.co_simulation_checked(model)

    def co_simulation(self, doc: ModelDoc) -> CoSimulation | None:
        """Read the ``co_simulation`` block (ADR 0053) and keep the fields its conditions read."""
        block = doc.co_simulation
        if block is None:
            return None
        where: Location = ("co_simulation",)
        if doc.sweep is not None:
            msg = "a sweep is not available with co_simulation: the other program runs once"
            self.problems.append(Problem(msg, where))
        kind = self.attempt((*where, "type"), self.co_simulation_type, block.type)
        interfaces = [
            self.attempt(
                (*where, "interfaces", name),
                _co_simulation_interface,
                name,
                item,
                Space(doc.geometry.space),
            )
            for name, item in block.interfaces.items()
        ]
        for interface in interfaces:
            if interface is not None:
                self.external.update({str(f.name): f.dimension for f in interface.reads})
        if kind is None or any(i is None for i in interfaces):
            return None
        raw = block.model_dump(exclude={"type", "study", "step"})
        settings = self.attempt(where, kind.read, raw)
        if settings is None:
            return None
        found = tuple(i for i in interfaces if i is not None)
        return self.attempt(
            where,
            lambda: CoSimulation(block.type, Identifier(block.study), found, block.step, settings),
        )

    def co_simulation_type(self, name: str) -> CoSimulationType:
        """Find a kind of co-simulation: the coupling modules publish them."""
        get = getattr(self.couplings, "cosimulation", None)
        if get is None:
            msg = f"unknown co-simulation type {name!r}; installed: (none installed)"
            raise UnknownEntityError(msg)
        found: CoSimulationType = get(name)
        return found

    def co_simulation_checked(self, model: SimulationModel) -> SimulationModel | None:
        """Run the checks of the co-simulation's type on a valid model."""
        if model.co_simulation is None:
            return model
        lists = {
            Severity.ERROR: self.problems,
            Severity.WARNING: self.warnings,
            Severity.NOTE: self.notes,
        }
        for finding in self.co_simulation_type(model.co_simulation.type).check(model):
            lists[finding.severity].append(
                Problem(finding.message, ("co_simulation", *finding.path))
            )
        return None if self.problems else model

    def geometry(self, doc: GeometryDoc) -> Geometry | None:
        """Build the geometry; interfaces are checked one by one, at their own entries."""
        regions = self.names("regions", doc.regions)
        boundaries = self.names("boundaries", doc.boundaries)

        def outer() -> Geometry:
            return Geometry(
                Space(doc.space),
                tuple(Region(name) for name in regions or ()),
                tuple(Boundary(name) for name in boundaries or ()),
            )

        self.warnings.extend(_unused_shapes(doc.source))
        self.warnings.extend(_ignored_lengths(doc.source))
        self.problems.extend(_mesh_source_problems(doc))
        named = regions is not None and boundaries is not None
        base = self.attempt(("geometry",), outer) if named else None
        selected = self.selected_interfaces(doc)
        if base is None or not doc.interfaces:
            return base
        built = [
            self.attempt(
                ("geometry", "interfaces", name),
                _interface,
                base,
                name,
                interface,
                name in selected,
            )
            for name, interface in doc.interfaces.items()
        ]
        if any(interface is None for interface in built):
            return None
        every = (*base.boundaries, *(b for b in built if b is not None))
        return self.attempt(("geometry", "interfaces"), lambda: replace(base, boundaries=every))

    def names(self, what: str, given: list[str]) -> tuple[Identifier, ...] | None:
        """Read the names of the regions or boundaries, each one's problem at its item."""
        read = [
            self.attempt(("geometry", what, index), Identifier, name)
            for index, name in enumerate(given)
        ]
        good = tuple(name for name in read if name is not None)
        return good if len(good) == len(read) else None

    def selected_interfaces(self, doc: GeometryDoc) -> set[str]:
        """Names restricted by ``geometry.source.interfaces``, reporting unknown ones.

        The selectors themselves (CAD ``plane``/``box``, mesh-file group names)
        are read by the geometry adapters.
        """
        selectors = (doc.source or {}).get("interfaces")
        if selectors is None:
            return set()
        path: Location = ("geometry", "source", "interfaces")
        if not isinstance(selectors, dict):
            self.problems.append(
                Problem("expected a mapping of interface names to face selectors", path)
            )
            return set()
        names = {str(name) for name in selectors}
        unknown = sorted(names - set(doc.interfaces))
        if unknown:
            declared = ", ".join(doc.interfaces) or "none"
            self.problems.append(
                Problem(
                    f"undeclared interfaces: {', '.join(unknown)}; "
                    f"geometry.interfaces: {declared}",
                    path,
                )
            )
        return names & set(doc.interfaces)

    def mesh(self, doc: MeshDoc, geometry: GeometryDoc) -> MeshSpec | None:
        """Build the mesh settings; the names in ``refinements`` are checked by the model."""

        def size(field: str, value: QuantityText | None) -> MeshSize | None:
            if value is None:
                return None
            return self.attempt(("mesh", field), lambda: MeshSize(quantity(value)))

        max_size = size("max_size", doc.max_size)
        min_size = size("min_size", doc.min_size)
        if doc.refinements and "mesh" in (geometry.source or {}):
            msg = (
                "refinements do not apply to a ready-made mesh (geometry.source.mesh), which is "
                "used as it is: refine it in the program that made it"
            )
            self.problems.append(Problem(msg, ("mesh", "refinements")))
        if doc.level is not None and "mesh" in (geometry.source or {}):
            msg = (
                "level does not apply to a ready-made mesh (geometry.source.mesh), which is used "
                "as it is: leave level out"
            )
            self.problems.append(Problem(msg, ("mesh", "level")))
        if doc.optimize and (why := _not_optimized(geometry)):
            self.problems.append(Problem(why, ("mesh", "optimize")))
        refinements = [
            self.mesh_refinement(name, refinement, max_size, min_size)
            for name, refinement in doc.refinements.items()
        ]
        adaptive = (
            None if doc.adaptive is None else AdaptiveRefinement(**doc.adaptive.model_dump())
        )
        by_hand = "max_size" if doc.max_size is not None else "min_size"
        both = doc.level is not None and getattr(doc, by_hand) is not None
        return self.attempt(
            ("mesh", by_hand) if both else ("mesh",),
            lambda: MeshSpec(
                max_size,
                min_size,
                doc.geometric_order,
                CellShape(doc.cell_shape),
                tuple(r for r in refinements if r is not None),
                adaptive,
                doc.optimize,
                None if doc.level is None else MeshLevel(doc.level),
            ),
        )

    def mesh_refinement(
        self,
        name: str,
        doc: MeshRefinementDoc,
        max_size: MeshSize | None,
        min_size: MeshSize | None,
    ) -> MeshRefinement | None:
        """Convert one refinement (RF-05); its size must lie between the mesh's two sizes."""
        where: Location = ("mesh", "refinements", name)

        def limited() -> MeshSize:
            size = MeshSize(quantity(doc.size))
            if max_size is not None and size.meters > max_size.meters:
                msg = f"size ({size.length}) must not exceed mesh.max_size ({max_size.length})"
                raise InvariantViolationError(msg)
            if min_size is not None and size.meters < min_size.meters:
                msg = f"size ({size.length}) must not be below mesh.min_size ({min_size.length})"
                raise InvariantViolationError(msg)
            return size

        def length(key: str, value: QuantityText | None) -> Quantity | None:
            if value is None:
                return None
            return self.attempt(
                (*where, key), lambda: quantity(value).require_dimension("m", name=key)
            )

        before = len(self.problems)
        size = self.attempt((*where, "size"), limited)
        distance = length("distance", doc.distance)
        transition = length("transition", doc.transition)
        corners = doc.box
        box = (
            None
            if corners is None
            else self.attempt(
                (*where, "box"),
                lambda: MeshBox(
                    tuple(quantity(v) for v in corners[0]), tuple(quantity(v) for v in corners[1])
                ),
            )
        )
        if size is None or len(self.problems) > before:
            return None
        return self.attempt(
            where,
            lambda: MeshRefinement(
                Identifier(name),
                size,
                tuple(Identifier(r) for r in doc.regions or ()),
                tuple(Identifier(b) for b in doc.boundaries or ()),
                box,
                distance,
                transition,
            ),
        )

    def model_property(self, name: str, value: PropertyDoc | QuantityText) -> Property:
        """Convert a property of the model, its ``model`` replaced by an expression (ADR 0068)."""
        if not isinstance(value, PropertyDoc) or value.model is None:
            return _model_property(name, value)
        get = getattr(self.catalog, "property_law", None)
        if get is None:
            msg = f"unknown property model {value.model!r}; installed: (none installed)"
            raise UnknownEntityError(msg)
        law: PropertyLaw = get(value.model)
        given = value.law_keys or {}
        names = {str(i.name) for i in law.inputs}
        constants: dict[str, Quantity] = {}
        for key, item in given.items():
            if key not in names:
                try:
                    constants[key] = quantity(item)
                except DomainError as error:
                    raise SettingsError(f"{key}: {error}", (key,)) from error
        expression = law.expand(
            Identifier(name),
            Parameters.of(constants),
            {key: str(item) for key, item in given.items() if key in names},
        )
        use = LawUse(law.name, tuple((key, str(item)) for key, item in given.items()))
        plain = value.model_copy(
            update={"model": None, "law_keys": None, "expression": expression.text}
        )
        found = _model_property(name, plain)
        return replace(found, model=ExpressionModel(expression, use))

    def material(self, label: str, doc: MaterialDoc, model_name: str) -> MaterialAssignment | None:
        where: Location = ("materials", label)
        props = [
            self.attempt((*where, "properties", name), self.model_property, name, value)
            for name, value in doc.properties.items()
        ]
        refs = [
            self.attempt((*where, "references", key), to_reference, key, ref_doc)
            for key, ref_doc in doc.references.items()
        ]
        orientation = (
            None
            if doc.orientation is None
            else self.attempt((*where, "orientation"), to_orientation, doc.orientation)
        )
        if any(item is None for item in [*props, *refs]) or (
            doc.orientation is not None and orientation is None
        ):
            return None
        props_ok = [p for p in props if p is not None]
        refs_ok = [r for r in refs if r is not None]
        uses_default = any(p.reference == Identifier(MODEL_REFERENCE_KEY) for p in props_ok)
        if uses_default and MODEL_REFERENCE_KEY not in doc.references:
            refs_ok.append(
                Reference(Identifier(MODEL_REFERENCE_KEY), f"Value given in model {model_name}.")
            )

        def build() -> MaterialAssignment:
            if doc.library is not None:
                base = self.materials.get(MaterialId(doc.library))
                material = base.with_overrides(props_ok, refs_ok)
                if doc.name is not None:
                    material = replace(material, name=doc.name)
            else:
                material = Material(
                    MaterialId(f"model/{label}"),
                    doc.name or label,
                    tuple(props_ok),
                    tuple(refs_ok),
                )
            if orientation is not None:
                material = _oriented(material, orientation, doc)
            return MaterialAssignment(
                Identifier(label), material, tuple(Identifier(r) for r in doc.regions)
            )

        return self.attempt(where, build)

    def with_parameters(
        self,
        where: Location,
        doc: BoundaryConditionDoc | SourceDoc,
        specs_of: Callable[[Identifier], tuple[ParameterSpec, ...] | None],
        build: Callable[..., T],
        interface: PhysicsInterface | None,
        label: str = "",
    ) -> T | None:
        """Build a condition or source, reporting a bad parameter at the parameter's own key.

        Each value is read and checked against its specification first, located
        at ``where + (name,)``; the whole item (type, unknown or missing
        parameters) is then built and checked at ``where``.
        """
        try:
            specs = specs_of(Identifier(doc.type))
        except DomainError:
            specs = None  # an unknown type is reported by ``build``, at ``where``
        by_name = {str(spec.name): spec for spec in specs or ()}
        context = str(doc.type)
        scope = self.scope_of(interface, label)
        build = partial(build, scope=scope, external=self.external)
        if specs is None and interface is not None:  # unknown type: say that, not more
            return self.attempt((*where, "type"), build, doc, interface)
        good = True
        read = []  # kept until the build, which then finds the expressions already parsed
        for name, value in (doc.model_extra or {}).items():
            checked = self.attempt(
                (*where, name), _parameter, name, value, by_name, context, scope, self.external
            )
            good = good and checked is not None
            read.append(checked)
            if checked is not None and name in by_name:
                self.warn((*where, name), checked, scope)
        if not good:
            return None
        # The build reports unknown parameters first: point at the first of them.
        unknown = [name for name in doc.model_extra or {} if specs and name not in by_name]
        at = (*where, unknown[0]) if unknown and interface is not None else where
        return self.attempt(at, build, doc, interface)

    def configure(
        self, label: str, doc: PhysicsDoc, physics: ConfigurablePhysics
    ) -> ConfiguredPhysics | None:
        """Read the ``equation`` block of a configurable physics and configure it (ADR 0026).

        Problems point inside the block: the values it cannot read, then those
        ``configure`` finds (a :class:`SettingsError` carries its path).
        """
        where: Location = ("physics", label, "equation")
        if doc.equation is None:
            msg = (
                f"physics {label}: type {physics.name} is configured by the model and needs "
                "an 'equation' block"
            )
            self.problems.append(Problem(msg, ("physics", label)))
            return None
        block = self.equation_block(where, doc.equation)
        if block is None:
            return None
        assert self.space is not None
        return self.attempt(where, physics.configured, block, self.space)

    def equation_block(self, where: Location, raw: dict[Any, Any]) -> EquationBlock | None:
        """Turn a block of the model file into an :class:`EquationBlock`, locating problems."""
        entries: dict[str, EquationValue] = {}
        good = True
        for key, value in raw.items():
            if not isinstance(key, str):
                self.problems.append(Problem(f"a key must be a name, got {key!r}", where))
                good = False
                continue
            node = self.equation_value((*where, key), key, value)
            if node is None:
                good = False
            else:
                entries[key] = node
        return EquationBlock.of(entries) if good else None

    def equation_value(self, where: Location, name: str, raw: Any) -> EquationValue | None:
        """Read one node of an equation block: expressions and tables are parsed here."""
        if isinstance(raw, dict):
            if "expression" in raw or "table" in raw:  # never a constant: an Expression
                return self.attempt(where, _varying, name, raw)
            return self.equation_block(where, raw)
        if isinstance(raw, list):
            items = [
                self.equation_value((*where, index), name, item) for index, item in enumerate(raw)
            ]
            if any(item is None for item in items):
                return None
            return tuple(item for item in items if item is not None)
        if isinstance(raw, bool) or not isinstance(raw, str | int | float):
            msg = (
                f"{name}: expected a name, a value with a unit such as '5 mm', a number, a list, "
                f"a block, {{expression: ...}} or {{table: ...}}, got {raw!r}"
            )
            self.problems.append(Problem(msg, where))
            return None
        return raw

    def physics(self, label: str, doc: PhysicsDoc) -> PhysicsSetup | None:
        where: Location = ("physics", label)
        found = self.attempt((*where, "type"), lambda: self.catalog.get(doc.type))
        interface: PhysicsInterface | None = None
        configured = self.configured.get(label)
        if isinstance(found, ConfigurablePhysics):
            interface = None if configured is None else configured.interface
            if doc.field is not None:
                msg = (
                    f"physics {label}: type {doc.type} names its field in its 'equation' "
                    "block, not with 'field'"
                )
                self.problems.append(Problem(msg, (*where, "field")))
        elif found is not None:
            # the setup's own field name (ADR 0035); None if renaming it failed (reported)
            interface = found if doc.field is None else self.interfaces.get(label)
            if doc.equation is not None:
                msg = (
                    f"physics {label}: type {doc.type} takes no 'equation' block; only physics "
                    "configured by the model do (e.g. pde)"
                )
                self.problems.append(Problem(msg, (*where, "equation")))
        conditions = [
            self.with_parameters(
                (*where, "boundary_conditions", index),
                bc,
                lambda kind: (
                    interface.boundary_condition_type(kind).parameters if interface else None
                ),
                _boundary_condition,
                interface,
                label,
            )
            for index, bc in enumerate(doc.boundary_conditions)
        ]
        sources = [
            self.with_parameters(
                (*where, "sources", index),
                src,
                lambda kind: interface.source_type(kind).parameters if interface else None,
                _source,
                interface,
                label,
            )
            for index, src in enumerate(doc.sources)
        ]
        scope = self.scope_of(interface, label)
        initial = [
            self.attempt(
                (*where, "initial", variable), _initial, variable, value, interface, scope
            )
            for variable, value in doc.initial.items()
        ]
        for variable, ic in zip(doc.initial, initial, strict=True):
            if ic is not None:
                self.warn((*where, "initial", variable), ic.value, scope)
        regions = self.attempt(
            (*where, "regions"), lambda: tuple(Identifier(r) for r in doc.regions)
        )
        discretization = self.discretization(
            (*where, "discretization"), doc.discretization, interface
        )
        options = [
            self.attempt((*where, "options", name), _option, name, choice, interface, label)
            for name, choice in doc.options.items()
        ]
        parameters = self.physics_parameters(where, doc, interface, label)
        bodies = [
            self.attempt((*where, "bodies", name), _body, name, regions_)
            for name, regions_ in doc.bodies.items()
        ]
        temperature = self.material_temperature(where, doc, label)
        parts = [
            interface,
            regions,
            discretization,
            parameters,
            *conditions,
            *sources,
            *initial,
            *options,
            *bodies,
        ]
        if doc.material_temperature is not None and temperature is None:
            return None
        if any(part is None for part in parts):
            return None
        assert interface is not None and regions is not None and discretization is not None
        assert parameters is not None
        return self.attempt(
            where,
            lambda: PhysicsSetup(
                Identifier(label),
                interface,
                regions,
                tuple(c for c in conditions if c is not None),
                tuple(s for s in sources if s is not None),
                tuple(i for i in initial if i is not None),
                discretization,
                self.other_fields(label),
                specification=None if configured is None else configured.specification,
                equation_regions=() if configured is None else configured.regions,
                dynamics=None if doc.dynamics is None else Dynamics(doc.dynamics),
                damping=None if doc.damping is None else _rayleigh(doc.damping.rayleigh),
                options=tuple(o for o in options if o is not None),
                parameters=parameters,
                bodies=tuple(b for b in bodies if b is not None),
                material_temperature=temperature,
            ),
        )

    def material_temperature(
        self, where: Location, doc: PhysicsDoc, label: str
    ) -> Quantity | None:
        """Read the temperature of the materials of a physics (ADR 0094): one value, checked."""
        if doc.material_temperature is None:
            return None
        name = MATERIAL_TEMPERATURE
        value = self.attempt(
            (*where, name),
            _parameter,
            name,
            doc.material_temperature,
            {name: material_temperature_spec()},
            f"physics {label}",
            self.scope_of(None, label),
        )
        return value if isinstance(value, Quantity) else None

    def physics_parameters(
        self, where: Location, doc: PhysicsDoc, interface: PhysicsInterface | None, label: str
    ) -> Parameters | None:
        """Read the physics' ``parameters`` block (ADR 0027 section 2), each value at its key.

        An unknown name is reported at its own key, with the parameters the
        physics has; a missing required one at the block (or at the physics
        when the block is absent). ``None`` if anything is wrong or the
        physics is unknown.
        """
        if interface is None:
            return None
        block: Location = (*where, "parameters")
        specs = {str(spec.name): spec for spec in interface.parameters}
        scope = self.scope_of(interface, label)
        context = f"physics {label}, parameters"
        good = True
        for name, value in doc.parameters.items():
            if name not in specs:
                self.attempt((*block, name), interface.parameter, name)
                good = False
                continue
            checked = self.attempt((*block, name), _parameter, name, value, specs, context, scope)
            good = good and checked is not None
            if checked is not None:
                self.warn((*block, name), checked, scope)
        if not good:
            return None
        values = _parameters(doc.parameters, interface.parameters)
        missing = [s.name for s in interface.parameters if s.required and s.name not in values]
        if missing:
            listing = ", ".join(str(name) for name in missing)
            msg = f"{context}: missing parameters {listing}"
            self.problems.append(Problem(msg, block if doc.parameters else where))
            return None
        return values

    def coupling(self, label: str, doc: CouplingDoc) -> CouplingSetup | None:
        """Convert a coupling (ADR 0018): its type from the coupling catalog, roles and values.

        The key of the coupling's data file, if it has one, is not a parameter: the file it
        names is read here (ADR 0064).
        """
        where: Location = ("couplings", label)
        interface = self.attempt((*where, "type"), lambda: self.couplings.get(doc.type))
        if interface is None:
            return None
        specs = {str(spec.name): spec for spec in interface.parameters}
        given = dict(doc.model_extra or {})
        data: CouplingData | None = None
        if interface.data_file is not None and str(interface.data_file.parameter) in given:
            key = str(interface.data_file.parameter)
            data = self.attempt((*where, key), self.coupling_data, interface, given.pop(key))
            if data is None:
                return None
        scope = Scope(self.coordinates)  # and the time; no field
        values = [
            self.attempt(
                (*where, name), _parameter, name, value, specs, f"coupling {label}", scope
            )
            for name, value in given.items()
        ]
        if any(value is None for value in values):
            return None

        def build() -> CouplingSetup:
            return CouplingSetup(
                Identifier(label),
                interface,
                tuple(
                    (Identifier(role), Identifier(p))
                    for role, p in doc.physics.items()
                    if isinstance(p, str)
                ),
                tuple(Identifier(r) for r in doc.regions),
                _parameters(given, interface.parameters),
                tuple(
                    (Identifier(role), name, Identifier(p))
                    for role, several in doc.physics.items()
                    if not isinstance(several, str)
                    for name, p in several.items()
                ),
                data,
            )

        return self.attempt(_coupling_location(where, doc, interface, given), build)

    def coupling_data(self, interface: CouplingInterface, name: Any) -> CouplingData:
        """Read the data file of a coupling; what is wrong in it is said with its line."""
        assert interface.data_file is not None
        if not isinstance(name, str):
            msg = f"{interface.data_file.parameter}: expected the name of a file, got {name!r}"
            raise InvariantViolationError(msg)
        read = getattr(self.couplings, "coupling_file", None)
        if read is None:
            msg = f"{name}: this program cannot read the files of couplings"
            raise InvariantViolationError(msg)
        found: CouplingFile = read(name)
        try:
            content = interface.data_file.read(found.document.data)
        except SettingsError as error:
            message = f"{dotted(error.path)}: {error}" if error.path else str(error)
            line = found.document.line_of(error.path)
            raise DocumentError(message, name, line) from error
        except DomainError as error:
            raise DocumentError(str(error), name) from error
        return CouplingData(name, found.sha256, content)

    def discretization(
        self,
        where: Location,
        doc: DiscretizationDoc | None,
        interface: PhysicsInterface | None,
    ) -> Discretization | None:
        """Read the degree and each block of physics settings, each at its own key.

        A block (``discretization.<name>``) is read by the physics'
        :class:`~omphys.domain.physics.DiscretizationSection`; its errors point
        inside the block. With an unknown physics only the degree is read.
        """
        degree = self.attempt((*where, "degree"), _degree, doc, interface)
        quadrature = None if doc is None else doc.quadrature_degree
        sections: list[tuple[Identifier, object] | None] = []
        for name, raw in ((doc.model_extra or {}) if doc is not None else {}).items():
            if interface is None:
                continue
            sections.append(self.attempt((*where, name), _section, interface, name, raw))
        if degree is None or any(section is None for section in sections):
            return None
        return self.attempt(
            where,
            lambda: Discretization(
                degree, tuple(s for s in sections if s is not None), quadrature
            ),
        )

    def study(self, label: str, doc: StudyDoc) -> Study | None:
        where: Location = ("studies", label)
        steps = [
            self.attempt((*where, "steps", index), _step, step)
            for index, step in enumerate(doc.steps)
        ]
        if any(step is None for step in steps):
            return None
        self._unused_coupling_settings(where, doc)
        return self.attempt(
            where,
            lambda: Study(
                Identifier(label),
                tuple(s for s in steps if s is not None),
                CouplingStrategy(doc.coupling_strategy),
            ),
        )

    def _unused_coupling_settings(self, where: Location, doc: StudyDoc) -> None:
        """Warn about ``coupling:`` settings of a step solved by the monolithic strategy.

        Those settings drive the segregated loop (ADR 0018); the monolithic
        strategy's Newton's method follows the step's ``solver:`` settings and
        ignores them. A warning, not an error: the model still runs.
        """
        for index, step in enumerate(doc.steps):
            if isinstance(step, EigenfrequencyDoc | EigenvalueDoc | BucklingDoc):
                continue  # no coupling settings: physics are solved on their own
            given = [] if step.coupling is None else list(step.coupling.model_fields_set)
            strategy = step.coupling_strategy or doc.coupling_strategy
            if not given or strategy != "monolithic":
                continue
            names = ", ".join(name for name in CouplingSettingsDoc.model_fields if name in given)
            source = "step" if step.coupling_strategy else "study"
            message = (
                f"coupling settings ({names}) are those of the segregated loop; the "
                f"monolithic strategy (set by the {source}) ignores them: its Newton's "
                "method follows the step's solver settings"
            )
            self.warnings.append(Problem(message, (*where, "steps", index, "coupling")))

    def region_integral(self, name: str, doc: RegionIntegralDoc) -> RegionIntegral | None:
        """Convert a region integral (ADR 0041), reporting a bad expression at its key."""
        where: Location = ("output", "region_integrals", name)
        try:
            Expression.parse(doc.expression)
        except ExpressionError as error:
            self.problems.append(Problem.of(error, (*where, "expression")))
            return None
        return self.attempt(where, _region_integral, name, doc)

    def boundary_integral(self, name: str, doc: BoundaryIntegralDoc) -> BoundaryIntegral | None:
        """Convert a boundary integral (ADR 0093), reporting a bad expression at its key."""
        where: Location = ("output", "boundary_integrals", name)
        try:
            Expression.parse(doc.expression)
        except ExpressionError as error:
            self.problems.append(Problem.of(error, (*where, "expression")))
            return None
        return self.attempt(where, _boundary_integral, name, doc)

    def state_variable(self, name: str, doc: StateVariableDoc) -> StateVariableSpec | None:
        """Convert a state variable (ADR 0042, 0068), reporting a bad expression or value there."""
        where: Location = ("state_variables", name)
        if (doc.rate is None) == (doc.maximum is None):
            msg = f"state variable {name}: give either a rate or a maximum"
            self.problems.append(Problem(msg, where))
            return None
        key, text = ("rate", doc.rate) if doc.maximum is None else ("maximum", doc.maximum)
        assert text is not None
        if key == "maximum":
            given = {"scheme", "coupling", "coupling_tolerance"} & doc.model_fields_set
            for refused in sorted(given):
                msg = f"state variable {name}: {refused} does not apply with maximum (ADR 0068)"
                self.problems.append(Problem(msg, (*where, refused)))
            if given:
                return None
        try:
            definition = Expression.parse(text)
        except ExpressionError as error:
            self.problems.append(Problem.of(error, (*where, key)))
            return None
        initial: ParameterValue | None
        if doc.initial is not None:
            initial = self.attempt((*where, "initial"), parameter_value, "initial", doc.initial)
        elif key == "maximum":  # zero of the SI unit, also for a unit with an offset
            initial = self.attempt(
                (*where, "unit"),
                lambda: Quantity.of(0, doc.unit.strip() or "1", difference=True),
            )
        else:
            msg = f"state variable {name}: a rate needs an initial value"
            self.problems.append(Problem(msg, (*where, "initial")))
            return None
        if initial is None:
            return None
        return self.attempt(
            where,
            lambda: StateVariableSpec(
                Identifier(name),
                Identifier(doc.physics),
                doc.unit,
                definition if key == "rate" else None,
                initial,
                tuple(Identifier(r) for r in doc.regions),
                None if doc.scheme is None else StateScheme(doc.scheme),
                doc.degree,
                StateCoupling(doc.coupling),
                doc.coupling_tolerance,
                maximum=definition if key == "maximum" else None,
            ),
        )

    def name_source_states(self, label: str, doc: PhysicsDoc) -> None:
        """Let expressions read the state variables a physics' sources bring (ADR 0061).

        Only the names and units; what is wrong with a source is reported when it is built.
        """
        interface = self.interfaces.get(label)
        if interface is None:
            return
        for source in doc.sources:
            try:
                state = interface.source_type(source.type).state
                if state is None:
                    continue
                given = (source.model_extra or {}).get(str(state.parameter))
                named = None if given is None else str(given)
                name = state.name(named, str(interface.variables[0].name))
                self.state_fields.setdefault(str(name), FieldVariable(name, state.unit))
            except DomainError:
                continue

    def event(self, name: str, doc: EventDoc) -> Event | None:
        """Convert an event (ADR 0043), reporting a bad value or bad times at their keys."""
        where: Location = ("events", name)
        try:
            value = Expression.parse(doc.value)
        except ExpressionError as error:
            self.problems.append(Problem.of(error, (*where, "value")))
            return None
        when = self.attempt((*where, "at"), _event_times, doc)
        if when is None:
            return None
        return self.attempt(
            where,
            lambda: Event(
                Identifier(name),
                Identifier(doc.physics),
                when,
                Identifier(doc.set),
                value,
                None if doc.probe is None else Identifier(doc.probe),
                None if doc.region is None else Identifier(doc.region),
                Aggregate(doc.aggregate),
            ),
        )

    def probe(self, label: str, doc: ProbeDoc) -> Probe | None:
        """Convert a probe, reporting a coordinate that is not a length at its own index."""
        where: Location = ("probes", label)
        name = self.attempt(where, lambda: Identifier(label))

        def lengths(path: Location, values: list[QuantityText]) -> tuple[Quantity, ...] | None:
            read = [
                self.attempt((*path, index), _length, value) for index, value in enumerate(values)
            ]
            good = [q for q in read if q is not None]
            return None if len(good) < len(read) else tuple(good)

        if doc.point is not None:
            point = lengths((*where, "point"), doc.point)
            if name is None or point is None:
                return None
            return self.attempt((*where, "point"), PointProbe, name, point)
        assert doc.line is not None
        start = lengths((*where, "line", "from"), doc.line.start)
        end = lengths((*where, "line", "to"), doc.line.end)
        if name is None or start is None or end is None:
            return None
        if doc.line.points > MAX_LINE_POINTS:
            msg = f"probe {label}: a line has at most {MAX_LINE_POINTS} points"
            self.problems.append(Problem(msg, (*where, "line", "points")))
            return None
        return self.attempt((*where, "line"), LineProbe, name, start, end, doc.line.points)

    def constraint(self, label: str, doc: PeriodicConstraintDoc) -> PeriodicConstraint | None:
        """Convert a periodic constraint (ADR 0052); lengths and angles go to SI here."""
        where: Location = ("constraints", label)
        transform: Translation | Rotation | None
        if doc.translation is not None:
            vector = doc.translation
            transform = self.attempt(
                (*where, "translation"),
                lambda: Translation(tuple(_constraint_length(v) for v in vector)),
            )
        else:
            rotation = doc.rotation
            assert rotation is not None  # the schema asks for one of the two
            transform = self.attempt(
                (*where, "rotation"),
                lambda: Rotation(
                    constant_angle(rotation.angle),
                    tuple(_constraint_length(v) for v in rotation.center),
                    None if rotation.axis is None else tuple(rotation.axis),
                ),
            )
        if transform is None:
            return None
        return self.attempt(
            where,
            lambda: PeriodicConstraint(
                Identifier(label),
                tuple(Identifier(n) for n in doc.source),
                tuple(Identifier(n) for n in doc.target),
                transform,
                tuple(Identifier(n) for n in doc.physics),
                doc.antiperiodic,
            ),
        )


def _interface(base: Geometry, name: str, doc: InterfaceDoc, restricted: bool) -> Boundary:
    """Build an interface of ``base`` (ADR 0020), checking its regions against the declared."""
    interface = Boundary(
        Identifier(name),
        sides=(Identifier(doc.between[0]), Identifier(doc.between[1])),
        restricted=restricted,
    )
    Geometry(base.space, base.regions, (interface,))  # the domain's checks, for this entry
    return interface


def _not_optimized(geometry: GeometryDoc) -> str | None:
    """Why ``mesh.optimize`` does not apply to this geometry; ``None`` if it does."""
    if geometry.space != "3d":
        return f"optimize improves tetrahedra, and a {geometry.space} model has none: leave it out"
    if "mesh" in (geometry.source or {}):
        return (
            "optimize does not apply to a ready-made mesh (geometry.source.mesh), which is used "
            "as it is: improve it in the program that made it"
        )
    return None


def _global_variable(name: str, doc: GlobalVariableDoc) -> GlobalVariable:
    """Build a global variable (ADR 0043)."""
    return GlobalVariable(Identifier(name), doc.unit, quantity(doc.initial))


def _event_times(doc: EventDoc) -> EventTimes:
    """Read the instants of an event (ADR 0043)."""
    at = doc.at

    def time(value: QuantityText | None) -> Quantity | None:
        return None if value is None else quantity(value)

    return EventTimes(
        time(at.start), time(at.period), time(at.end), tuple(quantity(t) for t in at.times)
    )


def _region_integral(name: str, doc: RegionIntegralDoc) -> RegionIntegral:
    """Build a region integral (ADR 0041); the model checks its expression and references."""
    return RegionIntegral(
        Identifier(name),
        Expression.parse(doc.expression),
        tuple(Identifier(r) for r in doc.regions),
        None if doc.physics is None else Identifier(doc.physics),
        IntegralOperation(doc.operation),
        doc.points_degree,
    )


def _boundary_integral(name: str, doc: BoundaryIntegralDoc) -> BoundaryIntegral:
    """Build a boundary integral (ADR 0093); the model checks its expression and references."""
    return BoundaryIntegral(
        Identifier(name),
        Expression.parse(doc.expression),
        tuple(Identifier(b) for b in doc.boundaries),
        None if doc.side is None else Identifier(doc.side),
        None if doc.physics is None else Identifier(doc.physics),
        IntegralOperation(doc.operation),
        doc.points_degree,
    )


def _with_integrals(
    output: OutputSettings,
    regions: tuple[RegionIntegral, ...],
    boundaries: tuple[BoundaryIntegral, ...],
) -> OutputSettings:
    return replace(output, region_integrals=regions, boundary_integrals=boundaries)


def _output(doc: OutputDoc) -> OutputSettings:
    aggregates = doc.region_aggregates
    return OutputSettings(
        tuple(OutputFormat(name) for name in doc.formats),
        acceleration=doc.acceleration,
        region_aggregates=(aggregates,) if isinstance(aggregates, str) else tuple(aggregates),
        boundary_series=doc.boundary_series,
    )


def _length(value: QuantityText) -> Quantity:
    """Read a probe coordinate, which must be a length (a bare number is not)."""
    return quantity(value).require_dimension("m", name="probe coordinate")


def _constraint_length(value: QuantityText) -> Quantity:
    """Read a translation component or a rotation centre coordinate, which must be a length."""
    return quantity(value).require_dimension("m", name="constraint coordinate")


def _oriented(material: Material, orientation: Orientation, doc: MaterialDoc) -> Material:
    """Apply a material entry's ``orientation`` to its principal properties (ADR 0048).

    A property given in the entry with its own ``orientation`` keeps it.

    Raises
    ------
    InvariantViolationError
        If the material has no property given by principal values.
    """
    own = {
        name
        for name, value in doc.properties.items()
        if isinstance(value, PropertyDoc) and value.orientation is not None
    }
    principal = [p for p in material.properties if isinstance(p.model, PrincipalModel)]
    if not principal:
        msg = (
            f"material {material.id}: 'orientation' places the local axes of properties given "
            "by 'principal' values, and it has none"
        )
        raise InvariantViolationError(msg)
    return material.with_overrides(
        replace(p, model=p.model.with_orientation(orientation))
        for p in principal
        if str(p.name) not in own and isinstance(p.model, PrincipalModel)
    )


def _model_property(name: str, value: PropertyDoc | QuantityText) -> Property:
    doc = value if isinstance(value, PropertyDoc) else PropertyDoc(value=value)
    return to_property(name, doc, default_reference=MODEL_REFERENCE_KEY)


def _co_simulation_interface(
    name: str, doc: CoSimulationInterfaceDoc, space: Space
) -> CoSimulationInterface:
    """Read what the core knows of an interface of a co-simulation (ADR 0053)."""
    reads: list[ExternalField] = []
    for key, given in doc.read.items():
        field = given
        if isinstance(field, str):  # name and unit alone (ADR 0065)
            if not doc.regions:
                msg = (
                    f"{key}: on boundaries write {{name: ..., unit: ...}}; the short form "
                    f"'{key}: {field}' is for interfaces of regions"
                )
                raise SettingsError(msg, ("read", key))
            field = ExternalFieldDoc(name=key, unit=field)
        if field.vector and doc.regions:
            msg = f"{field.name}: an interface of regions reads scalars, not vectors"
            raise InvariantViolationError(msg)
        if field.vector and space is Space.LINE:
            msg = f"{field.name}: a 1d model has no vectors"
            raise InvariantViolationError(msg)
        names = (
            [f"{field.name}_{axis}" for axis in space.coordinates]
            if field.vector
            else [field.name]
        )
        reads.extend(ExternalField(Identifier(n), field.unit) for n in names)
    return CoSimulationInterface(
        Identifier(name),
        Identifier(doc.physics),
        tuple(Identifier(b) for b in doc.boundaries or ([] if doc.regions else [name])),
        tuple(reads),
        tuple(Identifier(r) for r in doc.regions),
    )


def _boundary_condition(
    doc: BoundaryConditionDoc,
    interface: PhysicsInterface | None,
    *,
    scope: Scope,
    external: Mapping[str, Dimension],
) -> BoundaryCondition:
    kind = Identifier(doc.type)
    # Check the type first, so the error points to this condition (and its specs tell
    # which parameters are names).
    specs = interface.boundary_condition_type(kind).parameters if interface else ()
    condition = BoundaryCondition(
        kind,
        tuple(Identifier(b) for b in doc.boundaries),
        _parameters(doc.model_extra, specs, external),
    )
    if interface is not None:
        check_parameters(condition.parameters, specs, context=f"{condition.type}", scope=scope)
    return condition


def _source(
    doc: SourceDoc,
    interface: PhysicsInterface | None,
    *,
    scope: Scope,
    external: Mapping[str, Dimension],
) -> Source:
    kind = Identifier(doc.type)
    specs = interface.source_type(kind).parameters if interface else ()
    regions = tuple(Identifier(r) for r in doc.regions)
    source = Source(kind, regions, _parameters(doc.model_extra, specs, external))
    if interface is not None:  # check here too, so the error points to this source
        check_parameters(source.parameters, specs, context=f"{source.type}", scope=scope)
    return source


def _degree(doc: DiscretizationDoc | None, interface: PhysicsInterface | None) -> int:
    """Read the element degree and check it against the physics, if the physics is known."""
    if doc is not None and (interface is None or "degree" in doc.model_fields_set):
        discretization = Discretization(doc.degree)
    elif interface is not None:
        discretization = Discretization(interface.default_degree)
    else:
        discretization = Discretization()
    if interface is not None:  # check here too, so the error points to the degree
        interface.check_discretization(discretization)
    return discretization.degree


def _section(interface: PhysicsInterface, name: str, raw: Any) -> tuple[Identifier, object]:
    """Read a block of physics settings under ``discretization`` (e.g. ``surface_to_surface``)."""
    section = interface.discretization_section(name)
    return section.name, section.read(raw)


def _varying(name: str, raw: dict[str, Any]) -> Expression:
    """Read ``{expression: ...}`` or ``{table: ...}`` (ADR 0015) as an expression."""
    value = parameter_value(name, raw)
    assert isinstance(value, Expression)
    return value


def _initial(
    variable: str, value: Any, interface: PhysicsInterface | None, scope: Scope
) -> InitialCondition:
    """Read an initial value and check it against its field, if the physics is known."""
    v = parameter_value(variable, value)
    if interface is not None:
        check_initial_value(interface.initial_target(variable), v, scope=scope)
    return InitialCondition(Identifier(variable), v)


def _coupling_location(
    where: Location, doc: CouplingDoc, interface: CouplingInterface, given: Mapping[str, Any]
) -> Location:
    """Where the check of a whole coupling points: its roles, regions or first unknown key."""
    roles = {str(role.name): role for role in interface.roles}
    bound: list[str] = []
    for name, value in doc.physics.items():
        if name not in roles or roles[name].several != isinstance(value, dict):
            return (*where, "physics")
        bound += [value] if isinstance(value, str) else value.values()
    missing = {n for n, role in roles.items() if not role.optional} - set(doc.physics)
    if missing or len(set(bound)) != len(bound):
        return (*where, "physics")
    if len(set(doc.regions)) != len(doc.regions):
        return (*where, "regions")
    names = {str(spec.name) for spec in interface.parameters}
    unknown = [name for name in given if name not in names]
    return (*where, unknown[0]) if unknown else where


def _parameter(
    name: str,
    value: Any,
    specs: dict[str, ParameterSpec],
    context: str,
    scope: Scope,
    external: Mapping[str, Dimension] | None = None,
) -> ParameterInput:
    """Read one parameter and check it against its specification, if one is known."""
    spec = specs.get(name)
    v = (
        identifier_value(name, value)
        if spec and spec.is_identifier
        else _with_external(parameter_value(name, value), external)
    )
    if spec is not None:
        spec.check(v, context=context, scope=scope)
    return v


def _with_external(
    value: ParameterValue, external: Mapping[str, Dimension] | None
) -> ParameterValue:
    """Let an expression read the fields another program gives (ADR 0053)."""
    if external and isinstance(value, Expression):
        return value.with_external(external)
    return value


def _parameters(
    extra: dict[str, Any] | None,
    specs: tuple[ParameterSpec, ...],
    external: Mapping[str, Dimension] | None = None,
) -> Parameters:
    """Read the parameters of a condition or source; names for identifier parameters."""
    names = {str(spec.name) for spec in specs if spec.is_identifier}
    return Parameters.of(
        {
            name: identifier_value(name, value)
            if name in names
            else _with_external(parameter_value(name, value), external)
            for name, value in (extra or {}).items()
        }
    )


def _solver(doc: SolverDoc | None) -> SolverSettings:
    if doc is None:
        return SolverSettings()
    given = doc.model_dump(exclude_none=True)
    if "linear_solver" in given:
        given["linear_solver"] = LinearSolver(given["linear_solver"])
    if "line_search" in given:
        given["line_search"] = LineSearch(given["line_search"])
    if doc.fieldsplit is not None:
        split = doc.fieldsplit
        given["fieldsplit"] = FieldSplitSettings(
            FieldSplitType(split.type or FieldSplitType.MULTIPLICATIVE.value),
            tuple((Identifier(label), BlockSolver(name)) for label, name in split.blocks.items()),
        )
    return SolverSettings(**given)


def _option_text(value: bool | int | float | str) -> str:
    """Text of an option's value: ``true``/``false`` for a flag, ``repr`` for a number."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else repr(value)


def _eigen_solver(doc: EigenSolverDoc | None) -> tuple[SolverSettings, EigenSolverSettings]:
    """Split an eigenvalue step's ``solver`` into linear and eigensolver settings (ADR 0051)."""
    if doc is None:
        return SolverSettings(), EigenSolverSettings()
    eigen: dict[str, Any] = {}
    if doc.tolerance is not None:
        eigen["tolerance"] = doc.tolerance
    if doc.max_iterations is not None:
        eigen["max_iterations"] = doc.max_iterations
    if doc.options:
        eigen["options"] = tuple((k, _option_text(v)) for k, v in doc.options.items())
    linear = SolverDoc(**doc.model_dump(exclude={"tolerance", "max_iterations", "options"}))
    return _solver(linear), EigenSolverSettings(**eigen)


def _adaptive(doc: AdaptiveDoc | None) -> AdaptiveStepping | None:
    if doc is None:
        return None
    given: dict[str, Any] = {
        name: quantity(value)
        for name, value in doc.model_dump(exclude_none=True).items()
        if name != "tolerance"
    }
    if doc.tolerance is not None:
        given["tolerance"] = doc.tolerance
    return AdaptiveStepping(**given)


def _accelerated(settings: CouplingSettings) -> str:
    """Describe the acceleration of a segregated loop for the solve-order note, if any."""
    if settings.acceleration is CouplingAcceleration.NONE:
        return ""
    if settings.acceleration is CouplingAcceleration.ANDERSON:
        return f", anderson acceleration over {settings.history} sweeps"
    return f", {settings.acceleration.value} acceleration"


def _coupling_settings(doc: CouplingSettingsDoc | None) -> CouplingSettings:
    if doc is None:
        return CouplingSettings()
    given = doc.model_dump(exclude_none=True)
    if "acceleration" in given:
        given["acceleration"] = CouplingAcceleration(given["acceleration"])
    return CouplingSettings(**given)


def _step(
    doc: StationaryDoc | TransientDoc | EigenfrequencyDoc | EigenvalueDoc | BucklingDoc,
) -> Step:
    physics = tuple(Identifier(p) for p in doc.physics)
    if isinstance(doc, BucklingDoc):
        linear, eigensolver = _eigen_solver(doc.solver)
        return Buckling(
            doc.modes,
            Normalization(doc.normalization),
            physics,
            linear,
            eigensolver=eigensolver,
        )
    if isinstance(doc, EigenfrequencyDoc):
        linear, eigensolver = _eigen_solver(doc.solver)
        around = Quantity.of(0, "Hz") if doc.around is None else quantity(doc.around)
        return Eigenfrequency(
            doc.modes,
            around,
            Normalization(doc.normalization),
            physics,
            linear,
            eigensolver=eigensolver,
            prestress=Prestress(doc.prestress),
            damped=doc.damped,
        )
    if isinstance(doc, EigenvalueDoc):
        linear, eigensolver = _eigen_solver(doc.solver)
        around = Quantity.of(0, "1/s") if doc.around is None else quantity(doc.around)
        return Eigenvalue(
            doc.modes,
            around,
            Normalization(doc.normalization),
            physics,
            linear,
            eigensolver=eigensolver,
        )
    strategy = None if doc.coupling_strategy is None else CouplingStrategy(doc.coupling_strategy)
    coupling = _coupling_settings(doc.coupling)
    if isinstance(doc, StationaryDoc):
        return Stationary(physics, _solver(doc.solver), strategy, coupling)
    start = {"start": quantity(doc.span.start)} if doc.span.start is not None else {}
    span = TimeSpan(end=quantity(doc.span.end), step=quantity(doc.span.step), **start)
    return Transient(
        span,
        physics,
        TimeScheme(doc.scheme),
        _solver(doc.solver),
        doc.output_every,
        _adaptive(doc.adaptive),
        strategy,
        coupling,
        doc.spectral_radius,
    )


def subdomain_notes(model: SimulationModel) -> list[Problem]:
    """Return one note per physics with its regions, when some physics is on part of them.

    ADR 0025: a physics whose ``regions`` leave a region out is solved on a
    sub-mesh of its regions. Each physics gets its regions (or "every region")
    and its one-sided interfaces, with the side that is in it; models whose
    physics all apply everywhere get no note. The area of the cut (the faces
    between the physics' regions and the others, insulated unless an interface
    there has a condition) is known once the mesh exists: ``omphys run`` reports it.
    """
    if all(model.is_whole_domain(setup) for setup in model.physics):
        return []
    notes: list[Problem] = []
    for setup in model.physics:
        path: Location = ("physics", str(setup.label))
        if model.is_whole_domain(setup):
            notes.append(Problem(f"physics {setup.label}: every region", path))
            continue
        regions = ", ".join(str(r) for r in model.regions_of(setup))
        text = f"physics {setup.label}: regions {regions} only (solved on a sub-mesh)"
        sided = model.one_sided_interfaces(setup)
        if sided:
            text += "; one-sided interfaces (outer faces for it): " + ", ".join(
                f"{name} (side {side})" for name, side in sided
            )
        notes.append(Problem(text, (*path, "regions")))
    return notes


def solve_order_notes(model: SimulationModel) -> list[Problem]:
    """Return notes saying how each step solves physics that read each other (ADR 0018).

    For every step with a dependence between physics: the solve order, with
    the coupled groups and their strategy, then one line per field read from
    another physics, saying through what (coupling, material table,
    expression). Steps whose physics are independent get no note.
    """
    notes: list[Problem] = []
    needs = model.field_needs()
    for study in model.studies:
        for number, step in enumerate(study.steps, start=1):
            plan = model.solve_plan(study, step)
            in_step = {label for group in plan.groups for label in group}
            linked = [n for n in needs if n.physics in in_step]
            if not linked:
                continue
            path: Location = ("studies", str(study.name), "steps", number - 1)
            order = ", then ".join(
                " + ".join(str(label) for label in group) for group in plan.groups
            )
            text = f"study {study.name}, step {number}: solves {order}"
            if plan.coupled:
                settings = plan.settings
                groups = "; ".join(" + ".join(str(x) for x in group) for group in plan.coupled)
                if plan.strategy is CouplingStrategy.MONOLITHIC:
                    text += (
                        f"; coupled: {groups}, monolithic (one Newton's method over the "
                        "group, with the step's solver settings"
                    )
                    if step.solver.linear_solver is LinearSolver.FIELDSPLIT:
                        text += f", {step.solver.split.type.value} field-split preconditioner"
                    text += ")"
                else:
                    text += (
                        f"; coupled: {groups}, {plan.strategy.value} (tolerance "
                        f"{settings.tolerance:g}, at most {settings.max_iterations} "
                        f"iterations, relaxation {settings.relaxation:g}{_accelerated(settings)})"
                    )
            notes.append(Problem(text, path))
            seen: set[tuple[Identifier, Identifier, str]] = set()
            for need in linked:
                solvers = [s for s in model.solvers_of(need.field) if s != need.physics]
                key = (need.physics, need.field, need.via)
                if len(solvers) != 1 or key in seen:
                    continue
                seen.add(key)
                held = "" if solvers[0] in in_step else ", held at its result of an earlier step"
                notes.append(
                    Problem(
                        f"  {need.physics} reads {need.field} from {solvers[0]} "
                        f"({need.via}){held}",
                        need.path,
                    )
                )
    return notes


def to_model(
    doc: ModelDoc,
    catalog: PhysicsCatalog,
    materials: MaterialRepository,
    warnings: list[Problem] | None = None,
    notes: list[Problem] | None = None,
    couplings: CouplingCatalog | None = None,
) -> tuple[SimulationModel | None, tuple[Problem, ...]]:
    """Convert a model document into a :class:`SimulationModel`.

    Parameters
    ----------
    doc : ModelDoc
        The parsed and shape-checked model document.
    catalog : PhysicsCatalog
        Where to find the physics named by ``type``.
    materials : MaterialRepository
        Where to find the materials named by ``library``.
    warnings : list of Problem, optional
        Receives the warnings found (legal but suspicious values, such as
        ``temperature + 5[degC]``), when given.
    notes : list of Problem, optional
        Receives the notes of the physics' rules for the validation summary
        (e.g. the radiation enclosures and their surfaces) and the solve order
        of physics that read each other (ADR 0018), when given.
    couplings : CouplingCatalog, optional
        Where to find the couplings named by ``type`` (ADR 0018); none
        installed when omitted.

    Returns
    -------
    tuple
        The model (``None`` if anything is wrong) and every problem found.
    """
    converter = _Converter(catalog, materials, couplings)
    model = converter.model(doc)
    if warnings is not None:
        warnings.extend(converter.warnings)
    if notes is not None:
        notes.extend(converter.notes)
    return model, tuple(converter.problems)


class _NoPhysics:
    """The physics catalog of a geometry-only conversion: never asked."""

    def names(self) -> tuple[str, ...]:
        return ()

    def get(self, name: str) -> PhysicsInterface | ConfigurablePhysics:
        msg = f"no physics in a geometry-only model (asked for {name!r})"
        raise UnknownEntityError(msg)


class _NoMaterials:
    """The material library of a geometry-only conversion: never asked."""

    def get(self, material_id: MaterialId) -> Material:
        msg = f"no materials in a geometry-only model (asked for {material_id})"
        raise UnknownEntityError(msg)


def _mesh_source_problems(doc: GeometryDoc) -> list[Problem]:
    """Check the names and selectors of a ready-made mesh, without opening it (ADR 0060)."""
    source = doc.source or {}
    if "mesh" not in source:
        return []
    errors = mesh_source_errors(source, Space(doc.space), doc.regions, doc.boundaries)
    return [  # the problem shows the location, so the message goes without it
        Problem(str(e).removeprefix(dotted(e.location)).lstrip(": "), e.location) for e in errors
    ]


def _unused_shapes(source: Mapping[str, Any] | None) -> list[Problem]:
    """Warn of each shape of ``geometry.source`` that no region uses (ADR 0066).

    A run goes on without it. The rest of the source is checked by the geometry adapters.
    """
    shapes, regions = (source or {}).get("shapes"), (source or {}).get("regions")
    if not isinstance(shapes, Mapping) or not isinstance(regions, Mapping) or not regions:
        return []
    used: set[str] = set()
    waiting: list[Any] = list(regions.values())
    while waiting:
        part = waiting.pop()
        if isinstance(part, str):
            used.add(part)
        elif isinstance(part, Mapping):
            waiting.extend(part.values())
        elif isinstance(part, list):
            waiting.extend(part)
    rest = "is not used by any region: a run leaves it out, and only the preview shows it"
    return [
        Problem(f"{name} {rest}", ("geometry", "source", "shapes", str(name)))
        for name in shapes
        if name not in used
    ]


STRAIGHT_PRIMITIVES = {"interval": "an interval", "rectangle": "a rectangle", "box": "a box"}
ROUND_FIELDS = ("center", "radius", "inner_radius", "outer_radius", "height", "axis")
"""Fields that only the round primitives read."""


def _ignored_lengths(source: Mapping[str, Any] | None) -> list[Problem]:
    """Warn of each field of a round primitive given to one with straight sides.

    The run ignores it. It is no error, since files with one were always accepted (ADR 0056);
    a round primitive refuses the fields it does not take, in the geometry adapters.
    """
    given = source or {}
    kind = STRAIGHT_PRIMITIVES.get(str(given.get("primitive")))
    if kind is None:
        return []
    return [
        Problem(f"{name} does not apply to {kind} and is ignored", ("geometry", "source", name))
        for name in ROUND_FIELDS
        if given.get(name) is not None
    ]


def to_geometry_model(
    doc: GeometryOnlyDoc, warnings: list[Problem] | None = None
) -> tuple[SimulationModel | None, tuple[Problem, ...]]:
    """Convert the geometry part of a model file into a geometry-only model (ADR 0036).

    Only ``geometry`` and ``mesh`` are converted, with the same checks and locations as
    :func:`to_model`; the result is :meth:`SimulationModel.geometry_only`, which only the
    geometry adapters (the preview) may be given. A ``name`` that is not an identifier is
    replaced by ``geometry``: it only names Gmsh's model.

    Parameters
    ----------
    doc : GeometryOnlyDoc
        The shape-checked geometry part.
    warnings : list of Problem, optional
        Receives the warnings found, as in :func:`to_model`, when given.

    Returns
    -------
    tuple
        The model (``None`` if the geometry or the mesh is wrong) and every problem found.
    """
    converter = _Converter(_NoPhysics(), _NoMaterials())
    converter.space = Space(doc.geometry.space)
    converter.coordinates = converter.space.coordinates
    geometry = converter.geometry(doc.geometry)
    mesh = converter.mesh(doc.mesh, doc.geometry)
    if warnings is not None:
        warnings.extend(converter.warnings)
    if converter.problems or geometry is None or mesh is None:
        return None, tuple(converter.problems)
    try:
        name = Identifier(doc.name)
    except DomainError:
        name = Identifier("geometry")
    if wrong := mesh.reference_problems(geometry):  # what the whole model checks when built
        return None, tuple(Problem(message, ("mesh", *path)) for message, path in wrong)
    return SimulationModel.geometry_only(name, geometry, mesh), ()


def to_verification(
    doc: VerificationDoc, model: SimulationModel
) -> tuple[ManufacturedSolution | None, tuple[Problem, ...]]:
    """Convert a ``verification:`` block (ADR 0026, item 5) against a valid model.

    Parameters
    ----------
    doc : VerificationDoc
        The shape-checked block.
    model : SimulationModel
        The model it belongs to: the physics and field are looked up there, and
        the solution checked against the field's dimension and the space.

    Returns
    -------
    tuple
        The manufactured solution (``None`` if anything is wrong) and every
        problem found, located under ``verification``.
    """
    where: Location = ("verification",)
    if doc.physics is None:
        if len(model.physics) != 1:
            labels = ", ".join(str(p.label) for p in model.physics)
            msg = f"the model has several physics ({labels}): name the one to verify"
            return None, (Problem(msg, (*where, "physics")),)
        setup = model.physics[0]
    else:
        try:
            setup = model.physics_setup(doc.physics)
        except DomainError as error:
            return None, (Problem.of(error, (*where, "physics")),)
    names = [str(v.name) for v in setup.interface.variables]
    if doc.field is None and len(names) != 1:
        msg = f"physics {setup.label} solves several fields ({', '.join(names)}): name one"
        return None, (Problem(msg, (*where, "field")),)
    field = doc.field if doc.field is not None else names[0]
    if field not in names:
        msg = f"physics {setup.label} does not solve {field!r}; fields: {', '.join(names)}"
        return None, (Problem(msg, (*where, "field")),)
    variable = next(v for v in setup.interface.variables if str(v.name) == field)
    text = doc.solution if isinstance(doc.solution, str) else doc.solution.expression
    location: Location = (*where, "solution")
    try:
        solution = Expression.parse(text)
        checked = check(solution, Scope(model.geometry.space.coordinates))
        if checked.dimension != variable.dimension:
            msg = (
                f"the manufactured solution must have the dimension of {field} "
                f"({variable.unit}), the expression gives {checked.dimension}"
            )
            raise ExpressionError(msg, text, 0, len(text))
        manufactured = ManufacturedSolution(setup.label, variable.name, solution, doc.levels)
    except ExpressionError as error:
        return None, (Problem.of(error, location),)
    except DomainError as error:
        return None, (Problem.of(error, where),)
    return manufactured, ()

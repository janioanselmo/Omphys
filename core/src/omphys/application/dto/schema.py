"""Pydantic v2 schema of the model and material files (ADR 0004).

These classes only describe the shape of the files. Units, names and
cross-references are checked when the documents are converted into domain
objects (:mod:`omphys.application.dto.convert`).

Physical values are written as text with a unit, such as ``"5 mm"`` or
``"37 degC"``; a bare number means a dimensionless value. Parameters and
initial values may also be ``{expression: "..."}`` or ``{table: ...}``
(ADR 0015); a plain string always stays a constant.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    GetJsonSchemaHandler,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    WithJsonSchema,
    model_validator,
)
from pydantic.json_schema import JsonSchemaValue, SkipJsonSchema
from pydantic_core import CoreSchema

QuantityText = Annotated[str | int | float, Field(union_mode="left_to_right")]
"""A value with its unit (``"401 W/(m*K)"``); a bare number is dimensionless."""


def _as_list(value: Any) -> Any:
    return [value] if isinstance(value, str) else value


class OneOrList:
    """JSON Schema marker: a list of strings that may also be written as one string.

    The Pydantic schema already reads a lone string as a one-item list (a
    ``BeforeValidator``); this marker makes the JSON Schema say so too, so that
    editors accept ``regions: plate`` as the validation does. Constraints of
    the list (``minItems``) are kept on the list branch; what the names are
    (:func:`picks`) holds for both.
    """

    @classmethod
    def __get_pydantic_json_schema__(
        cls, schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        """Return ``anyOf`` a string and the list's own schema."""
        listed = handler(schema)
        said = {key: listed.pop(key) for key in ("x-omphys-picks",) if key in listed}
        return {"anyOf": [{"type": "string"}, listed], **said}


def _not_a_flag(value: Any) -> Any:
    """Refuse ``true`` and ``false``, which Python takes for 1 and 0."""
    if isinstance(value, bool):
        msg = f"expected a whole number, got {str(value).lower()}"
        raise ValueError(msg)
    return value


WholeNumber = Annotated[int, BeforeValidator(_not_a_flag)]
"""A whole number; ``true`` is not one."""

SchemaVersion = Annotated[Literal[2], BeforeValidator(_not_a_flag)]
"""The version of the format of a model file."""

MaterialSchemaVersion = Annotated[Literal[1], BeforeValidator(_not_a_flag)]
"""The version of the format of a material file."""


NameList = Annotated[list[str], BeforeValidator(_as_list), OneOrList]
"""A list of names; a single name may be written without brackets."""


def picks(*kinds: str) -> dict[str, Any]:
    """JSON Schema keyword of a field that names regions, boundaries, interfaces or physics.

    ``x-omphys-picks`` (ADR 0036) tells a form that the names come from the
    geometry (``regions``, ``boundaries``, ``interfaces``) or from the model's
    physics labels (``physics``), so that it offers them and a 3D view fills them.
    """
    return {"x-omphys-picks": list(kinds)}


ADVANCED: dict[str, Any] = {"x-omphys-advanced": True}
"""JSON Schema keyword of a field that most models leave at its default.

``x-omphys-advanced`` (ADR 0036) tells a form to fold it away. It changes nothing in what a
model file may have.
"""


def titled(**titles: str) -> dict[str, Any]:
    """JSON Schema keyword with what a person reads for some values of a choice.

    ``x-omphys-titles`` (ADR 0036): only those whose name does not say it well.
    """
    return {"x-omphys-titles": titles}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------- varying values


class ExpressionDoc(_Strict):
    """A value written as an expression (ADR 0015).

    For example ``{expression: "20[degC] + 5[K/min]*t"}``.
    """

    expression: str


class TableDoc(_Strict):
    """A value tabulated in one variable (ADR 0015).

    ``table`` has the variable's points (``time``, a coordinate or a solved
    field) and the ``value`` list, e.g.
    ``{time: ["0 s", "60 s"], value: ["0 W/m^3", "1 MW/m^3"]}``.
    """

    table: dict[str, list[QuantityText]]
    interpolation: Literal["linear", "previous"] = "linear"
    extrapolation: Literal["constant", "error"] = "constant"


VALUE_JSON_SCHEMA: dict[str, Any] = {
    "anyOf": [
        {
            "type": "string",
            "description": (
                "A value with its unit, e.g. '5 mm'; or a name, for parameters that take one "
                "(e.g. enclosure: oven)."
            ),
        },
        {"type": "number", "description": "A dimensionless value."},
        ExpressionDoc.model_json_schema(),
        TableDoc.model_json_schema(),
    ]
}
"""JSON Schema of a parameter or initial value: constant, expression or table."""

ParameterValueDoc = Annotated[Any, WithJsonSchema(VALUE_JSON_SCHEMA)]
"""A parameter or initial value, read by :func:`omphys.application.dto.convert.parameter_value`.

Kept loose here so that each problem is reported once, by the conversion, at
the value's own field.
"""


# --------------------------------------------------------------------------- materials


class ReferenceDoc(_Strict):
    """A bibliographic reference."""

    citation: str
    doi: str | None = None
    url: str | None = None


class PrincipalValueDoc(_Strict):
    """One principal value of an anisotropic property (ADR 0048).

    A constant ``value``, a ``table`` of one variable or an ``expression``, as
    for a scalar property; a bare quantity text is a constant.
    """

    value: QuantityText | None = None
    table: dict[str, list[QuantityText]] | None = None
    expression: str | None = None
    interpolation: Literal["linear"] = "linear"
    extrapolation: Literal["constant", "error"] = "constant"

    @model_validator(mode="after")
    def _one_value(self) -> PrincipalValueDoc:
        if sum(x is not None for x in (self.value, self.table, self.expression)) != 1:
            msg = "give exactly one of 'value', 'table' or 'expression' for a principal value"
            raise ValueError(msg)
        return self


class AxesDoc(_Strict):
    """Local axes 1 and 2 of a 3D orientation, in the model's coordinates (ADR 0048).

    Three components each, numbers or expressions of the coordinates (e.g.
    ``["cos(atan2(y, x))", "sin(atan2(y, x))", 0]``); normalised by the code,
    ``e3 = e1 x e2``. Constant axes must be orthogonal.
    """

    e1: list[float | str]
    e2: list[float | str]


class OrientationDoc(_Strict):
    """Orientation of the local axes of an anisotropic material (ADR 0048).

    Exactly one of:

    - ``angle`` (2D and axisymmetric): axis 1 rotated from x (or r) towards y
      (or z), counter-clockwise, e.g. ``"45 deg"``;
    - ``axes`` (3D): directions ``e1`` and ``e2`` (recommended);
    - ``angles`` (3D): ``[alpha, beta, gamma]``, intrinsic rotations about z, then
      the new y, then the new x (Z-Y'-X'', "yaw, pitch, roll").

    Angles are quantities, always with their unit (``"30 deg"``, ``"0.5 rad"``), or
    expressions of the coordinates (in rad); they may not read fields, variables or ``t``.
    """

    angle: QuantityText | ExpressionDoc | None = None
    axes: AxesDoc | None = None
    angles: list[QuantityText | ExpressionDoc] | None = None

    @model_validator(mode="after")
    def _one_form(self) -> OrientationDoc:
        if sum(x is not None for x in (self.angle, self.axes, self.angles)) != 1:
            msg = "give exactly one of 'angle' (2D), 'axes' or 'angles' (3D)"
            raise ValueError(msg)
        return self


LAW_KEYS = "law_keys"


def _law_keys(schema: dict[str, Any]) -> None:
    """Let a block with a ``model`` have the keys of its law (ADR 0068), and no other block."""
    known = sorted(schema["properties"])
    schema["additionalProperties"] = {"type": ["string", "number"]}
    schema["if"] = {"required": ["model"]}
    schema["then"] = {}
    schema["else"] = {"propertyNames": {"enum": known}}


class PropertyDoc(_Strict):
    """A material property: a ``value``, a ``table``, an ``expression``, a ``model`` or a tensor.

    A table has the variable's points and the ``value`` list, e.g.
    ``{temperature: ["300 K", "400 K"], value: ["401 W/(m*K)", "393 W/(m*K)"]}``.
    An expression (ADR 0045) is text in the language of ADR 0015, e.g.
    ``"0.5[S/m] + N*2e-9[S*m]"``; it may read coordinates, ``t``, parameters,
    global and state variables and the fields of every physics with their
    gradients, and must have the property's dimension.

    A ``model`` (ADR 0068) is a law by name that an installed module publishes, with the
    law's own keys beside it (``initial: 0.1 S/m``); it stands for an expression.

    An anisotropic property (ADR 0048), where the physics allows it, is a
    ``tensor`` (a symmetric square matrix of constants in the model's
    coordinates, 2 x 2 in 2D, 3 x 3 in 3D) or ``principal`` values (2 or 3,
    each a quantity or a ``{value | table | expression}``) along local axes,
    placed by ``orientation`` (here, or on the material entry for all its
    principal properties).
    """

    model_config = ConfigDict(extra="forbid", frozen=True, json_schema_extra=_law_keys)

    value: QuantityText | None = None
    table: dict[str, list[QuantityText]] | None = None
    expression: str | None = None
    model: str | None = None
    law_keys: SkipJsonSchema[dict[str, QuantityText] | None] = None
    """What the block gives besides the keys of this class, with a ``model``."""
    tensor: list[list[QuantityText]] | None = None
    principal: list[PrincipalValueDoc | QuantityText] | None = None
    orientation: OrientationDoc | None = None
    interpolation: Literal["linear"] = "linear"
    extrapolation: Literal["constant", "error"] = "constant"
    valid_for: dict[str, tuple[QuantityText, QuantityText]] = Field(default_factory=dict)
    reference: str | None = Field(default=None, min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _gather_law(cls, data: Any) -> Any:
        """Put the keys of the law of a ``model`` together, for the module to check."""
        if not isinstance(data, dict) or not isinstance(data.get("model"), str):
            return data
        own = {k: v for k, v in data.items() if k in cls.model_fields and k != LAW_KEYS}
        return {**own, LAW_KEYS: {k: v for k, v in data.items() if k not in own}}

    @model_validator(mode="after")
    def _value_or_table(self) -> PropertyDoc:
        forms = (
            self.value,
            self.table,
            self.expression,
            self.model,
            self.tensor,
            self.principal,
        )
        if sum(x is not None for x in forms) != 1 or (
            self.law_keys is not None and self.model is None
        ):
            msg = (
                "give exactly one of 'value', 'table', 'expression' or 'model' (or, for an "
                "anisotropic property, 'tensor' or 'principal')"
            )
            raise ValueError(msg)
        if self.orientation is not None and self.principal is None:
            msg = "'orientation' places 'principal' values; a full 'tensor' is in the model's axes"
            raise ValueError(msg)
        return self


class MaterialFileDoc(_Strict):
    """A material library file (``data/materials/<field>/<name>.yaml``)."""

    schema_version: MaterialSchemaVersion
    id: str
    name: str
    description: str = ""
    properties: dict[str, PropertyDoc]
    references: dict[str, ReferenceDoc]


class MaterialDoc(_Strict):
    """A material used in a model: from the library, inline, or a library one with overrides."""

    library: str | None = None
    name: str | None = None
    regions: NameList = Field(json_schema_extra=picks("regions"))
    properties: dict[str, PropertyDoc | QuantityText] = Field(default_factory=dict)
    references: dict[str, ReferenceDoc] = Field(default_factory=dict, json_schema_extra=ADVANCED)
    orientation: OrientationDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    """Orientation of the local axes of every property given by ``principal`` values
    (ADR 0048); a property's own ``orientation`` overrides it."""

    @model_validator(mode="after")
    def _library_or_properties(self) -> MaterialDoc:
        if self.library is None and not self.properties:
            msg = "give a 'library' material or inline 'properties'"
            raise ValueError(msg)
        return self


# --------------------------------------------------------------------------- geometry and mesh


class InterfaceDoc(_Strict):
    """An interface: the internal faces between two regions (ADR 0020).

    ``between: [first, second]`` names two different regions; the order is the
    orientation (the normal points from ``first`` into ``second``, and flows
    through the interface are counted that way). By default the interface
    takes every face the two regions share; ``geometry.source.interfaces`` may
    restrict it to some of them.
    """

    between: list[str] = Field(min_length=2, max_length=2, json_schema_extra=picks("regions"))


class GeometryDoc(_Strict):
    """Space and named regions, outer boundaries and interfaces.

    ``source`` (Gmsh primitives, a CAD, STL or mesh file) is read by the
    geometry adapters; its optional ``interfaces`` entry, selectors keyed by
    interface name, is checked here against ``interfaces``.
    """

    space: Literal["1d", "2d", "2d_axisymmetric", "3d"]
    regions: NameList = Field(min_length=1)
    boundaries: NameList = Field(default_factory=list)
    interfaces: dict[str, InterfaceDoc] = Field(default_factory=dict)
    source: dict[str, Any] | None = None


class MeshRefinementDoc(_Strict):
    """Smaller cells in part of the geometry (RF-05).

    The zone is exactly one of ``regions``, ``boundaries`` (outer ones or
    interfaces, with the points up to ``distance`` from them) and ``box`` (two
    opposite corners). Cells have ``size`` there and grow linearly to
    ``mesh.max_size`` over ``transition``, by default twice the difference
    between the two sizes. For example::

        mesh:
          max_size: 5 mm
          refinements:
            contact: {boundaries: electrode, distance: 1 mm, size: 0.2 mm}
    """

    size: QuantityText
    regions: NameList | None = Field(
        default=None, min_length=1, json_schema_extra=picks("regions")
    )
    boundaries: NameList | None = Field(
        default=None, min_length=1, json_schema_extra=picks("boundaries", "interfaces")
    )
    box: list[Annotated[list[QuantityText], Field(min_length=1, max_length=3)]] | None = Field(
        default=None, min_length=2, max_length=2
    )
    distance: QuantityText | None = None
    transition: QuantityText | None = None


class AdaptiveMeshDoc(_Strict):
    """Refine the mesh where the estimated error of the solution is large (ADR 0062).

    The model is solved, its error estimated, the cells with most of it split,
    and so on until the estimated error (energy norm, relative) reaches
    ``target_energy_error``, the next mesh would have more than ``max_cells``, or the
    mesh was refined ``max_rounds`` times. ``marking`` is the fraction of the
    squared error held by the cells marked in a round. For example::

        mesh:
          max_size: 5 mm
          adaptive: {target_energy_error: 0.02, max_cells: 50000}
    """

    target_energy_error: float = Field(gt=0, lt=1)
    max_cells: WholeNumber = Field(default=200_000, ge=1)
    max_rounds: WholeNumber = Field(default=20, ge=1)
    marking: float = Field(default=0.5, gt=0, le=1)


class MeshDoc(_Strict):
    """Meshing settings: the cell size, and smaller cells in some zones (``refinements``).

    ``level`` (``coarse``, ``normal``, ``fine`` or ``very_fine``) chooses the sizes from the
    geometry, instead of ``max_size`` and ``min_size`` (ADR 0075). It is a starting point, not
    a promise of accuracy: compare with a finer level.

    ``optimize: true`` improves the worst tetrahedra of a 3D mesh once it is made.
    """

    level: Literal["coarse", "normal", "fine", "very_fine"] | None = None
    max_size: QuantityText | None = None
    min_size: QuantityText | None = Field(default=None, json_schema_extra=ADVANCED)
    geometric_order: WholeNumber = Field(default=1, json_schema_extra=ADVANCED)
    cell_shape: Literal["simplex", "hypercube"] = Field(
        default="simplex", json_schema_extra=ADVANCED
    )
    refinements: dict[str, MeshRefinementDoc] = Field(default_factory=dict)
    adaptive: AdaptiveMeshDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    optimize: bool = Field(default=False, json_schema_extra=ADVANCED)


# --------------------------------------------------------------------------- constraints


class RotationDoc(_Strict):
    """Rotation of a periodic constraint (ADR 0052): ``x_target = R (x_source - center) + center``.

    ``angle`` has a unit (``"30 deg"``), or is an expression of the parameters, in rad
    (``{expression: 2*pi/n}``); ``center`` has lengths, one per coordinate. ``axis`` (three
    numbers) only in 3D; a 2D rotation is about the out-of-plane axis.
    """

    angle: QuantityText | ExpressionDoc
    center: list[QuantityText] = Field(min_length=2, max_length=3)
    axis: list[float] | None = Field(default=None, min_length=3, max_length=3)


class PeriodicConstraintDoc(_Strict):
    """A periodic (or antiperiodic) condition between outer boundaries (ADR 0052).

    The field on ``target`` follows the field on ``source``:
    ``u(x_target) = u(x_source)`` (``-u`` with ``antiperiodic: true``), where
    the target point is the source point moved by exactly one of
    ``translation`` (lengths, ``x_target = x_source + translation``) or
    ``rotation``. ``physics`` restricts it to some physics (every physics on
    both sides by default). For example::

        constraints:
          cell_x:
            type: periodic
            source: [left]
            target: [right]
            translation: ["1 cm", "0 cm"]
    """

    type: Literal["periodic"]
    source: NameList = Field(min_length=1, json_schema_extra=picks("boundaries"))
    target: NameList = Field(min_length=1, json_schema_extra=picks("boundaries"))
    translation: list[QuantityText] | None = Field(default=None, min_length=1, max_length=3)
    rotation: RotationDoc | None = None
    physics: NameList = Field(default_factory=list, json_schema_extra=picks("physics"))
    antiperiodic: bool = False

    @model_validator(mode="after")
    def _one_map(self) -> PeriodicConstraintDoc:
        if (self.translation is None) == (self.rotation is None):
            msg = "give exactly one of translation and rotation"
            raise ValueError(msg)
        return self


# --------------------------------------------------------------------------- physics


class BoundaryConditionDoc(BaseModel):
    """A boundary condition: its ``type``, its ``boundaries`` and its parameters.

    Every other key is a parameter, e.g.
    ``{type: convection, boundaries: [skin], heat_transfer_coefficient: "10 W/(m^2*K)"}``.
    (The key is not ``on``: YAML 1.1 reads ``on`` as the boolean ``true``.)
    """

    model_config = ConfigDict(
        extra="allow", frozen=True, json_schema_extra={"additionalProperties": VALUE_JSON_SCHEMA}
    )

    type: str
    boundaries: NameList = Field(min_length=1, json_schema_extra=picks("boundaries", "interfaces"))


class SourceDoc(BaseModel):
    """A volumetric source: its ``type``, optional ``regions`` and its parameters."""

    model_config = ConfigDict(
        extra="allow", frozen=True, json_schema_extra={"additionalProperties": VALUE_JSON_SCHEMA}
    )

    type: str
    regions: NameList = Field(default_factory=list, json_schema_extra=picks("regions"))


SECTION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Numerical settings of a method of the physics, e.g. surface_to_surface for "
        "heat_transfer (ADR 0022); the keys depend on the physics."
    ),
}
"""JSON Schema of a block of physics-specific settings under ``discretization``."""


EQUATION_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "The equation of a physics configured by the model, e.g. a PDE in coefficient "
        "form for type pde (ADR 0026); the keys depend on the physics."
    ),
}
"""JSON Schema of the ``equation`` block of a configurable physics."""


class DiscretizationDoc(BaseModel):
    """Finite elements of a physics (ADR 0017), of ``degree`` (1 is linear).

    The physics chooses their family, and which degrees are allowed; the conversion
    checks it.
    A model that gives no ``degree`` takes 1 where the physics offers it, otherwise the
    lowest it offers, unless it prefers another (``PhysicsInterface.default_degree``).
    Every other key is a block of settings of one of the physics' methods (e.g.
    ``surface_to_surface: {patches: facets}`` in heat transfer, ADR 0022), read
    by the physics during the conversion.
    """

    model_config = ConfigDict(
        extra="allow", frozen=True, json_schema_extra={"additionalProperties": SECTION_JSON_SCHEMA}
    )

    degree: int = Field(default=1, strict=True)
    quadrature_degree: int | None = Field(default=None, strict=True, ge=1)
    """Degree of the quadrature of the physics' integrals; estimated per integrand if absent."""


class DampingRatioDoc(_Strict):
    """A damping ratio wanted at a frequency (Rayleigh damping by two pairs, ADR 0028)."""

    frequency: QuantityText
    ratio: float


class RayleighDoc(_Strict):
    """Rayleigh damping: ``mass`` (1/s) and ``stiffness`` (s), or two ``ratios``."""

    mass: QuantityText | None = None
    stiffness: QuantityText | None = None
    ratios: list[DampingRatioDoc] | None = None


class DampingDoc(_Strict):
    """Damping of a physics with a second-order field (ADR 0028)."""

    rayleigh: RayleighDoc


MaterialTemperatureDoc = Annotated[
    Any,
    WithJsonSchema(
        {
            "anyOf": [{"type": "string"}, {"type": "null"}],
            "x-omphys-kind": "quantity",
            "x-omphys-unit": "K",
            "x-omphys-dimension": "K",
            "x-omphys-title": "Temperature of the materials",
            "description": (
                "Temperature at which the physics reads the material properties tabulated in the "
                "temperature, in a model where no physics calculates it: 20 degC if left out. "
                "Where one does, the tables follow it, and this value is refused."
            ),
        }
    ),
]
"""The ``material_temperature`` of a physics (ADR 0094), read and checked by the conversion."""


class PhysicsDoc(_Strict):
    """A physics setup.

    ``regions`` lists where the physics' equation, unknowns and conditions
    exist (default: every region). A physics on part of the regions is solved
    on a sub-mesh of them (ADR 0025); its boundary is the outer boundary that
    touches them, the interfaces with one side in them (outer faces for the
    physics) and the faces between them and the other regions, which get the
    natural condition (zero normal flux) unless an interface there has one.

    ``field`` names the field this setup solves, for a physics that lets models
    rename it (ADR 0035): two setups of ``species_transport`` with ``field: c_a``
    and ``field: c_b`` are two species, whose expressions read each other's
    concentration by those names. Without it the field keeps the physics' name.

    ``equation`` is the block of a physics configured by the model, such as a
    user-written PDE (type ``pde``, ADR 0026): its keys depend on the physics,
    which reads and checks them; other physics take no ``equation``.

    ``options`` picks, by name, among the choices a physics offers (ADR 0034),
    e.g. ``{material_model: neo_hookean}`` for a solid (a choice ``true`` or
    ``false`` with or without quotes); options left out take
    the physics' default.

    ``parameters`` gives values that belong to the physics as a whole (ADR
    0027 section 2), by name, e.g. ``{arterial_temperature: 37 degC}``; each
    is a constant with a unit or, where the physics allows it, an expression
    or a table, checked at its own key.

    ``bodies`` names groups of the physics' regions, ``{particle: [core, coating]}``,
    for a physics that reports a result for a body as a whole (ADR 0049), such as the
    electrostatic force on it.
    """

    type: str
    regions: NameList = Field(default_factory=list, json_schema_extra=picks("regions"))
    field: str | None = Field(default=None, json_schema_extra=ADVANCED)
    equation: Annotated[dict[str, Any] | None, WithJsonSchema(EQUATION_JSON_SCHEMA)] = None
    boundary_conditions: list[BoundaryConditionDoc] = Field(default_factory=list)
    sources: list[SourceDoc] = Field(default_factory=list)
    initial: dict[str, ParameterValueDoc] = Field(default_factory=dict)
    discretization: DiscretizationDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    dynamics: Literal["quasi_static", "dynamic"] | None = Field(
        default=None, json_schema_extra=ADVANCED | titled(quasi_static="Quasi-static")
    )
    damping: DampingDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    options: dict[str, StrictBool | StrictStr] = Field(default_factory=dict)
    parameters: dict[str, ParameterValueDoc] = Field(default_factory=dict)
    bodies: dict[str, Annotated[NameList, Field(json_schema_extra=picks("regions"))]] = Field(
        default_factory=dict
    )
    material_temperature: MaterialTemperatureDoc = Field(default=None, json_schema_extra=ADVANCED)


# --------------------------------------------------------------------------- couplings


def _role_physics(value: Any) -> Any:
    """Check what a role is bound to: a physics label, or one label per name."""
    if not isinstance(value, dict):
        if isinstance(value, str):
            return value
        msg = f"expected a physics label, or one per name ({{name: label}}), got {value!r}"
        raise ValueError(msg)
    for name, label in value.items():
        if isinstance(name, bool):  # YAML 1.1 reads NO, a name of chemistry, as false
            msg = f"a name was read as {str(name).lower()}; write it in quotes, e.g. 'NO': c_no"
            raise ValueError(msg)
        if not isinstance(name, str) or not name:
            msg = f"expected a name, got {name!r}; write it in quotes"
            raise ValueError(msg)
        if not isinstance(label, str):
            msg = f"{name}: expected a physics label, got {label!r}"
            raise ValueError(msg)
    if not value:
        msg = "expected at least one physics"
        raise ValueError(msg)
    return value


PhysicsLabel = Annotated[str, Field(json_schema_extra=picks("physics"))]


class CouplingDoc(BaseModel):
    """A coupling between physics (ADR 0018): its ``type``, role bindings and parameters.

    ``physics`` maps each role of the coupling type to a physics label, e.g.
    ``{type: joule_heating, physics: {electric: electric, heat: heat}}``, or, for a
    role that takes several physics, to one label per name (``{species: {A: c_a, B: c_b}}``);
    ``regions`` (optional) restricts it, by default to where every bound
    physics applies. Every other key is a parameter of the coupling type, or
    names the file of data it reads.
    """

    model_config = ConfigDict(
        extra="allow", frozen=True, json_schema_extra={"additionalProperties": VALUE_JSON_SCHEMA}
    )

    type: str
    physics: dict[
        str,
        Annotated[PhysicsLabel | dict[str, PhysicsLabel], BeforeValidator(_role_physics)],
    ] = Field(min_length=1)
    regions: NameList = Field(default_factory=list, json_schema_extra=picks("regions"))


# --------------------------------------------------------------------------- studies


BlockSolverName = Literal["amg", "hypre", "gamg", "lu"]
"""Solver of one physics' block in a field-split preconditioner."""


class FieldSplitDoc(_Strict):
    """Field-split preconditioner of a monolithic block system (ADR 0018).

    For example ``{type: multiplicative, blocks: {solid: gamg}}``; ``blocks``
    maps physics labels to their block solver, ``amg`` for the others.
    """

    type: Literal["additive", "multiplicative", "schur"] | None = None
    blocks: dict[str, BlockSolverName] = Field(default_factory=dict)


class SolverDoc(_Strict):
    """Solver settings; omitted fields keep their defaults."""

    linear_solver: Literal["direct", "iterative", "fieldsplit"] | None = None
    relative_tolerance: float | None = None
    absolute_tolerance: float | None = None
    max_iterations: WholeNumber | None = None
    line_search: Literal["backtracking", "basic"] | None = None
    fieldsplit: FieldSplitDoc | None = None
    picard_iterations: WholeNumber | None = None


EngineOption = StrictBool | StrictInt | StrictFloat | StrictStr
"""Value of a raw engine option (ADR 0051 §5): a flag, a number or a word."""


class EigenSolverDoc(SolverDoc):
    """Solver settings of an eigenvalue step (ADR 0051, section 5).

    ``tolerance`` is the relative tolerance of each eigenpair (1e-10 by
    default), ``max_iterations`` the eigensolver's iteration limit (1000 by
    default) and ``options`` raw SLEPc/PETSc options without the leading dash,
    e.g. ``{eps_ncv: 40}``, copied to the run manifest.
    """

    tolerance: float | None = None
    options: dict[str, EngineOption] | None = None


class SpanDoc(_Strict):
    """Time interval of a transient step."""

    start: QuantityText | None = None
    end: QuantityText
    step: QuantityText


class CouplingSettingsDoc(_Strict):
    """How the coupled physics are iterated until they agree; what is omitted keeps its default."""

    tolerance: float | None = None
    max_iterations: int | None = Field(default=None, strict=True)
    relaxation: float | None = None
    acceleration: Literal["none", "aitken", "anderson"] | None = None
    history: int | None = Field(default=None, strict=True)


CouplingStrategyName = Literal["monolithic", "segregated"]
"""How the coupled groups of a step are solved (ADR 0018)."""


class StationaryDoc(_Strict):
    """Steady-state step."""

    type: Literal["stationary"]
    physics: NameList = Field(default_factory=list, json_schema_extra=picks("physics"))
    solver: SolverDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    coupling_strategy: CouplingStrategyName | None = Field(
        default=None, json_schema_extra=ADVANCED
    )
    coupling: CouplingSettingsDoc | None = Field(default=None, json_schema_extra=ADVANCED)


class AdaptiveDoc(_Strict):
    """Adaptive time stepping (ADR 0023); omitted fields keep their defaults."""

    tolerance: float | None = None
    initial_step: QuantityText | None = None
    min_step: QuantityText | None = None
    max_step: QuantityText | None = None
    absolute_tolerance: QuantityText | None = None


class TransientDoc(_Strict):
    """Time-dependent step; with ``adaptive``, ``span.step`` is the output interval."""

    type: Literal["transient"]
    span: SpanDoc
    physics: NameList = Field(default_factory=list, json_schema_extra=picks("physics"))
    scheme: Literal["backward_euler", "crank_nicolson", "bdf2", "generalized_alpha"] = Field(
        default="backward_euler",
        json_schema_extra=titled(
            backward_euler="Backward Euler",
            crank_nicolson="Crank-Nicolson",
            generalized_alpha="Generalized alpha",
        ),
    )
    solver: SolverDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    output_every: WholeNumber = 1
    adaptive: AdaptiveDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    coupling_strategy: CouplingStrategyName | None = Field(
        default=None, json_schema_extra=ADVANCED
    )
    coupling: CouplingSettingsDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    spectral_radius: float = Field(default=0.8, json_schema_extra=ADVANCED)


class EigenfrequencyDoc(_Strict):
    """Natural frequencies and modes of second-order physics (ADR 0028).

    ``prestress: previous`` gives the modes about the previous step's solution
    (its stress, or the tangent of a nonlinear physics; ADR 0051); ``none`` is
    the default. ``damped: true`` uses the Rayleigh damping of the physics.
    """

    model_config = ConfigDict(json_schema_extra={"x-omphys-title": "Natural modes"})

    type: Literal["eigenfrequency"]
    modes: int = Field(default=6, strict=True)
    around: QuantityText | None = None
    normalization: Literal["mass", "max"] = Field(default="mass", json_schema_extra=ADVANCED)
    physics: NameList = Field(default_factory=list, json_schema_extra=picks("physics"))
    solver: EigenSolverDoc | None = Field(default=None, json_schema_extra=ADVANCED)
    prestress: Literal["none", "previous"] = "none"
    damped: bool = Field(
        default=False, strict=True, json_schema_extra={"x-omphys-title": "With damping"}
    )


class EigenvalueDoc(_Strict):
    """Decay rates and modes of first-order physics (ADR 0028)."""

    model_config = ConfigDict(json_schema_extra={"x-omphys-title": "Eigenvalues"})

    type: Literal["eigenvalue"]
    modes: int = Field(default=6, strict=True)
    around: QuantityText | None = None
    normalization: Literal["mass", "max"] = Field(default="mass", json_schema_extra=ADVANCED)
    physics: NameList = Field(default_factory=list, json_schema_extra=picks("physics"))
    solver: EigenSolverDoc | None = Field(default=None, json_schema_extra=ADVANCED)


class BucklingDoc(_Strict):
    """Linear buckling load factors and modes about the previous step's stress (ADR 0051)."""

    model_config = ConfigDict(json_schema_extra={"x-omphys-title": "Linear buckling"})

    type: Literal["buckling"]
    modes: int = Field(default=4, strict=True)
    normalization: Literal["max", "stiffness"] = Field(default="max", json_schema_extra=ADVANCED)
    physics: NameList = Field(default_factory=list, json_schema_extra=picks("physics"))
    solver: EigenSolverDoc | None = Field(default=None, json_schema_extra=ADVANCED)


StepDoc = Annotated[
    StationaryDoc | TransientDoc | EigenfrequencyDoc | EigenvalueDoc | BucklingDoc,
    Field(discriminator="type"),
]


class StudyDoc(_Strict):
    """A study: steps solved in order."""

    steps: list[StepDoc] = Field(min_length=1)
    coupling_strategy: CouplingStrategyName = "segregated"


# --------------------------------------------------------------------------- probes


class LineDoc(_Strict):
    """A segment sampled at ``points`` equally spaced points, both ends included.

    For example ``{from: [0 mm, 25 mm], to: [100 mm, 25 mm], points: 101}``.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    start: list[QuantityText] = Field(alias="from")
    end: list[QuantityText] = Field(alias="to")
    points: int = Field(strict=True)


class ProbeDoc(_Strict):
    """A probe (ADR 0019): a ``point`` or a ``line``, with length coordinates.

    For example ``{point: [10 mm, 10 mm, 5 mm]}``.
    """

    point: list[QuantityText] | None = None
    line: LineDoc | None = None

    @model_validator(mode="after")
    def _point_or_line(self) -> ProbeDoc:
        if (self.point is None) == (self.line is None):
            msg = "give either 'point' or 'line'"
            raise ValueError(msg)
        return self


# --------------------------------------------------------------------------- output


FormatName = Literal["xdmf", "vtk"]
"""Name of a field file format in the model file."""


def _xdmf_only() -> list[FormatName]:
    return ["xdmf"]


class RegionIntegralDoc(_Strict):
    """An expression integrated over regions at every output instant (ADR 0041).

    ``expression`` may read coordinates, ``t``, every field and its gradient
    (``norm(grad(V))``); ``operation`` is ``integral`` (default), ``mean``,
    ``max`` or ``min``; for the last two, ``points_degree`` is the degree of the
    Lagrange points of each cell where the expression is evaluated (default: the
    degree of the physics' field); ``regions`` default to those of the physics;
    ``physics`` may be left out when the expression reads the fields of one
    physics only.
    """

    expression: str
    regions: NameList = Field(default_factory=list, json_schema_extra=picks("regions"))
    physics: str | None = Field(default=None, json_schema_extra=picks("physics"))
    operation: Literal["integral", "mean", "max", "min"] = "integral"
    points_degree: int | None = Field(default=None, ge=0, json_schema_extra=ADVANCED)


class BoundaryIntegralDoc(_Strict):
    """An expression integrated over boundaries at every output instant (ADR 0093).

    ``expression`` is as in a region integral; ``operation`` is ``integral`` (default),
    ``mean``, ``max`` or ``min``; for the last two, ``points_degree`` is the degree of the
    Lagrange points of each face of the mesh where the expression is evaluated (default: the
    degree of the physics' field). On an interface between two regions of the physics,
    ``side`` is the region whose side is taken. ``physics`` may be left out when the
    expression reads the fields of one physics only.
    """

    expression: str
    boundaries: NameList = Field(min_length=1, json_schema_extra=picks("boundaries", "interfaces"))
    side: str | None = Field(default=None, json_schema_extra=picks("regions"))
    physics: str | None = Field(default=None, json_schema_extra=picks("physics"))
    operation: Literal["integral", "mean", "max", "min"] = "integral"
    points_degree: int | None = Field(default=None, ge=0, json_schema_extra=ADVANCED)


class OutputDoc(_Strict):
    """Field output: the file ``formats`` the solved fields are written in.

    ``xdmf`` (XDMF + HDF5) and ``vtk`` (``.pvd`` + ``.pvtu``/``.vtu``); a single
    format may be written without brackets. XDMF alone by default; an empty
    list (``formats: []``) writes no field files, while probes, region series
    and integrals and the manifest are still written.
    ``acceleration: true`` also writes the acceleration of fields solved with
    inertia (ADR 0028); their velocity is always written. ``region_aggregates``
    lists scalar fields (solved or derived) whose minimum, maximum and mean over
    each region go to the run manifest, or ``all`` for every one (ADR 0040);
    those of solved fields at every instant written, to ``<stem>_regions.csv``
    (ADR 0041). ``region_integrals`` maps names to expressions integrated over
    regions at the same instants (ADR 0041), and ``boundary_integrals`` to those over
    boundaries (ADR 0093). ``boundary_series: true`` also gives the
    boundary quantities (flows, forces) of transient steps at every instant written, in
    ``<stem>_boundaries.csv`` and the run manifest.
    """

    formats: Annotated[list[FormatName], BeforeValidator(_as_list), OneOrList] = Field(
        default_factory=_xdmf_only
    )
    acceleration: bool = False
    region_aggregates: Literal["all"] | list[str] = Field(default_factory=list)
    region_integrals: dict[str, RegionIntegralDoc] = Field(default_factory=dict)
    boundary_integrals: dict[str, BoundaryIntegralDoc] = Field(default_factory=dict)
    boundary_series: bool = False


# --------------------------------------------------------------------------- state variables


class StateVariableDoc(_Strict):
    """A state variable: an ODE at every point, ``dy/dt = rate`` (ADR 0042), or a maximum.

    ``physics`` is the carrier (its transient steps integrate the variable);
    ``regions`` default to the carrier's; ``unit`` is the variable's; ``rate``
    an expression in that unit per second, which may read the variable, the
    fields and their gradients (``norm(grad(V))``), other state variables,
    coordinates and ``t``; ``initial`` a value or ``{expression: ...}`` in space;
    ``scheme`` is ``exponential`` (rates affine in the variable), ``explicit``
    or ``implicit``, by default exponential when the rate allows it; ``degree``
    of the discontinuous elements of the values (0: one per cell), by default
    the carrier's; ``coupling`` is ``explicit`` (the carrier's forms read a
    predictor, the default) or ``implicit`` (field and state iterated together in
    each step until the state changes by less than ``coupling_tolerance``,
    relative, 1e-8 by default).

    ``maximum`` in place of ``rate`` (ADR 0068) is an expression in the variable's unit
    whose highest value at every point is kept; ``initial`` is then 0 by default, and
    ``scheme`` and ``coupling`` do not apply.
    """

    physics: str = Field(json_schema_extra=picks("physics"))
    regions: NameList = Field(default_factory=list, json_schema_extra=picks("regions"))
    unit: str = "1"
    rate: str | None = None
    maximum: str | None = None
    initial: ParameterValueDoc | None = None
    scheme: Literal["exponential", "explicit", "implicit"] | None = Field(
        default=None, json_schema_extra=ADVANCED
    )
    degree: int | None = Field(default=None, strict=True, json_schema_extra=ADVANCED)
    coupling: Literal["explicit", "implicit"] = Field(
        default="explicit", json_schema_extra=ADVANCED
    )
    coupling_tolerance: float = Field(default=1e-8, gt=0.0, lt=1.0, json_schema_extra=ADVANCED)


class GlobalVariableDoc(_Strict):
    """A scalar of the whole model, set by events (ADR 0043): ``unit``, ``initial`` value."""

    unit: str = "1"
    initial: QuantityText


class EventTimesDoc(_Strict):
    """When an event happens: ``start``, ``period`` and an optional ``end``, or ``times``."""

    start: QuantityText | None = None
    period: QuantityText | None = None
    end: QuantityText | None = None
    times: list[QuantityText] = Field(default_factory=list)


class EventDoc(_Strict):
    """An event (ADR 0043): at the instants ``at``, set the global variable ``set``.

    ``value`` is an expression (fields and gradients of the physics, state
    variables, global variables, ``t``) read at the point ``probe`` or reduced over
    ``region`` by ``aggregate`` (``max``, the default, ``min`` or ``mean``);
    ``physics`` is the physics whose transient steps land on the instants.
    """

    physics: str = Field(json_schema_extra=picks("physics"))
    at: EventTimesDoc
    set: str
    value: str
    probe: str | None = None
    region: str | None = Field(default=None, json_schema_extra=picks("regions"))
    aggregate: Literal["max", "min", "mean"] = "max"


# --------------------------------------------------------------------------- co-simulation


class ExternalFieldDoc(BaseModel):
    """A field another program gives (ADR 0053): its ``name`` for the conditions, its ``unit``.

    A ``vector`` gives one field per coordinate: ``t`` is ``t_x``, ``t_y`` (and ``t_z``).
    Every other key depends on the type of the co-simulation.
    """

    model_config = ConfigDict(extra="allow", frozen=True)

    name: str
    unit: str
    vector: bool = False


class CoSimulationInterfaceDoc(BaseModel):
    """Boundaries through which a physics exchanges data with another program (ADR 0053).

    ``boundaries`` is the name of the interface when omitted. ``read`` and ``write`` are
    by the name the data have in the other program; what an entry of ``write`` holds, and
    every other key, depend on the type of the co-simulation.

    With ``regions`` in place of ``boundaries`` (ADR 0065) the exchange is of one number
    per quantity, for a program without space: what is read is the same in all the
    regions, and the sources there read it. Only there an entry of ``read`` may be
    short, ``{q_cell: W/m^3}``: the name for the sources and its unit.
    """

    model_config = ConfigDict(extra="allow", frozen=True)

    physics: str = Field(json_schema_extra=picks("physics"))
    boundaries: NameList = Field(default_factory=list, json_schema_extra=picks("boundaries"))
    regions: NameList = Field(default_factory=list, json_schema_extra=picks("regions"))
    read: dict[str, ExternalFieldDoc | str] = Field(default_factory=dict)
    write: dict[str, dict[str, Any]] = Field(default_factory=dict)


class CoSimulationDoc(BaseModel):
    """One transient step solved together with another program (ADR 0053).

    ``type`` is offered by an installed module (``precice``); ``step`` counts from 1.
    Every other key depends on the type.
    """

    model_config = ConfigDict(extra="allow", frozen=True)

    type: str
    study: str
    step: WholeNumber = 1
    interfaces: dict[str, CoSimulationInterfaceDoc] = Field(min_length=1)


# --------------------------------------------------------------------------- verification


class VerificationDoc(_Strict):
    """A manufactured solution for ``omphys verify`` (ADR 0026); ``omphys run`` ignores it.

    ``solution`` is an expression in space, in the unit of the field, e.g.
    ``"sin(pi*x/1[m]) * exp(y/1[m]) * 1[mol/m^3]"``; ``physics`` and ``field``
    may be left out when the model has one physics and it solves one field;
    ``levels`` meshes are solved, the sizes of ``mesh`` halved at each.
    """

    solution: str | ExpressionDoc
    physics: str | None = None
    field: str | None = None
    levels: WholeNumber = 3


# --------------------------------------------------------------------------- views


AxisName = Literal["x", "y", "z"]


class _FieldViewDoc(_Strict):
    """What every view of a field says: which field, of which step, and when."""

    field: str
    physics: str | None = Field(default=None, json_schema_extra=picks("physics"))
    study: str | None = None
    step: int | None = Field(default=None, ge=1, strict=True)
    component: AxisName | None = None
    time: QuantityText | None = None
    mode: int | None = Field(default=None, ge=1, strict=True)


class CutDoc(_Strict):
    """A plane through the geometry: ``slice`` shows what lies in it, ``clip`` the part below.

    ``normal`` is the axis it is perpendicular to and ``position`` where it crosses the
    geometry, from 0 (its start along that axis) to 1 (its end).
    """

    type: Literal["clip", "slice"]
    normal: AxisName = "x"
    position: float = Field(default=0.5, ge=0.0, le=1.0)


Direction = Annotated[list[float], Field(min_length=3, max_length=3)]


class CameraDoc(_Strict):
    """Where a picture is looked at from.

    ``position`` and ``target`` (the point looked at) are measured from the centre of the
    geometry, in lengths of its diagonal, so they still fit when its size changes; ``up`` is
    the direction that points up.
    """

    position: Direction
    target: Direction
    up: Direction


class PictureViewDoc(_FieldViewDoc):
    """The geometry coloured by a field.

    ``cut`` clips or slices it, ``deformed`` moves it by the displacement times that factor,
    ``arrows`` draws a vector field's arrows, ``streamlines`` the lines that follow it, and
    ``equal_values`` where the field has each of that many values, evenly spread: surfaces in a
    solid, lines in a flat geometry or in a slice. ``same_colours`` keeps one range of colours
    over all the instants, and ``pictures_per_second`` is how fast they play, at most. Without a
    ``camera`` it is seen as when results are opened.
    """

    type: Literal["picture"]
    cut: CutDoc | None = None
    deformed: float | None = None
    arrows: bool = False
    streamlines: bool = False
    equal_values: int | None = Field(default=None, ge=1, le=50, strict=True)
    same_colours: bool = False
    pictures_per_second: int = Field(default=10, ge=1, le=30, strict=True)
    camera: CameraDoc | None = None


class LineViewDoc(_FieldViewDoc):
    """A field plotted over a straight line.

    The line goes ``along`` an axis through the middle of the geometry, or ``from`` a point
    ``to`` another. ``as_table`` shows its values as a table; ``same_colours`` keeps one range
    of values over all the instants, and ``pictures_per_second`` is how fast they play, at most.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)

    type: Literal["line"]
    along: AxisName | None = None
    start: list[QuantityText] | None = Field(default=None, alias="from")
    end: list[QuantityText] | None = Field(default=None, alias="to")
    points: int = Field(default=201, ge=2, strict=True)
    as_table: bool = False
    same_colours: bool = False
    pictures_per_second: int = Field(default=10, ge=1, le=30, strict=True)

    @model_validator(mode="after")
    def _one_line(self) -> LineViewDoc:
        ends = self.start is not None and self.end is not None
        if (self.start is None) != (self.end is None) or ends == (self.along is not None):
            msg = "give either 'along' or both 'from' and 'to'"
            raise ValueError(msg)
        return self


class ProbesViewDoc(_FieldViewDoc):
    """A plot of the run's probes: a line ``probe``, or every point probe over time without it.

    ``as_table`` shows its values as a table.
    """

    type: Literal["probes"]
    probe: str | None = None
    as_table: bool = False


class TableViewDoc(_Strict):
    """A table of numbers of the run."""

    type: Literal["table"]
    table: Literal["boundary_quantities", "region_quantities", "modes", "modal_masses", "probes"]


ViewDoc = Annotated[
    PictureViewDoc | LineViewDoc | ProbesViewDoc | TableViewDoc, Field(discriminator="type")
]
"""A view of the results with a name (ADR 0076); the engine does not use it.

``study`` and ``step`` may be left out: the first that has the field. Without ``time`` or
``mode`` a view shows the last instant or the first mode; without ``component``, the magnitude
of a vector.
"""


# --------------------------------------------------------------------------- parameters and sweep


class RangeDoc(_Strict):
    """Values of a swept parameter as a range (ADR 0031).

    ``{start, stop, num}`` gives ``num`` values, both ends included (``scale:
    log`` spaces them geometrically); ``{start, stop, step}`` steps from
    ``start`` up to ``stop`` (included when on the grid). ``step`` is a
    difference: for temperatures write ``5 K``.
    """

    start: QuantityText
    stop: QuantityText
    num: int | None = Field(default=None, strict=True)
    step: QuantityText | None = None
    scale: Literal["linear", "log"] = "linear"

    @model_validator(mode="after")
    def _num_or_step(self) -> RangeDoc:
        if (self.num is None) == (self.step is None):
            msg = "give either 'num' or 'step'"
            raise ValueError(msg)
        if self.scale == "log" and self.num is None:
            msg = "a log scale takes 'num', not 'step'"
            raise ValueError(msg)
        return self


class SweepDoc(_Strict):
    """A parametric sweep (RF-22, ADR 0031), run by ``omphys sweep``; ``omphys run`` ignores it.

    ``parameters`` gives each swept parameter (declared under the model's
    ``parameters``) a list of values or a range; ``combine`` is ``product``
    (every combination, the default) or ``zip`` (the i-th values together);
    ``results`` are patterns (``*``, ``?``) of the scalar results tabulated in
    ``sweep.csv`` and ``sweep.json``, every one when omitted.
    """

    parameters: dict[str, list[QuantityText] | RangeDoc] = Field(min_length=1)
    combine: Literal["product", "zip"] = "product"
    results: NameList = Field(default_factory=list)


PARAMETERS_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "Named constants of the model (ADR 0031), e.g. {k: 14.9 W/(m*K), L: 10 cm}; values "
        "refer to them as $k or $(L/10), expressions by their bare names."
    ),
    "additionalProperties": {
        "anyOf": [
            {"type": "string", "description": "A value with its unit, or $(expression)."},
            {"type": "number", "description": "A dimensionless value."},
        ]
    },
}
"""JSON Schema of the ``parameters`` block."""


# --------------------------------------------------------------------------- model


class ModelDoc(_Strict):
    """A model file.

    It has the geometry, the mesh, the materials, the physics and the studies, and what else
    the model needs. ``schema_version`` is the version of this format, and ``schemas`` holds
    those of the modules that are not at 1 (ADR 0056).
    """

    schema_version: SchemaVersion
    schemas: dict[str, Annotated[int, Field(ge=1, strict=True)]] = Field(default_factory=dict)
    name: str
    description: str = ""
    parameters: Annotated[dict[str, QuantityText], WithJsonSchema(PARAMETERS_JSON_SCHEMA)] = Field(
        default_factory=dict
    )
    sweep: SweepDoc | None = None
    geometry: GeometryDoc
    mesh: MeshDoc = Field(default_factory=MeshDoc)
    constraints: dict[str, PeriodicConstraintDoc] = Field(default_factory=dict)
    materials: dict[str, MaterialDoc] = Field(default_factory=dict)
    physics: dict[str, PhysicsDoc] = Field(min_length=1)
    couplings: dict[str, CouplingDoc] = Field(default_factory=dict)
    studies: dict[str, StudyDoc] = Field(min_length=1)
    probes: dict[str, ProbeDoc] = Field(default_factory=dict)
    output: OutputDoc = Field(default_factory=OutputDoc)
    state_variables: dict[str, StateVariableDoc] = Field(default_factory=dict)
    global_variables: dict[str, GlobalVariableDoc] = Field(default_factory=dict)
    events: dict[str, EventDoc] = Field(default_factory=dict)
    co_simulation: CoSimulationDoc | None = None
    verification: VerificationDoc | None = None
    views: dict[str, ViewDoc] = Field(default_factory=dict)


GEOMETRY_ONLY_KEYS = ("schema_version", "name", "description", "parameters", "geometry", "mesh")
"""The blocks of a model file that a geometry-only preview reads (ADR 0036, addendum)."""


class GeometryOnlyDoc(_Strict):
    """The geometry part of a model file: what a geometry-only preview checks (ADR 0036).

    Only the blocks of :data:`GEOMETRY_ONLY_KEYS` are given to it, so the materials,
    physics and studies may be missing or wrong. ``name`` may be missing too.
    """

    schema_version: SchemaVersion
    name: str = "geometry"
    description: str = ""
    parameters: dict[str, QuantityText] = Field(default_factory=dict)
    geometry: GeometryDoc
    mesh: MeshDoc = Field(default_factory=MeshDoc)

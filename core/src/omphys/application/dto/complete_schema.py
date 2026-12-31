"""The complete JSON Schema of the model file for the installed modules (ADR 0036, section 3).

:class:`~omphys.application.dto.schema.ModelDoc` describes the shape of every
model file, but leaves open what each physics fills in: the parameters of its
boundary conditions and sources, its options, degrees and physics parameters,
the roles and parameters of couplings, the keys of each type of co-simulation, and
``geometry.source``. Those are
declared by the modules in the domain (:class:`~omphys.domain.physics.ParameterSpec`
and friends). This module composes them into one JSON Schema 2020-12 document,
so that a form generator (the GUI) or a YAML editor knows every key.

Omphys keywords carry what JSON Schema cannot; they are generated from the
domain, never written by hand:

``x-omphys-unit``
    A unit with the expected dimension (the one the module declared).
``x-omphys-dimension``
    The physical dimension, as its SI unit (``"W/(m^2*K)"``) or ``"dimensionless"``.
``x-omphys-varies-in``
    What the value may depend on as an expression or a table: ``space``,
    ``time``, ``field`` (ADR 0015); empty for constants only.
``x-omphys-minimum``, ``x-omphys-maximum``, ``x-omphys-exclusive-minimum``
    Bounds, as text in the parameter's unit.
``x-omphys-kind``
    ``quantity`` or ``identifier`` (a name, ADR 0022) for a parameter;
    the mathematical kind (``dirichlet``, ``robin``...) for a boundary condition.
``x-omphys-picks``
    The field is a list of names of ``regions``, ``boundaries``, ``interfaces``
    or ``physics`` (also in the plain schema).
``x-omphys-title``, ``x-omphys-titles``
    What a person reads for a name: for a key or a type, and for each value of a choice or of a
    list of types. The module's own, or made from the name. Not JSON Schema's ``title``, which
    holds a name here. The core's own fields have them only where the name does not say it well.
``x-omphys-areas``
    Beside the types of physics: the field of science of each one that declares it.
``x-omphys-synonyms``
    Other words that find something in a search: a list on a boundary condition or a source; beside
    the types of physics and of couplings, a list for each one that declares them.
``x-omphys-advanced``
    Most models leave the field at its default: a form folds it away (also in the plain schema).
``x-omphys-symbol``
    What a drawing shows where a boundary condition is (``fixed``, ``force``...), if it says so.
``x-omphys-placement``
    Where a boundary condition may go: ``outer``, ``interface`` or ``any`` (ADR 0020).
``x-omphys-needed-by``
    For a material property: the physics or couplings that read it and how
    (``always``, ``transient``, ``optional``).
``x-omphys-primitives``
    For a field of a shape (``geometry.source.shapes``): the primitives that take
    it, each ``required`` or ``optional`` (from ``infrastructure/gmsh/csg.py``).
``x-omphys-boundary-flows``
    In the rule of a physics: the boundary flows it declares, for ``write`` of a co-simulation.
``x-omphys-read-flags``, ``x-omphys-flux-forms``
    On ``read`` and on ``write`` of an interface of a co-simulation: the flags an entry takes,
    and the ways to give a flux, each with its description (ADR 0053). They restrict nothing.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Sequence
from typing import Any, Protocol

from pydantic import BaseModel

from omphys.application.dto.schema import ExpressionDoc, ModelDoc, TableDoc
from omphys.domain.cosimulation import (
    CoSimulationKey,
    CoSimulationKeys,
    CoSimulationType,
    ExchangePlace,
    FlagSpec,
    SettingKind,
    SettingSpec,
)
from omphys.domain.coupling import CouplingInterface, CouplingRole
from omphys.domain.expressions import Dependence
from omphys.domain.physics import (
    BoundaryConditionType,
    ConfigurablePhysics,
    ParameterKind,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    Placement,
    SourceType,
)
from omphys.domain.shared import Quantity
from omphys.domain.shared.titles import choice_title, title_from

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
"""The JSON Schema version of the complete schema."""

_DEPENDENCE_ORDER = (Dependence.SPACE, Dependence.TIME, Dependence.FIELD)

_PICKS = {
    Placement.OUTER: ["boundaries"],
    Placement.INTERFACE: ["interfaces"],
    Placement.ANY: ["boundaries", "interfaces"],
}

JsonSchema = dict[str, Any]


def complete_model_schema(
    physics: Sequence[PhysicsInterface | ConfigurablePhysics],
    couplings: Sequence[CouplingInterface],
    geometry_sources: Sequence[type[BaseModel]] = (),
    *,
    problems: Iterable[str] = (),
    co_simulations: Sequence[CoSimulationType] = (),
) -> JsonSchema:
    """Return the JSON Schema of the model file, completed with what the modules declare.

    Parameters
    ----------
    physics : sequence of PhysicsInterface or ConfigurablePhysics
        The installed physics. A physics configured by the model (ADR 0026)
        adds only its name: its keys depend on the model.
    couplings : sequence of CouplingInterface
        The installed couplings (ADR 0018).
    geometry_sources : sequence of Pydantic model classes, optional
        The shapes ``geometry.source`` may take (the geometry adapters' own
        models: CAD, STL, mesh file, primitives); ``geometry.source`` stays an
        open object when empty.
    problems : iterable of str, optional
        Interfaces that failed to load, listed under ``x-omphys-problems``.
    co_simulations : sequence of CoSimulationType, optional
        The installed types of co-simulation (ADR 0053). One that declares no keys adds
        only its name.

    Returns
    -------
    dict
        A JSON Schema 2020-12 document; every ``$ref`` points into its ``$defs``.

    Raises
    ------
    ValueError
        If two geometry source models define different schemas under one name.
    """
    schema: JsonSchema = {"$schema": JSON_SCHEMA_DIALECT, **ModelDoc.model_json_schema()}
    defs: dict[str, JsonSchema] = schema["$defs"]
    if (
        physics or couplings or co_simulations
    ):  # their parameters refer to these (parameter_schema)
        for form in (ExpressionDoc, TableDoc):
            defs.setdefault(form.__name__, form.model_json_schema())
    if geometry_sources:
        _add_geometry_sources(defs, geometry_sources)
    _add_physics(defs, physics)
    _add_couplings(defs, couplings)
    _add_co_simulations(defs, co_simulations)
    _add_material_properties(defs, physics, couplings)
    listed = list(problems)
    if listed:
        schema["x-omphys-problems"] = listed
    return schema


# --------------------------------------------------------------------------- parameters


def dimension_of(unit: str) -> str:
    """Return the dimension of a unit as its SI unit (``"W/(m^2*K)"``) or ``"dimensionless"``."""
    return str(Quantity.of(1, unit, difference=True).dimension)


def parameter_schema(spec: ParameterSpec) -> JsonSchema:
    """JSON Schema of one parameter: its accepted forms and its ``x-omphys-*`` keywords."""
    if spec.kind is ParameterKind.IDENTIFIER:
        return _declared({"type": "string", "x-omphys-kind": ParameterKind.IDENTIFIER.value}, spec)
    forms: list[JsonSchema] = [
        {
            "type": "string",
            "description": f"A value with its unit, e.g. '1 {spec.unit}'."
            if spec.unit
            else "A dimensionless value.",
        }
    ]
    if not spec.unit:
        forms.append({"type": "number", "description": "A dimensionless value."})
    if spec.varies_in:
        forms += [{"$ref": "#/$defs/ExpressionDoc"}, {"$ref": "#/$defs/TableDoc"}]
    out: JsonSchema = {
        "anyOf": forms,
        "x-omphys-kind": ParameterKind.QUANTITY.value,
        "x-omphys-unit": spec.unit,
        "x-omphys-dimension": dimension_of(spec.unit),
        "x-omphys-varies-in": [d.value for d in _DEPENDENCE_ORDER if d in spec.varies_in],
    }
    if spec.minimum is not None:
        out["x-omphys-minimum"] = spec.show(spec.minimum)
        out["x-omphys-exclusive-minimum"] = spec.exclusive_minimum
    if spec.maximum is not None:
        out["x-omphys-maximum"] = spec.show(spec.maximum)
    if spec.default is not None:
        out["default"] = spec.show(spec.default)
    return _declared(out, spec)


def _parameters(specs: Iterable[ParameterSpec]) -> tuple[JsonSchema, list[str]]:
    """Properties and required names of a set of parameters."""
    specs = tuple(specs)
    properties = {str(s.name): parameter_schema(s) for s in specs}
    return properties, [str(s.name) for s in specs if s.required]


class _Declared(Protocol):
    """What a module declares: a name, its title and a line on it."""

    @property
    def name(self) -> object: ...
    @property
    def title(self) -> str: ...
    @property
    def description(self) -> str: ...


def _declared(schema: JsonSchema, spec: _Declared) -> JsonSchema:
    """Add the title and the description of what a module declares."""
    schema["x-omphys-title"] = _title(spec)
    return _described(schema, spec.description)


def _title(spec: _Declared | CouplingRole) -> str:
    return spec.title or title_from(str(spec.name))


def _titles(specs: Iterable[_Declared]) -> dict[str, str]:
    return {str(spec.name): _title(spec) for spec in specs}


def _with_synonyms(schema: JsonSchema, synonyms: Sequence[str]) -> JsonSchema:
    if synonyms:
        schema["x-omphys-synonyms"] = list(synonyms)
    return schema


def _synonyms(
    specs: Iterable[PhysicsInterface | ConfigurablePhysics | CouplingInterface],
) -> dict[str, list[str]]:
    return {str(spec.name): list(spec.synonyms) for spec in specs if spec.synonyms}


def _described(schema: JsonSchema, description: str) -> JsonSchema:
    if description:
        schema["description"] = description
    return schema


def _names(*kinds: str, min_items: int = 0) -> JsonSchema:
    """Describe a list of names (a lone name allowed) that a form fills from ``kinds``."""
    listed: JsonSchema = {"type": "array", "items": {"type": "string"}}
    if min_items:
        listed["minItems"] = min_items
    return {"anyOf": [{"type": "string"}, listed], "x-omphys-picks": list(kinds)}


# --------------------------------------------------------------------------- physics


def _condition_schema(condition: BoundaryConditionType) -> JsonSchema:
    properties, required = _parameters(condition.parameters)
    out: JsonSchema = {
        "type": "object",
        "title": str(condition.name),
        "properties": {
            "type": {"const": str(condition.name)},
            "boundaries": _names(*_PICKS[condition.placement], min_items=1),
            **properties,
        },
        "required": ["type", "boundaries", *required],
        "additionalProperties": False,
        "x-omphys-kind": condition.kind.value,
        "x-omphys-placement": condition.placement.value,
    }
    if condition.symbol:
        out["x-omphys-symbol"] = condition.symbol
    return _with_synonyms(_declared(out, condition), condition.synonyms)


def _source_schema(source: SourceType) -> JsonSchema:
    properties, required = _parameters(source.parameters)
    out: JsonSchema = {
        "type": "object",
        "title": str(source.name),
        "properties": {
            "type": {"const": str(source.name)},
            "regions": _names("regions"),
            **properties,
        },
        "required": ["type", *required],
        "additionalProperties": False,
    }
    return _with_synonyms(_declared(out, source), source.synonyms)


def _variants(
    defs: dict[str, JsonSchema], prefix: str, schemas: Iterable[tuple[str, JsonSchema]]
) -> JsonSchema:
    """Store each variant under ``$defs`` and return the list schema that picks one by type."""
    refs = []
    for name, variant in schemas:
        key = f"{prefix}.{name}"
        defs[key] = variant
        refs.append({"$ref": f"#/$defs/{key}"})
    if not refs:
        return {"maxItems": 0}
    return {"items": {"oneOf": refs}}


def _option_schema(option: PhysicsOption) -> JsonSchema:
    """Return the choices of an option; ``true`` and ``false`` are taken without quotes too."""
    flags = {"true": True, "false": False}
    plain = [flags[c] for c in option.choices if c in flags]
    given = dict(option.choice_titles)
    titles = {choice: given.get(choice) or choice_title(choice) for choice in option.choices}
    return _declared(
        {"enum": [*plain, *option.choices], "default": option.default, "x-omphys-titles": titles},
        option,
    )


def _physics_rules(defs: dict[str, JsonSchema], interface: PhysicsInterface) -> JsonSchema:
    """Return the ``then`` part of the rule for a setup of this physics' type."""
    name = str(interface.name)
    conditions = _variants(
        defs,
        f"BoundaryCondition.{name}",
        ((str(c.name), _condition_schema(c)) for c in interface.boundary_condition_types),
    )
    sources = _variants(
        defs,
        f"Source.{name}",
        ((str(s.name), _source_schema(s)) for s in interface.source_types),
    )
    options = {str(o.name): _option_schema(o) for o in interface.options}
    sections = {
        str(s.name): _declared({"type": "object"}, s) for s in interface.discretization_sections
    }
    parameters, required = _parameters(interface.parameters)
    initial = {
        str(v.name): _declared(
            {
                "x-omphys-unit": v.unit,
                "x-omphys-dimension": dimension_of(v.unit),
                "x-omphys-varies-in": [
                    d.value for d in _DEPENDENCE_ORDER if d in v.initial_varies_in
                ],
            },
            v,
        )
        for v in interface.variables
    }
    parameters_block: JsonSchema = {"properties": parameters, "additionalProperties": False}
    if required:
        parameters_block["required"] = required
    return {
        "properties": {
            "boundary_conditions": conditions,
            "sources": sources,
            "options": {"properties": options, "additionalProperties": False},
            "discretization": {
                "properties": {
                    "degree": {
                        "enum": sorted(interface.degrees),
                        "default": interface.default_degree,
                    },
                    "quadrature_degree": {"type": "integer", "minimum": 1},
                    **sections,
                },
                "additionalProperties": False,
            },
            "parameters": parameters_block,
            "initial": {"properties": initial},
            "bodies": _described({}, interface.bodies)
            if interface.bodies
            else {"maxProperties": 0},
            "equation": {"maxProperties": 0},  # only a physics that the model configures reads it
        },
        **_flows(interface),
    }


def _flows(physics: PhysicsInterface | ConfigurablePhysics) -> JsonSchema:
    names = [str(name) for name in physics.boundary_flows]
    return {"x-omphys-boundary-flows": names} if names else {}


def _add_physics(
    defs: dict[str, JsonSchema], physics: Sequence[PhysicsInterface | ConfigurablePhysics]
) -> None:
    doc = defs["PhysicsDoc"]
    names = sorted(str(p.name) for p in physics)
    if names:
        doc["properties"]["type"] = {
            **doc["properties"]["type"],
            "enum": names,
            "description": "The physics, by the name its module publishes.",
            "x-omphys-titles": _titles(sorted(physics, key=lambda p: str(p.name))),
            "x-omphys-areas": {
                str(p.name): p.area for p in sorted(physics, key=lambda p: str(p.name)) if p.area
            },
            "x-omphys-synonyms": _synonyms(sorted(physics, key=lambda p: str(p.name))),
        }
    rules = [
        {
            "if": {"properties": {"type": {"const": str(p.name)}}, "required": ["type"]},
            "then": _described(
                _physics_rules(defs, p) if isinstance(p, PhysicsInterface) else _flows(p),
                p.description,
            ),
        }
        for p in sorted(physics, key=lambda p: str(p.name))
        if isinstance(p, PhysicsInterface) or p.boundary_flows or p.description
    ]
    if rules:
        doc["allOf"] = rules


# --------------------------------------------------------------------------- couplings


def _coupling_rules(coupling: CouplingInterface) -> JsonSchema:
    roles: dict[str, JsonSchema] = {}
    for role in coupling.roles:
        role_schema: JsonSchema = {
            "type": "string",
            "x-omphys-picks": ["physics"],
            "x-omphys-title": _title(role),
        }
        if role.physics_types:
            role_schema["x-omphys-physics-types"] = [str(t) for t in role.physics_types]
        roles[str(role.name)] = (
            {
                "type": "object",
                "minProperties": 1,
                "additionalProperties": role_schema,
                "x-omphys-title": _title(role),
            }
            if role.several
            else role_schema
        )
    parameters, required = _parameters(coupling.parameters)
    if (data := coupling.data_file) is not None:
        parameters[str(data.parameter)] = _described({"type": "string"}, data.description)
        required = [str(data.parameter), *required]
    return {
        "properties": {
            "type": {"const": str(coupling.name)},
            "physics": {
                "properties": roles,
                "required": [str(r.name) for r in coupling.roles if not r.optional],
                "additionalProperties": False,
            },
            "regions": _names("regions"),
            **parameters,
        },
        "required": ["type", "physics", *required],
        "additionalProperties": False,
    }


def _add_couplings(defs: dict[str, JsonSchema], couplings: Sequence[CouplingInterface]) -> None:
    if not couplings:
        return
    doc = defs["CouplingDoc"]
    ordered = sorted(couplings, key=lambda c: str(c.name))
    doc["properties"]["type"] = {
        **doc["properties"]["type"],
        "enum": [str(c.name) for c in ordered],
        "description": "The coupling, by the name its module publishes.",
        "x-omphys-titles": _titles(ordered),
        "x-omphys-synonyms": _synonyms(ordered),
    }
    doc["allOf"] = [
        {
            "if": {"properties": {"type": {"const": str(c.name)}}, "required": ["type"]},
            "then": _described(_coupling_rules(c), c.description),
        }
        for c in ordered
    ]


# --------------------------------------------------------------------------- co-simulation


def _setting_schema(spec: SettingSpec) -> JsonSchema:
    """JSON Schema of a key without a unit: a choice, a text or a number."""
    out: JsonSchema = {"type": "string"}
    if spec.choices:
        titles = {choice: choice_title(choice) for choice in spec.choices}
        out = {"enum": list(spec.choices), "x-omphys-titles": titles}
    elif spec.kind is not SettingKind.TEXT:
        bounds = {"minimum": spec.minimum, "maximum": spec.maximum}
        number = {"type": spec.kind.value, **{k: v for k, v in bounds.items() if v is not None}}
        out = {"anyOf": [number, {"type": "string", "description": "A parameter, $name."}]}
    if spec.settings:
        out = {"anyOf": [{"type": "string", **out}, _map_of(spec.settings)]}
    if spec.default is not None:
        out["default"] = spec.default
    return _declared(out, spec)


def _key_schema(spec: CoSimulationKey) -> JsonSchema:
    if isinstance(spec, SettingSpec):
        return _setting_schema(spec)
    schema = parameter_schema(spec)  # it varies as a table only (CoSimulationKey)
    expression = {"$ref": "#/$defs/ExpressionDoc"}
    return {**schema, "anyOf": [form for form in schema["anyOf"] if form != expression]}


def _map_of(keys: Iterable[CoSimulationKey]) -> JsonSchema:
    keys = tuple(keys)
    return {
        "type": "object",
        "properties": {str(key.name): _key_schema(key) for key in keys},
        "required": [str(key.name) for key in keys if key.required],
        "additionalProperties": False,
    }


def _told(flags: Iterable[FlagSpec]) -> dict[str, str]:
    return {str(flag.name): flag.description for flag in flags}


def _exchange_schema(keys: CoSimulationKeys, doc: JsonSchema) -> JsonSchema:
    """Return an interface of a type: the core's keys that it takes, and its own."""
    out = _map_of(keys.interface)
    base = copy.deepcopy(doc["properties"])
    required = [*doc.get("required", ()), *out["required"]]
    if keys.place is ExchangePlace.REGIONS:  # left out, boundaries are the interface's name
        required.append(ExchangePlace.REGIONS.value)
    for place in ExchangePlace:
        if place is not keys.place:
            base[place.value] = {"type": "array", "maxItems": 0}
    if not keys.writes:
        base["write"] = {"type": "object", "maxProperties": 0}
    if keys.read_flags:
        base["read"]["x-omphys-read-flags"] = _told(keys.read_flags)
        base["read"]["x-omphys-titles"] = _titles(keys.read_flags)
    if keys.flux_forms:
        base["write"]["x-omphys-flux-forms"] = _told(keys.flux_forms)
        base["write"]["x-omphys-titles"] = _titles(keys.flux_forms)
    out["properties"] = {**base, **out["properties"]}
    return {**out, "required": required, "description": doc.get("description", "")}


def _add_co_simulations(defs: dict[str, JsonSchema], types: Sequence[CoSimulationType]) -> None:
    if not types:
        return
    doc, interface = defs["CoSimulationDoc"], defs["CoSimulationInterfaceDoc"]
    ordered = sorted(types, key=lambda t: t.name)
    doc["properties"]["type"] = {
        **doc["properties"]["type"],
        "enum": [t.name for t in ordered],
        "description": "The type, by the name its module publishes.",
        "x-omphys-titles": _titles(ordered),
    }
    rules = []
    for kind in ordered:
        if kind.keys is None:
            continue
        key = f"CoSimulationInterface.{kind.name}"
        defs[key] = _exchange_schema(kind.keys, interface)
        own = _map_of(kind.keys.block)
        core: JsonSchema = {name: {} for name in doc["properties"]}
        core["interfaces"] = {"additionalProperties": {"$ref": f"#/$defs/{key}"}}
        then = {**own, "properties": {**core, **own["properties"]}}
        condition = {"properties": {"type": {"const": kind.name}}, "required": ["type"]}
        rules.append({"if": condition, "then": _described(then, kind.description)})
    if rules:
        doc["allOf"] = rules


# --------------------------------------------------------------------------- materials


def _add_material_properties(
    defs: dict[str, JsonSchema],
    physics: Sequence[PhysicsInterface | ConfigurablePhysics],
    couplings: Sequence[CouplingInterface],
) -> None:
    """Name the material properties the installed physics and couplings read.

    Other names stay allowed: a library material may carry properties no
    installed physics reads.
    """
    readers: list[tuple[str, ParameterSpec]] = [
        (str(p.name), spec)
        for p in physics
        if isinstance(p, PhysicsInterface)
        for spec in p.material_properties
    ]
    readers += [
        (str(c.name), spec)
        for c in couplings
        for role in c.roles
        for spec in role.material_properties
    ]
    if not readers:
        return
    block = defs["MaterialDoc"]["properties"]["properties"]
    value_forms = block["additionalProperties"]
    named: dict[str, JsonSchema] = {}
    for reader, spec in sorted(readers, key=lambda item: (str(item[1].name), item[0])):
        name = str(spec.name)
        if name not in named:
            named[name] = _declared(
                {
                    **copy.deepcopy(value_forms),
                    "x-omphys-unit": spec.unit,
                    "x-omphys-dimension": dimension_of(spec.unit),
                    "x-omphys-needed-by": {},
                },
                spec,
            )
        if spec.title:  # read by several, one of which names it
            named[name]["x-omphys-title"] = spec.title
        named[name]["x-omphys-needed-by"][reader] = _need(spec)
    block["properties"] = named


def _need(spec: ParameterSpec) -> str:
    """Return how a reader needs a material property: always, in transients, or optionally."""
    if spec.required:
        return "always"
    return "transient" if spec.needed_by_transient else "optional"


# --------------------------------------------------------------------------- geometry


def _add_geometry_sources(defs: dict[str, JsonSchema], sources: Sequence[type[BaseModel]]) -> None:
    refs: list[JsonSchema] = []
    for model in sources:
        own = model.model_json_schema()
        for name, sub in own.pop("$defs", {}).items():
            _add_def(defs, name, sub)
        _add_def(defs, model.__name__, own)
        refs.append({"$ref": f"#/$defs/{model.__name__}"})
    source = defs["GeometryDoc"]["properties"]["source"]
    source["anyOf"] = [*refs, {"type": "null"}]
    source["description"] = (
        "How the geometry is built: a CAD file, STL files, a Gmsh mesh file, a Gmsh primitive "
        "or Gmsh shapes combined by union, difference and intersection."
    )


def _add_def(defs: dict[str, JsonSchema], name: str, schema: JsonSchema) -> None:
    if name in defs and defs[name] != schema:
        msg = f"two schemas are named {name!r} in the complete model schema"
        raise ValueError(msg)
    defs[name] = schema

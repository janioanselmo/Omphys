"""The reaction file of the coupling ``reactions``: a mechanism as plain data (ADR 0064).

The command of the module writes it once from a Cantera file; a run reads it and nothing else.
It is meant to be reviewed: every quantity has its unit, each reaction lists what it consumes and
makes, and the origin is there with its hash. This module turns the plain data into the
mechanism and back; reading and writing the text is done elsewhere. For example::

    schema_version: 1
    mechanism: {file: mechanism.yml, phase: pores, sha256: ..., read_with: Cantera 3.2.0}
    species:
      E:
        composition: {C: 2, H: 4}
        thermo: {pressure: 101325 Pa, low: [7 coefficients], high: [7 coefficients]}
      P: ...
    reactions:
    - equation: E <=> P
      reactants: {E: 1}
      products: {P: 1}
      reversible: true
      rate: {A: 2000000 1/s, b: 0, E: 60000 J/mol}

A rate constant that holds only at one pressure and bath composition says which rate law of the
mechanism it stands for, and the file has these conditions (format 2, written only then)::

    conditions: {pressure: 101325 Pa, bath: {N2: 1}}
    reactions:
    - equation: A + M => B + M
      ...
      rate: {law: three-body-Arrhenius, A: 12.2 1/s, b: -1, E: 0 J/mol}
    - equation: A (+M) => B (+M)
      ...
      rate: {law: falloff-Troe, unit: 1/s, temperatures_K: [...], ln_k: [...], error: 0.0008}

The second is a :class:`Tabulated`: ``ln_k`` is the logarithm of the rate constant in ``unit``.
The collision partners are in the rate constants, not among the reactants.

``thermo`` has the NASA polynomials of :class:`NasaPolynomial`, for a temperature in kelvin, up to
``middle`` (``low``) and above it (``high``, left out if it is the same), with the limits ``min``
and ``max`` of the data when they are known.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from omphys.domain.physics import SettingsError
from omphys.domain.shared import DomainError, Quantity, did_you_mean
from omphys_chemistry.domain.mechanism import (
    Arrhenius,
    Conditions,
    Mechanism,
    MechanismError,
    NasaPolynomial,
    Reaction,
    Species,
    Tabulated,
)
from omphys_chemistry.domain.rates import factor_unit

PLAIN_VERSION = 1
"""Format of a file whose rate constants are all Arrhenius' law of the mechanism itself."""

SCHEMA_VERSION = 2
"""Newest format: adds rate constants that hold at the file's ``conditions``. Both are read."""

REVERSIBLE_ARROW = "<=>"
"""How the equation of a reversible reaction is written, as Cantera does."""

Path = tuple[str | int, ...]


@dataclass(frozen=True, slots=True)
class MechanismFile:
    """What was read, and from where.

    Parameters
    ----------
    mechanism : Mechanism
        The species asked for and the reactions among them.
    name : str
        Name of the file, without its folder.
    phase : str
        Name of the phase in the file.
    sha256 : str
        Hash of the file, in hexadecimal.
    reader : str
        Program and version that read it.
    dropped : tuple of str
        Reactions left out because of species outside the list.
    other_files : tuple of str
        Mechanism files this one takes data from; the hash does not cover them.
    conditions : Conditions or None, optional
        Where the rate constants of the reactions with a ``law`` hold; needed if there is one.
    idle : tuple of str, optional
        Reactions left out because the bath has none of their collision partners.
    """

    mechanism: Mechanism
    name: str
    phase: str
    sha256: str
    reader: str
    dropped: tuple[str, ...] = ()
    other_files: tuple[str, ...] = ()
    conditions: Conditions | None = None
    idle: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate the invariants."""
        conditional = [r.equation for r in self.mechanism.reactions if r.law]
        if conditional and self.conditions is None:
            msg = (
                f"the rate constant of {conditional[0]!r} depends on the pressure or on the "
                "bath: give the conditions where it holds"
            )
            raise MechanismError(msg)

    @property
    def reacting(self) -> tuple[Species, ...]:
        """The species that some reaction names, even if it leaves them unchanged."""
        used = {name for reaction in self.mechanism.reactions for name in reaction.species}
        return tuple(s for s in self.mechanism.species if s.name in used)

    def record(self) -> dict[str, object]:
        """Describe the reactions for the manifest of a run: their origin and equations."""
        found: dict[str, object] = {"mechanism": _origin(self)}
        if self.conditions is not None:
            found["conditions"] = _conditions_data(self.conditions)
        if span := table_range(self.mechanism):
            found["tables"] = {
                "temperatures_K": list(span),
                "interpolation_error": largest_error(self.mechanism),
            }
        found["reactions"] = [reaction.equation for reaction in self.mechanism.reactions]
        return found


def table_range(mechanism: Mechanism) -> tuple[float, float] | None:
    """Temperatures, K, that every table of the mechanism covers; ``None`` without tables."""
    tables = [r.rate for r in mechanism.reactions if isinstance(r.rate, Tabulated)]
    if not tables:
        return None
    return max(t.temperatures[0] for t in tables), min(t.temperatures[-1] for t in tables)


def largest_error(mechanism: Mechanism) -> float:
    """Largest relative interpolation error of the tables of the mechanism."""
    errors = (r.rate.error for r in mechanism.reactions if isinstance(r.rate, Tabulated))
    return max(errors, default=0.0)


def _conditional(source: MechanismFile) -> Iterator[str]:
    """Say what the rate constants at fixed conditions assume."""
    reactions = source.mechanism.reactions
    if source.conditions is not None and (count := sum(1 for r in reactions if r.law)):
        mixture = source.conditions.mixture
        yield (
            f"{count} of {len(reactions)} rate constants hold only at "
            f"{source.conditions.pressure:.6g} Pa"
            + (f" with collision partners of a fixed composition ({mixture})" if mixture else "")
            + ": the concentrations that the model solves do not change them, which is right for "
            "species diluted in that gas."
        )
    if span := table_range(source.mechanism):
        yield (
            f"The tables of rate constants go from {span[0]:g} K to {span[1]:g} K, with an "
            f"interpolation error of at most {largest_error(source.mechanism):.2g}; outside, a "
            "rate constant keeps its value at the end of the table."
        )


def cautions(source: MechanismFile, *, heat: bool) -> tuple[str, ...]:
    """Say what a user must know of the rates before trusting them, one sentence or two each."""
    mechanism = source.mechanism
    found = list(_conditional(source))
    used = [r for r in mechanism.reactions if heat or r.reversible]
    names = {name for r in used for name in r.net}
    data = [s.thermo for s in mechanism.species if s.name in names and s.thermo is not None]
    if data:
        low, high = max(t.minimum for t in data), min(t.maximum for t in data)
        known = low > 0 or math.isfinite(high)
        found.append(
            f"The thermodynamic data hold from {low:g} K to {high:g} K; outside, the "
            "polynomials extrapolate without a warning."
            if known
            else "The mechanism gives no temperature range for its thermodynamic data."
        )
    if data and any(r.reversible for r in mechanism.reactions):
        found.append(
            "Reverse rates come from the equilibrium constant of ideal gases at the standard "
            f"pressure of {data[0].pressure:g} Pa."
        )
    if heat:
        found.append(
            "The heat of reaction goes into the density and heat capacity of the material: "
            "right for species diluted in a carrier or a solid, not for a gas whose "
            "composition changes much."
        )
    return tuple(found)


# --------------------------------------------------------------------------- writing


def _origin(source: MechanismFile) -> dict[str, object]:
    found: dict[str, object] = {
        "file": source.name,
        "phase": source.phase,
        "sha256": source.sha256,
        "read_with": source.reader,
    }
    if source.dropped:
        found["dropped"] = list(source.dropped)
    if source.other_files:
        found["other_files"] = list(source.other_files)
    if source.idle:
        found["idle"] = list(source.idle)
    return found


def _rounded(value: float) -> float | int:
    """15 digits, as the expressions have, which hides the round-off of a change of units."""
    short = float(f"{value:.15g}")
    return int(short) if short.is_integer() and abs(short) < 1e15 else short


def _with_unit(value: float, unit: str) -> str:
    return f"{value:.15g} {unit}"


def _conditions_data(conditions: Conditions) -> dict[str, object]:
    data: dict[str, object] = {"pressure": _with_unit(conditions.pressure, "Pa")}
    if conditions.bath:
        data["bath"] = {name: _rounded(x) for name, x in conditions.bath}
    return data


def _rate_data(reaction: Reaction) -> dict[str, object]:
    rate, unit = reaction.rate, factor_unit(reaction.order)
    data: dict[str, object] = {"law": reaction.law} if reaction.law else {}
    if isinstance(rate, Tabulated):
        return data | {
            "unit": unit,
            "temperatures_K": [_rounded(t) for t in rate.temperatures],
            "ln_k": [_rounded(y) for y in rate.logarithms],
            "error": float(f"{rate.error:.3g}"),
        }
    return data | {
        "A": _with_unit(rate.factor, unit),
        "b": _rounded(rate.exponent),
        "E": _with_unit(rate.activation_energy, "J/mol"),
    }


def _thermo_data(thermo: NasaPolynomial) -> dict[str, object]:
    data: dict[str, object] = {"pressure": _with_unit(thermo.pressure, "Pa")}
    if thermo.minimum > 0:
        data["min"] = _with_unit(thermo.minimum, "K")
    if thermo.middle < thermo.maximum:
        data["middle"] = _with_unit(thermo.middle, "K")
    if math.isfinite(thermo.maximum):
        data["max"] = _with_unit(thermo.maximum, "K")
    data["low"] = [_rounded(a) for a in thermo.low]
    if thermo.high != thermo.low:
        data["high"] = [_rounded(a) for a in thermo.high]
    return data


def reaction_data(source: MechanismFile) -> dict[str, object]:
    """Return the content of the reaction file: mappings, lists, texts and numbers.

    Only the species that a reaction names are in it: the model binds each one to a physics.
    """
    species: dict[str, object] = {}
    for item in source.reacting:
        entry: dict[str, object] = {"composition": {e: _rounded(n) for e, n in item.composition}}
        if item.thermo is not None:
            entry["thermo"] = _thermo_data(item.thermo)
        species[item.name] = entry
    reactions = []
    for reaction in source.mechanism.reactions:
        entry = {
            "equation": reaction.equation,
            "reactants": {name: _rounded(nu) for name, nu in reaction.reactants},
            "products": {name: _rounded(nu) for name, nu in reaction.products},
        }
        if reaction.reversible:
            entry["reversible"] = True
        entry["rate"] = _rate_data(reaction)
        reactions.append(entry)
    data: dict[str, object] = {
        "schema_version": PLAIN_VERSION if source.conditions is None else SCHEMA_VERSION,
        "mechanism": _origin(source),
    }
    if source.conditions is not None:
        data["conditions"] = _conditions_data(source.conditions)
    return data | {"species": species, "reactions": reactions}


# --------------------------------------------------------------------------- reading


def _mapping(
    value: Any, path: Path, required: tuple[str, ...] = (), optional: tuple[str, ...] = ()
) -> dict[str, Any]:
    """Check a mapping and, unless both are empty, its keys."""
    if not isinstance(value, Mapping):
        raise SettingsError(f"expected a mapping, got {value!r}", path)
    for key in value:
        if not isinstance(key, str):  # YAML 1.1 reads NO, nitric oxide, as false
            msg = f"a name was read as {key!r}; write it in quotes, e.g. 'NO'"
            raise SettingsError(msg, path)
        if (required or optional) and key not in (*required, *optional):
            msg = f"unknown key {key!r}; "
            allowed = (*required, *optional)
            msg += did_you_mean(key, allowed) or f"keys: {', '.join(allowed)}"
            raise SettingsError(msg, (*path, key))
    if missing := [key for key in required if key not in value]:
        raise SettingsError(f"missing {', '.join(missing)}", path)
    return dict(value)


def _text(value: Any, path: Path) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SettingsError(f"expected a text, got {value!r}", path)
    return value


def _texts(value: Any, path: Path) -> tuple[str, ...]:
    return tuple(_text(item, (*path, i)) for i, item in enumerate(_list(value, path)))


def _list(value: Any, path: Path) -> list[Any]:
    if not isinstance(value, list):
        raise SettingsError(f"expected a list, got {value!r}", path)
    return value


def _number(value: Any, path: Path) -> float:
    """Read a pure number; a text such as ``1e8``, which YAML 1.1 does not take for one, too."""
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
    except (TypeError, ValueError):
        raise SettingsError(f"expected a number, got {value!r}", path) from None
    if not math.isfinite(number):
        raise SettingsError(f"expected a finite number, got {value!r}", path)
    return number


def _quantity(value: Any, unit: str, path: Path) -> float:
    """Read a value with its unit, in ``unit``."""
    try:
        found = Quantity.parse(_text(value, path)).to(unit)
    except SettingsError:
        raise SettingsError(f"expected a value in {unit}, got {value!r}", path) from None
    except DomainError as error:
        raise SettingsError(f"{error} (a value in {unit} is needed)", path) from error
    return _number(found, path)


def _numbers(value: Any, path: Path) -> tuple[tuple[str, float], ...]:
    """Read a mapping of names to numbers."""
    return tuple(
        (name, _number(number, (*path, name))) for name, number in _mapping(value, path).items()
    )


def _read_thermo(raw: Any, path: Path) -> NasaPolynomial:
    data = _mapping(raw, path, ("pressure", "low"), ("high", "min", "middle", "max"))

    def temperature(key: str, default: float) -> float:
        return _quantity(data[key], "K", (*path, key)) if key in data else default

    def coefficients(key: str) -> tuple[float, ...]:
        here = (*path, key)
        return tuple(_number(a, (*here, i)) for i, a in enumerate(_list(data[key], here)))

    maximum = temperature("max", math.inf)
    if "high" in data and "middle" not in data:
        raise SettingsError("middle is needed where low and high meet", path)
    low = coefficients("low")
    try:
        return NasaPolynomial(
            low,
            coefficients("high") if "high" in data else low,
            temperature("min", 0.0),
            temperature("middle", maximum),
            maximum,
            _quantity(data["pressure"], "Pa", (*path, "pressure")),
        )
    except SettingsError:
        raise
    except DomainError as error:
        raise SettingsError(str(error), path) from error


def _read_species(name: str, raw: Any) -> Species:
    path: Path = ("species", name)
    data = _mapping(raw, path, ("composition",), ("thermo",))
    thermo = _read_thermo(data["thermo"], (*path, "thermo")) if "thermo" in data else None
    return Species(name, _numbers(data["composition"], (*path, "composition")), thermo)


def _read_conditions(raw: Any) -> Conditions:
    path: Path = ("conditions",)
    data = _mapping(raw, path, ("pressure",), ("bath",))
    pressure = _quantity(data["pressure"], "Pa", (*path, "pressure"))
    bath = _numbers(data["bath"], (*path, "bath")) if "bath" in data else ()
    try:
        return Conditions(pressure, bath)
    except DomainError as error:
        raise SettingsError(str(error), path) from error


def _read_rate(raw: Any, unit: str, path: Path, version: int) -> tuple[Arrhenius | Tabulated, str]:
    """Read a rate constant, in ``unit``, and the name of the rate law it stands for."""
    tabulated = version > PLAIN_VERSION and isinstance(raw, Mapping) and "ln_k" in raw
    if tabulated:
        data = _mapping(raw, path, ("law", "unit", "temperatures_K", "ln_k", "error"))
    else:
        laws = ("law",) if version > PLAIN_VERSION else ()
        data = _mapping(raw, path, ("A",), ("b", "E", *laws))
    law = _text(data["law"], (*path, "law")) if "law" in data else ""
    if not tabulated:
        return (
            Arrhenius(
                _quantity(data["A"], unit, (*path, "A")),
                _number(data.get("b", 0), (*path, "b")),
                _quantity(data.get("E", "0 J/mol"), "J/mol", (*path, "E")),
            ),
            law,
        )

    def column(key: str) -> tuple[float, ...]:
        here = (*path, key)
        return tuple(_number(v, (*here, i)) for i, v in enumerate(_list(data[key], here)))

    written = _text(data["unit"], (*path, "unit"))
    scale = _quantity(f"1 {written}", unit, (*path, "unit"))
    if not scale > 0:
        raise SettingsError(f"{written!r} is not a unit", (*path, "unit"))
    values = tuple(y + math.log(scale) if scale != 1 else y for y in column("ln_k"))
    error = _number(data["error"], (*path, "error"))
    try:
        return Tabulated(column("temperatures_K"), values, error), law
    except SettingsError:
        raise
    except DomainError as problem:
        raise SettingsError(str(problem), path) from problem


def _read_reaction(raw: Any, index: int, version: int) -> Reaction:
    path: Path = ("reactions", index)
    data = _mapping(raw, path, ("equation", "reactants", "products", "rate"), ("reversible",))
    reversible = data.get("reversible", False)
    if not isinstance(reversible, bool):
        msg = f"expected true or false, got {reversible!r}"
        raise SettingsError(msg, (*path, "reversible"))
    equation = _text(data["equation"], (*path, "equation"))
    if (REVERSIBLE_ARROW in equation) != reversible:
        msg = (
            f"{equation!r} and 'reversible: {str(reversible).lower()}' disagree; a reversible "
            f"reaction is written with {REVERSIBLE_ARROW} and has 'reversible: true'"
        )
        raise SettingsError(msg, path)
    reactants = _numbers(data["reactants"], (*path, "reactants"))
    at = (*path, "rate")
    unit = factor_unit(math.fsum(nu for _, nu in reactants))
    try:
        rate, law = _read_rate(data["rate"], unit, at, version)
        return Reaction(
            equation,
            reactants,
            _numbers(data["products"], (*path, "products")),
            rate,
            reversible,
            law,
        )
    except SettingsError:
        raise
    except DomainError as error:
        raise SettingsError(str(error), path) from error


def read_reactions(raw: object) -> MechanismFile:
    """Read the content of a reaction file, already parsed from its text.

    Raises
    ------
    SettingsError
        If something is missing, unknown, without the right unit or inconsistent, with its
        path in the file.
    """
    data = _mapping(
        raw, (), ("schema_version", "mechanism", "species", "reactions"), ("conditions",)
    )
    version = data["schema_version"]
    if isinstance(version, bool) or version not in (PLAIN_VERSION, SCHEMA_VERSION):
        msg = (
            f"this version reads the formats {PLAIN_VERSION} and {SCHEMA_VERSION}, got {version!r}"
        )
        raise SettingsError(msg, ("schema_version",))
    if "conditions" in data and version == PLAIN_VERSION:
        msg = f"conditions need schema_version: {SCHEMA_VERSION}"
        raise SettingsError(msg, ("conditions",))
    conditions = _read_conditions(data["conditions"]) if "conditions" in data else None
    at: Path = ("mechanism",)
    keys = ("file", "phase", "sha256", "read_with")
    origin = _mapping(data["mechanism"], at, keys, ("dropped", "other_files", "idle"))
    file, phase, sha256, reader = (_text(origin[key], (*at, key)) for key in keys)
    species = tuple(
        _read_species(name, item) for name, item in _mapping(data["species"], ("species",)).items()
    )
    reactions = tuple(
        _read_reaction(item, i, version)
        for i, item in enumerate(_list(data["reactions"], ("reactions",)))
    )
    if not reactions:
        raise SettingsError("there is no reaction", ("reactions",))
    try:
        found = MechanismFile(
            Mechanism(species, reactions),
            file,
            phase,
            sha256,
            reader,
            _texts(origin.get("dropped", []), (*at, "dropped")),
            _texts(origin.get("other_files", []), (*at, "other_files")),
            conditions,
            _texts(origin.get("idle", []), (*at, "idle")),
        )
    except SettingsError:
        raise
    except DomainError as error:
        raise SettingsError(str(error), ("reactions",)) from error
    if len(found.reacting) != len(species):
        unused = [s.name for s in species if s not in found.reacting]
        raise SettingsError(f"no reaction names {', '.join(unused)}", ("species", unused[0]))
    return found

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

``thermo`` has the NASA polynomials of :class:`NasaPolynomial`, for a temperature in kelvin, up to
``middle`` (``low``) and above it (``high``, left out if it is the same), with the limits ``min``
and ``max`` of the data when they are known.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from omphys.domain.physics import SettingsError
from omphys.domain.shared import DomainError, Quantity, did_you_mean
from omphys_chemistry.domain.mechanism import (
    Arrhenius,
    Mechanism,
    NasaPolynomial,
    Reaction,
    Species,
)
from omphys_chemistry.domain.rates import factor_unit

SCHEMA_VERSION = 1
"""Version of the format of the reaction file."""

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
    """

    mechanism: Mechanism
    name: str
    phase: str
    sha256: str
    reader: str
    dropped: tuple[str, ...] = ()
    other_files: tuple[str, ...] = ()

    @property
    def reacting(self) -> tuple[Species, ...]:
        """The species that some reaction names, even if it leaves them unchanged."""
        used = {name for reaction in self.mechanism.reactions for name in reaction.species}
        return tuple(s for s in self.mechanism.species if s.name in used)

    def record(self) -> dict[str, object]:
        """Describe the reactions for the manifest of a run: their origin and equations."""
        return {
            "mechanism": _origin(self),
            "reactions": [reaction.equation for reaction in self.mechanism.reactions],
        }


def cautions(mechanism: Mechanism, *, heat: bool) -> tuple[str, ...]:
    """Say what a user must know of the rates before trusting them, one sentence or two each."""
    found = []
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
    return found


def _rounded(value: float) -> float | int:
    """15 digits, as the expressions have, which hides the round-off of a change of units."""
    short = float(f"{value:.15g}")
    return int(short) if short.is_integer() and abs(short) < 1e15 else short


def _with_unit(value: float, unit: str) -> str:
    return f"{value:.15g} {unit}"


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
        entry["rate"] = {
            "A": _with_unit(reaction.rate.factor, factor_unit(reaction.order)),
            "b": _rounded(reaction.rate.exponent),
            "E": _with_unit(reaction.rate.activation_energy, "J/mol"),
        }
        reactions.append(entry)
    return {
        "schema_version": SCHEMA_VERSION,
        "mechanism": _origin(source),
        "species": species,
        "reactions": reactions,
    }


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


def _read_reaction(raw: Any, index: int) -> Reaction:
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
    rate = _mapping(data["rate"], at, ("A",), ("b", "E"))
    unit = factor_unit(math.fsum(nu for _, nu in reactants))
    try:
        return Reaction(
            equation,
            reactants,
            _numbers(data["products"], (*path, "products")),
            Arrhenius(
                _quantity(rate["A"], unit, (*at, "A")),
                _number(rate.get("b", 0), (*at, "b")),
                _quantity(rate.get("E", "0 J/mol"), "J/mol", (*at, "E")),
            ),
            reversible,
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
    data = _mapping(raw, (), ("schema_version", "mechanism", "species", "reactions"))
    if data["schema_version"] != SCHEMA_VERSION:
        msg = f"this version reads the format {SCHEMA_VERSION}, got {data['schema_version']!r}"
        raise SettingsError(msg, ("schema_version",))
    at: Path = ("mechanism",)
    keys = ("file", "phase", "sha256", "read_with")
    origin = _mapping(data["mechanism"], at, keys, ("dropped", "other_files"))
    file, phase, sha256, reader = (_text(origin[key], (*at, key)) for key in keys)
    species = tuple(
        _read_species(name, item) for name, item in _mapping(data["species"], ("species",)).items()
    )
    reactions = tuple(
        _read_reaction(item, i) for i, item in enumerate(_list(data["reactions"], ("reactions",)))
    )
    if not reactions:
        raise SettingsError("there is no reaction", ("reactions",))
    try:
        mechanism = Mechanism(species, reactions)
    except DomainError as error:
        raise SettingsError(str(error), ("reactions",)) from error
    found = MechanismFile(
        mechanism,
        file,
        phase,
        sha256,
        reader,
        _texts(origin.get("dropped", []), (*at, "dropped")),
        _texts(origin.get("other_files", []), (*at, "other_files")),
    )
    if len(found.reacting) != len(species):
        unused = [s.name for s in species if s not in found.reacting]
        raise SettingsError(f"no reaction names {', '.join(unused)}", ("species", unused[0]))
    return found

"""Read a mechanism file with Cantera, once and outside any run (ADR 0064).

Cantera (BSD-3-Clause, ADR 0050 class 1) is optional and imported inside the functions. Its
unit of amount is the kmol; everything leaves this module in SI, per mole. Only what the closed
form of :mod:`omphys_chemistry.domain.rates` represents exactly is accepted.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from omphys.domain.shared import did_you_mean
from omphys_chemistry.domain import (
    Arrhenius,
    Mechanism,
    MechanismError,
    NasaPolynomial,
    Reaction,
    Species,
)

INSTALL_HINT = 'reading a mechanism needs Cantera: pip install "omphys-chemistry[cantera]"'

KMOL = 1000.0
"""Moles in Cantera's unit of amount."""

ANY_PARTNER = "M"
"""Cantera's name for a third body that stands for the whole mixture."""

_OTHER_FILE = re.compile(r"[\w./\\ -]+\.ya?ml(?=/)")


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


def read_mechanism(
    file: str | Path,
    species: Sequence[str],
    *,
    phase: str | None = None,
    drop_others: bool = False,
) -> MechanismFile:
    """Read the reactions among the given species.

    Parameters
    ----------
    file : str or Path
        A Cantera mechanism file (YAML): a path, or the name of one that comes with Cantera.
    species : sequence of str
        Species to keep, by their names in the mechanism.
    phase : str, optional
        Phase to read; the first of the file by default.
    drop_others : bool, optional
        Leave out the reactions with a species outside the list instead of refusing them.

    Raises
    ------
    MechanismError
        If Cantera is missing or cannot read the file, a species is unknown, or a reaction
        that would be kept is outside the closed form; the message names each one.
    """
    try:
        import cantera
    except ImportError as error:
        raise MechanismError(INSTALL_HINT) from error
    path = _find(cantera, Path(file))
    content = path.read_bytes()
    try:
        solution = cantera.Solution(str(path), phase or "")
        reactions = solution.reactions()
    except cantera.CanteraError as error:
        msg = f"Cantera cannot read {path.name}: {_message(error)}"
        raise MechanismError(msg) from error
    if solution.thermo_model != "ideal-gas":
        msg = (
            f"phase {solution.name!r} of {path.name} is of the model {solution.thermo_model!r}, "
            "whose rates need not follow the concentrations; only 'ideal-gas' phases are read"
        )
        raise MechanismError(msg)
    kept, dropped = _select(reactions, _known(species, solution.species_names), drop_others)
    if not kept:
        msg = f"no reaction of {path.name} is left among {', '.join(species)}"
        raise MechanismError(msg)
    mechanism = Mechanism(
        tuple(_species(cantera, solution.species(name)) for name in species),
        tuple(_reaction(reaction) for reaction in kept),
    )
    text = content.decode("utf-8", errors="replace")
    others = sorted({m.strip() for m in _OTHER_FILE.findall(text)})
    return MechanismFile(
        mechanism,
        path.name,
        solution.name,
        hashlib.sha256(content).hexdigest(),
        f"Cantera {cantera.__version__}",
        tuple(dropped),
        tuple(others),
    )


def _find(cantera: Any, file: Path) -> Path:
    """Resolve the file as Cantera does, so that the bytes hashed are the bytes read."""
    if file.is_file():
        return file.resolve()
    if not file.is_absolute():
        for folder in cantera.get_data_directories():
            if (Path(folder) / file).is_file():
                return (Path(folder) / file).resolve()
    msg = f"no mechanism file {str(file)!r}, here or among those that come with Cantera"
    raise MechanismError(msg)


def _message(error: Exception) -> str:
    """Cantera's message without its frame."""
    lines = (line.strip() for line in str(error).splitlines())
    return " ".join(line for line in lines if line.strip("*"))


def _known(species: Sequence[str], available: Sequence[str]) -> set[str]:
    for name in species:
        if name not in available:
            msg = f"the phase has no species {name!r}; "
            raise MechanismError(msg + (did_you_mean(name, available) or ", ".join(available)))
    if len(set(species)) != len(species):
        msg = "a species is listed twice"
        raise MechanismError(msg)
    return set(species)


def _select(
    reactions: Sequence[Any], species: set[str], drop_others: bool
) -> tuple[list[Any], list[str]]:
    """Split the reactions into those among the species and the names of the others."""
    kept, outside, refused = [], [], []
    for reaction in reactions:
        names = {*reaction.reactants, *reaction.products, *_partner(reaction)}
        if missing := sorted(names - species):
            outside.append((reaction.equation, missing))
        elif problem := _outside_the_slice(reaction):
            refused.append(f"{reaction.equation} ({problem})")
        else:
            kept.append(reaction)
    if refused:
        msg = "rate laws that have no closed form here (ADR 0064): " + "; ".join(refused)
        raise MechanismError(msg)
    if outside and not drop_others:
        listed = "; ".join(f"{equation} ({', '.join(names)})" for equation, names in outside)
        msg = f"reactions with species outside the list (add them, or drop these): {listed}"
        raise MechanismError(msg)
    return kept, [equation for equation, _ in outside]


def _partner(reaction: Any) -> dict[str, float]:
    """Find the collision partner of a reaction that names one, with its efficiency.

    Cantera reads ``H + O2 + AR <=> HO2 + AR`` as a third-body reaction whose only partner is
    AR and takes it off both sides; it is an ordinary reaction of one more order.
    """
    body = reaction.third_body
    if body is None or body.name == ANY_PARTNER:
        return {}
    return {body.name: float(body.efficiencies.get(body.name, body.default_efficiency))}


def _outside_the_slice(reaction: Any) -> str:
    """Why a reaction is not of the slice, or an empty text."""
    kind = str(reaction.reaction_type)
    if kind not in ("Arrhenius", "three-body-Arrhenius"):
        return f"rate of type {kind}"
    body = reaction.third_body
    if body is not None:
        if body.name == ANY_PARTNER:
            return "third body M"
        if body.default_efficiency or set(body.efficiencies) - {body.name}:
            return "several collision partners"
    if reaction.orders:
        return "orders other than the stoichiometric coefficients"
    return ""


def _reaction(reaction: Any) -> Reaction:
    reactants = {str(k): float(v) for k, v in reaction.reactants.items()}
    products = {str(k): float(v) for k, v in reaction.products.items()}
    factor = float(reaction.rate.pre_exponential_factor)
    for name, efficiency in _partner(reaction).items():
        reactants[name] = reactants.get(name, 0.0) + 1.0
        products[name] = products.get(name, 0.0) + 1.0
        factor *= efficiency
    order = sum(reactants.values())
    return Reaction(
        str(reaction.equation),
        tuple(reactants.items()),
        tuple(products.items()),
        Arrhenius(
            factor / KMOL ** (order - 1),
            float(reaction.rate.temperature_exponent),
            float(reaction.rate.activation_energy) / KMOL,
        ),
        bool(reaction.reversible),
    )


def _species(cantera: Any, species: Any) -> Species:
    composition = tuple((str(e), float(n)) for e, n in species.composition.items())
    return Species(str(species.name), composition, _thermo(cantera, species.thermo))


def _thermo(cantera: Any, thermo: Any) -> NasaPolynomial | None:
    """Thermodynamic data as NASA polynomials, or ``None`` for the other models."""
    limits = (float(thermo.min_temp), float(thermo.max_temp))
    pressure = float(thermo.reference_pressure)
    values = [float(v) for v in thermo.coeffs]
    if isinstance(thermo, cantera.NasaPoly2):
        return NasaPolynomial(
            tuple(values[8:15]), tuple(values[1:8]), limits[0], values[0], limits[1], pressure
        )
    if isinstance(thermo, cantera.ConstantCp):
        temperature, enthalpy, entropy, capacity = values
        return NasaPolynomial.constant_heat_capacity(
            temperature, enthalpy / KMOL, entropy / KMOL, capacity / KMOL, limits, pressure
        )
    return None

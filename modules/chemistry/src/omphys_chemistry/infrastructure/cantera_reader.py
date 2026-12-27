r"""Read a mechanism file with Cantera, once and outside any run (ADR 0064).

Cantera (BSD-3-Clause, ADR 0050 class 1) is optional and imported inside the functions. Its
unit of amount is the kmol; everything leaves this module in SI, per mole. Arrhenius' law is taken
over exactly. A rate law that also depends on the pressure or on collision partners is taken at the
pressure and the bath composition given: a third body only multiplies Arrhenius' law, which
keeps its form; the others (falloff, chemically activated, P-log, Chebyshev) become tables of
:math:`\ln k`, with the values that Cantera gives. What is left is refused by name.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from omphys.domain.shared import did_you_mean
from omphys_chemistry.domain import (
    DEFAULT_ERROR,
    GAS_CONSTANT,
    Arrhenius,
    Conditions,
    Mechanism,
    MechanismError,
    MechanismFile,
    NasaPolynomial,
    Reaction,
    Species,
    Tabulated,
    tabulate,
)

INSTALL_HINT = 'reading a mechanism needs Cantera: pip install "omphys-chemistry[cantera]"'

KMOL = 1000.0
"""Moles in Cantera's unit of amount."""

ANY_PARTNER = "M"
"""Cantera's name for a third body that stands for the whole mixture."""

ARRHENIUS = ("Arrhenius", "three-body-Arrhenius")
MIXTURE_LAWS = ("falloff-", "chemically-activated-")
"""Starts of the types whose rate constant depends on the concentration of the bath."""
PRESSURE_LAWS = ("pressure-dependent-Arrhenius", "Chebyshev")
THREE_BODY = "three-body-"

_OTHER_FILE = re.compile(r"[\w./\\ -]+\.ya?ml(?=/)")


def read_mechanism(
    file: str | Path,
    species: Sequence[str],
    *,
    phase: str | None = None,
    drop_others: bool = False,
    conditions: Conditions | None = None,
    temperatures: tuple[float, float] | None = None,
    tolerance: float = DEFAULT_ERROR,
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
    conditions : Conditions, optional
        Pressure and bath composition for the rate laws that depend on them. A reaction whose
        collision partner is a species outside the list, but in the bath, takes it from there.
    temperatures : tuple of float, optional
        Lowest and highest temperature of the tables, K; needed if a rate law becomes one.
    tolerance : float, optional
        Largest relative interpolation error of the tables.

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
    bath = dict(conditions.bath) if conditions is not None else {}
    _known(tuple(bath), solution.species_names)
    laws = _Laws(solution, conditions, temperatures, tolerance)
    listed = _known(species, solution.species_names)
    kept, dropped, idle = _select(reactions, listed, laws, drop_others)
    if not kept:
        msg = f"no reaction of {path.name} is left among {', '.join(species)}"
        raise MechanismError(msg)
    mechanism = Mechanism(
        tuple(_species(cantera, solution.species(name)) for name in species),
        tuple(laws.reaction(number, reactions[number], listed) for number in kept),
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
        _used(conditions, mechanism, idle, laws),
        tuple(idle),
    )


def _used(
    conditions: Conditions | None, mechanism: Mechanism, idle: Sequence[str], laws: _Laws
) -> Conditions | None:
    """Conditions without what no reaction needed, or ``None``."""
    if conditions is None or not (idle or any(r.law for r in mechanism.reactions)):
        return None
    return conditions if laws.used_bath or idle else Conditions(conditions.pressure)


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
    reactions: Sequence[Any], species: set[str], laws: _Laws, drop_others: bool
) -> tuple[list[int], list[str], list[str]]:
    """Split the reactions into the places of those to keep and the names of the others.

    The others are those with a species outside the list, and those that do not go on because
    the bath has none of their collision partners.
    """
    kept, outside, idle, refused = [], [], [], []
    for number, reaction in enumerate(reactions):
        names = {*reaction.reactants, *reaction.products, *_partner(reaction)}
        if laws.partner_from_bath(reaction, species):
            names -= set(_partner(reaction))
        if missing := sorted(names - species):
            outside.append((reaction.equation, missing))
        elif problem := laws.refusal(reaction, species):
            refused.append(f"{reaction.equation} ({problem})")
        elif laws.idle(reaction, species):
            idle.append(reaction.equation)
        else:
            kept.append(number)
    if refused:
        msg = "rate laws that cannot be taken over (ADR 0064): " + "; ".join(refused)
        raise MechanismError(msg)
    if outside and not drop_others:
        listed = "; ".join(f"{equation} ({', '.join(names)})" for equation, names in outside)
        msg = f"reactions with species outside the list (add them, or drop these): {listed}"
        raise MechanismError(msg)
    return kept, [equation for equation, _ in outside], idle


def _partner(reaction: Any) -> dict[str, float]:
    """Find the collision partner of a reaction that names one, with its efficiency.

    Cantera reads ``H + O2 + AR <=> HO2 + AR`` as a third-body reaction whose only partner is
    AR and takes it off both sides; it is an ordinary reaction of one more order. The partner of
    ``A (+AR) <=> B (+AR)`` is not one: its concentration is inside the rate constant.
    """
    body = reaction.third_body
    if body is None or body.name == ANY_PARTNER or not body.mass_action:
        return {}
    return {body.name: float(body.efficiencies.get(body.name, body.default_efficiency))}


class _Laws:
    """The rate laws of a solution, at the conditions given."""

    def __init__(
        self,
        solution: Any,
        conditions: Conditions | None,
        temperatures: tuple[float, float] | None,
        tolerance: float,
    ) -> None:
        self._solution = solution
        self._conditions, self._temperatures, self._tolerance = conditions, temperatures, tolerance
        self._bath = dict(conditions.bath) if conditions is not None else {}
        self._known: dict[float, Any] = {}
        self.used_bath = False

    def partner_from_bath(self, reaction: Any, species: set[str]) -> bool:
        """Whether the partner that a reaction names is in the bath and not among the species."""
        names = set(_partner(reaction))
        return bool(names) and not names & species and names <= set(self._bath)

    def _collisions(self, reaction: Any, species: set[str]) -> float | None:
        """Mole fractions times efficiencies, if the bath is the partner of a reaction."""
        body = reaction.third_body
        if body is None or (_partner(reaction) and not self.partner_from_bath(reaction, species)):
            return None
        return float(
            sum(
                x * float(body.efficiencies.get(name, body.default_efficiency))
                for name, x in self._bath.items()
            )
        )

    def idle(self, reaction: Any, species: set[str]) -> bool:
        """Whether a reaction does not go on because the bath has no partner for it."""
        activated = str(reaction.reaction_type).startswith(MIXTURE_LAWS[1])
        return not activated and self._collisions(reaction, species) == 0

    def refusal(self, reaction: Any, species: set[str]) -> str:
        """Why a reaction cannot be taken over, or an empty text."""
        kind = str(reaction.reaction_type)
        plain = kind.removeprefix(THREE_BODY)
        mixture = kind.startswith(MIXTURE_LAWS)
        if kind not in ARRHENIUS and plain not in PRESSURE_LAWS and not mixture:
            return f"rate of type {kind}"
        if reaction.orders:
            return "orders other than the stoichiometric coefficients"
        body = reaction.third_body
        named = body is not None and body.name != ANY_PARTNER and body.mass_action
        if named and (body.default_efficiency or set(body.efficiencies) - {body.name}):
            return "several collision partners"
        name = "third body M" if kind in ARRHENIUS else f"rate of type {kind}"
        needs_bath = self._collisions(reaction, species) is not None
        missing = []
        if self._conditions is None and (needs_bath or kind not in ARRHENIUS):
            missing.append("the pressure")
        if needs_bath and not self._bath:
            missing.append("the bath composition")
        if kind not in ARRHENIUS and self._temperatures is None:
            missing.append("the temperature range of its table")
        if missing:
            return f"{name}: give {', '.join(missing)}"
        return self._outside(reaction) if plain == "Chebyshev" else ""

    def _outside(self, reaction: Any) -> str:
        """Why the conditions are outside a Chebyshev polynomial, or an empty text."""
        assert self._conditions is not None
        assert self._temperatures is not None
        slack = 1e-9
        for what, unit, asked, given in (
            ("pressure", "Pa", (self._conditions.pressure,) * 2, reaction.rate.pressure_range),
            ("temperature", "K", self._temperatures, reaction.rate.temperature_range),
        ):
            if asked[0] < given[0] * (1 - slack) or asked[1] > given[1] * (1 + slack):
                return (
                    f"its Chebyshev polynomial has no {what} outside {given[0]:g} {unit} to "
                    f"{given[1]:g} {unit}"
                )
        return ""

    def reaction(self, number: int, reaction: Any, species: set[str]) -> Reaction:
        """Take over one reaction of the solution, by its place there."""
        reactants = {str(k): float(v) for k, v in reaction.reactants.items()}
        products = {str(k): float(v) for k, v in reaction.products.items()}
        efficiency, collisions = 1.0, self._collisions(reaction, species)
        if collisions is None:
            for name, value in _partner(reaction).items():
                reactants[name] = reactants.get(name, 0.0) + 1.0
                products[name] = products.get(name, 0.0) + 1.0
                efficiency = value
        else:
            self.used_bath = True
        scale = efficiency / KMOL ** (sum(reactants.values()) - 1)
        kind = str(reaction.reaction_type)
        in_bath = collisions is not None and reaction.third_body.mass_action
        if in_bath:
            scale *= self._amount(collisions)
        rate: Arrhenius | Tabulated
        if kind in ARRHENIUS:
            law = kind if in_bath else ""
            rate = Arrhenius(
                float(reaction.rate.pre_exponential_factor) * scale,
                float(reaction.rate.temperature_exponent) - in_bath,
                float(reaction.rate.activation_energy) / KMOL,
            )
        else:
            law = kind + self._held(reaction)
            rate = self._table(number, reaction, scale, over_temperature=in_bath)
        return Reaction(
            str(reaction.equation),
            tuple(reactants.items()),
            tuple(products.items()),
            rate,
            bool(reaction.reversible),
            law,
        )

    def _amount(self, collisions: float | None) -> float:
        """Concentration of the partners in an ideal gas times the temperature, kmol·K/m³."""
        assert self._conditions is not None
        assert collisions is not None
        return collisions * self._conditions.pressure / (GAS_CONSTANT * KMOL)

    def _held(self, reaction: Any) -> str:
        """Say that a P-log rate is held at its first or last pressure, or nothing."""
        if not str(reaction.reaction_type).endswith("pressure-dependent-Arrhenius"):
            return ""
        assert self._conditions is not None
        given = [float(pressure) for pressure, _ in reaction.rate.rates]
        end = min(max(self._conditions.pressure, given[0]), given[-1])
        if math.isclose(end, self._conditions.pressure, rel_tol=1e-9):
            return ""
        return f", at its end pressure of {end:.6g} Pa"

    def _table(
        self, number: int, reaction: Any, scale: float, *, over_temperature: bool
    ) -> Tabulated:
        """Tabulate the rate constant that Cantera gives, times ``scale`` and, if asked, 1/T."""
        assert self._temperatures is not None

        def constant(temperature: float) -> float:
            value = float(self._constants(temperature)[number]) * scale
            return value / temperature if over_temperature else value

        try:
            return tabulate(constant, *self._temperatures, self._tolerance)
        except MechanismError as error:
            msg = f"reaction {reaction.equation!r}: {error}"
            raise MechanismError(msg) from error

    def _constants(self, temperature: float) -> Any:
        """Forward rate constants of every reaction at the conditions, in kmol, m³ and s."""
        if temperature not in self._known:
            assert self._conditions is not None
            mixture = self._bath or {self._solution.species_names[0]: 1.0}
            self._solution.TPX = temperature, self._conditions.pressure, mixture
            self._known[temperature] = self._solution.forward_rate_constants.copy()
        return self._known[temperature]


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

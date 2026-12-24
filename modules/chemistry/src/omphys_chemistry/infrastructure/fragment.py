"""The model fragment: the sources of a mechanism as YAML to paste into a model (ADR 0064)."""

from __future__ import annotations

import math
import textwrap
from collections.abc import Iterable

from omphys.domain.expressions import Expression
from omphys_chemistry.domain import (
    Reaction,
    Variables,
    heat_source,
    production_rates,
)
from omphys_chemistry.infrastructure.cantera_reader import MechanismFile

WIDTH = 99
HEAT_LABEL = "heat"


def _wrapped(text: str, indent: str = "") -> list[str]:
    return textwrap.wrap(
        text,
        WIDTH,
        initial_indent="# ",
        subsequent_indent=f"# {indent}",
        break_long_words=False,
        break_on_hyphens=False,
    )


def _described(number: int, reaction: Reaction) -> list[str]:
    rate = reaction.rate
    text = (
        f"R{number}: {reaction.equation}   A = {rate.factor:.6g}, b = {rate.exponent:.6g}, "
        f"E = {rate.activation_energy:.6g} J/mol"
    )
    return _wrapped(text, indent="      ")


def _header(source: MechanismFile, command: str, *, heat: bool) -> list[str]:
    mechanism = source.mechanism
    lines = [
        *_wrapped(
            f"Reactions of {source.name}, phase {source.phase}, as sources of a model "
            "(Omphys ADR 0064)."
        ),
        *_wrapped(f"Written by: {command}", indent="  "),
        *_wrapped(f"SHA-256 of {source.name}: {source.sha256}"),
        *_wrapped(f"Read with {source.reader}; a run of the model does not need it."),
    ]
    if source.other_files:
        lines += _wrapped(
            "The mechanism takes data from other files, which the hash does not cover: "
            f"{', '.join(source.other_files)}."
        )
    lines += [
        "#",
        *_wrapped(
            "Reactions (k = A T^b exp(-E/RT), T in K; A in SI with mol, m^3 and s). In each "
            "expression below, one line is one reaction, in this order; a species has only the "
            "lines of the reactions that change it."
        ),
    ]
    for number, reaction in enumerate(mechanism.reactions, start=1):
        lines += _described(number, reaction)
    if source.dropped:
        lines += [
            "#",
            *_wrapped("DROPPED, because they have species outside the list:"),
        ]
        for equation in source.dropped:
            lines += _wrapped(f"  {equation}", indent="    ")
    lines += ["#", *_notes(source, heat=heat)]
    return lines


def _notes(source: MechanismFile, *, heat: bool) -> list[str]:
    mechanism, lines = source.mechanism, []
    used = [r for r in mechanism.reactions if heat or r.reversible]
    names = {name for r in used for name in r.net}
    data = [s.thermo for s in mechanism.species if s.name in names and s.thermo is not None]
    if data:
        low, high = max(t.minimum for t in data), min(t.maximum for t in data)
        known = low > 0 or math.isfinite(high)
        lines += _wrapped(
            f"The thermodynamic data hold from {low:g} K to {high:g} K; outside, the "
            "polynomials extrapolate without a warning."
            if known
            else "The mechanism gives no temperature range for its thermodynamic data."
        )
    if data and any(r.reversible for r in mechanism.reactions):
        lines += _wrapped(
            "Reverse rates come from the equilibrium constant of ideal gases at the standard "
            f"pressure of {data[0].pressure:g} Pa."
        )
    if heat:
        lines += _wrapped(
            "The heat of reaction goes into the density and heat capacity of the material: "
            "right for species diluted in a carrier or a solid, not for a gas whose "
            "composition changes much."
        )
    changed = {name for r in mechanism.reactions for name in r.net}
    unchanged = [s.name for s in mechanism.species if s.name not in changed]
    if unchanged:
        lines += _wrapped(
            f"No reaction changes {', '.join(unchanged)}: no source is written for it, but "
            "its field must exist if an expression reads it."
        )
    lines += _wrapped(
        "To complete in the model: diffusivities, boundary conditions, initial values and, if "
        "not every region reacts, the regions of each source."
    )
    return lines


def _source(kind: str, parameter: str, expression: Expression) -> list[str]:
    return [
        "    sources:",
        f"      - type: {kind}",
        f"        {parameter}:",
        "          expression: >-",
        *(f"            {line}" for line in expression.text.splitlines()),
    ]


def model_fragment(
    source: MechanismFile, variables: Variables, *, heat: bool = False, command: str = ""
) -> str:
    """Text of the fragment: the ``physics`` block with the sources of the reactions.

    Parameters
    ----------
    source : MechanismFile
        The mechanism and its origin.
    variables : Variables
        Fields of the concentrations and the temperature. Each species' physics is labelled
        with the name of its field.
    heat : bool, optional
        Write the heat of reaction too, in a physics labelled ``heat``.
    command : str, optional
        Command that writes the fragment again, for its header.

    Returns
    -------
    str
        YAML with line feeds only; the same input gives the same text.
    """
    fields = dict(variables.concentrations)
    lines: list[str] = [*_header(source, command, heat=heat), "physics:"]
    for species, rate in production_rates(source.mechanism, variables).items():
        lines += [f"  {fields[species]}:  # {species}"]
        lines += ["    type: species_transport", f"    field: {fields[species]}"]
        lines += _source("species_source", "production_rate", rate)
    if heat:
        lines += [f"  {HEAT_LABEL}:", "    type: heat_transfer"]
        released = heat_source(source.mechanism, variables)
        lines += _source("heat_source", "power_density", released)
    return _joined(lines)


def _joined(lines: Iterable[str]) -> str:
    return "\n".join(line.rstrip() for line in lines) + "\n"

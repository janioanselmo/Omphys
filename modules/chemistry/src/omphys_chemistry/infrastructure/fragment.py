"""What the command writes from a mechanism, as commented YAML (ADR 0064).

:func:`model_fragment` gives the sources to paste into a model; :func:`reaction_file` the file of
data that the coupling ``reactions`` reads.
"""

from __future__ import annotations

import textwrap
from collections.abc import Iterable

import yaml

from omphys.domain.expressions import Expression
from omphys_chemistry.domain import (
    MechanismFile,
    Reaction,
    Tabulated,
    Variables,
    cautions,
    heat_source,
    production_rates,
    reaction_data,
)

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
    if isinstance(rate, Tabulated):
        low, high = rate.temperatures[0], rate.temperatures[-1]
        constant = (
            f"table of {len(rate.temperatures)} points, {low:g} K to {high:g} K, "
            f"error {rate.error:.2g}"
        )
    else:
        constant = (
            f"A = {rate.factor:.6g}, b = {rate.exponent:.6g}, "
            f"E = {rate.activation_energy:.6g} J/mol"
        )
    law = f" ({reaction.law})" if reaction.law else ""
    text = f"R{number}: {reaction.equation}   {constant}{law}"
    return _wrapped(text, indent="      ")


def _origin(source: MechanismFile, command: str, purpose: str) -> list[str]:
    lines = [
        *_wrapped(
            f"Reactions of {source.name}, phase {source.phase}, {purpose} (Omphys ADR 0064)."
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
    return lines


def _header(source: MechanismFile, command: str, *, heat: bool) -> list[str]:
    mechanism = source.mechanism
    lines = [
        *_origin(source, command, "as sources of a model"),
        "#",
        *_wrapped(
            "Reactions (k = A T^b exp(-E/RT), T in K; A in SI with mol, m^3 and s). In each "
            "expression below, one line is one reaction, in this order; a species has only the "
            "lines of the reactions that change it."
        ),
    ]
    for number, reaction in enumerate(mechanism.reactions, start=1):
        lines += _described(number, reaction)
    for why, equations in (
        ("they have species outside the list", source.dropped),
        ("the bath has none of their collision partners", source.idle),
    ):
        if equations:
            lines += ["#", *_wrapped(f"DROPPED, because {why}:")]
        for equation in equations:
            lines += _wrapped(f"  {equation}", indent="    ")
    lines += ["#", *_notes(source, heat=heat)]
    return lines


def _notes(source: MechanismFile, *, heat: bool) -> list[str]:
    mechanism = source.mechanism
    lines = [line for text in cautions(source, heat=heat) for line in _wrapped(text)]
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


def reaction_file(source: MechanismFile, *, command: str = "") -> str:
    """Text of the reaction file, which the coupling ``reactions`` reads.

    Parameters
    ----------
    source : MechanismFile
        The mechanism and its origin.
    command : str, optional
        Command that writes the file again, for its header.

    Returns
    -------
    str
        YAML with line feeds only; the same input gives the same text.
    """
    names = [s.name for s in source.reacting]
    heat = all(s.thermo is not None for s in source.reacting)
    lines = [
        *_origin(source, command, "for the coupling 'reactions'"),
        "#",
        *_wrapped(
            "Rate constants are k = A T^b exp(-E/RT), T in K. 'low' and 'high' are the NASA "
            "polynomials of 7 coefficients below and above 'middle', for T in K."
        ),
        *(
            _wrapped(
                "Between two points of a table ln(k) is linear in 1/T. A rate constant with a "
                "'law' holds at the 'conditions' and has the collision partners of the bath in it."
            )
            if source.conditions is not None
            else ()
        ),
        *(line for text in cautions(source, heat=heat) for line in _wrapped(text)),
    ]
    if unused := [s.name for s in source.mechanism.species if s.name not in names]:
        lines += _wrapped(f"No reaction names {', '.join(unused)}: not in this file.")
    text = yaml.safe_dump(
        reaction_data(source), sort_keys=False, default_flow_style=None, width=WIDTH
    )
    return _joined([*lines, *text.splitlines()])


def _joined(lines: Iterable[str]) -> str:
    return "\n".join(line.rstrip() for line in lines) + "\n"

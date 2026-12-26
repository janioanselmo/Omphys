"""``python -m omphys_chemistry``: a reaction file, or a model fragment, from a mechanism."""

from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Annotated

import typer

from omphys.domain.shared import DomainError, Quantity
from omphys_chemistry.domain import MechanismError, Variables, field_name
from omphys_chemistry.infrastructure.cantera_reader import read_mechanism
from omphys_chemistry.infrastructure.fragment import HEAT_LABEL, model_fragment, reaction_file

app = typer.Typer(add_completion=False)


def _named(species: list[str]) -> list[tuple[str, str]]:
    """Split ``NAME`` or ``NAME=FIELD``."""
    pairs = []
    for text in species:
        name, _, field = text.partition("=")
        pairs.append((name, field or field_name(name)))
    return pairs


def _temperature(text: str) -> str | float:
    """Name of a field, or a constant in kelvin."""
    if re.fullmatch(r"[A-Za-z]\w*", text):
        return text
    return Quantity.parse(text).to("K")


def _write(path: Path, text: str, *, overwrite: bool) -> None:
    content = text.encode("utf-8")
    if path.exists() and path.read_bytes() != content and not overwrite:
        msg = f"{path} exists with other content; choose another name or replace it (--force)"
        raise MechanismError(msg)
    path.write_bytes(content)


def _command(
    mechanism: str,
    species: list[str],
    *,
    phase: str,
    temperature: str,
    heat: bool,
    drop_others: bool,
    reactions: bool,
) -> str:
    """Return the command that writes the same text, without the folders of this machine."""
    parts = ["python", "-m", "omphys_chemistry", Path(mechanism).name, "--phase", phase]
    for text in species:
        parts += ["--species", text]
    if reactions:
        parts.append("--reactions")
    if temperature != "temperature":
        parts += ["--temperature", temperature]
    if heat:
        parts.append("--heat")
    if drop_others:
        parts.append("--drop-others")
    return shlex.join(parts)


@app.command()
def fragment_command(
    mechanism: Annotated[
        str,
        typer.Argument(help="Cantera mechanism file (YAML), or one that comes with Cantera."),
    ],
    species: Annotated[
        list[str],
        typer.Option(
            "--species",
            "-s",
            help="Species to keep; repeat for more. NAME=FIELD also names the field of its "
            "concentration (default: c_ and the name in lower case).",
        ),
    ],
    phase: Annotated[
        str | None, typer.Option("--phase", "-p", help="Phase of the file (default: the first).")
    ] = None,
    temperature: Annotated[
        str,
        typer.Option(
            "--temperature", "-t", help="Field with the temperature, or a constant: '350 K'."
        ),
    ] = "temperature",
    heat: Annotated[bool, typer.Option("--heat", help="Write the heat of reaction too.")] = False,
    drop_others: Annotated[
        bool,
        typer.Option(
            "--drop-others",
            help="Leave out the reactions with a species outside the list, and say which.",
        ),
    ] = False,
    reactions: Annotated[
        bool,
        typer.Option(
            "--reactions",
            help="Write the file that the coupling 'reactions' reads, instead of a fragment. "
            "The model then says the fields, the temperature and whether there is heat.",
        ),
    ] = False,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="File to write (default: standard output)."),
    ] = None,
    force: Annotated[
        bool, typer.Option("--force", help="Replace a file that has other content.")
    ] = False,
) -> None:
    r"""Write the reactions of a mechanism for an Omphys model (ADR 0064).

    With --reactions, the file of data that the coupling 'reactions' reads. Without it, a
    fragment to review and paste into a model file: the irreversible and reversible Arrhenius
    reactions as the production rate of each species and, if asked, the heat released. Needs
    Cantera: pip install "omphys-chemistry\[cantera]"; running the model does not.
    """
    try:
        pairs = _named(species)
        if reactions and (heat or temperature != "temperature" or any("=" in s for s in species)):
            msg = (
                "--reactions writes only the reactions: give the fields, the temperature and "
                "the heat in the model, not with NAME=FIELD, --temperature or --heat"
            )
            raise MechanismError(msg)
        variables = Variables(tuple(pairs), _temperature(temperature))
        if heat and HEAT_LABEL in dict(pairs).values():
            msg = f"{HEAT_LABEL!r} is the label of the heat physics; name that field otherwise"
            raise MechanismError(msg)
        found = read_mechanism(
            mechanism, [name for name, _ in pairs], phase=phase, drop_others=drop_others
        )
        command = _command(
            mechanism,
            species,
            phase=found.phase,
            temperature=temperature,
            heat=heat,
            drop_others=drop_others,
            reactions=reactions,
        )
        text = (
            reaction_file(found, command=command)
            if reactions
            else model_fragment(found, variables, heat=heat, command=command)
        )
        if output is not None:
            _write(output, text, overwrite=force)
    except (DomainError, OSError) as error:
        typer.echo(f"ERR {error}", err=True)
        raise typer.Exit(code=1) from error
    if output is None:
        typer.echo(text, nl=False)
    else:
        typer.echo(f"ok  {output}: {len(found.mechanism.reactions)} reactions", err=True)
    for equation in found.dropped:
        typer.echo(f"    dropped: {equation}", err=True)


def main() -> None:
    """Run the command."""
    app(prog_name="python -m omphys_chemistry")

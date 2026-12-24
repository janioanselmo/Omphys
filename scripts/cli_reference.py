"""Generate ``docs/reference/cli.md`` from the ``omphys`` command line itself.

The page is built by walking the Typer application (through the Click command Typer builds
from it): every command and group, its usage line, its help text and, for every argument and
option, the type, the default and the help that ``omphys <command> --help`` prints. Nothing is
written by hand, so the page cannot drift from the code; a unit test
(``core/tests/unit/test_cli_reference.py``) fails when the committed page is stale.

Usage (from the repository root)::

    uv run python scripts/cli_reference.py          # rewrite docs/reference/cli.md
    uv run python scripts/cli_reference.py --check  # exit 1 if the page is stale
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs" / "reference" / "cli.md"
COMMAND = "uv run python scripts/cli_reference.py"

# A wide, fixed terminal so that the usage lines never depend on the console running this.
_WIDTH = 1000
_CODE_SPAN = re.compile(r"(`+)(.+?)\1", re.DOTALL)
_SPECIAL = re.compile(r"([\\*_<>\[\]|#])")


def _escape(text: str) -> str:
    """Escape Markdown (MyST) syntax in plain help text, leaving code spans alone."""
    parts: list[str] = []
    last = 0
    for match in _CODE_SPAN.finditer(text):
        parts.append(_SPECIAL.sub(r"\\\1", text[last : match.start()]))
        parts.append(match.group(0))
        last = match.end()
    parts.append(_SPECIAL.sub(r"\\\1", text[last:]))
    return "".join(parts)


def _plain(text: str) -> str:
    r"""Help text as the terminal shows it: ``\[`` is how Rich markup writes a plain ``[``."""
    return text.replace("\\[", "[")


def _paragraphs(text: str) -> str:
    """Join the hard-wrapped lines of each paragraph of a docstring into one line."""
    blocks = re.split(r"\n\s*\n", _plain(text).strip())
    return "\n\n".join(" ".join(line.strip() for line in block.splitlines()) for block in blocks)


def _cell(text: str) -> str:
    """Help text for one table cell: one line, Markdown escaped."""
    return _escape(" ".join(_plain(text).split()))


def _default(param: Any) -> str:
    """Default of a parameter for the table: ``required``, ``none`` or the value."""
    if param.required:
        return "required"
    default = param.default
    if default is None:
        return "none"
    if isinstance(default, bool) and getattr(param, "is_flag", False):
        return "off" if not default else "on"
    if default in ((), []):
        return "none"
    return f"`{default!r}`" if isinstance(default, str) else f"`{default}`"


def _walk(command: Any, context: Any) -> Iterator[tuple[Any, Any]]:
    """Yield every command below ``command`` (depth first, in declaration order)."""
    for name in command.list_commands(context):
        sub = command.get_command(context, name)
        if sub is None or sub.hidden:
            continue
        sub_context = sub.make_context(
            name, [], parent=context, resilient_parsing=True, terminal_width=_WIDTH
        )
        yield sub, sub_context
        if hasattr(sub, "list_commands"):
            yield from _walk(sub, sub_context)


def _section(command: Any, context: Any, level: int) -> list[str]:
    """Markdown of one command: heading, usage, help and parameter table."""
    path = context.command_path
    lines = [f"{'#' * level} `{path}`", ""]
    usage = command.get_usage(context).removeprefix("Usage:").strip()
    lines += ["```text", usage, "```", ""]
    if command.help:
        lines += [_escape(_paragraphs(command.help)), ""]
    rows: list[str] = []
    for param in command.params:
        if param.hidden:
            continue
        record = param.get_help_record(context)
        if record is None:
            continue
        name, help_text = record
        kind = param.display_type(context)
        name = name.removesuffix(f" {kind}")
        rows.append(f"| `{name}` | `{kind}` | {_default(param)} | {_cell(help_text)} |")
    if hasattr(command, "list_commands"):
        for name in command.list_commands(context):
            sub = command.get_command(context, name)
            if sub is not None and not sub.hidden:
                summary = sub.get_short_help_str(limit=_WIDTH)
                rows.append(f"| `{name}` | command | | {_cell(summary)} |")
    rows.append("| `--help` | | | Show the help of this command and exit. |")
    header = ["| Parameter | Type | Default | Help |", "| --- | --- | --- | --- |"]
    lines += [*header, *rows, ""]
    return lines


def render() -> str:
    """Return the Markdown of ``docs/reference/cli.md`` for the installed ``omphys`` CLI."""
    import typer.main

    from omphys.interfaces.cli.main import app

    root = typer.main.get_command(app)
    context = root.make_context(
        "omphys", ["--help"], resilient_parsing=True, terminal_width=_WIDTH
    )
    lines = [
        "# Command line",
        "",
        "<!-- Generated by scripts/cli_reference.py from the omphys CLI; do not edit by hand.",
        f"     Regenerate with: {COMMAND} -->",
        "",
        "Every command of `omphys`, with its arguments and options, as `omphys <command> --help`",
        "prints them. In the usage lines, `{name}` is a positional argument; `[OPTIONS]` are the",
        "options of the table below it. An option whose type is a list can be repeated.",
        "",
        *_section(root, context, 2),
    ]
    for command, sub_context in _walk(root, context):
        level = 2 + sub_context.command_path.count(" ")
        lines += _section(command, sub_context, min(level, 4))
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the page, or with ``--check`` report whether it is up to date."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--check", action="store_true", help="exit 1 if the page is stale")
    args = parser.parse_args(argv)
    text = render()
    current = PAGE.read_text(encoding="utf-8") if PAGE.exists() else ""
    if args.check:
        if current != text:
            print(f"{PAGE.relative_to(ROOT)} is stale; regenerate with: {COMMAND}")
            return 1
        print(f"{PAGE.relative_to(ROOT)} is up to date")
        return 0
    if current != text:
        PAGE.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {PAGE.relative_to(ROOT)}")
    else:
        print(f"{PAGE.relative_to(ROOT)} already up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())

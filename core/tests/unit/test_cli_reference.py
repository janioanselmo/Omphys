"""The command line reference (docs/reference/cli.md) matches the ``omphys`` CLI."""

import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parents[3] / "scripts" / "cli_reference.py"
_SPEC = importlib.util.spec_from_file_location("omphys_cli_reference_tool", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
cli_reference = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = cli_reference
_SPEC.loader.exec_module(cli_reference)


def test_cli_reference_is_up_to_date() -> None:
    expected = cli_reference.render()
    current = cli_reference.PAGE.read_text(encoding="utf-8")
    assert current == expected, (
        f"docs/reference/cli.md is stale; regenerate with: {cli_reference.COMMAND}"
    )


def test_cli_reference_lists_every_command() -> None:
    text = cli_reference.render()
    for command in (
        "modules",
        "validate",
        "run",
        "verify",
        "report",
        "bench",
        "cad",
        "schema",
        "engine-file write",
    ):
        assert f"`omphys {command}`" in text


def test_help_text_is_escaped_outside_code_spans() -> None:
    assert cli_reference._escape("a <b> `c_d` e_f") == r"a \<b\> `c_d` e\_f"

"""Tests of the session tooling (queue gate)."""

import importlib.util
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parent.parent / "session.py"
_SPEC = importlib.util.spec_from_file_location("omphys_session_tool", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
session = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = session
_SPEC.loader.exec_module(session)


def test_selftest_finds_every_bait_and_accepts_valid_cases() -> None:
    assert session.selftest() == []


def test_repository_queue_passes_the_gate() -> None:
    _, findings = session.gate()
    assert [str(f) for f in findings] == []


def test_blank_line_inside_a_table_is_found() -> None:
    text = session.VALID.replace("| `B_TWO`", "\n| `B_TWO`", 1)
    _, findings = session.check_queue(text)
    assert any("solta" in f.message for f in findings)


def test_pipe_inside_code_does_not_split_a_cell() -> None:
    assert session.split_row("| `a|b` | c |") == ["`a|b`", "c"]


def test_order_items_are_read_in_sequence() -> None:
    date, items = session.order_items(session.VALID_ORDER)
    assert date == "08/12/2026"
    assert len(items) == 2
    assert items[0].startswith("`A_ONE`")

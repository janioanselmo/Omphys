"""Edits of a model whose entries are repeated with ``<<: *name``, and of blocks left empty."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from omphys_gui.model import document as document_module
from omphys_gui.model.document import DocumentError, KeyPath, ModelDocument

SHAPES: KeyPath = ("geometry", "source", "shapes")
MERGED = """\
a: &one  # the first
  # its height
  height: 4 mm  # to cut
  # its place
  move: 1 mm
b:
  <<: *one  # the same
  # turned
  mirror: x  # in x
  # wider
  height: 5 mm
c: {<<: *one, mirror: y}  # in a line
d: &flow {p: 1, q: 2}
e: {<<: *flow, r: 3}
"""


def _lines_gone(before: str, after: str) -> list[str]:
    kept = after.splitlines()
    return [line for line in before.splitlines() if line not in kept]


@pytest.mark.parametrize("edit", ["remove", "cut"])
def test_a_field_that_another_shape_repeats_can_go(examples: Path, edit: str) -> None:
    text = (examples / "bio" / "electroporation_tumor" / "model.yaml").read_text(encoding="utf-8")
    document = ModelDocument(text)
    getattr(document, edit)((*SHAPES, "right", "height"))
    [gone] = _lines_gone(text, document.text)
    assert gone.strip().startswith("height: 4 mm")
    assert document.value((*SHAPES, "right", "height")) is None
    assert document.value((*SHAPES, "left", "height")) is None  # it had it from there


def test_a_field_that_another_shape_repeats_can_be_renamed(examples: Path) -> None:
    text = (examples / "bio" / "electroporation_tumor" / "model.yaml").read_text(encoding="utf-8")
    document = ModelDocument(text)
    document.rename((*SHAPES, "right", "move"), "shift")
    assert document.text == text.replace(
        "        move: [0 mm, 3.5 mm", "        shift: [0 mm, 3.5 mm"
    )
    assert document.value((*SHAPES, "left", "shift")) == ["0 mm", "3.5 mm", "0 mm"]


def test_a_changed_field_is_seen_where_it_is_repeated() -> None:
    document = ModelDocument(MERGED)
    document.set_value(("a", "move"), "9 mm")
    assert document.text == MERGED.replace("move: 1 mm", "move: 9 mm")
    assert document.value(("c", "move")) == "9 mm"


def test_a_field_with_its_own_value_gets_that_of_the_other_back() -> None:
    document = ModelDocument(MERGED)
    document.remove(("b", "height"))
    assert document.text == MERGED.replace("  height: 5 mm\n", "")
    assert document.value(("b", "height")) == "4 mm"


def test_the_own_fields_of_a_map_that_repeats_another() -> None:
    document = ModelDocument(MERGED)
    document.rename(("b", "mirror"), "a: b")
    assert document.text == MERGED.replace("  mirror: x", "  'a: b': x")
    document = ModelDocument(MERGED)
    document.remove(("b", "mirror"))
    assert document.text == MERGED.replace("  mirror: x  # in x\n", "")
    document.remove(("b", "height"))
    assert document.text.count("<<: *one") == 2


def test_flow_maps_that_are_repeated() -> None:
    document = ModelDocument(MERGED)
    document.remove(("d", "q"))
    assert "d: &flow {p: 1}\ne: {<<: *flow, r: 3}\n" in document.text
    assert "q" not in document.value(("e",))
    document.remove(("e", "r"))
    assert document.text.endswith("e: {<<: *flow}\n")


@pytest.mark.parametrize("edit", ["remove", "cut", "rename"])
def test_a_field_written_in_another_entry_is_changed_there(edit: str) -> None:
    document = ModelDocument(MERGED)
    with pytest.raises(DocumentError, match=r"b\.move comes from a: change it there"):
        getattr(document, edit)(("b", "move"), *(["shift"] if edit == "rename" else []))
    assert document.text == MERGED
    assert document.value(("b", "move")) == "1 mm"


@pytest.mark.parametrize("edit", ["remove", "cut"])
@pytest.mark.parametrize(
    ("text", "path", "left"),
    [
        (
            "a:  # of a\n  # above\n  x: 1  # own\n\n# next\nc: 1\n",
            ("a", "x"),
            "a: {}  # of a\n  # above\n\n# next\nc: 1\n",
        ),
        ("a:\n  # above\n  - 1\n# next\nc: 1\n", ("a", 0), "a: []\n  # above\n# next\nc: 1\n"),
        ("c: 1\na:\n  # above\n  x: 1\n# end\n", ("a", "x"), "c: 1\na: {}\n  # above\n# end\n"),
        ("b:\n  - x: 1  # own\n  - 2\n", ("b", 0, "x"), "b:\n  - {}\n  - 2\n"),
        ("# head\nx: 1\n# end\n", ("x",), "# head\n{}\n# end\n"),
    ],
)
def test_a_block_left_empty_keeps_the_comments(
    text: str, path: KeyPath, left: str, edit: str
) -> None:
    document = ModelDocument(text)
    getattr(document, edit)(path)
    assert document.text == left
    assert document.syntax_problem is None
    yaml.safe_load(document.text)


def test_what_comes_into_an_emptied_block_goes_above_the_lines_after_it() -> None:
    document = ModelDocument("a:  # of a\n  # above\n  x: 1\n\n# next\nc: 1\n")
    document.remove(("a", "x"))
    document.set_value(("a", "y"), 2)
    assert document.value(("a",)) == {"y": 2}
    before, after = document.text.split("\n\n# next\n")
    assert "  y: 2" in before and "# of a" in before and "# above" in before
    assert after == "c: 1\n"


@pytest.mark.parametrize("edit", ["remove", "cut"])
def test_the_first_entry_of_an_item_of_a_list(edit: str) -> None:
    """It shares its line with the dash: the item must not join the one before."""
    text = "b:\n  - a: 1\n  - x: 1  # own\n    y: 2  # two\n  - x: 1\n    # of y\n    y: 3\n"
    document = ModelDocument(text)
    getattr(document, edit)(("b", 1, "x"))
    getattr(document, edit)(("b", 2, "x"))
    assert document.value(("b",)) == [{"a": 1}, {"y": 2}, {"y": 3}]
    assert document.text == "b:\n  - a: 1\n  - y: 2  # two\n  -\n    # of y\n    y: 3\n"


def test_removing_an_entry_keeps_the_comment_of_the_next() -> None:
    document = ModelDocument("a:\n  x: 1  # own\n  # of y\n  y: 2\n  # of z\n  z: 3\n")
    document.remove(("a", "y"))
    assert document.text == "a:\n  x: 1  # own\n  # of y\n  # of z\n  z: 3\n"
    document.remove(("a", "x"))
    assert document.text == "a:\n  # of y\n  # of z\n  z: 3\n"


def test_an_edit_that_would_leave_an_unreadable_file_is_not_made(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = ModelDocument("a: 1  # one\n")
    monkeypatch.setattr(document_module, "_dump", lambda *_args: "a:\n{}\nb: 1\n")
    with pytest.raises(DocumentError, match="cannot be read"):
        document.set_value(("a",), 2)
    assert document.text == "a: 1  # one\n"
    assert document.value(("a",)) == 1

from __future__ import annotations

import copy

from omphys_gui.model.document import ModelDocument

ANCHORS = """\
shapes:
  right: &plate   # one plate
    # its size
    size: &unused 4 mm  # an anchor that nothing names
  left:
    <<: *plate  # the same
    move: 1 mm
  others:
    - *plate  # first
    - *plate  # second
    - &list [1, 2]  # a list
    - *list # again
    - m: &deep  # deep

        x: 1
  copy: *deep  # the last
k: 1
"""


def test_an_edit_keeps_the_comments_after_anchors_and_aliases() -> None:
    document = ModelDocument(ANCHORS)
    assert document.comments_at_risk() == ()
    for value in (2, 3):
        document.set_value(("k",), value)
        assert document.text == ANCHORS.replace("k: 1", f"k: {value}")


def test_the_comment_of_an_alias_goes_with_its_line_and_no_other() -> None:
    for remove in (ModelDocument.remove, ModelDocument.cut):
        document = ModelDocument(ANCHORS)
        remove(document, ("shapes", "others", 0))
        assert document.text == ANCHORS.replace("    - *plate  # first\n", "")
    document = ModelDocument(ANCHORS)
    document.set_value(("shapes", "copy"), 7)
    assert document.text == ANCHORS.replace("*deep  # the last", "7  # the last")
    document.rename(("shapes", "right"), "plate")
    assert "  plate: &plate   # one plate\n    # its size\n" in document.text


def test_an_alias_of_a_value_has_only_its_own_comment() -> None:
    document = ModelDocument("a: &size 5 mm  # of a\nb: *size  # of b\n")
    document.set_value(("b",), "7 mm")
    assert document.text == "a: &size 5 mm  # of a\nb: 7 mm  # of b\n"


def test_cutting_or_moving_an_alias_of_a_list_takes_its_own_line() -> None:
    """For an alias ruamel.yaml notes the line of the anchor: another part of the file."""
    text = "a: &x\n  y: 1\nb:\n  - *x\n  - 3\nc: 1\n"
    document = ModelDocument(text)
    document.cut(("b", 0))
    assert document.text == text.replace("  - *x\n", "")
    document = ModelDocument(text)
    assert document.move(("b", 0), 1)
    assert document.text == text.replace("  - *x\n  - 3\n", "  - 3\n  - *x\n")


def test_an_anchor_that_leaves_its_alias_gives_it_the_content() -> None:
    text = "a: &x  # one\n  y: 1\nb: *x  # two\nc: 1\n"
    document = ModelDocument(text)
    document.cut(("a",))
    assert document.text == "b: &x  # two\n  y: 1\nc: 1\n"
    document = ModelDocument(text)
    assert document.move(("a",), 1)
    assert document.text == "b: &x  # two\n  y: 1\na: *x  # one\nc: 1\n"


def test_an_emptied_block_keeps_its_anchor_before_the_braces() -> None:
    document = ModelDocument("a: &x  # one\n  y: 1\nc: 1\n")
    document.cut(("a", "y"))
    assert document.text == "a: &x {}  # one\nc: 1\n"


def test_a_copy_has_not_the_anchor_that_nothing_names() -> None:
    """The engine refuses two anchors of one name."""
    document = ModelDocument("a: &x  # one\n  y: 1\n")
    document.set_value(("b",), copy.deepcopy(document.value(("a",))))
    assert document.text == "a: &x  # one\n  y: 1\nb:\n  y: 1\n"


def test_comments_that_an_edit_would_lose_are_told() -> None:
    document = ModelDocument("a: 1  # kept\nb: {c: 1,  # lost\n  d: 2}\n")
    assert document.comments_at_risk() == (2,)

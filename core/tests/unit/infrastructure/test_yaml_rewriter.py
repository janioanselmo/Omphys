"""The rewriter of ``omphys migrate`` on what ``ruamel.yaml`` moves, loses or refuses."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.dto.migration import rename_key
from omphys.infrastructure.io.yaml_rewriter import RuamelRewriter

ROOT = Path(__file__).parents[4]
TUMOR = (ROOT / "examples" / "bio" / "electroporation_tumor" / "model.yaml").read_text(
    encoding="utf-8"
)
MERGED = """\
a: &x  # the first
  # of p
  p: 1  # own p
  # of q
  q: 2
b: {<<: *x, r: 1}  # flow
c:
  <<: *x  # merged
  # of z
  z: 1
d:
  # before
  q: 9
  # taken
  <<: [*x, *x]  # twice
e: {<<: *x, r: 1}
f:
  - *x  # first
  - *x  # second
g: &unused 5 mm  # named by nothing
h: [1, 2,
    3]  # folded
"""


def _rewritten(text: str, change: Callable[[Any], object]) -> str:
    """Rewrite a text, and check the values against the same change on plain ones."""
    out = RuamelRewriter().rewrite(text, change)
    expected = yaml.safe_load(text)
    change(expected)
    assert yaml.safe_load(out) == expected
    return out


def _everywhere(old: str, new: str) -> Callable[[Any], None]:
    def visit(node: Any) -> None:
        if isinstance(node, dict):
            if old in node:
                rename_key(node, old, new)
            for value in list(node.values()):
                visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)

    return visit


def test_a_change_leaves_every_other_line_as_it_was() -> None:
    assert _rewritten(MERGED, lambda d: d.update(new=1)) == MERGED + "new: 1\n"


@pytest.mark.parametrize("old", ["height", "mirror", "rotate", "segments"])
def test_a_field_of_a_shape_that_another_repeats_is_renamed_once(old: str) -> None:
    out = _rewritten(TUMOR, _everywhere(old, old + "_2"))
    changed = [(a, b) for a, b in zip(TUMOR.splitlines(), out.splitlines(), strict=True) if a != b]
    assert changed
    for before, after in changed:
        assert after.split() == before.replace(old, old + "_2", 1).split()


def test_a_renamed_key_keeps_its_place_and_comments_in_every_order_of_visit() -> None:
    expected = MERGED.replace("  q: 2", "  qq: 2").replace("  q: 9", "  qq: 9")
    assert _rewritten(MERGED, _everywhere("q", "qq")) == expected

    def backwards(document: Any) -> None:
        for name in "edcba":
            if "q" in document[name]:
                rename_key(document[name], "q", "qq")

    assert _rewritten(MERGED, backwards) == expected


def test_a_removed_key_goes_where_it_is_written() -> None:
    out = _rewritten(MERGED, lambda d: [d[name].pop("q", None) for name in "abcde"])
    assert out == MERGED.replace("  q: 2\n", "").replace("  q: 9\n", "")


def test_a_block_left_empty_keeps_the_comments_around_it() -> None:
    text = "a:\n  # above\n  x: 1  # own\n\n# next\nc: 1\n"
    out = _rewritten(text, lambda d: d["a"].pop("x"))
    assert out == "a: {}\n  # above\n\n# next\nc: 1\n"


def test_the_comment_of_the_next_entry_stays() -> None:
    text = "a:\n  x: 1\n  # of y\n  y:\n    # inside\n    k: 1\n  # of z\n  z: 3\n"
    out = _rewritten(text, lambda d: d["a"].pop("y"))
    assert out == "a:\n  x: 1\n  # of y\n  # of z\n  z: 3\n"

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys_gui.model import sweep_edit
from omphys_gui.model.document import DocumentError, ModelDocument
from omphys_gui.model.forms import SWEEP_PATH
from omphys_gui.model.sweep_edit import Axis, AxisForm, read_axes
from omphys_gui.model.units import spacing
from omphys_gui.model.validation import validate

BLOCK = """\
parameters: {a: 1, b: 2}
sweep:
  parameters:
    # about all
    a:
      - 1  # one
      # two is next
      - 2
      - 3

    # about b
    b:   # eol
    - 5
    - 6

  # tail
  combine: product
# end
mesh: {}
"""


@pytest.fixture
def wall(examples: Path) -> ModelDocument:
    return ModelDocument.open(examples / "thermal" / "wall_sweep" / "model.yaml")


def changed(document: ModelDocument, edit: Callable[[ModelDocument], None]) -> list[list[str]]:
    """The lines an edit took out and those it put in."""
    before = document.text.splitlines()
    edit(document)
    after = document.text.splitlines()
    return [[x for x in before if x not in after], [x for x in after if x not in before]]


def axis(document: ModelDocument, name: str) -> Axis:
    return next(a for a in read_axes(document.value(SWEEP_PATH)) if a.name == name)


def test_the_axes_of_the_example(wall: ModelDocument) -> None:
    k, thickness = read_axes(wall.value(SWEEP_PATH))
    assert k == Axis("k", AxisForm.LIST, ("14.9 W/(m*K)", "50 W/(m*K)", "237 W/(m*K)"))
    assert thickness == Axis("L", AxisForm.NUMBER, start="5 cm", stop="20 cm", count="4")
    assert sweep_edit.parameters_left(wall.value(("parameters",)), (k, thickness))[0] == "h"


def test_reordering_moves_a_parameter_with_its_comment(wall: ModelDocument) -> None:
    before = wall.text.splitlines()
    sweep_edit.move_axis(wall, "L", -1)
    after = wall.text.splitlines()
    assert sorted(before) == sorted(after)
    first = next(i for i, line in enumerate(after) if line.startswith("    L: {start"))
    assert after[first].endswith("# 5, 10, 15 and 20 cm")
    assert after[first + 1].startswith("    k: [") and after[first + 1].endswith("aluminium")
    sweep_edit.move_axis(wall, "L", 1)
    assert wall.text.splitlines() == before
    sweep_edit.move_axis(wall, "L", 1)  # already the last
    assert wall.text.splitlines() == before


def test_a_value_changes_only_its_line(wall: ModelDocument) -> None:
    out, new = changed(wall, lambda d: sweep_edit.set_item(d, "k", 1, "60 W/(m*K)"))
    assert len(out) == len(new) == 1
    assert new[0].startswith("    k: [14.9 W/(m*K), 60 W/(m*K), 237 W/(m*K)]")
    assert new[0].endswith("# stainless steel, carbon steel, aluminium")


def test_blocks_keep_their_comments() -> None:
    document = ModelDocument(BLOCK)
    sweep_edit.move_item(document, "a", 1, -1)
    assert "      # two is next\n      - 2\n      - 1  # one\n      - 3\n" in document.text
    document = ModelDocument(BLOCK)
    sweep_edit.move_axis(document, "b", -1)
    assert "    # about all\n\n    # about b\n    b:   # eol\n    - 5\n    - 6\n    a:" in (
        document.text
    )
    assert document.value(SWEEP_PATH) == {"b": [5, 6], "a": [1, 2, 3]}
    document = ModelDocument(BLOCK)
    sweep_edit.remove_axis(document, "b")
    assert document.text == BLOCK.replace("    b:   # eol\n    - 5\n    - 6\n", "")
    sweep_edit.remove_axis(document, "a")  # the last one: no sweep is left
    assert document.text == "parameters: {a: 1, b: 2}\n# end\nmesh: {}\n"


def test_add_a_parameter_and_its_values(wall: ModelDocument) -> None:
    sweep_edit.add_axis(wall, "h")
    sweep_edit.add_item(wall, "h")
    sweep_edit.set_item(wall, "h", 1, "60 W/(m^2*K)")
    assert "    h: [50 W/(m^2*K), 60 W/(m^2*K)]\n" in wall.text
    name = sweep_edit.declare(wall, "q = 3")
    assert name == "q" and wall.value(("parameters", "q")) == 3
    with pytest.raises(DocumentError, match="exists already"):
        sweep_edit.declare(wall, "q = 4")
    with pytest.raises(DocumentError, match="name = value"):
        sweep_edit.declare(wall, "q")
    result = validate(wall.text, wall.base_folder)
    assert result.ok and result.sweep.startswith("24 point(s)")


def test_a_sweep_from_nothing() -> None:
    document = ModelDocument("name: m\n")
    sweep_edit.add_axis(document, sweep_edit.declare(document, "k = 2 W/(m*K)"))
    assert document.value(("sweep",)) == {"parameters": {"k": ["2 W/(m*K)"]}}
    assert document.text.startswith("name: m\n")


def test_between_a_list_and_a_range(wall: ModelDocument) -> None:
    known = validate(wall.text, wall.base_folder).axes["L"]
    sweep_edit.set_form(wall, axis(wall, "L"), AxisForm.STEP, known)
    assert wall.value((*SWEEP_PATH, "L")) == {"start": "5 cm", "stop": "20 cm", "step": "5 cm"}
    assert validate(wall.text, wall.base_folder).axes["L"] == known
    sweep_edit.set_form(wall, axis(wall, "L"), AxisForm.LIST, known)
    assert wall.value((*SWEEP_PATH, "L")) == ["5 cm", "10 cm", "15 cm", "20 cm"]
    sweep_edit.set_form(wall, axis(wall, "L"), AxisForm.NUMBER, known)
    sweep_edit.set_end(wall, axis(wall, "L"), "scale", "log")
    sweep_edit.set_end(wall, axis(wall, "L"), "count", "3")
    written = {"start": "5 cm", "stop": "20 cm", "num": 3, "scale": "log"}
    assert wall.value((*SWEEP_PATH, "L")) == written
    log = validate(wall.text, wall.base_folder).axes["L"]
    assert float(log[1].split()[0]) == pytest.approx(0.1, rel=1e-12)
    assert "# 5, 10, 15 and 20 cm" in wall.text


def test_the_step_between_temperatures_is_a_difference() -> None:
    assert spacing("20 degC", "30 degC", 2) == "5 K"
    assert spacing("$k", "1", 2) is None

from __future__ import annotations

from pathlib import Path

import pytest
from ruamel.yaml.comments import CommentedMap

from omphys_gui.model.document import NEW_MODEL, DocumentError, ModelDocument

COMMENTED = """\
# A slab of steel.
schema_version: 2
name: slab   # the name in the results
geometry:
  space: 1d
  regions: [steel]
physics:
  heat:
    type: heat_transfer
    boundary_conditions:      # both faces fixed
      - type: temperature
        boundaries: left
        value: 20 degC
      - type: temperature     # the hot one
        boundaries: right
        value: 80 degC
studies:
  steady: {steps: [{type: stationary}]}
"""


def test_the_line_of_a_key_follows_the_edits() -> None:
    document = ModelDocument("a: 1\nb:\n  c: [1, 2]\n  d:\n    - 3\n    - 4\n")
    assert document.line_of(("b", "d", 1)) == 6
    assert document.line_of(("b", "d", 7)) == 4  # the deepest part there
    assert document.line_of(("nowhere",)) is None and document.line_of(()) is None
    document.set_text("# one more line\n" + document.text)
    assert document.line_of(("b", "c")) == 4


def test_unchanged_text_is_saved_byte_for_byte(tmp_path: Path) -> None:
    source = tmp_path / "model.yaml"
    source.write_bytes(COMMENTED.encode("utf-8"))
    document = ModelDocument.open(source)
    assert not document.modified
    target = document.save(tmp_path / "copy.yaml")
    assert target.read_bytes() == source.read_bytes()
    assert document.path == target


def test_windows_line_ends_survive_an_unchanged_save(tmp_path: Path) -> None:
    source = tmp_path / "model.yaml"
    source.write_bytes(COMMENTED.replace("\n", "\r\n").encode("utf-8"))
    document = ModelDocument.open(source)
    assert document.value(("name",)) == "slab"
    assert document.save(tmp_path / "copy.yaml").read_bytes() == source.read_bytes()


def test_an_edit_keeps_comments_order_and_indentation() -> None:
    document = ModelDocument(COMMENTED)
    document.set_value(("physics", "heat", "boundary_conditions", 1, "value"), "90 degC")
    expected = COMMENTED.replace("value: 80 degC", "value: 90 degC")
    assert document.text == expected


def test_set_value_creates_missing_sections_and_appends_to_lists() -> None:
    document = ModelDocument(COMMENTED)
    document.set_value(("mesh", "max_size"), "1 mm")
    document.set_value(
        ("physics", "heat", "boundary_conditions", 2),
        {"type": "heat_flux", "boundaries": "left", "value": "0 W/m^2"},
    )
    assert document.value(("mesh", "max_size")) == "1 mm"
    assert document.value(("physics", "heat", "boundary_conditions", 2, "type")) == "heat_flux"
    assert "# the hot one" in document.text
    with pytest.raises(DocumentError):
        document.set_value(("physics", "heat", "boundary_conditions", 7), {})
    with pytest.raises(DocumentError):
        document.set_value(("name", "inner"), 1)


def test_remove() -> None:
    document = ModelDocument(COMMENTED)
    document.remove(("physics", "heat", "boundary_conditions", 0))
    document.remove(("not", "there"))
    assert document.value(("physics", "heat", "boundary_conditions", 0, "boundaries")) == "right"
    assert "# A slab of steel." in document.text


def test_value_with_default() -> None:
    document = ModelDocument(COMMENTED)
    assert document.value(("geometry", "regions", 0)) == "steel"
    assert document.value(("geometry", "regions", 3), "none") == "none"
    assert document.value(("name", "x")) is None
    assert document.title == "slab"


def test_syntax_error_keeps_the_text_and_blocks_edits() -> None:
    document = ModelDocument("name: [unclosed\nmesh: {}\n")
    assert document.data is None
    problem = document.syntax_problem
    assert problem is not None
    assert problem.line is not None
    assert document.text.startswith("name: [unclosed")
    with pytest.raises(DocumentError):
        document.set_value(("name",), "x")
    document.set_text("name: closed\n")
    assert document.syntax_problem is None
    assert document.value(("name",)) == "closed"


NOT_YAML_ERRORS = {
    "a number that is none": ("a: 1\nb: !!float abc\n", 2, "cannot read 'abc' as a number"),
    "5000 digits": ("a: " + "9" * 5000 + "\n", 1, "as a number"),
    "no such date": ("a: 1\nb: 2026-13-45\n", 2, "as a date"),
    "deep": ("a: " + "[" * 3000 + "]" * 3000 + "\n", 1, "inside one another"),
    "deep, never closed": ("a: " + "[" * 20000, 1, "inside one another"),
    "a list inside itself": ("a: &x\n  - *x\n", 2, "no end"),
    "half of a character": ('a: "\\ud800"\n', 1, "half of a character"),
    "a control character": ("a: 1\nb: \x07\n", 2, "U+0007"),
    "a comment before the value": ("a: 1\nb: # note\n  2\n\nc: 3\n", 2, "move it"),
}


@pytest.mark.parametrize("name", NOT_YAML_ERRORS)
def test_any_text_that_cannot_be_read_is_kept_and_its_place_told(name: str) -> None:
    text, line, said = NOT_YAML_ERRORS[name]
    document = ModelDocument("name: before\n")
    document.set_text(text)
    assert document.text == text
    assert document.data is None
    problem = document.syntax_problem
    assert problem is not None
    assert said in problem.message
    assert problem.line == line
    assert problem.column is not None


def test_aliases_of_aliases_are_refused_before_they_fill_the_memory() -> None:
    rows = ["a0: &a0 [1, 1, 1, 1]"]
    rows += [f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]" for i in range(1, 12)]
    problem = ModelDocument("\n".join(rows)).syntax_problem
    assert problem is not None
    assert "aliases" in problem.message


def test_a_text_that_no_file_can_hold_is_not_written(tmp_path: Path) -> None:
    file = tmp_path / "model.yaml"
    file.write_text("name: good\n", encoding="utf-8")
    document = ModelDocument.open(file)
    document.set_text("name: good\nother: \ud800\n")
    with pytest.raises(DocumentError, match="line 2"):
        document.save()
    assert file.read_text(encoding="utf-8") == "name: good\n"


def test_an_edit_that_cannot_be_written_leaves_the_document_as_it_was(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    document = ModelDocument("name: before  # note\n")

    def fails(*_: object) -> str:
        raise NotImplementedError("overlap in comment")

    monkeypatch.setattr("omphys_gui.model.document._dump", fails)
    with pytest.raises(DocumentError):
        document.set_value(("name",), "after")
    assert document.text == "name: before  # note\n"
    assert document.value(("name",)) == "before"
    assert document.comments_at_risk() == ()


def test_new_model_is_unsaved_and_has_the_main_sections() -> None:
    document = ModelDocument()
    assert document.text == NEW_MODEL
    assert document.modified
    assert document.path is None
    with pytest.raises(DocumentError):
        document.save()
    for key in ("geometry", "mesh", "materials", "physics", "studies"):
        assert document.value((key,)) is not None


def test_every_example_round_trips_with_an_edit(examples: Path) -> None:
    """An edit changes only its line, apart from flow lists the file folded over lines."""
    files = sorted(examples.rglob("*.yaml"))
    assert len(files) >= 20
    for file in files:
        original = file.read_text(encoding="utf-8")
        document = ModelDocument.open(file)
        assert document.data is not None, file
        document.set_value(("description",), "edited")
        before = [line for line in original.splitlines() if not line.startswith("description")]
        after = [line for line in document.text.splitlines() if not line.startswith("description")]
        if before != after:
            # Only the folding of long flow lists may differ (radiant_oven's boundaries).
            assert "".join(before).replace(" ", "") == "".join(after).replace(" ", ""), file
        assert [c for c in original.splitlines() if c.lstrip().startswith("#")] == [
            c for c in document.text.splitlines() if c.lstrip().startswith("#")
        ], file


def test_a_key_added_at_the_end_of_a_block_stays_in_it() -> None:
    """The blank line after a block stays after it (ruamel keeps it on the last value)."""
    text = "physics:\n  heat:\n    type: heat_transfer\n    regions: [a]\n\nstudies: {}\n"
    document = ModelDocument(text)
    document.set_value(("physics", "heat", "field"), "T")
    assert document.text == (
        "physics:\n  heat:\n    type: heat_transfer\n    regions: [a]\n    field: T\n\n"
        "studies: {}\n"
    )
    listed = ModelDocument("a:\n  - x: 1\n\nb: 2\n")
    listed.set_value(("a", 1), "y")
    assert listed.text == "a:\n  - x: 1\n  - y\n\nb: 2\n"


@pytest.mark.parametrize("last", ["- {a: 1}", "- {a: 1}   # one", "- [1, 2]", "- a: 1", "- 1"])
def test_a_new_entry_goes_before_the_lines_after_the_block(last: str) -> None:
    text = f"p:\n  h:\n    b:\n      {last}\n\n# The next.\nq: 1\n"
    document = ModelDocument(text)
    document.set_value(("p", "k"), 2)
    assert document.text == text.replace("\n\n#", "\n  k: 2\n\n#")


def test_an_empty_section_becomes_a_block_and_back() -> None:
    text = "a: {}   # first\n\n# The next.\nb: 1\n"
    document = ModelDocument(text)
    document.set_value(("a",), CommentedMap({"x": 1}))
    assert document.text == "a:      # first\n  x: 1\n\n# The next.\nb: 1\n"
    document.cut(("a", "x"))
    assert document.text == "a: {}      # first\n\n# The next.\nb: 1\n"
    document = ModelDocument("a:\n  # above\n  - x: 1  # gone\n    y: 2\nb: 1\n")
    document.cut(("a", 0))
    assert document.text == "a: []\n  # above\nb: 1\n"


def test_removing_the_last_key_of_a_block_keeps_what_comes_after_it() -> None:
    text = "a:\n  b: 1   # one\n\n# about c\nc: 2\n"
    document = ModelDocument(text)
    document.set_value(("a", "d"), "x")
    document.remove(("a", "d"))
    assert document.text == text


OLD = COMMENTED.replace("schema_version: 2", "schema_version: 1").replace(
    "type: heat_transfer", "type: solid_mechanics  # elastic"
)


def test_a_model_of_an_earlier_version_is_brought_to_the_present(tmp_path: Path) -> None:
    file = tmp_path / "slab.yaml"
    file.write_text(OLD, encoding="utf-8", newline="")
    document = ModelDocument.open(file)
    notes = document.update()
    assert "physics.heat: it has no element degree, and is now written with 1" in notes
    assert document.value(("schema_version",)) == 2
    assert document.value(("physics", "heat", "discretization", "degree")) == 1
    assert "# the name in the results" in document.text and "# elastic" in document.text
    assert document.modified
    assert file.read_text(encoding="utf-8") == OLD  # until it is saved
    document.save()
    backup = tmp_path / "slab.yaml.bak"
    assert backup.read_text(encoding="utf-8") == OLD
    assert ModelDocument.open(file).update() is None
    other = OLD.replace("slab ", "other ")
    file.write_text(other, encoding="utf-8", newline="")
    again = ModelDocument.open(file)
    assert again.update()
    assert again.backup == tmp_path / "slab.yaml.2.bak"
    again.save()
    assert again.backup is None
    assert backup.read_text(encoding="utf-8") == OLD  # the first one stays
    assert (tmp_path / "slab.yaml.2.bak").read_text(encoding="utf-8") == other


def test_a_model_with_nothing_but_its_version_to_change_is_updated() -> None:
    document = ModelDocument(COMMENTED.replace("schema_version: 2", "schema_version: 1"))
    assert document.update() is not None
    assert document.text == COMMENTED
    assert document.backup is None  # it has no file


@pytest.mark.parametrize("text", ["a: [", "name: x\n", "schema_version: 9\n", NEW_MODEL])
def test_what_cannot_or_need_not_be_brought_stays(text: str) -> None:
    document = ModelDocument(text)
    assert document.update() is None
    assert document.text == text


def test_a_model_recovered_after_a_crash_has_the_copy_of_its_file(tmp_path: Path) -> None:
    file = tmp_path / "slab.yaml"
    file.write_text(OLD, encoding="utf-8", newline="")
    left = ModelDocument.open(file)
    left.update()
    document = ModelDocument.recovered(left.text, file, left.saved_text)
    assert document.update() is None  # it came in the present format
    assert document.backup == tmp_path / "slab.yaml.bak"
    document.save()
    assert (tmp_path / "slab.yaml.bak").read_text(encoding="utf-8") == OLD
    assert document.backup is None


def test_the_same_file_by_another_path_has_its_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = tmp_path / "slab.yaml"
    file.write_text(OLD, encoding="utf-8", newline="")
    monkeypatch.chdir(tmp_path)
    document = ModelDocument.open("slab.yaml")
    document.update()
    document.save(file)
    assert (tmp_path / "slab.yaml.bak").read_text(encoding="utf-8") == OLD


def test_a_model_of_a_module_that_is_not_installed_stays(tmp_path: Path) -> None:
    file = tmp_path / "slab.yaml"
    old = OLD.replace("type: solid_mechanics", "type: of_another_module")
    file.write_text(old, encoding="utf-8", newline="")
    document = ModelDocument.open(file)
    assert document.update() is None
    assert "the type of_another_module (physics.heat)" in document.held
    assert document.text == old and not document.modified
    document.set_value(("name",), "other")
    document.save()
    assert document.value(("schema_version",)) == 1
    assert not (tmp_path / "slab.yaml.bak").exists()  # nothing was updated

import re
from pathlib import Path

import pytest

from omphys.application.ports import DocumentError
from omphys.infrastructure.io import YamlDocumentReader


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_reads_data_and_lines(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "name: slab\nphysics:\n  heat:\n    boundary_conditions:\n      - type: temperature\n"
        "      - {type: convection}\n",
    )
    doc = YamlDocumentReader().read(path)
    assert doc.data["physics"]["heat"]["boundary_conditions"][1] == {"type": "convection"}
    assert doc.origin == str(path)
    assert doc.line_of(("name",)) == 1
    assert doc.line_of(("physics", "heat")) == 3
    assert doc.line_of(("physics", "heat", "boundary_conditions", 0)) == 5
    assert doc.line_of(("physics", "heat", "boundary_conditions", 1, "type")) == 6
    assert doc.line_of(("physics", "heat", "missing", "deeper")) == 3


def test_rejects_repeated_keys(tmp_path: Path) -> None:
    path = write(tmp_path, "name: a\ngeometry: {}\nname: b\n")
    with pytest.raises(DocumentError, match=r"key 'name' appears twice \(lines 1 and 3\)") as info:
        YamlDocumentReader().read(path)
    assert info.value.line == 3


def test_reports_syntax_errors_with_line(tmp_path: Path) -> None:
    path = write(tmp_path, "name: a\nphysics: [unclosed\n")
    with pytest.raises(DocumentError, match="invalid YAML") as info:
        YamlDocumentReader().read(path)
    assert info.value.line is not None
    assert str(path) in str(info.value)


def test_empty_and_missing_files(tmp_path: Path) -> None:
    with pytest.raises(DocumentError, match="the file is empty"):
        YamlDocumentReader().read(write(tmp_path, "# only a comment\n"))
    with pytest.raises(DocumentError, match="cannot read file"):
        YamlDocumentReader().read(tmp_path / "nope.yaml")


def test_does_not_run_arbitrary_tags(tmp_path: Path) -> None:
    path = write(tmp_path, "x: !!python/object/apply:os.system ['echo hi']\n")
    with pytest.raises(DocumentError, match="invalid YAML"):
        YamlDocumentReader().read(path)


def _refusal(text: str) -> DocumentError:
    with pytest.raises(DocumentError) as info:
        YamlDocumentReader().parse(text, "model.yaml")
    return info.value


@pytest.mark.parametrize(
    ("value", "said"),
    [
        ("2026-13-45", "cannot read '2026-13-45' as a date; correct it, or write it between"),
        ("!!float abc", "cannot read 'abc' as a number"),
        ("!!int ''", "cannot read '' as a number"),
        ("!!bool x", "cannot read 'x' as true or false"),
        ("9" * 5000, "cannot read '9999999999999999999999999999999999999999...' as a number"),
        ("1" + "0" * 400, "the number is too large"),
        ("&a [*a]", r"the alias \*a is inside the value that &a names"),
        ("&a {b: *a}", r"the alias \*a is inside the value that &a names"),
        ("[" * 5000 + "]" * 5000, "more than 100 lists or maps inside one another"),
        ("{[a, b]: 1}", "a list or a map is written where the name of a key goes"),
        ('"\\ud800"', r"the escape \\ud800 is half of a character"),
        ('"\\UFFFFFFFF"', "an escape that is no character"),
        ("a\x07b", r"the character U\+0007 is not allowed; remove it"),
    ],
    ids=(
        "date", "float", "int", "bool", "digits", "large", "list-in-itself", "map-in-itself",
        "nested", "list-as-key", "surrogate", "escape", "control",
    ),
)  # fmt: skip
def test_an_odd_value_is_refused_in_its_place(value: str, said: str) -> None:
    error = _refusal(f"name: a\nmesh:\n  max_size: {value}\n")
    assert re.search(said, error.message), error.message
    assert error.line == 3
    assert error.column is not None
    assert error.column > 1


def test_aliases_that_repeat_millions_of_values_are_refused() -> None:
    levels = [f"b{i}: &b{i} [{', '.join([f'*b{i - 1}'] * 9)}]" for i in range(1, 9)]
    error = _refusal("\n".join(["b0: &b0 [x, x, x, x, x, x, x, x, x]", *levels]))
    assert "the aliases of the file repeat more than 100000 values" in error.message
    assert error.line == 6


def test_ordinary_aliases_and_merge_keys_are_read() -> None:
    text = "a: &a {x: 1}\nb: *a\nc: {<<: *a, y: 2}\nd: [*a, *a]\n"
    data = YamlDocumentReader().parse(text, "model.yaml").data
    assert data == {"a": {"x": 1}, "b": {"x": 1}, "c": {"x": 1, "y": 2}, "d": [{"x": 1}] * 2}


@pytest.mark.parametrize(
    ("raw", "said", "line"),
    [
        ("name: ação\n".encode("utf-16"), "the file is UTF-16 text; save it again as UTF-8", 1),
        ("a: 1\nname: ação\n".encode("latin-1"), r"not UTF-8 text \(byte 0xe7\); save it", 2),
    ],
    ids=("utf-16", "latin-1"),
)
def test_a_file_that_is_not_utf8_is_refused(
    tmp_path: Path, raw: bytes, said: str, line: int
) -> None:
    path = tmp_path / "model.yaml"
    path.write_bytes(raw)
    with pytest.raises(DocumentError, match=said) as info:
        YamlDocumentReader().read(path)
    assert info.value.line == line

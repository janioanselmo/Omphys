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

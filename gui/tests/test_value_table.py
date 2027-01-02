"""Tables of values: in the model, pasted from a spreadsheet and read from a file (no Qt)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import validate_text
from omphys_gui.model.document import ModelDocument
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.value_table import (
    MOST_ROWS,
    Pasted,
    TableError,
    ValueTable,
    Variable,
    problem_of,
    read_file,
    read_table,
    read_text,
    variables,
    write_table,
)

T = Variable("temperature", "Temperature", "K")
K = Variable("value", "Thermal conductivity", "W/(m*K)")
PLAIN = (("20", "0.5"), ("30", "0.75"))


def read(text: str, *, file: bool = False) -> Pasted:
    return read_text(text, T, K, from_file=file)


@pytest.mark.parametrize(
    "text",
    [
        "20\t0.5\n30\t0.75",
        "20\t0,5\r\n30\t0,75\r\n",
        "20;0,5\n30;0,75;\n\n",
        "20 0.5\n30   0.75",
        "20 0,5\n30 0,75",
        "20, 0.5\n30, 0.75",
        "20,0.5\n30,0.75",
        '"20","0,5"\n"30","0,75"',
        "sep=;\n20;0,5\n30;0,75",
        "\ufeffk of the sample\n\nT\tk\n20\t0,5\n30\t0,75",
        "T;k\n\n20;0,5\n30;0,75",
    ],
)
def test_the_ways_of_writing_two_columns(text: str) -> None:
    assert read(text, file=True) == Pasted(PLAIN)
    assert read(text) == Pasted(PLAIN)


@pytest.mark.parametrize(
    "header",
    [
        "T (degC)\tk (W/(m*K))",
        "T [°C]\tk [W/(m·K)]",
        "T\tk\n°C\tW/(m*K)",
        "T\tk\n(ºC)\t[W/(m*K)]",
        "# T (degC)\tk (W/(m*K))",
        "degC\tW/(m*K)",
    ],
)
def test_the_units_of_the_header(header: str) -> None:
    assert read(f"{header}\n20\t0,5\n30\t0,75") == Pasted(PLAIN, ("degC", "W/(m*K)"))


def test_units_in_a_header_with_spaces_and_in_the_cells() -> None:
    spaced = "T (degC) k (W/(m*K))\n20 0.5\n30 0.75"
    assert read(spaced).units == ("degC", "W/(m*K)")
    assert read("20 °C\t0,5\n30 °C\t0,75") == Pasted(PLAIN, ("degC", None))
    assert read("T (K)\tk\n20\t0,5\n30\t0,75").units == ("K", None)


def test_numbers_keep_what_they_say() -> None:
    assert read("-2,5e1\t1,500\n0\t,5").rows == (("-2.5e1", "1.500"), ("0", ".5"))


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("", "nothing to read"),
        ("only words\nand more", "no two columns of numbers"),
        ("20\t0.5\n30\tn/a\n40\t1", 'Line 2: "n/a" is not a number'),
        ("20\t0.5\n30\n40\t1", "Line 2 needs both values"),
        ("20\t0.5\n\t1\n40\t1", "Line 2 needs both values"),
        ("20\t0.5\t3\n30\t1\t4", "Line 1 has 3 columns"),
        ("20\t0.5", "two rows or more"),
        ("20\t0.5\n\n30\t1\n25\t2", "Line 4: 25 comes after 30"),
        ("20\t0.5\n20\t1", "Line 2: 20 comes after 20"),
        ("20\t1.234,5\n30\t1", 'Line 1: write "1.234,5" without'),
        ("20\t1 234,5\n30\t1", "Line 1"),
        ("20\t0.5\n30\t0,75", 'Line 2 has "0,75" and line 1 has "0.5"'),
        ("20\t1,500\n30\t2,500", '"1,500" may be 1.500 or 1500'),
        ("20,300\n30,310", "may be of a decimal or between two columns"),
        ("T (bar)\tk\n20\t1\n30\t2", '"bar" is not a unit of Temperature, which is measured in K'),
        ("k (W/(m*K))\tT (K)\n1\t20\n2\t30", "is not a unit of Temperature"),
        ("T (measured)\tk\n20\t1\n30\t2", '"measured" is not a unit'),
        ("20 K\t1\n30 degC\t2", "Line 2 is in degC, and what comes before it in K"),
        ("20 bar\t1\n30 bar\t2", '"bar" is not a unit'),
    ],
)
def test_what_cannot_be_read_is_told(text: str, said: str) -> None:
    with pytest.raises(TableError) as problem:
        read(text)
    assert said in str(problem.value)


def test_a_comma_separates_only_in_a_file() -> None:
    assert read("20,300\n30,310", file=True).rows == (("20", "300"), ("30", "310"))
    with pytest.raises(TableError, match="4 columns"):
        read("20,5,0,5\n30,5,0,75", file=True)


def test_too_many_rows() -> None:
    text = "\n".join(f"{i}\t1" for i in range(MOST_ROWS + 1))
    with pytest.raises(TableError, match=str(MOST_ROWS)):
        read(text)


@pytest.mark.parametrize("coding", ["utf-8", "utf-8-sig", "utf-16", "cp1252"])
def test_files_of_every_coding(tmp_path: Path, coding: str) -> None:
    file = tmp_path / "k.csv"
    file.write_bytes("T (°C);k\n20;0,5\n30;0,75\n".encode(coding))
    assert read_file(file, T, K) == Pasted(PLAIN, ("degC", None))


def test_files_that_are_no_text(tmp_path: Path) -> None:
    files = {"book.xlsx": b"PK\x03\x04\x14\0", "a.bin": b"1\0\0", "o": b"\xff\xfe1"}
    for name, data in files.items():
        file = tmp_path / name
        file.write_bytes(data)
        with pytest.raises(TableError, match="save it as CSV"):
            read_file(file, T, K)
    with pytest.raises(TableError, match="cannot be read"):
        read_file(tmp_path / "none.csv", T, K)


def test_a_table_of_the_model_comes_and_goes() -> None:
    value: dict[str, Any] = {
        "table": {"temperature": ["20 degC", "30 degC"], "value": ["0.5 W/(m*K)", "$k"]},
        "extrapolation": "error",
        "reference": "Measured",
    }
    found = read_table(value)
    assert found == ValueTable("temperature", "degC", "W/(m*K)", (("20", "0.5"), ("30", "$k")))
    assert write_table(found, value) == value
    plain = ValueTable("time", "s", "", (("0", "1"), ("1", "0.5")))
    assert write_table(plain, {"value": "3", "reference": "R"}) == {
        "table": {"time": ["0 s", "1 s"], "value": [1, 0.5]},
        "reference": "R",
    }


@pytest.mark.parametrize(
    "value",
    [
        None,
        "3 W/(m*K)",
        {"expression": "1"},
        {"table": {"value": [1]}},
        {"table": {"time": ["0 s", "1 min"], "value": [1, 2]}},
        {"table": {"time": ["0 s"], "value": [1, 2]}},
        {"table": {"time": ["0 s", "soon"], "value": [1, 2]}},
    ],
)
def test_what_is_left_to_yaml(value: Any) -> None:
    assert read_table(value) is None


def test_rows_typed_by_hand() -> None:
    assert problem_of([("1", "2"), ("$a", "3"), ("2", "4")]) == ""
    assert "two rows" in problem_of([("1", "2")])
    assert "Row 2 needs both" in problem_of([("1", "2"), ("3", "")])
    assert 'Row 1: "x" is not' in problem_of([("x", "2"), ("3", "1")])
    assert "Row 2: 1 comes after 1" in problem_of([("1", "2"), ("1", "3")])


MODEL = """\
schema_version: 1
name: bar
geometry:
  space: 2d
  regions: [bar]
  boundaries: [hot]
  source:
    shapes: {plate: {primitive: rectangle, size: [1 m, 1 m]}}
    regions: {bar: plate}
    boundaries: {hot: plate.xmin}
mesh: {level: normal}
materials:
  mine: {regions: bar, properties: {thermal_conductivity: 1 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: heat_flux, boundaries: hot, heat_flux: 1 W/m^2}
studies: {steady: {steps: [{type: stationary}]}}
"""


def test_what_a_table_can_be_against(complete_schema: dict[str, Any]) -> None:
    index, model = SchemaIndex(complete_schema), ModelDocument(MODEL).data
    path = ("materials", "mine", "properties", "thermal_conductivity")
    assert [(v.key, v.unit) for v in variables(index, model, path)] == [("temperature", "K")]
    flux = ("physics", "heat", "boundary_conditions", 0, "heat_flux")
    every = variables(index, model, flux, ("space", "time", "field"))
    assert [v.key for v in every] == ["time", "temperature", "x", "y"]
    assert variables(index, model, ("mesh", "max_size")) == ()


def test_what_is_written_is_a_valid_model() -> None:
    document = ModelDocument(MODEL)
    path = ("materials", "mine", "properties", "thermal_conductivity")
    found = read("T (°C)\tk\n20\t0,5\n30\t0,75")
    document.set_value(
        path, write_table(ValueTable("temperature", "degC", "W/(m*K)", found.rows), None)
    )
    assert not validate_text(document.text, origin="x").problems

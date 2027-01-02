"""A table of values against a quantity: in the model, pasted from a spreadsheet or read from CSV.

No Qt here. What cannot be read for certain is refused, and the message says in which line: a
number taken wrongly would give a run that looks right.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Any

from omphys_gui.model.document import KeyPath
from omphys_gui.model.language import tr
from omphys_gui.model.schema import SchemaIndex
from omphys_gui.model.titles import field_title
from omphys_gui.model.transforms import axes
from omphys_gui.model.units import fits, split_quantity, unit_in_file

TIME, VALUE, TABLE = "time", "value", "table"
MOST_ROWS = 2000
"""Of a table in a model file: more are slow to read, and no property needs them."""
MOST_BYTES = 5_000_000

_FORMS = ("value", "table", "expression", "model", "tensor", "principal", "orientation")
_NUMBER = re.compile(r"[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?$")
_GROUPED = re.compile(r"[+-]?\d{1,3}(?:[.,\s']\d{3})+(?:[.,]\d+)?$")
_THOUSANDS = re.compile(r"[+-]?[1-9]\d{0,2},\d{3}$")
_POWERS = str.maketrans(
    {"²": "^2", "³": "^3", "·": "*", "\u00d7": "*", "\u22c5": "*", "\u2212": "-"}
)
_SPACES = str.maketrans(dict.fromkeys("\u00a0\u202f\u2009", " "))
_LAST_BRACKET = re.compile(r"[(\[]")


class TableError(ValueError):
    """Why a text is not read as a table, in the language of the window."""


@dataclass(frozen=True, slots=True)
class Variable:
    """What a table can be against.

    Parameters
    ----------
    key : str
        Its key in the model: ``time``, a coordinate or a field.
    title : str
        What a person reads.
    unit : str
        Its SI unit.
    """

    key: str
    title: str
    unit: str


@dataclass(frozen=True, slots=True)
class ValueTable:
    """A table of the model, one unit in each column.

    Parameters
    ----------
    variable : str
        The key of the first column.
    unit, value_unit : str
        The unit of each column; ``None`` where no row says it.
    rows : tuple of (str, str)
        The numbers as written; a parameter is ``$name``.
    """

    variable: str
    unit: str | None
    value_unit: str | None
    rows: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class Pasted:
    """What was read from a text: the rows, and the units that it says.

    ``None`` for the unit of a column that says none.
    """

    rows: tuple[tuple[str, str], ...]
    units: tuple[str | None, str | None] = field(default=(None, None))


# ------------------------------------------------------------------ in the model
def variables(
    index: SchemaIndex, model: Any, path: KeyPath, varies_in: Sequence[str] = ()
) -> tuple[Variable, ...]:
    """Return what the value at a key path may be tabulated against; none where it may not.

    A property of a material may be against the fields that the model solves; a parameter,
    against what its schema says.
    """
    of_material = path[:1] == ("materials",) and path[2:3] == ("properties",) and len(path) == 4
    if not of_material and not varies_in:
        return ()
    found: dict[str, Variable] = {}
    if TIME in varies_in:
        found[TIME] = Variable(TIME, tr("Time"), "s")
    if of_material or "field" in varies_in:
        every = model.get("physics") if isinstance(model, Mapping) else None
        names = list(every) if isinstance(every, Mapping) else []
        own = path[1] if path[:1] == ("physics",) and len(path) > 1 else None
        for name in sorted(names, key=lambda each: each != own):
            schema = index.at(model, ("physics", str(name), "initial"))
            for key, rule in schema.get("properties", {}).items():
                unit = index.deref(rule).get("x-omphys-unit", rule.get("x-omphys-unit"))
                if unit is not None:
                    found.setdefault(
                        str(key), Variable(str(key), field_title(str(key), rule), str(unit))
                    )
    if of_material and not found:
        found["temperature"] = Variable("temperature", field_title("temperature", {}), "K")
    if "space" in varies_in:
        space = model.get("geometry", {}).get("space") if isinstance(model, Mapping) else None
        for axis in axes(space):
            found[axis] = Variable(axis, axis, "m")
    return tuple(found.values())


def read_table(value: Any) -> ValueTable | None:
    """Read a table of the model; ``None`` for what is no table, or mixes units in a column."""
    table = value.get(TABLE) if isinstance(value, Mapping) else None
    if not isinstance(table, Mapping) or len(table) != 2 or VALUE not in table:
        return None
    variable = next(str(key) for key in table if key != VALUE)
    columns = []
    for cells in (table[variable], table[VALUE]):
        column = _column(cells)
        if column is None:
            return None
        columns.append(column)
    (points, unit), (values, value_unit) = columns
    if len(points) != len(values):
        return None
    return ValueTable(variable, unit, value_unit, tuple(zip(points, values, strict=True)))


def _column(cells: Any) -> tuple[list[str], str | None] | None:
    if not isinstance(cells, list):
        return None
    numbers, units = [], set()
    for cell in cells:
        split = split_quantity(cell)
        if split is not None:
            numbers.append(split.number)
            units.add(split.unit)
        elif is_parameter(cell):
            numbers.append(str(cell))
        else:
            return None
    if len(units) > 1:
        return None
    return numbers, next(iter(units), None)


def write_table(table: ValueTable, before: Any = None) -> dict[str, Any]:
    """Return the value of the model for a table, with what ``before`` says beside it.

    The interpolation, what happens outside the points and the reference stay.
    """
    kept = before if isinstance(before, Mapping) else {}
    rest = {str(key): item for key, item in kept.items() if key not in _FORMS}
    return {
        TABLE: {
            table.variable: [_written(row[0], table.unit) for row in table.rows],
            VALUE: [_written(row[1], table.value_unit) for row in table.rows],
        },
        **rest,
    }


def _written(number: str, unit: str | None) -> str | float | int:
    if is_parameter(number):
        return number
    if unit:
        return f"{number} {unit}"
    return float(number) if re.search(r"[.eE]", number) else int(number)


def problem_of(rows: Sequence[tuple[str, str]]) -> str:
    """Return why rows typed by hand are not a table yet, or ``""``."""
    for place, (point, value) in enumerate(rows, 1):
        if not point or not value:
            return tr("Row {0} needs both values.").format(place)
        for cell in (point, value):
            if not is_parameter(cell) and not is_number(cell):
                return tr('Row {0}: "{1}" is not a number.').format(place, cell)
    if len(rows) < 2:
        return tr("A table needs two rows or more.")
    for place, ((a, _), (b, _)) in enumerate(pairwise(rows), 2):
        if is_number(a) and is_number(b) and float(b) <= float(a):
            return tr(
                "Row {0}: {1} comes after {2}. Each value of the first column has to be larger "
                "than the one before."
            ).format(place, b, a)
    return ""


def is_parameter(value: Any) -> bool:
    """Whether a cell of the model is a parameter, or is worked out of some: ``$k``."""
    return isinstance(value, str) and value.lstrip().startswith("$")


def is_number(text: str) -> bool:
    """Whether a text is a number with a decimal point, or none."""
    return "," not in text and _NUMBER.match(text) is not None


# ------------------------------------------------------------------ from a text
def read_file(path: Path, first: Variable, second: Variable) -> Pasted:
    """Read two columns of a CSV or text file.

    Raises
    ------
    TableError
        If it cannot be read, or not for certain.
    """
    try:
        if path.stat().st_size > MOST_BYTES:
            raise TableError(tr("{0} is too large for a table.").format(path.name))
        data = path.read_bytes()
    except OSError as error:
        raise TableError(
            tr("{0} cannot be read: {1}").format(path.name, error.strerror or error)
        ) from error
    return read_text(_decoded(data, path.name), first, second, from_file=True)


def _decoded(data: bytes, name: str) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            data = b"\0"
    if b"\0" in data or data.startswith(b"PK\x03\x04"):
        raise TableError(
            tr("{0} is not a text file. In the spreadsheet, save it as CSV.").format(name)
        )
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


@dataclass(frozen=True, slots=True)
class _Line:
    number: int
    cells: tuple[str, ...]


def read_text(text: str, first: Variable, second: Variable, *, from_file: bool = False) -> Pasted:
    r"""Read two columns of numbers, with or without a header that says their units.

    Parameters
    ----------
    text : str
        The cells copied from a spreadsheet, or what a file has.
    first, second : Variable
        What each column is, with its SI unit.
    from_file : bool, optional
        Whether a comma may separate the columns: in what is pasted ``0,300`` may be one number.

    Raises
    ------
    TableError
        If something cannot be read, or can be in two ways.

    Examples
    --------
    >>> heat = Variable("temperature", "Temperature", "K"), Variable("value", "k", "W/(m*K)")
    >>> read_text("T (°C)\tk (W/(m*K))\n20\t0,5\n30\t0,7", *heat)
    Pasted(rows=(('20', '0.5'), ('30', '0.7')), units=('degC', 'W/(m*K)'))
    """
    lines = _lines(text, from_file=from_file)
    start = next((i for i, line in enumerate(lines) if _is_data(line)), None)
    if start is None:
        raise TableError(tr("There are no two columns of numbers here."))
    units = _units(lines[:start], (first, second))
    rows, comma = [], _comma_is_decimal(lines[start:])
    for line in lines[start:]:
        if len(line.cells) != 2:
            raise TableError(_miscounted(line))
        found = []
        for column, cell in enumerate(line.cells):
            number, unit = _number(cell, line.number, comma=comma)
            found.append(number)
            if unit:
                units[column] = _same_unit(units[column], unit, line, (first, second)[column])
        rows.append((found[0], found[1]))
        if len(rows) > MOST_ROWS:
            raise TableError(
                tr("There are more than {0} rows: take fewer points.").format(MOST_ROWS)
            )
    if len(rows) < 2:
        raise TableError(tr("A table needs two rows or more."))
    for (a, _), (b, _), line in zip(rows, rows[1:], lines[start + 1 :], strict=False):
        if float(b) <= float(a):
            raise TableError(
                tr(
                    "Line {0}: {1} comes after {2}. Each value of the first column has to be "
                    "larger than the one before."
                ).format(line.number, b, a)
            )
    return Pasted(tuple(rows), (units[0], units[1]))


def _lines(text: str, *, from_file: bool) -> list[_Line]:
    """Split a text in cells; the numbers of the lines are those of the text."""
    written = [line.translate(_SPACES) for line in text.lstrip("\ufeff").splitlines()]
    separator = ""
    if written and (given := re.match(r"(?i)\s*sep=(.)\s*$", written[0])):
        separator, written[0] = given[1], ""
    numbered = [(i, line) for i, line in enumerate(written, 1) if line.strip(" \t;,")]
    if not numbered:
        raise TableError(tr("There is nothing to read."))
    data = [line for _, line in numbered if line.strip()[0].isdigit() or line.strip()[0] in "+-.,"]
    sample = data or [line for _, line in numbered]
    if not separator:
        separator = _separator(sample, from_file=from_file)
    found = []
    for number, line in numbered:
        bare = line.lstrip("# ") if line.lstrip().startswith("#") else line
        cells = _split(bare, separator)
        while cells and not cells[-1]:
            cells.pop()
        if cells:
            found.append(_Line(number, tuple(cells)))
    return found


def _separator(lines: Sequence[str], *, from_file: bool) -> str:
    for each in ("\t", ";"):
        if any(each in line for line in lines):
            return each
    if not any("," in line for line in lines):
        return " "
    if all(re.match(r"\s*\S+\s+\S+\s*$", line) for line in lines):
        # 0,5 1,5: the space separates; but not in 0.5, 1.5.
        return "," if all(re.match(r"\s*[^\s,]+,\s+[^\s,]+\s*$", line) for line in lines) else " "
    if from_file or any('"' in line for line in lines) or any("." in line for line in lines):
        return ","
    raise TableError(
        tr(
            "The comma may be of a decimal or between two columns. Copy the two columns from the "
            "spreadsheet, or put a tab or a semicolon between them."
        )
    )


def _split(line: str, separator: str) -> list[str]:
    if separator == " ":
        cells = re.split(r"\s{2,}", line.strip())
        if len(cells) != 2:
            plain = line.split()
            named = re.findall(r"[^()\[\]]+?\s*[(\[].*?[)\]](?=\s|$)", line)
            cells = named if len(named) == 2 and not _is_number(plain[0]) else plain
        return [cell.strip() for cell in cells]
    return [cell.strip() for cell in next(csv.reader([line.strip(" ")], delimiter=separator), [])]


def _is_number(cell: str) -> bool:
    return bool(_NUMBER.match(cell) or _GROUPED.match(cell))


def _is_data(line: _Line) -> bool:
    """Whether the rows start here: the first cell, or the second, is a number."""
    return any(_with_unit(cell) is not None for cell in line.cells[:2])


def _with_unit(cell: str) -> tuple[str, str] | None:
    """Split ``20,5 °C`` into its number, as written, and its unit."""
    found = re.match(r"([+-]?[\d.,]+(?:[eE][+-]?\d+)?)\s*(.*)$", cell.translate(_POWERS))
    if found is None or not _is_number(found[1]) or found[2][:1].isdigit():
        return None
    return found[1], unit_in_file(found[2].strip())


def _comma_is_decimal(lines: Sequence[_Line]) -> bool:
    """Whether the numbers have a decimal comma; refuse those that may be read in two ways."""
    commas: list[tuple[_Line, str]] = []
    points: list[tuple[_Line, str]] = []
    for line in lines:
        for cell in line.cells:
            split = _with_unit(cell)
            if split is None:
                continue
            number = split[0]
            if number.count(",") + number.count(".") > 1:
                raise TableError(
                    tr(
                        'Line {0}: write "{1}" without separating the thousands, with only the '
                        "decimal comma or point."
                    ).format(line.number, number)
                )
            if "," in number:
                commas.append((line, number))
            elif "." in number:
                points.append((line, number))
    if commas and points:
        raise TableError(
            tr(
                'Line {0} has "{1}" and line {2} has "{3}": use only the comma or only the point '
                "for decimals."
            ).format(commas[0][0].number, commas[0][1], points[0][0].number, points[0][1])
        )
    if commas and all(_THOUSANDS.match(number) for _, number in commas):
        line, number = commas[0]
        raise TableError(
            tr('Line {0}: "{1}" may be {2} or {3}. Write it with a decimal point.').format(
                line.number, number, number.replace(",", "."), number.replace(",", "")
            )
        )
    return bool(commas)


def _number(cell: str, line: int, *, comma: bool) -> tuple[str, str]:
    """Return a cell as a number with a decimal point, and the unit beside it."""
    if not cell:
        raise TableError(tr("Line {0} needs both values.").format(line))
    split = _with_unit(cell)
    if split is None:
        raise TableError(tr('Line {0}: "{1}" is not a number.').format(line, cell))
    return (split[0].replace(",", ".") if comma else split[0]), split[1]


def _miscounted(line: _Line) -> str:
    if len(line.cells) < 2:
        return tr("Line {0} needs both values.").format(line.number)
    return tr("Line {0} has {1} columns: take only the two of the table.").format(
        line.number, len(line.cells)
    )


def _same_unit(before: str | None, unit: str, line: _Line, column: Variable) -> str:
    if before is not None and unit != before:
        raise TableError(
            tr("Line {0} is in {1}, and what comes before it in {2}.").format(
                line.number, unit, before or tr("no unit")
            )
        )
    return _checked(unit, line.number, column)


def _units(header: Sequence[_Line], columns: Sequence[Variable]) -> list[str | None]:
    """Return the unit that the lines before the numbers give each column."""
    units: list[str | None] = [None, None]
    for line in header:
        if len(line.cells) != 2:
            continue  # a title, a comment
        for place, (cell, column) in enumerate(zip(line.cells, columns, strict=True)):
            inside = _bracketed(cell)
            fit = [u for u in (inside, cell or None) if u is not None]
            fit = [u for u in fit if fits(_plain_unit(u), column.unit)]
            if fit:  # in brackets after the name, or alone in a line under the names
                units[place] = _plain_unit(fit[0])
            elif inside is not None:
                units[place] = _checked(inside, line.number, column)
    return units


def _bracketed(cell: str) -> str | None:
    """Return what the last pair of brackets of a header has: its unit."""
    cell = cell.strip()
    if not cell.endswith((")", "]")):
        return None
    depth = 0
    for place in range(len(cell) - 1, -1, -1):
        depth += (cell[place] in ")]") - (cell[place] in "([")
        if depth == 0:
            return cell[place + 1 : -1].strip() if _LAST_BRACKET.match(cell[place]) else None
    return None


def _plain_unit(text: str) -> str:
    unit = unit_in_file(text.strip().translate(_POWERS))
    return "" if unit in ("-", "1", "--") else unit


def _checked(text: str, line: int, column: Variable) -> str:
    unit = _plain_unit(text)
    if not fits(unit, column.unit):
        raise TableError(
            tr(
                'Line {0}: "{1}" is not a unit of {2}, which is measured in {3}. Write the unit '
                "in brackets after the name of the column, or nothing."
            ).format(line, text, column.title, column.unit or tr("no unit"))
        )
    return unit

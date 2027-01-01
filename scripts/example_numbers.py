r"""Run the examples and check the numbers that their READMEs promise (test R8).

    python scripts/example_numbers.py list
    python scripts/example_numbers.py run --work WORK            # with the Omphys of this Python
    python scripts/example_numbers.py run --work WORK --only 'thermal.*' --part 1/3
    python scripts/example_numbers.py check --work WORK          # what was run before, again

The numbers are in ``benchmarks/example_numbers.yaml``, which says how to write one. Each has the
text of the README it comes from, so that a change of one without the other fails
``scripts/tests/test_example_numbers.py``, which needs no engine. What is accepted is half a unit
of the last digit that the README prints; a number that needs more has the reason beside it.

``run`` copies the folder of each example to ``WORK/runs/<name>``, solves it there and leaves the
results in ``WORK/out/<name>``. The engine and the names of the numbers are those of
``result_baseline.py``.
"""

from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import os
import re
import shutil
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from fnmatch import fnmatchcase
from pathlib import Path
from types import ModuleType
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / "benchmarks" / "example_numbers.yaml"
INDEX = "examples/README.md"
SECONDS = 2400
"""Time limit of one run; the longest example takes about five minutes."""


def _load(file: Path) -> ModuleType:
    """Import a script of the repository, which is in no package."""
    if file.stem in sys.modules:
        return sys.modules[file.stem]
    spec = importlib.util.spec_from_file_location(file.stem, file)
    if spec is None or spec.loader is None:
        raise ImportError(str(file))
    module = importlib.util.module_from_spec(spec)
    sys.modules[file.stem] = module
    spec.loader.exec_module(module)
    return module


baseline = _load(ROOT / "scripts" / "result_baseline.py")


# ------------------------------------------------------------------------------- the table
@dataclass(frozen=True)
class Number:
    """A number of a README, where it is in the results, and what is accepted."""

    value: str
    """With its unit, and with the digits that the README prints."""
    says: str
    """Text of the README that has the number."""
    read: Any
    """A reading, or the names of several for ``formula``."""
    origin: str
    """What the number of the README is: a closed form, a published value, an earlier run."""
    formula: str = ""
    tolerance: str = ""
    """With its unit. Empty for half a unit of the last digit of ``value``."""
    why: str = ""
    """Why ``tolerance`` is not that."""
    readme: str = ""
    """The file that says it, if not the README beside the model."""

    @property
    def digits(self) -> str:
        """The number without its sign and its power of ten, as it is in the text."""
        return _split(self.value)[0].lstrip("+-").lower().partition("e")[0]


@dataclass(frozen=True)
class Run:
    """One command on an example, perhaps with something changed in the model."""

    name: str
    model: str
    command: str = "run"
    set: Mapping[str, str] = field(default_factory=dict)
    replace: Mapping[str, str] = field(default_factory=dict)
    """Text of the model to change, as the README tells to; each is there exactly once."""
    needs: str = ""
    """A package that the locked environment does not have."""
    numbers: tuple[Number, ...] = ()

    @property
    def readme(self) -> str:
        """The README of the example, in the repository."""
        return f"{self.model.rpartition('/')[0]}/README.md"


def _split(text: str) -> tuple[str, str]:
    found = re.fullmatch(r"\s*([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*(.*?)\s*", text)
    if found is None:
        raise ValueError(f"no number with its unit: {text!r}")
    return found[1], found[2]


def read_table(file: Path = TABLE) -> tuple[list[Run], dict[str, str]]:
    """Return the runs, and the examples that another workflow checks, with the reason."""
    table = yaml.safe_load(file.read_text(encoding="utf-8"))
    runs = []
    for name, entry in table["runs"].items():
        given = dict(entry)
        origin = given.pop("origin", "")
        numbers = tuple(
            Number(**{"origin": origin, **n, "value": str(n["value"])})
            for n in given.pop("numbers")
        )
        changed = {k: str(v) for k, v in given.pop("set", {}).items()}
        runs.append(Run(name=name, set=changed, numbers=numbers, **given))
    return runs, table["elsewhere"]


def accepted(number: Number) -> float:
    """Return the largest difference accepted, in the unit of the value."""
    digits, unit = _split(number.value)
    if number.tolerance:
        given, other = _split(number.tolerance)
        if other != unit.replace("degC", "K"):
            raise ValueError(f"{number.value}: write the tolerance in the unit of the value")
        return float(given)
    return 0.5 * 10.0 ** int(Decimal(digits).as_tuple().exponent)


# ----------------------------------------------------------------------------- the results
@dataclass(frozen=True)
class Results:
    """What a run wrote."""

    folder: Path
    numbers: Mapping[str, list[Any]]
    manifest: Mapping[str, Any]
    printed: str


def results_of(folder: Path) -> Results:
    """Read the results of a run or of a sweep."""
    numbers: dict[str, list[Any]] = {}
    manifest: dict[str, Any] = {}
    if (folder / "manifest.json").exists():
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        numbers = baseline.manifest_numbers(manifest) | baseline.history_numbers(folder)
    if (folder / "sweep.json").exists():
        summary = json.loads((folder / "sweep.json").read_text(encoding="utf-8"))
        numbers |= baseline.sweep_numbers(summary)
    return Results(folder, numbers, manifest, (folder / "printed.txt").read_text(encoding="utf-8"))


def _same(text: str, wanted: object) -> bool:
    if isinstance(wanted, str):
        return text == wanted
    return math.isclose(float(text), float(str(wanted)), rel_tol=1e-6, abs_tol=1e-12)


def _unit(column: str) -> str:
    """Return the unit at the end of the name of a column, as in ``velocity[0] [m/s]``."""
    found = re.search(r"\[([^\[\]]*)\]$", column)
    return found[1] if found else "1"


def _from_file(results: Results, reading: Mapping[str, Any]) -> tuple[float, str]:
    """Return a value of a table: of one row, the largest or smallest, or where it is."""
    with (results.folder / reading["file"]).open(encoding="utf-8", newline="") as stream:
        rows = [
            row
            for row in csv.DictReader(stream)
            if all(_same(row[name], wanted) for name, wanted in reading.get("at", {}).items())
        ]
    column, take = reading["column"], reading.get("take", "")
    if not rows or (not take and len(rows) > 1):
        raise ValueError(f"{len(rows)} rows of {reading['file']} at {reading.get('at')}")
    values = [float(row[column]) for row in rows]
    unit = rows[0]["unit"] if column == "value" else _unit(column)
    if take in {"max", "min"}:
        return (max if take == "max" else min)(values), unit
    if take == "mean":
        return sum(values) / len(values), unit
    if take.startswith("where "):  # where max x [m]
        _, which, other = take.split(" ", 2)
        row = rows[values.index((max if which == "max" else min)(values))]
        return float(row[other]), _unit(other)
    if take.startswith("when "):  # when 333.15 time [s]: the first crossing, in a straight line
        _, level, other = take.split(" ", 2)
        for (a, x), (b, y) in zip(
            [(v - float(level), float(r[other])) for v, r in zip(values, rows, strict=True)],
            [(v - float(level), float(r[other])) for v, r in zip(values, rows, strict=True)][1:],
            strict=False,
        ):
            if a * b <= 0 and a != b:
                return x + (y - x) * a / (a - b), _unit(other)
        raise ValueError(f"{column} does not cross {level}")
    if take:
        raise ValueError(f"unknown: take: {take}")
    return values[0], unit


def _vortices(results: Results, reading: Mapping[str, Any]) -> float:
    """Return a coefficient of the vortex street, measured as the benchmark measures it."""
    import numpy as np

    folder = ROOT / "benchmarks" / "validation" / "cylinder_vortex_shedding"
    compare = _load(folder / "compare.py")
    times, drag, lift = compare.read(results.folder / reading["file"], reading["boundary"])
    kept = times >= times[-1] - 1.2  # three periods, as in the benchmark
    found = compare.measure(times[kept], drag[kept], lift[kept], np.zeros(int(kept.sum())))
    return float(found[reading["vortices"]])


def quantity_of(results: Results, reading: Any) -> Any:
    """Return what a reading finds, as a quantity with its unit.

    Parameters
    ----------
    results : Results
        Those of the run.
    reading : str or mapping
        The name of a number, as in ``benchmarks/compatibility``, or a quantity; or a mapping with
        ``file`` and ``column``, with ``manifest`` or with ``printed``.
    """
    import pint

    units = pint.get_application_registry()
    if isinstance(reading, str):
        if reading in results.numbers:
            value, unit = results.numbers[reading][:2]
        else:
            try:
                text, unit = _split(reading)
            except ValueError:
                raise ValueError(f"no number {reading!r} in the results") from None
            value = float(text)
    elif "vortices" in reading:
        value, unit = _vortices(results, reading), ""
    elif "file" in reading:
        value, unit = _from_file(results, reading)
    elif "manifest" in reading:
        found: Any = results.manifest
        for key in str(reading["manifest"]).split("."):
            found = found[int(key)] if isinstance(found, list) else found[key]
        value, unit = float(found), reading.get("unit", "")
    else:
        match = re.search(reading["printed"], results.printed)
        if match is None:
            raise ValueError(f"the run did not print {reading['printed']!r}")
        value, unit = float(match[1]), reading.get("unit", "")
    return units.Quantity(value, "" if unit == "1" else unit)


def value_of(results: Results, number: Number) -> float:
    """Return what the results have for a number, in the unit of the README."""
    import pint

    unit = _split(number.value)[1]
    if number.formula:
        names = {name: quantity_of(results, one) for name, one in number.read.items()}
        names |= {"abs": abs, "max": max, "min": min, "pi": math.pi}
        # the formulas are those of a file of the repository
        found = eval(number.formula, {"__builtins__": {}}, names)
        if not isinstance(found, pint.Quantity):
            found = pint.get_application_registry().Quantity(found, "")
    else:
        found = quantity_of(results, number.read)
    return float(found.to("" if unit in {"", "1"} else unit).magnitude)


@dataclass(frozen=True)
class Verdict:
    """What a run gives for a number."""

    run: str
    number: Number
    found: float | None = None
    problem: str = ""

    @property
    def ok(self) -> bool:
        """Whether the value is the one of the README."""
        if self.found is None:
            return False
        wanted = float(_split(self.number.value)[0])
        # a value on the edge, as 0.25 for 0.2 or 0.3, is not decided by its last bit
        return abs(self.found - wanted) <= accepted(self.number) * (1 + 1e-9)


def status_of(work: Path, run: Run) -> dict[str, Any]:
    """Return how a run ended."""
    file = work / "out" / run.name / "status.json"
    told: dict[str, Any] = json.loads(file.read_text(encoding="utf-8"))
    return told


def check(run: Run, work: Path) -> list[Verdict]:
    """Compare what a run left in ``work`` with its numbers."""
    folder = work / "out" / run.name
    status = status_of(work, run)
    if status["status"] != "done":
        why = f"{status['status']}: {status['message'].strip().splitlines()[-1:]}"
        return [Verdict(run.name, number, problem=why) for number in run.numbers]
    results = results_of(folder)
    verdicts = []
    for number in run.numbers:
        try:
            verdicts.append(Verdict(run.name, number, value_of(results, number)))
        except (ArithmeticError, LookupError, OSError, TypeError, ValueError) as error:
            problem = f"{type(error).__name__}: {error}"
            verdicts.append(Verdict(run.name, number, problem=problem))
    return verdicts


# ----------------------------------------------------------------------------------- a run
def changed(text: str, run: Run) -> str:
    """Return a model with the texts of ``run.replace`` changed."""
    for old, new in run.replace.items():
        if text.count(old) != 1:
            raise ValueError(f"{run.name}: {old!r} is {text.count(old)} times in {run.model}")
        text = text.replace(old, new)
    return text


def solve(run: Run, work: Path, limit: int = SECONDS) -> dict[str, Any]:
    """Run an example on a copy of its folder; what it printed stays beside the results."""
    folder, out = work / "runs" / run.name, work / "out" / run.name
    for old in (folder, out):
        shutil.rmtree(old, ignore_errors=True)
    source = ROOT / run.model
    shutil.copytree(source.parent, folder, ignore=shutil.ignore_patterns("results"))
    out.mkdir(parents=True)
    model = folder / source.name
    model.write_text(changed(source.read_text(encoding="utf-8"), run), encoding="utf-8")
    arguments = ["-m", "omphys", run.command, source.name]
    arguments += [part for k, v in run.set.items() for part in ("--set", f"{k}={v}")]
    if run.command != "verify":  # it writes nothing
        arguments += ["-o", str(out)]
    outcome = baseline.Engine(work).python(arguments, f"runs/{run.name}", limit)
    (out / "printed.txt").write_text(outcome.output + outcome.errors, encoding="utf-8")
    status = "done" if outcome.code == 0 else f"failed with {outcome.code}"
    told = {
        "status": status,
        "seconds": round(outcome.seconds, 1),
        "message": outcome.errors[-2000:] if outcome.code else "",
    }
    (out / "status.json").write_text(json.dumps(told, indent=1) + "\n", encoding="utf-8")
    return told


def report(verdicts: Sequence[Verdict]) -> str:
    """Return the verdicts as a Markdown table, the numbers that differ first."""
    lines = [
        "| Example | README | Found | Accepted | |",
        "| --- | --- | --- | --- | --- |",
    ]
    for v in sorted(verdicts, key=lambda v: v.ok):
        unit = _split(v.number.value)[1]
        found = v.problem.replace("|", "/") if v.found is None else f"{v.found:.6g} {unit}"
        verdict = "ok" if v.ok else "**differs**"
        limit = f"{accepted(v.number):.2g} {unit.replace('degC', 'K')}"
        lines.append(f"| {v.run} | {v.number.value} | {found} | {limit} | {verdict} |")
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- the command
def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("command", choices=("list", "run", "check"))
    parser.add_argument("--work", type=Path, help="folder for the copies and the results")
    parser.add_argument("--only", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--skip", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--part", type=baseline._part, default=(1, 1), metavar="N/PARTS")
    parser.add_argument("--summary", type=Path, help="file to add the table to, as Markdown")
    options = parser.parse_args(argv)
    if options.command != "list" and options.work is None:
        parser.error("give --work")
    return options


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    options = _arguments(argv)
    runs, elsewhere = read_table()
    chosen = [
        run
        for run in runs
        if (not options.only or any(fnmatchcase(run.name, p) for p in options.only))
        and not any(fnmatchcase(run.name, p) for p in options.skip)
    ][options.part[0] - 1 :: options.part[1]]
    if options.command == "list":
        for run in chosen:
            needs = f"  (needs {run.needs})" if run.needs else ""
            print(f"{run.name}  {run.command}, {len(run.numbers)} numbers{needs}")
        for name, where in elsewhere.items():
            print(f"{name}  not here: {where}")
        return 0
    work = options.work.resolve()
    verdicts = []
    for count, run in enumerate(chosen, 1):
        if options.command == "run":
            work.mkdir(parents=True, exist_ok=True)
            told = solve(run, work)
            print(f"{count}/{len(chosen)} {run.name}: {told['status']}, {told['seconds']} s")
            sys.stdout.flush()
        verdicts += check(run, work)
    failed = [run.name for run in chosen if status_of(work, run)["status"] != "done"]
    text = report(verdicts)
    print(text)
    if options.summary:
        with options.summary.open("a", encoding="utf-8") as stream:
            stream.write(text)
    wrong = [v for v in verdicts if not v.ok]
    print(f"{len(verdicts) - len(wrong)} of {len(verdicts)} numbers are those of the READMEs")
    for name in failed:
        print(f"{name}: did not run")
    if os.environ.get("GITHUB_ACTIONS"):
        for v in wrong:
            found = v.problem or f"{v.found:.6g}"
            print(f"::error title={v.run}::the README says {v.number.value}, the run {found}")
    return 1 if wrong or failed else 0


if __name__ == "__main__":
    sys.exit(main())

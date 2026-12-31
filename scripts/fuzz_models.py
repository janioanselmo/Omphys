r"""Spoil the example models at random and see that nothing breaks the reader (test B5).

    uv run python scripts/fuzz_models.py --minutes 30              # new seeds, for a weekly run
    uv run python scripts/fuzz_models.py --seed 7 --cases 500      # the same files every time
    uv run python scripts/fuzz_models.py --repeat thermal/fin_bar 7    # one file again
    uv run python scripts/fuzz_models.py --repeat thermal/fin_bar 7 --keep spoiled.yaml

Each case is an example and a seed: the seed picks one to three changes (types, keys, units,
numbers, references, nesting, indentation, bytes). ``omphys validate``, ``omphys migrate`` and the
document of the window must then end with a valid model or with problems that have a message and a
place: never an exception, never more than 10 s, never more than 1.5 GB, and never a changed file.

The cases run in a process of their own, which is stopped when it goes over a limit. A failure is
shown with the fewest of its changes that still give it, as a diff, and the command that repeats
it. Exits with 1 if anything failed.
"""

from __future__ import annotations

import argparse
import ctypes
import difflib
import json
import os
import queue
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import warnings
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SECONDS = 10.0
"""The most that a file may take."""
MEGABYTES = 1500
"""The most memory that the process of the cases may take."""
START_SECONDS = 180.0
"""The most that the process may take to start: it reads every module."""

WAITING = ("document.py:",)
"""Where in the window a known failure is: the reader of the editor lets errors that are not of
YAML through. They are counted, not reported; empty this when the ticket closes."""

_PYTHON = re.compile(
    r"Traceback|object at 0x|NoneType|<class |<function |\bunhashable\b|has no attribute"
    r"|not supported between|unsupported operand|positional argument|unexpected keyword"
    r"|\b(?:Type|Value|Key|Index|Attribute|Recursion|Overflow|ZeroDivision|Memory|Unicode\w*)"
    r"Error\b"
)
"""What a message says when it is the text of a Python error."""


# ------------------------------------------------------------------------------ what is written
def _nested(depth: int) -> str:
    return "[" * depth + "]" * depth


NUMBERS = (
    ".nan", ".inf", "-.inf", "0", "-1", "-3.5", "1e308", "-1e308", "1.0e-320", "1.0e+999",
    "1000000000", "1" + "0" * 400, "9" * 5000, "0x1F", "0b2", "1_000", "1,5", "1.5.2", "12:30:45",
    "true", "null", "~", "2026-12-31", "2026-13-45", "2026-12-31 25:61:00",
)  # fmt: skip
AMOUNTS = ("1", "-1", "0", "nan", "inf", "-inf", "1e400", "1e-400", "1,5", "1.5.2", "1e", "", "٣")
UNITS = (
    "K", "degC", "m", "mm", "kg", "s", "Pa", "W/(m*K)", "rad", "%", "bananas", "m/0", "1/(",
    "m**m",
    "K**-999999999", "m**9**9", "m^1e9", "°C", "Ω", "µm", "m m", "delta_degC", "mm mm mm", "1",
    "dB",
    "__class__", "m;", "m\\0", "9**9**9**9", "m**9**9**9", "m*(((", "m" * 3000, "m" + "*m" * 3000,
)  # fmt: skip
TEXTS = (
    "''", "' '", "nothing_like_this", "não_há", "日本 ü", '"\\0"', '"a\\ab\\e[31m"', '"\\ud800"',
    '"a\\nb"', '"\\u2028"', "a.b", "a b", "../../..", "CON", '"C:\\\\x\\0y"', "/", "$x", "$", "$(",
    "$(1/0)", "$(9**9**9**9)", "$(2**99999999)", "$(1[m]+1[s])", "$(-1**0.5)", "$((-1)**0.5)",
    "$(" + "(" * 300 + "1" + ")" * 300 + ")", "$(__import__('os'))", "${x}", "x" * 100_000,
)  # fmt: skip
EXPRESSIONS = (
    "1/0", "0/0", "9**9**9**9", "10.0**400", "x**x**x", "((((", "sin()", "sin(1,2,3)", "T[K][K]",
    "x if y else z", "lambda: 0", "[x for x in y]", "0.1[", "x[0]", "x[", "'a'*10**9",
    "(1[m])**1e9",
    "(2[m])**x", "x.__class__", "not x", "x<y<z", "a:=1", "", " ", "\\n", "sqrt(-1)", "log(0)",
    "1[bananas]", "1[m]+1[s]", "nothing(x)", "é", "x\\0", "t t", "1e999", "abs", "if(x>0,1)",
    "-" * 3000 + "1", "1" + "+1" * 3000, "(" * 150 + "1" + ")" * 150, "f'{x}'", "*x", "**", "#",
)  # fmt: skip
SHAPES = (
    "[]", "{}", "[[]]", "[null]", "[{}]", "{a: }", "{1: 2}", "{null: 1}", "{true: 1}", "{[a]: 1}",
    "{? {a: 1} : 2}", "{1.5: x}", "{'': 1}", "&a [*a]", "&a {b: *a}", "*nothing", "{<<: 3}",
    "{<<: [1, 2]}", "{<<: {a: 1}, a: 2}", "!!python/object:os.system x", "!!int x", "!!float abc",
    "!!binary é", "!!binary a", "!!set {a, b}", "!!omap [a: 1]", "!!omap 3", "!!pairs [a: 1]",
    "!!timestamp x", "!!bool x", "!!null x", "!!str 3", "!!seq x", "!!map [a]", "!nothing x",
    _nested(40), _nested(400), _nested(5000), "{a: " * 60 + "1" + "}" * 60,
    "[" + "1, " * 5000 + "]",
)  # fmt: skip
CONTROLS = ("\0", "\x07", "\x1b", "\x7f", "\x85", "\u2028", "\ufeff", "\ufffe", "\t", "\r", "\x0c")

_AMOUNT = re.compile(r"\s*([-+]?[\d.]+(?:[eE][-+]?\d+)?)\s*(.*)", re.DOTALL)


def _quoted(text: str) -> str:
    """Return a text between double quotes; its escapes are those of YAML."""
    return '"' + text.replace('"', '\\"') + '"'


# ------------------------------------------------------------------------------ where it goes
@dataclass(frozen=True)
class Place:
    """An entry of a map or an item of a list, as places in the text."""

    path: str
    start: int
    """Where the entry starts: its key, or the item."""
    key_end: int
    value: int
    end: int
    column: int
    flow: bool
    parent_flow: bool
    scalar: str | None
    is_item: bool


def places(text: str) -> list[Place]:
    """Return every entry of a YAML text; none if it cannot be read."""
    try:
        root = yaml.compose(text, Loader=yaml.SafeLoader)
    except (yaml.YAMLError, RecursionError, ValueError):
        return []
    found: list[Place] = []
    seen: set[int] = set()

    def end_of(node: Any) -> int:
        first, last = node.start_mark.index, node.end_mark.index
        return first + len(text[first:last].rstrip())

    def add(path: str, first: Any, node: Any, parent: Any, is_item: bool) -> None:
        scalar = isinstance(node, yaml.ScalarNode)
        found.append(
            Place(
                path,
                first.start_mark.index,
                first.end_mark.index,
                node.start_mark.index,
                end_of(node),
                first.start_mark.column,
                scalar or bool(node.flow_style),
                bool(parent.flow_style),
                node.value if scalar else None,
                is_item,
            )
        )

    stack = [(root, "")] if root is not None else []
    while stack:
        node, path = stack.pop()
        if id(node) in seen:  # an alias
            continue
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                where = f"{path}.{key.value}".lstrip(".")[:200]
                add(where, key, value, node, False)
                stack.append((value, where))
        elif isinstance(node, yaml.SequenceNode):
            for i, item in enumerate(node.value):
                add(f"{path}[{i}]", item, item, node, True)
                stack.append((item, f"{path}[{i}]"))
    return sorted(found, key=lambda p: (p.start, p.end))


_places = cache(places)

# ------------------------------------------------------------------------------ the changes
Change = Callable[[random.Random, str, Sequence[Place]], str]


def _put(text: str, start: int, end: int, new: str) -> str:
    return text[:start] + new + text[end:]


def _any_value(rng: random.Random, place: Place) -> str:
    """Return a value to write where another was, likelier of the same kind."""
    pool = rng.choice((NUMBERS, TEXTS, SHAPES, "units", "units", "expression"))
    if pool == "expression":
        return "{expression: " + _quoted(rng.choice(EXPRESSIONS)) + "}"
    if pool == "units":
        return _quoted(f"{rng.choice(AMOUNTS)} {rng.choice(UNITS)}")
    return str(rng.choice(pool))


def replace_value(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Write another value, of any type."""
    place = rng.choice(found)
    return _put(text, place.value, place.end, _any_value(rng, place))


def spoil_scalar(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Change a number, a unit, a reference or an expression into one like it."""
    place = rng.choice([p for p in found if p.scalar is not None] or found)
    old = place.scalar or ""
    parts = _AMOUNT.fullmatch(old)
    if place.path.endswith(("expression", "solution", "rate", "maximum")):
        new = _quoted(rng.choice(EXPRESSIONS))
    elif parts is not None and parts[2]:
        amount, unit = parts.groups()
        pair = rng.choice(((rng.choice(AMOUNTS), unit), (amount, rng.choice(UNITS)), (amount, "")))
        new = _quoted(" ".join(pair))
    elif parts is not None:
        new = rng.choice(NUMBERS)
    else:
        new = rng.choice((*TEXTS, old + "x", old.upper() or "X", _quoted(old + " ")))
    return _put(text, place.value, place.end, new)


def remove_entry(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Remove a key with its value, or an item."""
    place = rng.choice(found)
    end = place.end
    if place.parent_flow and (comma := re.match(r"\s*,\s*", text[end:])):
        end += comma.end()
    elif place.is_item and not place.parent_flow:
        return _put(text, place.start, end, "")
    return _put(text, place.start, end, "")


def repeat_entry(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Write an entry twice, or many times, with the same key or another."""
    place = rng.choice(found)
    times = rng.choice((1, 1, 1, 200))
    key, rest = text[place.start : place.key_end], text[place.key_end : place.end]
    other = rng.random() < 0.5 and not place.is_item
    gap = ", " if place.parent_flow else "\n" + " " * place.column
    if place.is_item and not place.parent_flow:
        gap = "\n" + " " * max(place.column - 2, 0) + "- "
    more = "".join((f"{key}_{i}" if other else key) + rest + gap for i in range(times))
    return _put(text, place.start, place.start, more)


def rename_key(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Give a key another name."""
    place = rng.choice([p for p in found if not p.is_item] or found)
    old = text[place.start : place.key_end]
    letters = list(old)
    rng.shuffle(letters)
    other = rng.choice(found)
    new = rng.choice(
        (
            old + "x", old[:-1] or "x", old.upper(), "".join(letters), "é", "1", "null", "true",
            "''",
            '"a.b"', '"\\0"', "[a, b]", "2026-12-31", "<<", ".nan", "x" * 2000,
            text[other.start : other.key_end],
        )
    )  # fmt: skip
    return _put(text, place.start, place.key_end, new)


def move_value(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Write the value of one place in another."""
    place = rng.choice(found)
    flows = [p for p in found if p.flow]
    source = rng.choice(flows or found)
    return _put(text, place.value, place.end, text[source.value : source.end])


def wrap_value(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Put a value in a list, a map or quotes."""
    place = rng.choice([p for p in found if p.flow] or found)
    old = text[place.value : place.end]
    new = rng.choice((f"[{old}]", f"[{old}, {old}]", f"{{value: {old}}}", f"{{x: {old}}}"))
    if place.scalar is not None and rng.random() < 0.3:
        new = _quoted(place.scalar.replace("\\", "\\\\"))
    return _put(text, place.value, place.end, new)


def spoil_lines(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Move, remove, repeat, indent or exchange lines."""
    lines = text.splitlines(keepends=True)
    if not lines:
        return "\n"
    i, j = rng.randrange(len(lines)), rng.randrange(len(lines))
    match rng.randrange(7):
        case 0:
            del lines[i]
        case 1:
            lines.insert(j, lines[i])
        case 2:
            lines[i], lines[j] = lines[j], lines[i]
        case 3:
            lines[i] = " " * rng.randint(1, 5) + lines[i]
        case 4:
            lines[i] = lines[i].removeprefix(" ")
        case 5:
            lines[i] = "\t" + lines[i].lstrip(" ")
        case _:
            lines[i] = lines[i].replace("\n", rng.choice(("\r", "\r\n", "", "\n\n", " #\n")))
    return "".join(lines)


def spoil_characters(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Cut the text, or remove, exchange or insert characters."""
    at = rng.randrange(len(text) + 1)
    match rng.randrange(5):
        case 0:
            return text[:at]
        case 1:
            return text[at:]
        case 2:
            return text[:at] + text[at + rng.randint(1, 30) :]
        case 3:
            return text[:at] + rng.choice(CONTROLS) + text[at:]
        case _:
            return (
                text[:at]
                + rng.choice("{}[]:,&*#?|-<>=!%@`'\"\\ é")
                + text[at + rng.randint(0, 1) :]
            )


def add_text(rng: random.Random, text: str, found: Sequence[Place]) -> str:
    """Add something before or after the whole text."""
    bomb = "\n".join(
        ["b0: &b0 [x, x, x, x, x, x, x, x, x]"]
        + [f"b{i}: &b{i} [" + ", ".join([f"*b{i - 1}"] * 9) + "]" for i in range(1, 9)]
    )
    return rng.choice(
        (
            f"---\n{text}---\nname: second\n", f"{text}...\nmore\n", f"%YAML 9.9\n---\n{text}",
            f"{text}\n{bomb}\n", f"{text}\nstudies: {{}}\n", f"{text}\n{'x: ' * 50}1\n",
            f"\ufeff{text}", text + "\n" * 3000, f"{text}\n" + "- " * 3000 + "1\n",
            f"{text}\nschemas: {{heat: 99, nothing: 1}}\n",
            f"{text}\nparameters: {{x: 1, T: 2 K}}\n",
            f"{text}\nsweep: {{parameters: {{x: {{start: 0, stop: 1, num: 1000000000}}}}}}\n",
            f"{text}\nparameters: {{L: 1 m}}\nsweep: {{parameters: {{L: {{start: 0 m, stop: 1 m, "
            "step: 1e-12 m}}}}\n",
        )
    )  # fmt: skip


CHANGES: dict[str, Change] = {
    c.__name__: c
    for c in (
        replace_value, spoil_scalar, remove_entry, repeat_entry, rename_key, move_value,
        wrap_value,
        spoil_lines, spoil_characters, add_text,
    )
}  # fmt: skip
WEIGHTS = (6, 8, 3, 2, 3, 4, 2, 2, 2, 1)
ENCODINGS = ("utf-16", "utf-32", "latin-1", "broken", "zeros", "empty")


@dataclass(frozen=True)
class Case:
    """An example spoiled by a seed: always the same file.

    ``without`` leaves out some of its changes, to find those that matter.
    """

    example: str
    seed: int
    without: tuple[int, ...] = ()

    def _rng(self, what: object) -> random.Random:
        return random.Random(f"{self.example}/{self.seed}/{what}")

    @property
    def changes(self) -> int:
        """How many changes the seed picks."""
        return self._rng("how many").choice((1, 1, 1, 2, 3))

    @property
    def source(self) -> str:
        """The example as it is."""
        return (EXAMPLES / self.example / "model.yaml").read_text(encoding="utf-8")

    def content(self) -> tuple[bytes, list[str]]:
        """Return the spoiled file and what was done to it."""
        text, done = self.source, []
        for i in range(self.changes):
            rng = self._rng(i)
            if i in self.without:
                continue
            found = _places(text) if i == 0 else places(text)
            names = list(CHANGES) if found else ["spoil_lines", "spoil_characters", "add_text"]
            weights = [w for w, name in zip(WEIGHTS, CHANGES, strict=True) if name in names]
            name = rng.choices(names, weights)[0]
            text = CHANGES[name](rng, text, found)
            done.append(name)
        raw = text.encode("utf-8", "surrogatepass")
        rng = self._rng("bytes")
        if rng.random() < 0.04 and self.changes not in self.without:
            kind = rng.choice(ENCODINGS)
            at = rng.randrange(len(raw) + 1)
            raw = {
                "broken": raw[:at] + bytes(rng.randrange(128, 256) for _ in range(3)) + raw[at:],
                "zeros": raw[:at] + bytes(500),
                "empty": b"",
            }.get(kind) or (b"" if kind == "empty" else text.encode(kind, "replace"))
            done.append(kind)
        return raw, done


def examples() -> list[str]:
    """Return the folder of every example model, below ``examples``."""
    return sorted(p.parent.relative_to(EXAMPLES).as_posix() for p in EXAMPLES.rglob("model.yaml"))


def cases(seed: int, count: int | None = None) -> Iterator[Case]:
    """Give the cases from a seed, the examples in turn."""
    names = examples()
    number = 0
    while count is None or number < count:
        yield Case(names[number % len(names)], seed + number // len(names))
        number += 1


# ------------------------------------------------------------------------------ the check
@dataclass(frozen=True)
class Failure:
    """Something that must not happen to a spoiled file.

    ``mark`` is the same for two failures of the same origin.
    """

    where: str
    mark: str
    detail: str


def _raised(where: str, error: BaseException) -> Failure:
    """Describe an exception by its type and the last lines of Omphys it went through."""
    frames = traceback.extract_tb(error.__traceback__)
    ours = [f for f in frames if "omphys" in Path(f.filename).as_posix().partition("src/")[2]]
    last = f"{Path(ours[-1].filename).name}:{ours[-1].name}" if ours else "?"
    path = " > ".join(f"{Path(f.filename).name}:{f.lineno}" for f in ours[-5:])
    text = f"{type(error).__name__}: {error}"[:400]
    return Failure(where, f"{type(error).__name__} in {last}", f"{text}\n    {path}")


def _message_failures(where: str, problems: Iterable[Any], lines: int) -> Iterator[Failure]:
    """See that each problem has a clear message and a place in the file."""
    for problem in problems:
        text = str(problem)
        said = f"{text[:400]!r}"
        if not problem.message.strip():
            yield Failure(where, "a problem without a message", said)
        elif found := _PYTHON.search(problem.message):
            yield Failure(where, f"a message of Python: {found[0]}", said)
        if problem.line is None:
            yield Failure(where, f"a problem without a line: {problem.message[:40]}", said)
        elif not 1 <= problem.line <= lines + 1:
            yield Failure(where, "a line that the file has not", f"{problem.line}: {said}")
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            yield Failure(where, "a message that cannot be printed", said)


def check_file(path: Path) -> list[Failure]:
    """Validate, migrate and open a file; return what went wrong, not the problems it has."""
    from omphys.interfaces.api import migrate, validate

    before = path.read_bytes()
    lines = len(re.split(rb"\r\n|\r|\n|\xc2\x85|\xe2\x80[\xa8\xa9]", before))
    failures: list[Failure] = []
    too_deep = False
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            report = validate(path)
            if not report.ok and not report.problems:
                failures.append(Failure("validate", "not valid, and no problem", ""))
            told = (*report.problems, *report.warnings)
            failures.extend(_message_failures("validate", told, lines))
            too_deep = any("inside one another" in p.message for p in report.problems)
        except Exception as error:  # noqa: BLE001 (this is what is looked for)
            failures.append(_raised("validate", error))
        try:
            migrated = migrate(path)
            if migrated.written is not None:
                failures.append(Failure("migrate", "a current file was written", ""))
        except Exception as error:  # noqa: BLE001
            failures.append(_raised("migrate", error))
        if not too_deep:  # see WAITING: the window takes many seconds to give up
            failures.extend(_window_failures(path))
    if path.read_bytes() != before:
        failures.append(Failure("file", "the file was changed", ""))
        path.write_bytes(before)
    return failures


def _window_failures(path: Path) -> Iterator[Failure]:
    """Open the file as the window does, without a window, if the window is installed."""
    try:
        from omphys_gui.model.document import ModelDocument
        from omphys_gui.model.outline import outline
    except ImportError:
        return
    try:
        document = ModelDocument.open(path)
    except (OSError, UnicodeDecodeError):  # the window says it
        return
    except Exception as error:  # noqa: BLE001
        yield _raised("window", error)
        return
    try:
        if document.data is not None:
            _ = document.title
            outline(document.data)
    except Exception as error:  # noqa: BLE001
        yield _raised("window", error)


class Bench:
    """A temporary folder with a copy of each example, where the spoiled files are checked."""

    def __init__(self, folder: Path) -> None:
        self._folder = folder

    def check(self, case: Case) -> list[Failure]:
        """Write the file of a case beside the files its example needs, and check it."""
        folder = self._folder / case.example
        if not folder.exists():
            shutil.copytree(EXAMPLES / case.example, folder)
        path = folder / "model.yaml"
        path.write_bytes(case.content()[0])
        return check_file(path)


# ------------------------------------------------------------------------------ the process
def _work(folder: Path) -> None:
    """Check in a folder the cases that come, one a line; say when each starts and ends."""
    out, sys.stdout = sys.stdout, sys.stderr

    def say(**what: Any) -> None:
        print(json.dumps(what), file=out, flush=True)

    bench = Bench(folder)
    first = folder / "first"  # what is read only once does not count
    shutil.copytree(EXAMPLES / examples()[0], first, dirs_exist_ok=True)
    check_file(first / "model.yaml")
    say(ready=os.getpid())
    for line in sys.stdin:
        asked = json.loads(line)
        case = Case(asked["example"], asked["seed"], tuple(asked["without"]))
        say(start=True)
        start = time.perf_counter()
        failures = bench.check(case)
        seconds = time.perf_counter() - start
        say(seconds=seconds, failures=[asdict(f) for f in failures])


def _megabytes(pid: int) -> float:
    """Return the memory that a process takes; 0 where it cannot be read."""
    if sys.platform != "win32":
        try:
            pages = int(Path(f"/proc/{pid}/statm").read_text(encoding="ascii").split()[1])
        except (OSError, IndexError):
            return 0.0
        return pages * 4096 / 1e6

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
            (f"n{i}", ctypes.c_size_t) for i in range(8)
        ]

    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = ctypes.c_void_p(kernel.OpenProcess(0x1000, False, pid))
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
    kernel.CloseHandle(handle)
    return max(counters.n1, counters.n5) / 1e6  # working set, and private memory


class Worker:
    """The process of the cases: started when needed, stopped when it goes over a limit."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._said: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self._pid = 0
        # Here, not in the process: one that is stopped does not clean up.
        self._folder = tempfile.TemporaryDirectory(
            prefix="omphys-fuzz-", ignore_cleanup_errors=True
        )

    def __enter__(self) -> Worker:
        """Give the process, not started yet."""
        return self

    def __exit__(self, *_: object) -> None:
        """Stop the process and remove its folder."""
        self.stop()
        self._folder.cleanup()

    def _start(self) -> subprocess.Popen[str]:
        process = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--work", self._folder.name],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        said: queue.Queue[dict[str, Any] | None] = queue.Queue()

        def listen() -> None:
            assert process.stdout is not None
            for line in process.stdout:
                said.put(json.loads(line))
            said.put(None)

        threading.Thread(target=listen, daemon=True).start()
        self._process, self._said = process, said
        ready = said.get(timeout=START_SECONDS)
        if ready is None:
            raise RuntimeError("the process of the cases did not start; see above")
        self._pid = ready["ready"]
        return process

    def stop(self) -> None:
        """Stop the process."""
        if self._process is None:
            return
        assert self._process.stdin is not None
        self._process.kill()
        self._process.wait()
        self._process = None

    def check(self, case: Case) -> tuple[float, list[Failure]]:
        """Check a case within the limits; return the seconds it took and what went wrong."""
        process = self._process or self._start()
        assert process.stdin is not None
        process.stdin.write(json.dumps(asdict(case)) + "\n")
        process.stdin.flush()
        self._said.get(timeout=START_SECONDS)
        start = time.perf_counter()
        while True:
            try:
                answer = self._said.get(timeout=0.2)
            except queue.Empty:
                seconds, memory = time.perf_counter() - start, _megabytes(self._pid)
                if seconds < SECONDS and memory < MEGABYTES:
                    continue
                self.stop()
                if memory >= MEGABYTES:
                    limit = f"more than {MEGABYTES} MB"
                else:
                    limit = f"more than {SECONDS:g} s"
                detail = f"stopped after {seconds:.1f} s, with {memory:.0f} MB"
                return seconds, [Failure("limits", limit, detail)]
            seconds = time.perf_counter() - start
            if answer is None:
                self.stop()
                return seconds, [Failure("limits", "the process ended by itself", "")]
            return answer["seconds"], [Failure(**f) for f in answer["failures"]]


# ------------------------------------------------------------------------------ the report
def fewest_changes(case: Case, mark: str, worker: Worker) -> Case:
    """Leave out the changes that a failure does not need."""
    for i in range(case.changes + 1):
        fewer = Case(case.example, case.seed, (*case.without, i))
        if fewer.content() != case.content() and any(
            f.mark == mark for f in worker.check(fewer)[1]
        ):
            case = fewer
    return case


def described(case: Case, failure: Failure) -> str:
    """Return a failure with the command that repeats it and the change as a diff."""
    raw, done = case.content()
    old = case.source.splitlines()
    new = raw.decode("utf-8", "backslashreplace").splitlines()
    diff = [
        line if len(line) < 200 else f"{line[:160]} ... ({len(line)} characters)"
        for line in difflib.unified_diff(old, new, lineterm="", n=0)
    ][2:]
    if len(diff) > 24:
        diff = [*diff[:24], f"... ({len(diff)} lines)"]
    left = "".join(f" --without {i}" for i in case.without)
    text = "\n    ".join(line.encode("unicode_escape").decode("ascii") for line in diff)
    return (
        f"{failure.where}: {failure.mark}\n  {failure.detail}\n"
        f"  python scripts/fuzz_models.py --repeat {case.example} {case.seed}{left}\n"
        f"  {', '.join(done)}:\n    {text}"
    )


@dataclass(frozen=True)
class Outcome:
    """What a run found: one text for each origin of a failure."""

    files: int
    waiting: int
    slowest: tuple[float, str]
    failures: tuple[str, ...]


def run(
    chosen: Iterable[Case],
    *,
    seconds: float | None = None,
    most: int = 20,
    tell: Callable[[str], None] | None = None,
) -> Outcome:
    """Check cases until they end, the time is over or ``most`` different failures are found.

    ``tell`` is given the text of each failure as soon as it is found.
    """
    end = None if seconds is None else time.monotonic() + seconds
    files, waiting, slowest = 0, 0, (0.0, "")
    known: dict[str, str] = {}
    with Worker() as worker:
        for case in chosen:
            if (end is not None and time.monotonic() > end) or len(known) >= most:
                break
            took, failures = worker.check(case)
            files += 1
            slowest = max(slowest, (took, f"{case.example} {case.seed}"))
            for failure in failures:
                if failure.where == "window" and any(w in failure.mark for w in WAITING):
                    waiting += 1
                elif failure.mark not in known:
                    known[failure.mark] = ""
                    fewest = fewest_changes(case, failure.mark, worker)
                    known[failure.mark] = described(fewest, failure)
                    if tell is not None:
                        tell(known[failure.mark])
    return Outcome(files, waiting, slowest, tuple(known.values()))


def main(arguments: Sequence[str] | None = None) -> int:
    """Run from the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--seed", type=int, help="the first seed (a new one if left out)")
    parser.add_argument("--cases", type=int, help="how many files")
    parser.add_argument("--minutes", type=float, help="for how long (10, without --cases)")
    parser.add_argument("--most", type=int, default=20, help="stop after so many failures")
    parser.add_argument("--repeat", nargs=2, metavar=("EXAMPLE", "SEED"), help="one file again")
    parser.add_argument("--without", type=int, action="append", default=[], help="leave a change")
    parser.add_argument("--keep", type=Path, help="with --repeat: write the spoiled file here")
    parser.add_argument("--work", type=Path, help=argparse.SUPPRESS)
    asked = parser.parse_args(arguments)
    if asked.work is not None:
        _work(asked.work)
        return 0
    if asked.repeat is not None:
        case = Case(asked.repeat[0], int(asked.repeat[1]), tuple(asked.without))
        if asked.keep is not None:
            asked.keep.write_bytes(case.content()[0])
        with Worker() as worker:
            took, failures = worker.check(case)
        print("\n\n".join(described(case, f) for f in failures) or f"ok ({took:.2f} s)")
        return int(bool(failures))
    seed = asked.seed if asked.seed is not None else random.SystemRandom().randrange(10**9)
    minutes = asked.minutes if asked.minutes or asked.cases else 10.0
    print(f"first seed: {seed}", flush=True)

    def tell(text: str) -> None:
        print(f"\n{text}", flush=True)

    outcome = run(
        cases(seed, asked.cases), seconds=minutes and minutes * 60, most=asked.most, tell=tell
    )
    print(
        f"\n{outcome.files} spoiled files, {len(outcome.failures)} kinds of failure, "
        f"{outcome.waiting} with a known one, "
        f"the slowest file took {outcome.slowest[0]:.2f} s ({outcome.slowest[1]})"
    )
    return int(bool(outcome.failures))


if __name__ == "__main__":
    sys.exit(main())

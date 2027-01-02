r"""Run the commands and the models of the tutorials and guides, and read the check of their links.

    python scripts/docs_commands.py list
    python scripts/docs_commands.py run --work WORK              # with the Omphys of this Python
    python scripts/docs_commands.py run --work WORK --only 'tutorials/*' --part 1/3
    python scripts/docs_commands.py links OUTPUT.json            # of sphinx-build -b linkcheck

Tests D1, D2 and D4 of ``docs/explanation/validation-plan-2-0.md``. ``run`` gives each page a new
folder with the files of the repository, as the reader has them, and the complete models of the
page, each saved as ``<name>.yaml``. There it runs the ``bash`` and ``console`` blocks in the order
of the page, and then the complete models that no block ran. Everything must end with 0.

``benchmarks/docs_commands/table.yaml`` says which blocks do not run, each with the reason, and
which files a page takes for granted. What it says is compared with the pages by
``scripts/tests/test_docs_commands.py``, which needs no engine.

The text of a page is data here, never given to a shell: a block is split into programs and
arguments, and only the programs of ``refusal`` are started. A block with anything else has to be
in the table, so a guide cannot make this script install, publish, sign or change the system.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
SUPPORT = ROOT / "benchmarks" / "docs_commands"
TABLE = SUPPORT / "table.yaml"
COMMANDS = ("tutorials", "how-to")
"""Folders of ``docs`` whose commands run."""
MODELS = ("how-to", "reference", "theory")
"""Those whose complete models are solved. A tutorial quotes its example file in parts."""
SECONDS = 2400
"""Time limit of one command."""

_LOOK = {"--version", "cad", "fluid", "modules", "schema", "validate", "verify"}
_WRITE = {"bench", "mesh", "migrate", "report", "run", "sweep", "uq"}
OMPHYS = _LOOK | _WRITE
"""The commands of ``omphys`` that only read and write in the folder where they run."""
SCRIPTS = ("examples/*.py", "benchmarks/*.py", "image_to_mesh.py", "scripts/translations.py")
GONE = frozenset({404, 410})
"""Answers that mean that a page is not there, whatever the site thinks of robots."""

_FENCE = re.compile(r"^( *)```(\w+)[^\n]*\n(.*?)^\1```", re.DOTALL | re.MULTILINE)
_COMPLETE = re.compile(r"(?:#.*\n)*schema_version:")


# ------------------------------------------------------------------------------- the pages
@dataclass(frozen=True)
class Block:
    """A fenced block of a page."""

    page: str
    """Path in ``docs``."""
    line: int
    language: str
    text: str

    @property
    def where(self) -> str:
        """The page and the line, to find the block."""
        return f"{self.page}:{self.line}"

    @property
    def commands(self) -> list[str]:
        """The commands, one in each, without the output that a ``console`` block shows."""
        text = self.text.replace("\\\n", " ")
        lines = [line.strip() for line in text.splitlines()]
        if self.language == "console":
            lines = [line[2:] for line in lines if line.startswith(("$ ", "> "))]
        return [line for line in lines if line and not line.startswith("#")]


def blocks_of(page: str) -> list[Block]:
    """Return the fenced blocks of a page of ``docs``."""
    text = (DOCS / page).read_text(encoding="utf-8")
    found = []
    for match in _FENCE.finditer(text):
        indent = match[1]
        body = "".join(line.removeprefix(indent) for line in match[3].splitlines(keepends=True))
        found.append(Block(page, text[: match.start()].count("\n") + 1, match[2], body))
    return found


def _pages(folders: Sequence[str]) -> list[str]:
    return [
        f"{folder}/{p.name}" for folder in folders for p in sorted((DOCS / folder).glob("*.md"))
    ]


def command_blocks() -> list[Block]:
    """Return every block of commands of the tutorials and guides."""
    return [b for p in _pages(COMMANDS) for b in blocks_of(p) if b.language in {"bash", "console"}]


def models() -> list[Block]:
    """Return every complete model of the guides, the reference and the theory."""
    return [
        b
        for p in _pages(MODELS)
        for b in blocks_of(p)
        if b.language in {"yaml", "yml"} and _COMPLETE.match(b.text)
    ]


def file_of(model: Block) -> str:
    """Return the name of the file that a complete model is saved in."""
    name = re.search(r"^name: *([\w.-]+)", model.text, re.MULTILINE)
    if name is None:
        raise ValueError(f"{model.where}: the model has no name")
    return f"{name[1]}.yaml"


# --------------------------------------------------------------------------- the commands
def arguments_of(command: str) -> list[str]:
    """Split a command as a shell would, and refuse what only a shell understands.

    ``uv run`` is left out: the packages are those of the Python that runs this script.
    """
    if re.search(r"[$`]", command):
        raise ValueError("needs a shell ($ or `)")
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = "#"
    words = list(lexer)
    if any(re.fullmatch(r"[();<>|&]+", word) for word in words):
        raise ValueError("needs a shell (an operator)")
    return words[2:] if words[:2] == ["uv", "run"] else words


def refusal(words: Sequence[str]) -> str:
    """Return why a command may not run here, or nothing if it may."""
    for word in words[1:]:
        value = word.rpartition("=")[2] if word.startswith("-") else word
        if value.startswith(("/", "~")) or ".." in PurePosixPath(value).parts or "\\" in value:
            return f"a path outside the folder: {word}"
    match list(words):
        case ["omphys", command, *_] if command in OMPHYS:
            return ""
        case ["python", "-m", "omphys_chemistry", *_]:
            return ""
        case ["python", script, *_] if any(fnmatchcase(script, p) for p in SCRIPTS):
            return ""
        case ["mpirun", "-n", count, "omphys", *rest] if count.isdecimal():
            return refusal(["omphys", *rest])
    return f"not a command that runs here: {' '.join(words[:3])}"


def problem_of(block: Block) -> str:
    """Return why a block may not run here, or nothing if it may."""
    for command in block.commands:
        try:
            why = refusal(arguments_of(command))
        except ValueError as error:
            why = str(error)
        if why:
            return f"{command!r}: {why}"
    return "" if block.commands else "no command"


# ------------------------------------------------------------------------------- the table
@dataclass(frozen=True)
class Skip:
    """A block that does not run, found by the page and the text that it starts with."""

    page: str
    starts: str
    why: str

    def holds(self, block: Block) -> bool:
        """Whether this is the block."""
        return block.page == self.page and block.text.startswith(self.starts)


@dataclass(frozen=True)
class Table:
    """What the pages do not say."""

    skip: tuple[Skip, ...]
    files: Mapping[str, Mapping[str, Mapping[str, str]]]
    """By page and name: the files that the page takes for granted."""
    folders: Mapping[str, str]
    """By page: the folder of the repository where its commands run, if not the root."""
    links: Mapping[str, str]
    """Links that are not there, or not for a robot, with the reason."""

    def reason(self, block: Block) -> str:
        """Return why a block does not run, or nothing."""
        return next((s.why for s in self.skip if s.holds(block)), "")


def read_table(file: Path = TABLE) -> Table:
    """Read the table."""
    given = yaml.safe_load(file.read_text(encoding="utf-8"))
    skip = tuple(
        Skip(page, starts, why)
        for page, entries in given["skip"].items()
        for starts, why in entries.items()
    )
    return Table(skip, given["files"], given["folders"], given["links"] or {})


# ------------------------------------------------------------------------------------ a run
@dataclass(frozen=True)
class Page:
    """What runs of a page, in order."""

    name: str
    blocks: tuple[Block, ...]
    models: tuple[Block, ...]
    """The complete models that no block solves."""


def pages(table: Table) -> list[Page]:
    """Return the pages that have something to run."""
    chosen: dict[str, tuple[list[Block], list[Block]]] = {}
    for block in command_blocks():
        if not table.reason(block):
            chosen.setdefault(block.page, ([], []))[0].append(block)
    for model in models():
        chosen.setdefault(model.page, ([], []))[1].append(model)
    found = []
    for name, (blocks, complete) in chosen.items():
        ran = [arguments_of(c) for b in blocks if not problem_of(b) for c in b.commands]
        left = [m for m in complete if not any(w[:3] == _solve(m) for w in ran)]
        found.append(Page(name, tuple(blocks), tuple(left)))
    return found


def _solve(model: Block) -> list[str]:
    return ["omphys", "run", file_of(model)]


def source_of(page: str, entry: Mapping[str, str]) -> str:
    """Return the text of a file that a page takes for granted."""
    [(kind, value)] = entry.items()
    if kind == "text":
        return value
    if kind == "copy":
        return (ROOT / value).read_text(encoding="utf-8")
    if kind == "block":
        [text] = [b.text for b in blocks_of(page) if b.text.startswith(value)]
        return text
    raise ValueError(f"{page}: unknown source {kind!r}")


def prepare(page: Page, table: Table, folder: Path) -> Path:
    """Write the folder of a page and return the one where its commands run."""
    shutil.rmtree(folder, ignore_errors=True)
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", ".", ":!governance", ":!docs", ":!.github"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    for name in filter(None, listed.stdout.decode().split("\0")):
        if (ROOT / name).is_file():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, folder / name)
    here = folder / table.folders.get(page.name, ".")
    for model in models():
        if model.page == page.name:
            (here / file_of(model)).write_text(model.text, encoding="utf-8")
    for name, entry in table.files.get(page.name, {}).items():
        target = here / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if "made" in entry:  # by inputs.py, which writes the file that it is told to
            made = [sys.executable, str(SUPPORT / "inputs.py"), entry["made"], str(target)]
            subprocess.run(made, check=True)
        else:
            target.write_text(source_of(page.name, entry), encoding="utf-8")
    return here


def environment(work: Path) -> dict[str, str]:
    """Return the variables of a command: none of GitHub's, and one cache of compiled forms."""
    kept = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith(("GITHUB_", "ACTIONS_", "RUNNER_", "INPUT_"))
    }
    one = {f"{name}_NUM_THREADS": "1" for name in ("OMP", "OPENBLAS", "MKL")}
    return {**kept, **one, "XDG_CACHE_HOME": str(work / "cache")}


@dataclass(frozen=True)
class Verdict:
    """How a block or a model ended."""

    where: str
    what: str
    seconds: float
    problem: str = ""
    output: str = field(default="", repr=False)


def run_command(words: Sequence[str], folder: Path, work: Path, limit: int) -> tuple[str, str]:
    """Run one command; return what went wrong, if anything, and the end of what it printed."""
    why = refusal(words)
    if why:
        return why, ""
    command = [sys.executable, *words[1:]] if words[0] == "python" else list(words)
    try:
        done = subprocess.run(
            command,
            cwd=folder,
            env=environment(work),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=limit,
        )
    except subprocess.TimeoutExpired:
        return f"stopped after {limit} s", ""
    except OSError as error:
        return str(error), ""
    printed = done.stdout.decode("utf-8", errors="replace")
    return (f"ended with {done.returncode}" if done.returncode else ""), printed[-3000:]


def run_page(page: Page, table: Table, work: Path, limit: int = SECONDS) -> list[Verdict]:
    """Run the blocks of a page, and the models that they leave."""
    folder = work / re.sub(r"\W+", "-", page.name.removesuffix(".md"))
    here = prepare(page, table, folder)
    steps = [(b.where, b.commands) for b in page.blocks]
    steps += [(m.where, [shlex.join(_solve(m))]) for m in page.models]
    verdicts = []
    for where, commands in steps:
        start, problem, output, command = time.monotonic(), "", "", ""
        for command in commands:
            problem, output = run_command(arguments_of(command), here, work, limit)
            if problem:
                break
        what = shlex.join(arguments_of(command if problem else commands[0]))
        seconds = time.monotonic() - start
        verdicts.append(Verdict(where, what, seconds, problem, output if problem else ""))
    shutil.rmtree(folder, ignore_errors=True)
    return verdicts


# --------------------------------------------------------------------------------- the links
def judge_links(
    found: Sequence[Mapping[str, Any]], expected: Mapping[str, str]
) -> tuple[list[str], list[str]]:
    """Return the broken links and those that could not be checked.

    Parameters
    ----------
    found : sequence of mapping
        The lines of the ``output.json`` of Sphinx.
    expected : mapping
        Links of the table, with the reason.

    Notes
    -----
    A site that is down, slow or refuses robots says nothing of the link, so it does not fail;
    a page that is not there does, and so does a check where most sites did not answer.
    """
    broken: list[str] = []
    unknown: list[str] = []
    outside = [e for e in found if str(e["uri"]).startswith(("http:", "https:"))]
    for entry in found:
        uri, status, info = str(entry["uri"]), entry["status"], str(entry["info"])
        if status not in {"broken", "timeout", "rate-limited"} or uri in expected:
            continue
        line = f"{entry['filename']}:{entry['lineno']}: {uri}: {' '.join(info.split())[:200]}"
        code = re.match(r"(\d{3}) ", info)
        gone = code is not None and int(code[1]) in GONE
        (broken if gone or entry not in outside else unknown).append(line)
    if 2 * len(unknown) >= len(outside):
        broken.append(f"{len(unknown)} of {len(outside)} links gave no answer")
    return broken, unknown


# ------------------------------------------------------------------------------- the command
def _part(text: str) -> tuple[int, int]:
    part, _, parts = text.partition("/")
    if not (part.isdecimal() and parts.isdecimal() and 1 <= int(part) <= int(parts)):
        raise argparse.ArgumentTypeError(f"not a part such as 1/3: {text!r}")
    return int(part), int(parts)


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="what runs, and what does not, with the reason")
    run = commands.add_parser("run", help="run the pages")
    run.add_argument("--work", type=Path, required=True, help="folder for the copies")
    run.add_argument("--only", action="append", default=[], metavar="PATTERN", help="of a page")
    run.add_argument("--part", type=_part, default=(1, 1), metavar="N/PARTS")
    run.add_argument("--summary", type=Path, help="file to add the table to, as Markdown")
    links = commands.add_parser("links", help="judge what the linkcheck of Sphinx found")
    links.add_argument("output", type=Path)
    links.add_argument("--summary", type=Path, help="file to add the links to, as Markdown")
    return parser.parse_args(argv)


def _tell(summary: Path | None, text: str) -> None:
    if summary:
        with summary.open("a", encoding="utf-8") as stream:
            stream.write(text + "\n")


def _list(table: Table) -> int:
    for page in pages(table):
        for block in page.blocks:
            print(f"{block.where}  {'; '.join(block.commands)}")
        for model in page.models:
            print(f"{model.where}  {shlex.join(_solve(model))}")
    for block in command_blocks():
        if table.reason(block):
            print(f"{block.where}  not run: {table.reason(block)}")
    return 0


def _run(table: Table, options: argparse.Namespace) -> int:
    work = options.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    chosen = [
        p
        for p in pages(table)
        if not options.only or any(fnmatchcase(p.name, pattern) for pattern in options.only)
    ][options.part[0] - 1 :: options.part[1]]
    verdicts = []
    for page in chosen:
        for verdict in run_page(page, table, work):
            verdicts.append(verdict)
            told = verdict.problem or "ok"
            print(f"{verdict.where}  {verdict.what}: {told}, {verdict.seconds:.0f} s", flush=True)
            if verdict.problem:
                # indented, so that GitHub reads no workflow command in what a program printed
                print("\n".join(f"    | {line}" for line in verdict.output.splitlines()))
                if os.environ.get("GITHUB_ACTIONS"):
                    told = f"{verdict.what}: {verdict.problem}"
                    print(f"::error title={verdict.where}::{told}", flush=True)
    wrong = [v for v in verdicts if v.problem]
    rows = [
        f"| {v.where} | `{v.what}` | {v.seconds:.0f} s | {v.problem or 'ok'} |"
        for v in sorted(verdicts, key=lambda v: not v.problem)
    ]
    head = ["| Block | Command | Time | |", "| --- | --- | --- | --- |"]
    _tell(options.summary, "\n".join([*head, *rows]))
    print(f"{len(verdicts) - len(wrong)} of {len(verdicts)} blocks and models ended with 0")
    return 1 if wrong or not verdicts else 0


def _links(table: Table, options: argparse.Namespace) -> int:
    lines = options.output.read_text(encoding="utf-8").splitlines()
    broken, unknown = judge_links([json.loads(line) for line in lines], table.links)
    for title, found in (("Broken", broken), ("Not checked", unknown)):
        text = "\n".join([f"{title}: {len(found)}", "", *(f"- {line}" for line in found), ""])
        print(text)
        _tell(options.summary, text)
    return 1 if broken else 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    options = _arguments(argv)
    table = read_table()
    if options.command == "list":
        return _list(table)
    return _links(table, options) if options.command == "links" else _run(table, options)


if __name__ == "__main__":
    sys.exit(main())

"""Session tooling: work queue gate, resume report and close checks.

The work queue (``governance/FILA.md``) is the only file that declares open work; its rules are in
``governance/README.md``. This script measures it at the source instead of trusting a summary.

Usage (from the repository root)::

    uv run python scripts/session.py resume    # git, pull requests, open tickets, ORDER x queue
    uv run python scripts/session.py check     # queue gate (CI); exit 1 on any finding
    uv run python scripts/session.py close     # gate + ruff, format, mypy, lint-imports, pytest
    uv run python scripts/session.py selftest  # baits and valid cases of the gate
    uv run python scripts/session.py note ID "**Feito (DD/MM/AAAA):** ..."  # block before Falta
    uv run python scripts/session.py falta ID "what is left"  # replace the Falta text
    uv run python scripts/session.py close ID "proof"  # ticket FECHADO, into today's table
    uv run python scripts/session.py ship 123   # wait checks, merge, clean branch and worktree

The editing commands write ``FILA.md`` without reading it into the conversation: they keep the
line endings, write UTF-8 without BOM, escape ``|`` and run the gate, undoing the write when the
edit brings a new finding. Their output is one line.

``check`` and ``close`` refuse to measure if the self-test fails: a gate that cannot prove it
finds defects is indistinguishable from a pass. Standard library only; messages in Portuguese,
because the queue is written in Portuguese.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GOVERNANCE = ROOT / "governance"
QUEUE = GOVERNANCE / "FILA.md"
CLAUDE_MD = ROOT / "CLAUDE.md"

STATES = ("ABERTO", "AGUARDA-AUTOR", "FECHADO")
OPEN_STATES = ("ABERTO", "AGUARDA-AUTOR")
COLUMNS = ("id", "origem", "item", "estado", "custo", "prova")
MARKERS = ("fila", "registro", "estado")

RE_ID = re.compile(r"^`([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)`$")
RE_ID_ANYWHERE = re.compile(r"`([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)`")
RE_CLOSED_HEADING = re.compile(r"^#{2,4}\s+Fechados em (\d{2}/\d{2}/\d{4})\s*$")
RE_HEADING = re.compile(r"^#{1,6}\s")
RE_DELIMITER = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+\s*$")
RE_MARKER = re.compile(r"^<!-- doc: (\w+) -->$")
RE_START = re.compile(r"COMECE AQUI \((\d{2}/\d{2}/\d{4})\)")
RE_ORDER_ITEM = re.compile(r"\((\d+)\)\s")


# --------------------------------------------------------------------------------- table reader
def split_row(line: str) -> list[str]:
    r"""Split a Markdown table row into cells.

    A ``|`` inside an inline code span or escaped as ``\\|`` does not split.
    """
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    cells: list[str] = []
    current: list[str] = []
    in_code = False
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\" and i + 1 < len(body) and body[i + 1] == "|":
            current.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    cells.append("".join(current).strip())
    return cells


@dataclass(frozen=True, slots=True)
class Ticket:
    """One row of a queue table.

    Parameters
    ----------
    line
        1-based line number in the queue file.
    cells
        Cell texts, keyed by column name.
    closed_section
        Date of the ``Fechados em`` section that holds the row, or ``None``.
    """

    line: int
    cells: dict[str, str]
    closed_section: str | None

    @property
    def id(self) -> str:
        """Ticket id without backticks (empty if malformed)."""
        match = RE_ID.match(self.cells.get("id", ""))
        return match.group(1) if match else ""

    @property
    def state(self) -> str:
        """State cell with backticks and bold markers removed."""
        return self.cells.get("estado", "").strip().strip("`*").strip()

    @property
    def missing(self) -> str:
        """Text of the last ``**Falta:**`` block of the item cell."""
        item = self.cells.get("item", "")
        start = item.rfind("**Falta:**")
        return item[start + len("**Falta:**") :].strip() if start >= 0 else ""


@dataclass(frozen=True, slots=True)
class Finding:
    """A gate finding: file, line and message."""

    file: str
    line: int
    message: str

    def __str__(self) -> str:
        """Render as ``file:line: message``."""
        return f"{self.file}:{self.line}: {self.message}"


def parse_queue(text: str, name: str = "FILA.md") -> tuple[list[Ticket], list[Finding]]:
    """Read every ticket table of a queue file and report structural defects.

    Parameters
    ----------
    text
        Content of the queue file.
    name
        File name used in findings.

    Returns
    -------
    tuple
        The tickets found and the structural findings (broken tables, wrong cell counts).
    """
    lines = text.splitlines()
    tickets: list[Ticket] = []
    findings: list[Finding] = []
    closed: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        heading = RE_CLOSED_HEADING.match(line)
        if heading:
            closed = heading.group(1)
        elif RE_HEADING.match(line):
            closed = None
        if not line.lstrip().startswith("|"):
            i += 1
            continue
        if i + 1 < len(lines) and RE_DELIMITER.match(lines[i + 1].strip()):
            header = [c.lower() for c in split_row(line)]
            i += 2
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                cells = split_row(lines[i])
                if tuple(header) == COLUMNS:
                    if len(cells) != len(header):
                        findings.append(
                            Finding(
                                name,
                                i + 1,
                                f"linha com {len(cells)} células; o cabeçalho tem {len(header)}",
                            )
                        )
                    else:
                        tickets.append(
                            Ticket(i + 1, dict(zip(header, cells, strict=True)), closed)
                        )
                i += 1
            continue
        findings.append(
            Finding(name, i + 1, "linha de tabela solta (tabela quebrada por linha vazia?)")
        )
        i += 1
    return tickets, findings


# ----------------------------------------------------------------------------------- the gate
def check_queue(text: str, name: str = "FILA.md") -> tuple[list[Ticket], list[Finding]]:
    """Apply every queue rule of ``governance/README.md`` section 5.

    Parameters
    ----------
    text
        Content of the queue file.
    name
        File name used in findings.

    Returns
    -------
    tuple
        The tickets and all findings.
    """
    tickets, findings = parse_queue(text, name)
    first = text.splitlines()[0] if text else ""
    if first.strip() != "<!-- doc: fila -->":
        findings.append(Finding(name, 1, "1ª linha não é <!-- doc: fila -->"))
    if not tickets:
        findings.append(Finding(name, 1, "nenhuma tabela de tickets com as seis colunas"))
    seen: dict[str, int] = {}
    for t in tickets:
        if not t.id:
            findings.append(Finding(name, t.line, f"id mal formado: {t.cells['id']!r}"))
        elif t.id in seen:
            findings.append(Finding(name, t.line, f"id {t.id} repetido (linha {seen[t.id]})"))
        else:
            seen[t.id] = t.line
        if t.state not in STATES or t.cells["estado"].count("`") not in (0, 2):
            findings.append(
                Finding(name, t.line, f"estado {t.cells['estado']!r} fora dos três valores secos")
            )
            continue
        if t.state in OPEN_STATES:
            if not t.cells["origem"].strip():
                findings.append(Finding(name, t.line, f"{t.id}: aberto sem origem"))
            if not t.missing:
                findings.append(Finding(name, t.line, f"{t.id}: aberto sem **Falta:**"))
            if t.closed_section:
                findings.append(
                    Finding(name, t.line, f"{t.id}: {t.state} dentro de 'Fechados em'")
                )
        else:
            if not t.cells["prova"].strip():
                findings.append(Finding(name, t.line, f"{t.id}: FECHADO sem prova"))
            if not t.closed_section:
                findings.append(
                    Finding(name, t.line, f"{t.id}: FECHADO fora de uma seção 'Fechados em'")
                )
    return tickets, findings


def order_items(claude_text: str) -> tuple[str | None, list[str]]:
    """Read the date and the ORDER items of the ``COMECE AQUI`` block.

    Parameters
    ----------
    claude_text
        Content of ``CLAUDE.md``.

    Returns
    -------
    tuple
        The block date (``DD/MM/AAAA``) or ``None``, and the item texts.
    """
    for line in claude_text.splitlines():
        start = RE_START.search(line)
        if start and "ORDEM:" in line:
            rest = line[line.index("ORDEM:") + len("ORDEM:") :]
            parts = RE_ORDER_ITEM.split(rest)
            items = [parts[k].strip() for k in range(2, len(parts), 2)]
            return start.group(1), items
    return None, []


def check_order(claude_text: str, states: dict[str, str]) -> list[Finding]:
    """Check that every ORDER item carries an existing, open ticket.

    Parameters
    ----------
    claude_text
        Content of ``CLAUDE.md``.
    states
        Ticket id to state, from the queue.

    Returns
    -------
    list
        Findings against ``CLAUDE.md``.
    """
    date, items = order_items(claude_text)
    if date is None or not items:
        return [
            Finding("CLAUDE.md", 1, "bloco 'COMECE AQUI (DD/MM/AAAA) ... ORDEM: (1) ...' ausente")
        ]
    findings = []
    for n, item in enumerate(items, 1):
        ids = RE_ID_ANYWHERE.findall(item)
        known = [x for x in ids if x in states]
        if not known:
            findings.append(
                Finding("CLAUDE.md", 1, f"ORDEM ({n}) sem ticket da fila: {item[:80]}")
            )
        for x in known:
            if states[x] == "FECHADO":
                findings.append(Finding("CLAUDE.md", 1, f"ORDEM ({n}) cita {x}, já FECHADO"))
    return findings


def check_markers(folder: Path) -> list[Finding]:
    """Every Markdown file of ``governance/`` declares what it is on its first line."""
    findings = []
    for md in sorted(folder.glob("*.md")):
        first = md.read_text(encoding="utf-8").splitlines()[:1]
        match = RE_MARKER.match(first[0].strip()) if first else None
        if not match or match.group(1) not in MARKERS:
            findings.append(Finding(md.name, 1, "sem marcador <!-- doc: fila|registro|estado -->"))
    return findings


def gate(
    queue: Path | None = None, claude: Path | None = None
) -> tuple[list[Ticket], list[Finding]]:
    """Run the whole gate on the repository files (or on the given queue and ``CLAUDE.md``)."""
    queue = queue or QUEUE
    tickets, findings = check_queue(queue.read_text(encoding="utf-8"))
    findings += check_markers(queue.parent)
    states = {t.id: t.state for t in tickets if t.id}
    findings += check_order((claude or CLAUDE_MD).read_text(encoding="utf-8"), states)
    return tickets, findings


# --------------------------------------------------------------------------------- self-test
HEAD = (
    "| id | origem | item | estado | custo | prova |\n"
    "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
)
VALID = (
    "<!-- doc: fila -->\n\n## Abertos\n\n"
    + HEAD
    + "| `A_ONE` | Jânio, 08/12/2026 | x `a|b` y. **Falta:** z | `ABERTO` | p | q |\n"
    + "| `B_TWO` | ADR 1 | x. **Falta:** decidir | `AGUARDA-AUTOR` | p | q |\n\n"
    + "### Fechados em 08/12/2026\n\n"
    + HEAD
    + "| `C_THREE` | o | feito | `FECHADO` | p | teste x |\n"
)
VALID_ORDER = "**COMECE AQUI (08/12/2026), ORDEM:** (1) `A_ONE` primeiro; (2) `B_TWO` e `X`.\n"

BAITS: dict[str, tuple[str, str]] = {
    "marcador": ("<!-- doc: fila -->", "<!-- doc: registro -->"),
    "estado qualificado": ("`ABERTO` |", "`ABERTO` em parte |"),
    "estado desconhecido": ("`AGUARDA-AUTOR`", "`PARCIAL`"),
    "sem origem": ("| Jânio, 08/12/2026 |", "|  |"),
    "sem falta": ("**Falta:** decidir", "decidir"),
    "fechado sem prova": ("| teste x |", "|  |"),
    "fechado fora da seção": (
        "x. **Falta:** decidir | `AGUARDA-AUTOR`",
        "x | `FECHADO`",
    ),
    "aberto na seção de fechados": ("| feito | `FECHADO` |", "| **Falta:** a | `ABERTO` |"),
    "id repetido": ("`B_TWO`", "`A_ONE`"),
    "id mal formado": ("`C_THREE`", "`c-three`"),
    "células a mais": ("| p | teste x |", "| p | teste x | extra |"),
    "tabela quebrada": ("| `B_TWO`", "\n| `B_TWO`"),
}
ORDER_BAITS: dict[str, str] = {
    "ordem ausente": "Sem bloco.\n",
    "item sem ticket": "**COMECE AQUI (08/12/2026), ORDEM:** (1) `A_ONE`; (2) algo sem ticket.\n",
    "ticket fechado": "**COMECE AQUI (08/12/2026), ORDEM:** (1) `C_THREE`.\n",
}


def selftest() -> list[str]:
    """Run baits (each must be found) and valid cases (none may be accused).

    Returns
    -------
    list
        Failure descriptions; empty when the gate works.
    """
    failures = []
    tickets, findings = check_queue(VALID)
    if findings:
        failures.append(f"válido acusado: {[str(f) for f in findings]}")
    if [t.id for t in tickets] != ["A_ONE", "B_TWO", "C_THREE"]:
        failures.append(f"válido lido errado: {[t.id for t in tickets]}")
    if tickets and tickets[0].cells["item"] != "x `a|b` y. **Falta:** z":
        failures.append("barra dentro de código partiu a célula")
    states = {t.id: t.state for t in tickets}
    if check_order(VALID_ORDER, states):
        failures.append(f"ORDEM válida acusada: {check_order(VALID_ORDER, states)}")
    for name, (old, new) in BAITS.items():
        if old not in VALID:
            failures.append(f"isca {name!r} não se aplica ao texto válido")
            continue
        if not check_queue(VALID.replace(old, new, 1))[1]:
            failures.append(f"isca {name!r} não foi achada")
    for name, text in ORDER_BAITS.items():
        if not check_order(text, states):
            failures.append(f"isca {name!r} não foi achada")
    return failures


# ---------------------------------------------------------------------------------- commands
def run(cmd: list[str]) -> tuple[int, str]:
    """Run a command in the repository root and return its exit code and output."""
    exe = shutil.which(cmd[0])
    if exe is None:
        return 127, f"{cmd[0]} não encontrado"
    proc = subprocess.run(
        [exe, *cmd[1:]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return proc.returncode, (proc.stdout + proc.stderr).rstrip()


def guarded_gate() -> tuple[list[Ticket], list[Finding]] | None:
    """Run the self-test first; return ``None`` (and print why) if it fails."""
    failures = selftest()
    if failures:
        print("AUTOTESTE FALHOU: o portão não mede.")
        for f in failures:
            print(f"  - {f}")
        return None
    return gate()


def print_gate(findings: list[Finding]) -> None:
    """Print the gate result."""
    if findings:
        print(f"PORTÃO DA FILA: {len(findings)} achado(s)")
        for f in findings:
            print(f"  - {f}")
    else:
        print("PORTÃO DA FILA: sem achados (autoteste ok)")


def cmd_check(_args: argparse.Namespace) -> int:
    """Gate only (used by CI)."""
    result = guarded_gate()
    if result is None:
        return 2
    print_gate(result[1])
    return 1 if result[1] else 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    """Self-test only."""
    failures = selftest()
    for f in failures:
        print(f"  - {f}")
    print(f"autoteste: {'FALHOU' if failures else 'ok'} ({len(BAITS) + len(ORDER_BAITS)} iscas)")
    return 1 if failures else 0


def print_git() -> None:
    """Branch, working tree, distance to ``origin/main``, last commits."""
    print("GIT")
    _, branch = run(["git", "branch", "--show-current"])
    print(f"  branch: {branch or '(HEAD solto)'}")
    _, status = run(["git", "status", "--short"])
    print(f"  mudanças locais: {len(status.splitlines()) if status else 0}")
    for line in status.splitlines()[:15]:
        print(f"    {line}")
    rc, counts = run(["git", "rev-list", "--left-right", "--count", "origin/main...HEAD"])
    if rc == 0 and counts:
        behind, ahead = counts.split()
        print(f"  em relação a origin/main: {ahead} à frente, {behind} atrás (sem fetch)")
    _, log = run(["git", "log", "--oneline", "-5"])
    for line in log.splitlines():
        print(f"    {line}")


def print_prs() -> None:
    """Open pull requests and their checks (``gh``)."""
    rc, out = run(["gh", "pr", "list", "--state", "open", "--json", "number,title,headRefName"])
    if rc != 0:
        print(f"\nPRs: não medido ({out[:120]})")
        return
    prs = json.loads(out or "[]")
    print(f"\nPRs ABERTOS: {len(prs)}")
    for pr in prs:
        print(f"  #{pr['number']} {pr['title']} ({pr['headRefName']})")
        _, checks = run(["gh", "pr", "checks", str(pr["number"])])
        for line in checks.splitlines():
            print(f"     {line}")


def print_queue(tickets: list[Ticket]) -> None:
    """Open tickets with their Falta, then the author's actions."""
    opened = [t for t in tickets if t.state in OPEN_STATES]
    print(f"\nTICKETS ABERTOS: {len(opened)} (ABERTO = executável agora)")
    for t in opened:
        if t.state == "ABERTO":
            print(f"  L{t.line:<4} {t.id:<30} {t.missing[:200]}")
    print("\nSUAS AÇÕES (AGUARDA-AUTOR)")
    for t in opened:
        if t.state == "AGUARDA-AUTOR":
            print(f"  L{t.line:<4} {t.id:<30} {t.missing[:200]}")


def print_order() -> None:
    """Print the ORDER of the COMECE AQUI block and its date."""
    date, items = order_items(CLAUDE_MD.read_text(encoding="utf-8"))
    print(f"\nORDEM DO COMECE AQUI ({date or 'ausente'})")
    for n, item in enumerate(items, 1):
        print(f"  ({n}) {item[:160]}")


def cmd_resume(_args: argparse.Namespace) -> int:
    """Measure where we stopped."""
    print_git()
    print_prs()
    result = guarded_gate()
    if result is None:
        return 2
    tickets, findings = result
    print_queue(tickets)
    print_order()
    print()
    print_gate(findings)
    return 0


CLOSE_CHECKS = (
    ("ruff", ["uv", "run", "ruff", "check", "."]),
    ("formato", ["uv", "run", "ruff", "format", "--check", "."]),
    ("mypy", ["uv", "run", "mypy"]),
    ("lint-imports", ["uv", "run", "lint-imports"]),
    ("pytest", ["uv", "run", "pytest", "-q"]),
)


def cmd_close(args: argparse.Namespace) -> int:
    """Gate, code checks and what is left before the commit; with ``ID PROOF``, close a ticket."""
    if args.id is not None:
        if args.proof is None:
            print('erro: close ID exige a prova: close ID "prova"')
            return 2
        return _edit_command(args, lambda ls: edit_close(ls, args.id, args.proof, today_br()))
    result = guarded_gate()
    if result is None:
        return 2
    print_gate(result[1])
    failed = bool(result[1])
    print("\nVERIFICAÇÕES")
    for name, cmd in CLOSE_CHECKS:
        rc, out = run(cmd)
        last = out.splitlines()[-1] if out else ""
        print(f"  {'ok ' if rc == 0 else 'FALHOU'} {name:<13} {last[:110]}")
        failed |= rc != 0
    date, _ = order_items(CLAUDE_MD.read_text(encoding="utf-8"))
    today = dt.date.today().strftime("%d/%m/%Y")
    print("\nTEXTOS VIVOS")
    if date != today:
        print(f"  - COMECE AQUI do CLAUDE.md datado {date}; hoje é {today}: atualizar")
    else:
        print("  - COMECE AQUI datado de hoje")
    print("  - fila: tickets terminados nesta sessão já FECHADOS, com prova? novos abertos?")
    print()
    print_git()
    print(f"\nFECHAMENTO: {'há o que corrigir' if failed else 'pronto para commit e push'}")
    return 1 if failed else 0


# ------------------------------------------------------------------------------- queue editing
FALTA = "**Falta:**"


class EditError(ValueError):
    """An edit of the queue that cannot be applied (message in Portuguese)."""


def cell_spans(line: str) -> list[tuple[int, int]]:
    r"""Raw ``(start, end)`` offsets of each cell of a table row, as :func:`split_row` splits it.

    The span excludes the ``|`` separators but keeps the padding spaces, so an edit can replace a
    cell in place without re-rendering (and losing the ``\\|`` escapes of) the other cells.
    """
    start = line.index("|") + 1
    end = len(line.rstrip())
    if line[:end].endswith("|") and not line[:end].endswith("\\|"):
        end -= 1
    spans: list[tuple[int, int]] = []
    cell_start = start
    in_code = False
    i = start
    while i < end:
        ch = line[i]
        if ch == "\\" and i + 1 < end and line[i + 1] == "|":
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            spans.append((cell_start, i))
            cell_start = i + 1
        i += 1
    spans.append((cell_start, end))
    return spans


def escape_cell(text: str) -> str:
    r"""Make ``text`` safe for one table cell: one line, every ``|`` escaped as ``\\|``."""
    if "\n" in text or "\r" in text:
        raise EditError("texto com quebra de linha: a célula da tabela tem de ser uma só linha")
    text = re.sub(r"(?<!\\)\|", r"\\|", text.strip())
    if not text:
        raise EditError("texto vazio")
    return text


def _replace_cell(line: str, column: str, new: str) -> str:
    """Replace the raw text of one cell of a ticket row."""
    start, end = cell_spans(line)[COLUMNS.index(column)]
    return f"{line[:start]} {new} {line[end:]}"


def _find_open(lines: list[str], ticket_id: str) -> tuple[int, Ticket]:
    """Index (0-based) and ticket of an open ticket; :class:`EditError` if missing or closed."""
    tickets, _ = parse_queue("".join(lines))
    for t in tickets:
        if t.id == ticket_id:
            if t.state not in OPEN_STATES:
                raise EditError(f"{ticket_id} está {t.state or 'sem estado'}, não aberto")
            return t.line - 1, t
    raise EditError(f"{ticket_id} não está na fila")


def _item_falta(line: str) -> tuple[int, int, int]:
    """Start and end of the item cell and position of its last ``**Falta:**``."""
    start, end = cell_spans(line)[COLUMNS.index("item")]
    pos = line.rfind(FALTA, start, end)
    if pos < 0:
        raise EditError("célula do item sem **Falta:**")
    return start, end, pos


def _ending(line: str) -> str:
    """Line ending kept at the end of ``line``."""
    return line[len(line.rstrip("\r\n")) :]


def edit_note(lines: list[str], ticket_id: str, block: str, today: str) -> list[str]:
    """Insert ``block`` just before the ``**Falta:**`` of an open ticket.

    A block that does not start with ``**`` gets the heading ``**Nota (today):**``.
    """
    block = escape_cell(block)
    if not block.startswith("**"):
        block = f"**Nota ({today}):** {block}"
    index, _ = _find_open(lines, ticket_id)
    line = lines[index]
    _, _, pos = _item_falta(line)
    before = line[:pos].rstrip(" ")
    lines = list(lines)
    lines[index] = f"{before} {block} {line[pos:]}"
    return lines


def edit_falta(lines: list[str], ticket_id: str, text: str) -> list[str]:
    """Replace the text after the last ``**Falta:**`` of an open ticket, up to the cell end."""
    text = escape_cell(text)
    index, _ = _find_open(lines, ticket_id)
    line = lines[index]
    _, end, pos = _item_falta(line)
    lines = list(lines)
    lines[index] = f"{line[: pos + len(FALTA)]} {text} {line[end:]}"
    return lines


def edit_close(lines: list[str], ticket_id: str, proof: str, today: str) -> list[str]:
    """Set an open ticket ``FECHADO`` with ``proof`` and move it to the table of ``today``.

    The section ``### Fechados em today`` is created at the top of the closed sections (or at the
    end of the file) when missing; the row goes to the end of the body of its table.
    """
    proof = escape_cell(proof)
    index, _ = _find_open(lines, ticket_id)
    row = _replace_cell(lines[index], "estado", "`FECHADO`")
    row = _replace_cell(row, "prova", proof)
    newline = "\r\n" if _ending(lines[index]) == "\r\n" else "\n"
    row = row.rstrip("\r\n") + newline
    lines = lines[:index] + lines[index + 1 :]
    heading = None
    first_closed = None
    for i, line in enumerate(lines):
        match = RE_CLOSED_HEADING.match(line.rstrip("\r\n"))
        if match:
            first_closed = i if first_closed is None else first_closed
            if match.group(1) == today:
                heading = i
                break
    if heading is not None:
        i = heading + 1
        while i < len(lines) and not lines[i].lstrip().startswith("|"):
            i += 1
        while i < len(lines) and lines[i].lstrip().startswith("|"):
            i += 1
        if i == len(lines) and lines and not _ending(lines[-1]):
            lines[-1] += newline
        return [*lines[:i], row, *lines[i:]]
    head = [line + newline for line in HEAD.splitlines()]
    section = [f"### Fechados em {today}{newline}", newline, *head, row]
    if first_closed is not None:
        return lines[:first_closed] + section + [newline] + lines[first_closed:]
    if lines and not _ending(lines[-1]):
        lines[-1] += newline
    return [*lines, newline, *section]


def apply_edit(
    queue: Path, claude: Path, edit: Callable[[list[str]], list[str]], ticket_id: str
) -> tuple[int, str]:
    """Apply ``edit`` to the queue file, run the gate and undo the write on a new finding.

    Returns
    -------
    tuple
        Exit code and the one-line report.
    """
    raw = queue.read_bytes()
    text = raw.decode("utf-8-sig")
    lines = text.splitlines(keepends=True)
    try:
        new = "".join(edit(lines))
    except EditError as exc:
        return 1, f"erro: {exc}"
    before = {f.message for f in gate(queue, claude)[1]}
    queue.write_bytes(new.encode("utf-8"))
    findings = [f for f in gate(queue, claude)[1] if f.message not in before]
    if findings:
        queue.write_bytes(raw)
        shown = "; ".join(str(f) for f in findings[:3])
        return 1, f"desfeito: {ticket_id}: {len(findings)} achado(s) novo(s): {shown}"
    note = f" ({len(before)} achado(s) anteriores no portão)" if before else ""
    return 0, f"ok: {ticket_id} {len(new) - len(text):+d} chars{note}"


def today_br() -> str:
    """Today as ``DD/MM/AAAA``."""
    return dt.date.today().strftime("%d/%m/%Y")


def _edit_command(args: argparse.Namespace, edit: Callable[[list[str]], list[str]]) -> int:
    """Run an editing command on the repository queue and print its line."""
    if selftest():
        print("erro: autoteste do portão falhou; rode 'session.py selftest'")
        return 2
    rc, line = apply_edit(QUEUE, CLAUDE_MD, edit, args.id)
    print(line)
    return rc


def cmd_note(args: argparse.Namespace) -> int:
    """Insert a dated block before the Falta of an open ticket."""
    return _edit_command(args, lambda ls: edit_note(ls, args.id, args.text, today_br()))


def cmd_falta(args: argparse.Namespace) -> int:
    """Replace the Falta of an open ticket."""
    return _edit_command(args, lambda ls: edit_falta(ls, args.id, args.text))


# --------------------------------------------------------------------------------------- ship
UNSETTLED = ("pending", "cancel")
"""Buckets of checks still to run: queued, running, or cancelled because a newer push restarted
them (``gh`` keeps the cancelled run until the new one reports)."""
SHIP_ROUNDS = 6
"""Rounds of ``--watch`` before ``ship`` gives up on checks that never settle."""


def _checks(pr: str) -> tuple[list[str], str, bool]:
    """Read the checks of ``pr``.

    Returns the names of those that did not pass, an error text when they cannot be read, and
    whether any is still unsettled (pending or cancelled by a newer push).
    """
    rc, out = run(["gh", "pr", "checks", pr, "--json", "name,bucket"])
    try:
        checks = json.loads(out) if out else []
    except json.JSONDecodeError:
        return [], out.splitlines()[0][:120] if out else f"gh saiu com {rc}", False
    if not checks:
        return [], "nenhum check", False
    failing = [c["name"] for c in checks if c.get("bucket") not in ("pass", "skipping")]
    return failing, "", any(c.get("bucket") in UNSETTLED for c in checks)


def _remote_branch_exists(branch: str) -> bool:
    """Whether ``origin`` still has ``branch`` (GitHub may delete it on merge by itself)."""
    _, out = run(["git", "ls-remote", "--heads", "origin", branch])
    return bool(out.strip())


def _worktrees() -> list[dict[str, str]]:
    """``git worktree list --porcelain`` as a list of records (the first is the main checkout)."""
    _, out = run(["git", "worktree", "list", "--porcelain"])
    records: list[dict[str, str]] = []
    for line in out.splitlines():
        key, _, value = line.partition(" ")
        if key == "worktree":
            records.append({"worktree": value})
        elif records and key:
            records[-1][key] = value
    return records


def ship(pr: str) -> tuple[int, list[str]]:
    """Wait for the checks of ``pr``, merge it when all pass and clean its branch and worktree.

    Never forces: no merge on a failing or missing check, no ``--force`` worktree removal, no
    ``branch -D``. Returns the exit code and one line per outcome.
    """
    for _ in range(SHIP_ROUNDS):
        run(["gh", "pr", "checks", pr, "--watch", "--interval", "30"])
        failing, error, unsettled = _checks(pr)
        if error or not unsettled:
            break
        time.sleep(30)  # a newer push cancelled a run: wait for the new one
    if error or failing:
        return 1, [f"failed #{pr}: {error or ', '.join(failing)}"]
    rc, out = run(["gh", "pr", "view", pr, "--json", "headRefName"])
    if rc != 0:
        return 1, [f"failed #{pr}: {out[:120]}"]
    branch = json.loads(out)["headRefName"]
    rc, out = run(["gh", "pr", "merge", pr, "--merge"])
    if rc != 0:
        return 1, [f"failed #{pr}: merge recusado: {out[:120]}"]
    report = [f"merged #{pr}"]
    code = 0
    rc, out = run(["git", "push", "origin", "--delete", branch])
    if rc == 0 or "remote ref does not exist" in out or not _remote_branch_exists(branch):
        report.append(f"ramo remoto {branch} apagado")
    else:
        report.append(f"ramo remoto {branch} não apagado: {out[:100]}")
        code = 1
    records = _worktrees()
    main_checkout = records[0] if records else {}
    if main_checkout.get("branch") == "refs/heads/main":
        rc, out = run(["git", "-C", main_checkout["worktree"], "pull", "--ff-only"])
        report.append("main atualizada" if rc == 0 else f"main não atualizada: {out[:100]}")
        code |= rc != 0
    holder = next((r for r in records if r.get("branch") == f"refs/heads/{branch}"), None)
    if holder is not None:
        path = Path(holder["worktree"])
        allowed = Path(main_checkout["worktree"]).resolve() / ".claude" / "worktrees"
        if holder is main_checkout or not path.resolve().is_relative_to(allowed):
            report.append(f"worktree {path} fora de .claude/worktrees: mantido")
            return 1, report
        _, status = run(["git", "-C", str(path), "status", "--porcelain"])
        if status:
            report.append(f"worktree {path} com mudanças: mantido")
            return 1, report
        rc, out = run(["git", "worktree", "remove", str(path)])
        if rc != 0:
            report.append(f"worktree {path} não removido: {out[:100]}")
            return 1, report
        report.append(f"worktree {path} removido")
    rc, out = run(["git", "branch", "-d", branch])
    if rc == 0:
        report.append(f"ramo local {branch} apagado")
    elif "not found" not in out:
        report.append(f"ramo local {branch} mantido: {out[:100]}")
        code = 1
    return code, report


def cmd_ship(args: argparse.Namespace) -> int:
    """Merge a pull request with green checks and clean up after it."""
    code, report = ship(str(args.pr))
    for line in report:
        print(line)
    return code


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, func in (
        ("resume", cmd_resume),
        ("check", cmd_check),
        ("selftest", cmd_selftest),
    ):
        sub.add_parser(name).set_defaults(func=func)
    close = sub.add_parser("close", help="fechamento; com ID e prova, fecha o ticket")
    close.add_argument("id", nargs="?", help="ticket a fechar (sem crases)")
    close.add_argument("proof", nargs="?", help="texto da célula prova")
    close.set_defaults(func=cmd_close)
    for name, handler, text in (
        ("note", cmd_note, "bloco a inserir antes do **Falta:**"),
        ("falta", cmd_falta, "novo texto depois do **Falta:**"),
    ):
        edit = sub.add_parser(name)
        edit.add_argument("id", help="ticket aberto (sem crases)")
        edit.add_argument("text", help=text)
        edit.set_defaults(func=handler)
    ship_parser = sub.add_parser("ship", help="espera os checks, faz o merge e limpa o ramo")
    ship_parser.add_argument("pr", type=int, help="número do PR")
    ship_parser.set_defaults(func=cmd_ship)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

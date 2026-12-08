"""Session tooling: work queue gate, resume report and close checks.

The work queue (``governance/FILA.md``) is the only file that declares open work; its rules are in
``governance/README.md``. This script measures it at the source instead of trusting a summary.

Usage (from the repository root)::

    uv run python scripts/session.py resume    # git, pull requests, open tickets, ORDER x queue
    uv run python scripts/session.py check     # queue gate (CI); exit 1 on any finding
    uv run python scripts/session.py close     # gate + ruff, format, mypy, lint-imports, pytest
    uv run python scripts/session.py selftest  # baits and valid cases of the gate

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


def gate() -> tuple[list[Ticket], list[Finding]]:
    """Run the whole gate on the repository files."""
    tickets, findings = check_queue(QUEUE.read_text(encoding="utf-8"))
    findings += check_markers(GOVERNANCE)
    states = {t.id: t.state for t in tickets if t.id}
    findings += check_order(CLAUDE_MD.read_text(encoding="utf-8"), states)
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


def cmd_close(_args: argparse.Namespace) -> int:
    """Gate, code checks and what is left before the commit."""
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


def main(argv: list[str] | None = None) -> int:
    """Entry point."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, func in (
        ("resume", cmd_resume),
        ("check", cmd_check),
        ("close", cmd_close),
        ("selftest", cmd_selftest),
    ):
        sub.add_parser(name).set_defaults(func=func)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

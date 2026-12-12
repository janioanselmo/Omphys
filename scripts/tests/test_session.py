"""Tests of the session tooling (queue gate)."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

_PATH = Path(__file__).resolve().parent.parent / "session.py"
_SPEC = importlib.util.spec_from_file_location("omphys_session_tool", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
session = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = session
_SPEC.loader.exec_module(session)


def test_selftest_finds_every_bait_and_accepts_valid_cases() -> None:
    assert session.selftest() == []


def test_repository_queue_passes_the_gate() -> None:
    _, findings = session.gate()
    assert [str(f) for f in findings] == []


def test_blank_line_inside_a_table_is_found() -> None:
    text = session.VALID.replace("| `B_TWO`", "\n| `B_TWO`", 1)
    _, findings = session.check_queue(text)
    assert any("solta" in f.message for f in findings)


def test_pipe_inside_code_does_not_split_a_cell() -> None:
    assert session.split_row("| `a|b` | c |") == ["`a|b`", "c"]


def test_order_items_are_read_in_sequence() -> None:
    date, items = session.order_items(session.VALID_ORDER)
    assert date == "08/12/2026"
    assert len(items) == 2
    assert items[0].startswith("`A_ONE`")


# ------------------------------------------------------------------------------- queue editing
TODAY = "11/12/2026"
ORDER_A_ONE = "**COMECE AQUI (08/12/2026), ORDEM:** (1) `A_ONE` primeiro.\n"


def _repo(
    tmp_path: Path, text: str = session.VALID, order: str = ORDER_A_ONE
) -> tuple[Path, Path]:
    folder = tmp_path / "governance"
    folder.mkdir()
    queue = folder / "FILA.md"
    queue.write_bytes(text.encode("utf-8"))
    claude = tmp_path / "CLAUDE.md"
    claude.write_text(order, encoding="utf-8")
    return queue, claude


def _apply(queue: Path, claude: Path, edit: Any, ticket: str) -> tuple[int, str]:
    return session.apply_edit(queue, claude, edit, ticket)


def _ticket(queue: Path, ticket: str) -> Any:
    tickets, _ = session.check_queue(queue.read_text(encoding="utf-8"))
    return next(t for t in tickets if t.id == ticket)


def test_cell_spans_agree_with_split_row_on_the_real_queue() -> None:
    for line in session.QUEUE.read_text(encoding="utf-8").splitlines():
        if line.startswith("| `"):
            cells = [line[a:b].strip() for a, b in session.cell_spans(line)]
            assert [c.replace("\\|", "|") for c in cells] == session.split_row(line)


def test_note_goes_before_falta(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path)
    block = "**Feito (11/12/2026):** algo."
    rc, line = _apply(
        queue, claude, lambda ls: session.edit_note(ls, "A_ONE", block, TODAY), "A_ONE"
    )
    assert rc == 0
    assert line == f"ok: A_ONE +{len(block) + 1} chars"
    assert _ticket(queue, "A_ONE").cells["item"] == f"x `a|b` y. {block} **Falta:** z"


def test_note_without_heading_gets_a_dated_one(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path)
    rc, _ = _apply(
        queue, claude, lambda ls: session.edit_note(ls, "B_TWO", "dado", TODAY), "B_TWO"
    )
    assert rc == 0
    assert "**Nota (11/12/2026):** dado **Falta:** decidir" in queue.read_text(encoding="utf-8")


def test_pipe_in_the_text_is_escaped_and_the_table_holds(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path)
    rc, _ = _apply(
        queue, claude, lambda ls: session.edit_note(ls, "A_ONE", "**F:** a | b", TODAY), "A_ONE"
    )
    assert rc == 0
    assert "**F:** a \\| b **Falta:**" in queue.read_text(encoding="utf-8")
    assert "**F:** a | b" in _ticket(queue, "A_ONE").cells["item"]
    assert session.gate(queue, claude)[1] == []


def test_missing_and_closed_tickets_and_newlines_are_refused(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path)
    before = queue.read_bytes()
    for ticket, text in (("NO_SUCH", "x"), ("C_THREE", "x"), ("A_ONE", "a\nb")):
        rc, line = _apply(
            queue, claude, lambda ls, t=ticket, x=text: session.edit_note(ls, t, x, TODAY), ticket
        )
        assert rc == 1
        assert line.startswith("erro:")
    assert queue.read_bytes() == before


def test_falta_replaces_the_text_to_the_end_of_the_cell(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path)
    rc, line = _apply(queue, claude, lambda ls: session.edit_falta(ls, "A_ONE", "nada|"), "A_ONE")
    assert rc == 0
    assert line.startswith("ok: A_ONE +")
    assert _ticket(queue, "A_ONE").missing == "nada|"


def test_close_creates_today_section_at_the_top_keeping_crlf(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path, session.VALID.replace("\n", "\r\n"))
    rc, line = _apply(
        queue, claude, lambda ls: session.edit_close(ls, "B_TWO", "PR #9", TODAY), "B_TWO"
    )
    assert rc == 0
    assert line.startswith("ok: B_TWO")
    raw = queue.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\n") == raw.count(b"\r\n")
    text = raw.decode("utf-8")
    assert text.index("### Fechados em 11/12/2026") < text.index("### Fechados em 08/12/2026")
    ticket = _ticket(queue, "B_TWO")
    assert (ticket.state, ticket.cells["prova"], ticket.closed_section) == (
        "FECHADO",
        "PR #9",
        TODAY,
    )
    assert session.gate(queue, claude)[1] == []


def test_close_appends_to_an_existing_section(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path)
    rc, _ = _apply(
        queue, claude, lambda ls: session.edit_close(ls, "B_TWO", "x", "08/12/2026"), "B_TWO"
    )
    assert rc == 0
    lines = queue.read_text(encoding="utf-8").splitlines()
    assert lines[-1].startswith("| `B_TWO`")
    assert lines[-2].startswith("| `C_THREE`")


def test_close_of_a_ticket_in_the_order_is_undone(tmp_path: Path) -> None:
    queue, claude = _repo(tmp_path)
    before = queue.read_bytes()
    rc, line = _apply(
        queue, claude, lambda ls: session.edit_close(ls, "A_ONE", "x", TODAY), "A_ONE"
    )
    assert rc == 1
    assert line.startswith("desfeito: A_ONE: 1 achado(s) novo(s)")
    assert queue.read_bytes() == before


# --------------------------------------------------------------------------------------- ship
class FakeRun:
    """Stand-in for ``session.run``: answers by command prefix and records the calls."""

    def __init__(self, answers: dict[str, tuple[int, str]]) -> None:
        self.answers = answers
        self.calls: list[str] = []

    def __call__(self, cmd: list[str]) -> tuple[int, str]:
        line = " ".join(cmd)
        self.calls.append(line)
        for prefix, answer in self.answers.items():
            if line.startswith(prefix):
                return answer
        return 0, ""


def _ship_answers(checks: list[dict[str, str]], status: str = "") -> dict[str, tuple[int, str]]:
    main = session.ROOT
    wt = main / ".claude" / "worktrees" / "agent-x"
    porcelain = (
        f"worktree {main}\nHEAD a\nbranch refs/heads/main\n\n"
        f"worktree {wt}\nHEAD b\nbranch refs/heads/feat/x\n"
    )
    return {
        "gh pr checks 7 --json": (0, json.dumps(checks)),
        "gh pr view 7": (0, json.dumps({"headRefName": "feat/x"})),
        "git worktree list": (0, porcelain),
        f"git -C {wt} status": (0, status),
    }


def test_ship_merges_and_cleans_up(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRun(_ship_answers([{"name": "lint", "bucket": "pass"}]))
    monkeypatch.setattr(session, "run", fake)
    code, report = session.ship("7")
    assert code == 0
    assert report[0] == "merged #7"
    assert "gh pr merge 7 --merge" in fake.calls
    assert "git push origin --delete feat/x" in fake.calls
    assert any(c.startswith("git worktree remove") for c in fake.calls)
    assert "git branch -d feat/x" in fake.calls
    assert not any("--force" in c or "branch -D" in c for c in fake.calls)


def test_ship_does_not_merge_on_a_failing_check(monkeypatch: pytest.MonkeyPatch) -> None:
    checks = [{"name": "lint", "bucket": "pass"}, {"name": "unit (3.12)", "bucket": "fail"}]
    fake = FakeRun(_ship_answers(checks))
    monkeypatch.setattr(session, "run", fake)
    assert session.ship("7") == (1, ["failed #7: unit (3.12)"])
    assert not any(c.startswith("gh pr merge") for c in fake.calls)


class SequencedRun(FakeRun):
    """``FakeRun`` whose answer to the checks query changes on every call."""

    def __init__(self, answers: dict[str, tuple[int, str]], checks: list[str]) -> None:
        super().__init__(answers)
        self.checks = checks

    def __call__(self, cmd: list[str]) -> tuple[int, str]:
        if " ".join(cmd).startswith("gh pr checks 7 --json"):
            self.calls.append(" ".join(cmd))
            return 0, self.checks.pop(0) if len(self.checks) > 1 else self.checks[0]
        return super().__call__(cmd)


def test_ship_waits_again_when_a_newer_push_cancelled_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled = json.dumps([{"name": "lint", "bucket": "cancel"}])
    passed = json.dumps([{"name": "lint", "bucket": "pass"}])
    fake = SequencedRun(_ship_answers([]), [cancelled, passed])
    monkeypatch.setattr(session, "run", fake)
    monkeypatch.setattr(session.time, "sleep", lambda _: None)
    code, report = session.ship("7")
    assert code == 0
    assert report[0] == "merged #7"
    assert sum(c.startswith("gh pr checks 7 --watch") for c in fake.calls) == 2


def test_ship_accepts_a_branch_github_already_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = _ship_answers([{"name": "lint", "bucket": "pass"}])
    answers["git push origin --delete"] = (1, "! [remote rejected] feat/x (cannot delete)")
    answers["git ls-remote"] = (0, "")
    monkeypatch.setattr(session, "run", FakeRun(answers))
    code, report = session.ship("7")
    assert code == 0
    assert "ramo remoto feat/x apagado" in report


def test_ship_keeps_a_dirty_worktree(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeRun(_ship_answers([{"name": "lint", "bucket": "pass"}], status=" M a.py"))
    monkeypatch.setattr(session, "run", fake)
    code, report = session.ship("7")
    assert code == 1
    assert report[-1].endswith("com mudanças: mantido")
    assert not any(c.startswith(("git worktree remove", "git branch -d")) for c in fake.calls)


# ------------------------------------------------------------------------------------- procs
NOW = session.dt.datetime(2026, 12, 12, 19, 0)


def _ago(**kw: float) -> Any:
    return NOW - session.dt.timedelta(**kw)


def _shell(script: str) -> str:
    """A command line shaped like the ones the Claude Code harness gives Git Bash."""
    return (
        '"C:\\Program Files\\Git\\bin\\bash.exe" -c "source \'/c/Users/u/.claude/shell-snapshots/'
        f"s.sh' 2>/dev/null || true && {{ eval '{script}' < /dev/null; }} && pwd\""
    )


class FakeOracle:
    def __init__(self, prs: dict[int, str], files: dict[str, Any]) -> None:
        self.prs = prs
        self.files = files
        self.asked: list[int] = []

    def pr_state(self, number: int) -> str | None:
        self.asked.append(number)
        return self.prs.get(number)

    def mtime(self, path: str) -> Any:
        return self.files.get(path)


def _procs() -> list[Any]:
    proc = session.Proc
    loop = 'cd \\"F:/Repo\\" && sleep 60; while gh pr checks 286 --required; do sleep 60; done'
    return [
        proc(100, 1, "claude.exe", _ago(days=1), "claude"),
        proc(4, 0, "explorer.exe", _ago(days=2), "explorer"),
        # live loop waiting on an open PR; its sleep was forked by a vanished MSYS subshell
        proc(200, 100, "bash.exe", _ago(minutes=10), _shell(loop)),
        proc(201, 200, "bash.exe", _ago(minutes=10), _shell(loop), 5000, 1, 5000),
        proc(202, 999, "sleep.exe", _ago(seconds=20), "sleep.exe 60", 5001, 5000, 5000),
        # orphaned Monitor pipeline: tail -F on a log idle for hours
        proc(
            300,
            998,
            "tail.exe",
            _ago(hours=10),
            '"C:\\G\\tail.exe" -n 0 -F "/f/logs/run.log"',
            6001,
            6000,
            6000,
        ),
        proc(301, 997, "grep.exe", _ago(hours=10), "grep.exe done", 6002, 6000, 6000),
        # young sleep with no MSYS link: transient
        proc(400, 996, "sleep.exe", _ago(seconds=30), "sleep.exe 5"),
        # this very command
        proc(500, 100, "bash.exe", _ago(minutes=1), _shell("uv run session.py procs")),
        proc(501, 500, "python.exe", _ago(minutes=1), "python scripts/session.py procs"),
        # too old
        proc(600, 100, "bash.exe", _ago(hours=5), _shell("while true; do sleep 300; done")),
        # waits on a merged PR
        proc(700, 100, "powershell.exe", _ago(minutes=30), "powershell -Command gh pr view 287"),
        # a process of the user outside Claude Code
        proc(800, 4, "bash.exe", _ago(hours=9), "bash --login"),
    ]


def _classified(**files: Any) -> dict[int, Any]:
    procs = _procs()
    groups = session.group_processes(procs, NOW, self_pid=501)
    oracle = FakeOracle({286: "OPEN", 287: "MERGED"}, files)
    out = session.classify(groups, NOW, session.dt.timedelta(hours=4), oracle)
    return {g.root.pid: g for g in out}


def test_procs_groups_by_root_shell_and_links_msys_forks() -> None:
    groups = _classified()
    assert set(groups) == {200, 300, 400, 500, 600, 700}
    assert {p.pid for p in groups[200].members} == {200, 201, 202}
    assert {p.pid for p in groups[300].members} == {300, 301}
    assert groups[300].kind == "órfão"
    assert groups[400].kind == "transitório"
    assert groups[500].own


def test_procs_marks_stale_with_reasons() -> None:
    groups = _classified(**{"F:/logs/run.log": _ago(hours=3)})
    assert not groups[200].stale  # PR 286 still open
    assert not groups[400].stale and not groups[500].stale
    assert groups[600].reasons == ["idade 5h00 > 4h00"]
    assert groups[700].reasons == ["espera o PR #287, já MERGED"]
    assert groups[300].reasons == ["idade 10h00 > 4h00", "log run.log parado há 3h00"]


def test_procs_recent_log_keeps_a_loop_alive() -> None:
    procs = [
        session.Proc(1, 0, "claude.exe", _ago(days=1), "claude"),
        session.Proc(2, 1, "bash.exe", _ago(hours=2), _shell('tail -f \\"/f/r/a.log\\" | grep x')),
    ]
    groups = session.group_processes(procs, NOW, self_pid=0)
    oracle = FakeOracle({}, {"F:/r/a.log": _ago(minutes=5)})
    (g,) = session.classify(groups, NOW, session.dt.timedelta(hours=4), oracle)
    assert not g.stale
    oracle = FakeOracle({}, {"F:/r/a.log": _ago(minutes=90)})
    (g,) = session.classify(groups, NOW, session.dt.timedelta(hours=4), oracle)
    assert g.reasons == ["log a.log parado há 1h30"]


def test_procs_summary_is_the_eval_script() -> None:
    cmd = _shell("cd \\\"F:/R\\\" && echo '\\\"'\\\"'x'\\\"'\\\"'")
    assert session.summary(cmd) == "cd \"F:/R\" && echo 'x'"


def test_procs_parsers() -> None:
    rows = json.dumps(
        [
            {
                "ProcessId": 7,
                "ParentProcessId": 1,
                "Name": "a.exe",
                "CreationDate": "/Date(1797113603502)/",
                "CommandLine": None,
            }
        ]
    )
    (p,) = session.parse_cim(rows)
    assert (p.pid, p.ppid, p.cmd) == (7, 1, "") and p.start is not None
    ps_w = (
        "      PID    PPID    PGID     WINPID   TTY         UID    STIME COMMAND\n"
        "  4194308       0       0          4  ?              0   Dec 11 System\n"
        "    68646   68361   68361      14392  ?         197609 19:19:38 /usr/bin/sleep\n"
    )
    assert session.parse_ps_w(ps_w) == {14392: (68646, 68361, 68361)}
    wsl = "  12  7200 mpirun mpirun -n 2 python x.py\n  13  10 bash bash\n"
    (w,) = session.parse_wsl_ps("Ubuntu", wsl)
    assert (w.pid, w.age, w.cmd) == (12, session.dt.timedelta(hours=2), "mpirun -n 2 python x.py")


def test_procs_log_files_and_paths() -> None:
    text = 'tail -n +1 -F "/f/A B/x.txt" run.log | grep y; cat "C:/z/q.log"'
    assert session.log_files(text) == ["/f/A B/x.txt", "run.log", "C:/z/q.log"]
    assert session.windows_path("/f/A B/x.txt", None) == "F:/A B/x.txt"
    assert session.windows_path("run.log", "F:/Repo") == "F:/Repo/run.log"
    assert session.windows_path("run.log", None) is None
    assert session.fmt_age(session.dt.timedelta(days=2, hours=4)) == "2d04h"

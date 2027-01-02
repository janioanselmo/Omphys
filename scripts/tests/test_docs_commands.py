"""The commands and the models of the tutorials and guides (tests D1, D2, D4). No engine runs."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(file: str) -> ModuleType:
    path = ROOT / file
    if path.stem in sys.modules:
        return sys.modules[path.stem]
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    return module


docs = _load("scripts/docs_commands.py")
inputs = _load("benchmarks/docs_commands/inputs.py")
TABLE = docs.read_table()
BLOCKS = docs.command_blocks()


# -------------------------------------------------------------------- the pages and the table
@pytest.mark.parametrize("block", BLOCKS, ids=lambda block: block.where)
def test_every_block_may_run_or_says_why_not(block: Any) -> None:
    assert TABLE.reason(block) or docs.problem_of(block) == ""


@pytest.mark.parametrize("skip", TABLE.skip, ids=lambda skip: f"{skip.page}: {skip.starts[:30]}")
def test_every_exception_is_of_one_block_and_has_its_reason(skip: Any) -> None:
    assert len([b for b in BLOCKS if skip.holds(b)]) == 1
    assert len(skip.why) > 15


def test_no_block_of_commands_escapes() -> None:
    """A fence that the script does not know would leave a command untried in silence."""
    fence = re.compile(r"^ *(?:`{3,}|~{3,}) *\{?(bash|console|sh|shell|shell-session)\b", re.M)
    written = sum(
        len(fence.findall(page.read_text(encoding="utf-8")))
        for folder in docs.COMMANDS
        for page in (ROOT / "docs" / folder).glob("*.md")
    )
    assert written == len(BLOCKS) > 100


def test_the_files_and_folders_are_of_pages_that_run() -> None:
    running = {page.name for page in docs.pages(TABLE)}
    assert set(TABLE.files) | set(TABLE.folders) <= running
    for page, files in TABLE.files.items():
        for entry in files.values():
            if "made" in entry:
                assert hasattr(inputs, entry["made"])
            else:
                assert docs.source_of(page, entry).strip()
    assert all((ROOT / folder).is_dir() for folder in TABLE.folders.values())


def test_the_links_of_the_table_are_in_the_pages() -> None:
    text = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "docs").rglob("*.md"))
    assert [link for link in TABLE.links if link not in text] == []
    assert all(len(reason) > 15 for reason in TABLE.links.values())


def test_every_model_that_is_validated_is_solved() -> None:
    validated = {where for where, _ in _load("core/tests/unit/test_docs_models.py").MODELS}
    assert {model.where for model in docs.models()} == validated
    solved = [model.where for page in docs.pages(TABLE) for model in page.models]
    ran = {c for p in docs.pages(TABLE) for b in p.blocks for c in b.commands}
    for model in docs.models():
        by_block = any(c.startswith(f"omphys run {docs.file_of(model)}") for c in ran)
        assert (model.where in solved) != by_block, model.where


# -------------------------------------------------------------------------- what may not run
@pytest.mark.parametrize(
    "command",
    [
        "pip install omphys",
        "uv run pip install omphys",
        "git push origin v1.0.0",
        "docker run image",
        "sudo apt install x",
        "curl https://example.org",
        "python scripts/sign_release.py publish 1.5.0",
        "uv run python scripts/release.py bump 2.0.0",
        "python -c 'import os'",
        "python examples/../scripts/release.py",
        "omphys engine-file write",
        "omphys run model.yaml -o /etc/x",
        "omphys run model.yaml --output=/etc/x",
        "omphys run ../model.yaml",
        "mpirun -n 2 python x.py",
        "omphys run a.yaml; git push",
        "omphys run a.yaml && git push",
        "omphys run a.yaml;git push",
        "omphys run a.yaml > b",
        "omphys run $HOME/a.yaml",
        "omphys run `git push`",
        "omphys run 'a.yaml",
    ],
)
def test_a_command_that_is_not_known_is_refused(command: str) -> None:
    assert docs.problem_of(docs.Block("x.md", 1, "bash", command))


@pytest.mark.parametrize(
    "command",
    [
        "omphys run model.yaml --set 'h=30 W/(m^2*K)' -o results/h30   # a comment; and more",
        "uv run omphys validate model.yaml",
        "mpirun -n 4 omphys run model.yaml",
        "python -m omphys_chemistry m.yml -s A \\\n  --reactions",
        "$ omphys cad part.stl --unit mm\nFaces (11):",
    ],
)
def test_a_command_of_the_guides_is_accepted(command: str) -> None:
    language = "console" if command.startswith("$") else "bash"
    assert docs.problem_of(docs.Block("x.md", 1, language, command)) == ""


def test_an_argument_with_spaces_stays_one() -> None:
    words = docs.arguments_of("omphys run a.yaml --set 'h=30 W/(m^2*K)'  # by hand")
    assert words == ["omphys", "run", "a.yaml", "--set", "h=30 W/(m^2*K)"]


# --------------------------------------------------------------------------------- the run
def test_a_page_gets_its_files_and_its_end_is_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    [page] = [p for p in docs.pages(TABLE) if p.name == "how-to/solve-on-a-segmented-image.md"]
    monkeypatch.setenv("GITHUB_ENV", "secret")
    asked = []

    def ran(words: list[str], folder: Path, work: Path, limit: int) -> tuple[str, str]:
        asked.append(words)
        assert (folder / "ball-in-a-block.yaml").is_file() and (folder / "mesh.vtu").is_file()
        assert (folder / "image_to_mesh.py").is_file()
        assert "GITHUB_ENV" not in docs.environment(work)
        return ("ended with 1", "why") if words[1] == "cad" else ("", "")

    monkeypatch.setattr(docs, "run_command", ran)
    first, second = docs.run_page(page, TABLE, tmp_path)
    assert (first.problem, first.what) == ("ended with 1", "omphys cad microstructure.vtk")
    assert second.problem == ""
    assert asked[-1] == ["omphys", "run", "ball-in-a-block.yaml"]


def test_a_program_that_fails_is_a_problem(tmp_path: Path) -> None:
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "x.py").write_text("print('no')\nraise SystemExit(3)\n")
    told = docs.run_command(["python", "examples/x.py"], tmp_path, tmp_path, 60)
    assert told[0] == "ended with 3" and told[1].strip() == "no"
    assert docs.run_command(["git", "status"], tmp_path, tmp_path, 60)[0].startswith("not a")


# ------------------------------------------------------------------------------- the links
def _link(uri: str, status: str = "working", info: str = "") -> dict[str, Any]:
    return {"filename": "x.md", "lineno": 1, "uri": uri, "status": status, "info": info}


def test_only_a_page_that_is_not_there_fails() -> None:
    found = [_link(f"https://a.org/{k}") for k in range(20)]
    found += [
        _link("https://a.org/gone", "broken", "404 Client Error: Not Found for url"),
        _link("https://a.org/known", "broken", "404 Client Error: Not Found for url"),
        _link("https://a.org/robots", "broken", "403 Client Error: Forbidden for url"),
        _link("https://a.org/down", "broken", "HTTPSConnectionPool: 404 tries"),
        _link("https://a.org/slow", "timeout", ""),
        _link("missing.md", "broken", ""),
    ]
    broken, unknown = docs.judge_links(found, {"https://a.org/known": "why"})
    assert [line.split(": ")[1] for line in broken] == ["https://a.org/gone", "missing.md"]
    assert len(unknown) == 3


def test_a_check_without_network_fails() -> None:
    broken, _ = docs.judge_links([_link("https://a.org", "broken", "no route")], {})
    assert "gave no answer" in broken[0]

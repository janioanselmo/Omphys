"""The messages of a run in the language of the window (ADR 0073).

A message without its translation fails, and so does one whose places take something else than what
the engine puts there: the translator of the window itself reads an example of each.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]

pytest.importorskip("omphys_gui")


def _load(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


translations = _load("translations")
run_messages = _load("run_messages")


@pytest.fixture(scope="module")
def code() -> run_messages.Code:  # type: ignore[name-defined]
    return run_messages.code()


@pytest.fixture(scope="module")
def said(code: run_messages.Code) -> dict[str, list[run_messages.Message]]:  # type: ignore[name-defined]
    return run_messages.by_package(code.messages())


@pytest.mark.parametrize("language", translations.LANGUAGES)
@pytest.mark.parametrize("name", run_messages.packages())
def test_every_message_of_a_run_is_translated(
    name: str,
    language: str,
    said: dict[str, list[run_messages.Message]],  # type: ignore[name-defined]
) -> None:
    left = run_messages.untranslated(said[name], run_messages.known(name, language))
    if left:
        file = translations.message_file(name, language).relative_to(ROOT).as_posix()
        pytest.fail(
            "Messages of a run that the window shows in English. To pass, put each sentence in\n"
            f"{file}, or correct its\n"
            "places ({0:names}, {1:said}...: see omphys_gui/model/messages.py):\n"
            + "\n".join(f"{m.file}:{m.line}\n    {m.shape}\n    {m.example}" for m in left),
            pytrace=False,
        )


def test_the_messages_are_found(said: dict[str, list[run_messages.Message]]) -> None:  # type: ignore[name-defined]
    """The search still finds what a run says: it does not pass for having found nothing."""
    assert len(said["core"]) > 1000
    assert all(said[name] for name in said if name != "chemistry")


@pytest.mark.parametrize("language", translations.LANGUAGES)
def test_no_text_of_the_engine_is_forgotten(
    language: str,
    code: run_messages.Code,  # type: ignore[name-defined]
    said: dict[str, list[run_messages.Message]],  # type: ignore[name-defined]
) -> None:
    left = run_messages.unseen(code, [m for messages in said.values() for m in messages], language)
    if left:
        pytest.fail(
            "Texts of the engine that no translation has. To pass, translate each, or add it to\n"
            "NOT_SAID in scripts/run_messages.py if no user reads it in a run:\n"
            + "\n".join(left),
            pytrace=False,
        )


def _examples(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str) -> list[str]:
    (tmp_path / "code.py").write_text(code, encoding="utf-8")
    monkeypatch.setattr(run_messages, "ROOT", tmp_path)
    return sorted(m.example for m in run_messages.Code([tmp_path]).messages())


def test_a_message_is_put_together_as_the_code_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = _examples(
        tmp_path,
        monkeypatch,
        'ADVICE = "use a finer mesh"\n'
        "def why(count: int, names: list[str], still: bool) -> str:\n"
        '    end = "in the step" if still else "in the study"\n'
        "    return f\"{count} of {', '.join(names)} failed {end}\"\n"
        "def solve(label: str, error: Exception) -> None:\n"
        '    msg = f"physics {label}: {why(3, [], True)}; {ADVICE}"\n'
        "    raise SimulationError(msg)\n"
        "def note(context, size: float) -> None:\n"
        '    context.notes.append(f"the cell has {size:.3g} m")\n',
    )
    assert found == [
        "physics name: 3 of a, b failed in the step; use a finer mesh",
        "physics name: 3 of a, b failed in the study; use a finer mesh",
        "the cell has 1.5 m",
    ]


def test_a_new_message_and_a_wrong_place_are_told(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code = "raise SimulationError(f\"no mode for {', '.join(names)}\")\n"
    (tmp_path / "code.py").write_text(code, encoding="utf-8")
    monkeypatch.setattr(run_messages, "ROOT", tmp_path)
    messages = list(run_messages.Code([tmp_path]).messages())
    assert len(run_messages.untranslated(messages, {})) == 1
    assert len(run_messages.untranslated(messages, {"no mode for {0}": "nenhum em {0}"})) == 1
    assert not run_messages.untranslated(messages, {"no mode for {0:names}": "nenhum em {0}"})

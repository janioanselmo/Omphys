"""No odd model file breaks the reader (test B5 of the validation before 2.0.0).

The same spoiled files every time: a failure shows the seed, the change and the command that
repeats it. ``scripts/fuzz_models.py`` alone takes new seeds, for as long as it is asked.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
SEED = 20
EACH = 2
"""Files made of each example."""


def _load(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


fuzz = _load("fuzz_models")


def test_spoiled_examples_end_in_a_model_or_in_problems() -> None:
    count = EACH * len(fuzz.examples())
    outcome = fuzz.run(fuzz.cases(SEED, count), most=5)
    assert not outcome.failures, "\n\n" + "\n\n".join(outcome.failures)
    assert outcome.files == count


def test_a_seed_gives_the_same_file_and_most_seeds_another() -> None:
    chosen = list(fuzz.cases(SEED, 30))
    contents = [case.content() for case in chosen]
    assert contents == [case.content() for case in fuzz.cases(SEED, 30)]
    original = [case.source.encode("utf-8") for case in chosen]
    assert sum(raw != old for (raw, _), old in zip(contents, original, strict=True)) >= 28


def test_a_failure_says_how_to_repeat_it() -> None:
    case = next(fuzz.cases(SEED, 1))
    text = fuzz.described(case, fuzz.Failure("validate", "KeyError in x.py:y", "KeyError: 1"))
    assert f"python scripts/fuzz_models.py --repeat {case.example} {SEED}" in text
    assert "@@" in text


def test_a_message_of_python_and_one_without_a_line_are_failures() -> None:
    class Problem(SimpleNamespace):
        def __str__(self) -> str:
            return str(self.message)

    problems = [
        Problem(message="'NoneType' object is not iterable", line=2),
        Problem(message="unknown region", line=None),
        Problem(message="unknown region", line=99),
        Problem(message="unknown region", line=2),
    ]
    marks = [f.mark for f in fuzz._message_failures("validate", problems, 10)]
    assert marks == [
        "a message of Python: NoneType",
        "a problem without a line: unknown region",
        "a line that the file has not",
    ]

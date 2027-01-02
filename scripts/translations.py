"""What there is to translate, and what is left (ADR 0073).

    uv run python scripts/translations.py                 # how much of each file is translated
    uv run python scripts/translations.py --missing heat  # the English texts it still lacks
    uv run python scripts/translations.py --language es   # only of one language
    uv run python scripts/translations.py --outside       # texts of the interface out of tr()

``gui`` is the interface, ``core`` the model file, and the others are the installed modules. A
translation whose English text is not in the program any more is an orphan: the text was changed
or taken out, so translate the new one and delete it. The tests refuse orphans and what is left.
"""

from __future__ import annotations

import argparse
import ast
import bisect
import difflib
import errno
import json
import os
import re
from collections.abc import Iterable, Iterator
from functools import cache
from importlib.metadata import entry_points
from importlib.util import find_spec
from pathlib import Path
from string import Formatter

from pydantic_core._pydantic_core import list_all_errors

ROOT = Path(__file__).resolve().parents[1]
GUI = ROOT / "gui" / "src" / "omphys_gui"
LANGUAGES = tuple(sorted(f.stem for f in (GUI / "locales").glob("*.json") if "." not in f.stem))
"""The languages to check: those of the interface. Each package must have them all."""
MARKS = re.compile(r"\{[^{}]*\}|``[^`]+``|\$\w+|\w*_\w+")
"""What a translation must keep: places to fill in, names of the model file, symbols."""


def gui_texts() -> frozenset[str]:
    """Return the English texts inside the ``tr()`` and ``later()`` calls of the interface."""
    return frozenset(text for file in sorted(GUI.rglob("*.py")) for text in _said(file))


def _said(file: Path) -> Iterator[str]:
    tree = ast.parse(file.read_text(encoding="utf-8"))
    named = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign) and _is_text(node.value)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for call in ast.walk(tree):
        if not _is_tr(call):
            continue
        parts = [call.args[0]]
        while parts:
            part = parts.pop()
            if isinstance(part, ast.IfExp):  # tr("a" if x else "b") says both
                parts += [part.body, part.orelse]
            elif _is_text(part) and part.value:
                yield part.value
            elif isinstance(part, ast.Name) and part.id in named:
                yield named[part.id]


def outside_tr() -> dict[str, list[str]]:
    """Return what looks like a text for people and is not inside ``tr()``, by file.

    It is an estimate: several words that start with a capital, in no docstring and no error of
    the program. Some are not shown to anyone.
    """
    found = {}
    for file in sorted(GUI.rglob("*.py")):
        tree = ast.parse(file.read_text(encoding="utf-8"))
        skip: set[int] = set()
        for node in ast.walk(tree):
            quiet = isinstance(node, ast.Expr) and _is_text(node.value)
            if quiet or _is_tr(node):
                skip.update(map(id, ast.walk(node)))
        texts = [
            node.value
            for node in ast.walk(tree)
            if _is_text(node) and id(node) not in skip and re.match(r"[A-Z][a-z]+ \S", node.value)
        ]
        if texts:
            found[file.relative_to(GUI).as_posix()] = texts
    return found


def _is_text(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def _is_tr(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call) or not node.args:
        return False
    name = node.func
    return getattr(name, "attr", getattr(name, "id", "")) in ("tr", "later")


def schema_texts() -> dict[str, frozenset[str]]:
    """Return the English texts of the model file: the core's, and what each module adds."""
    from omphys.application.dto import complete_schema, localized_schema
    from omphys.infrastructure.gmsh.cad import CadSource
    from omphys.infrastructure.gmsh.csg import CsgSource
    from omphys.infrastructure.gmsh.freecad import FreeCadSource
    from omphys.infrastructure.gmsh.meshfile import MeshFileSource
    from omphys.infrastructure.gmsh.primitives import PrimitiveSource
    from omphys.infrastructure.gmsh.stl import StlSource

    shapes = (CadSource, FreeCadSource, StlSource, MeshFileSource, PrimitiveSource, CsgSource)

    def texts(kind: str = "", one: object = None) -> frozenset[str]:
        declared = {k: (one,) if k == kind else () for k in ("physics", "couplings")}
        schema = complete_schema.complete_model_schema(
            declared["physics"],  # type: ignore[arg-type]
            declared["couplings"],  # type: ignore[arg-type]
            shapes,
            co_simulations=(one,) if kind == "cosimulation" else (),  # type: ignore[arg-type]
        )
        return localized_schema.schema_texts(schema)

    found = {"core": texts()}
    for kind in ("physics", "couplings", "cosimulation"):
        for entry in entry_points(group=f"omphys.{kind}"):
            module = entry.module.split(".")[0].removeprefix("omphys_")
            new = texts(kind, entry.load()) - found["core"]
            found[module] = found.get(module, frozenset()) | new
    return found


def translated(name: str, language: str) -> dict[str, str]:
    """Return the translations of ``gui``, ``core`` or a module."""
    from omphys.infrastructure.plugins.locales import read_texts

    if name == "gui":
        texts: dict[str, str] = json.loads(locale_file(name, language).read_text(encoding="utf-8"))
        return texts
    package = "omphys" if name == "core" else f"omphys_{name}"
    return read_texts(f"{package}:locales", language)


def locale_file(name: str, language: str) -> Path:
    """Return the file with the translations of ``gui``, ``core`` or a module."""
    if name == "gui":
        return GUI / "locales" / f"{language}.json"
    folder, package = (
        ("core", "omphys") if name == "core" else (f"modules/{name}", f"omphys_{name}")
    )
    return ROOT / folder / "src" / package / "locales" / f"{language}.json"


def orphans(name: str, texts: frozenset[str], language: str) -> list[str]:
    """Return what to do about each translation whose English text is gone, with its line."""
    file = locale_file(name, language)
    lines = file.read_text(encoding="utf-8").splitlines() if file.is_file() else []
    there = translated(name, language)
    left = sorted(texts - there.keys())
    found = []
    for old in sorted(there.keys() - texts):
        key = f"{json.dumps(old, ensure_ascii=False)}:"
        line = next((n for n, text in enumerate(lines, 1) if text.lstrip().startswith(key)), 0)
        close = difflib.get_close_matches(old, left, n=1, cutoff=0.6)
        new = json.dumps(close[0], ensure_ascii=False) if close else ""
        todo = (
            f"the English text now is {new}: put it here and correct the translation, or delete "
            "the line"
            if new
            else "the English text is gone: delete the line"
        )
        found.append(f"{file.relative_to(ROOT).as_posix()}:{line}: {todo}\n    was {key[:-1]}")
    return found


def message_file(name: str, language: str) -> Path:
    """Return the file with the messages of the check, of ``core`` or a module."""
    return locale_file(name, language).with_suffix(".messages.json")


def messages(name: str, language: str) -> dict[str, str]:
    """Return the sentences of the check that ``core`` or a module translates."""
    file = message_file(name, language)
    texts: dict[str, str] = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    return texts


def places(text: str) -> set[str]:
    """Return the numbers of the places in a sentence of the check."""
    return {place for _, place, *_ in Formatter().parse(text) if place is not None}


def unsaid(name: str, language: str) -> list[str]:
    """Return the sentences of the check that the program does not say any more, with the line.

    Each piece between two places of a sentence must stand in the code of the package, of the
    core, or of the libraries and the system whose errors the check passes on: in one text, or in
    some that join end to end, since the program puts many of its sentences together.
    """
    sources = [ROOT / "core" / "src", message_file(name, language).parents[1]]
    sources += [Path(str(find_spec(library).origin)).parent for library in ("yaml", "pint")]
    said = _Said(sources)
    library = [
        re.compile(re.sub(r"\\\{\w+\\\}", ".*", re.escape(error["message_template_python"])))
        for error in list_all_errors()
    ]
    library += [re.compile(re.escape(os.strerror(number))) for number in errno.errorcode]
    lines = message_file(name, language).read_text(encoding="utf-8").splitlines()
    found = []
    for english in messages(name, language):
        pieces = [text for text, *_ in Formatter().parse(english)]
        if any(each.fullmatch("0".join(pieces)) for each in library):
            continue
        for piece in pieces:
            if not said.has(piece) and piece.replace(" ", "_") not in said.texts:
                key = f"{json.dumps(english, ensure_ascii=False)}:"
                line = next(n for n, text in enumerate(lines, 1) if text.lstrip().startswith(key))
                file = message_file(name, language).relative_to(ROOT).as_posix()
                found.append(f"{file}:{line}: the program does not say {piece!r} any more")
    return found


class _Said:
    """The texts in the code of some folders."""

    def __init__(self, folders: Iterable[Path]) -> None:
        self.texts = frozenset().union(*map(_constants, folders))
        self._all = "\0".join(self.texts)
        self._starts = sorted(self.texts)
        self._ends = sorted(text[::-1] for text in self.texts)

    def has(self, piece: str) -> bool:
        """Say if a piece is in one text, or is an end, whole texts or numbers, and a start."""
        if piece in self._all:
            return True
        reached = {n for n in range(1, len(piece)) if _starts(self._ends, piece[:n][::-1])}
        for at in range(1, len(piece)):
            if at in reached:
                if _starts(self._starts, piece[at:]):
                    return True
                for to in range(at + 1, len(piece)):
                    if piece[at:to] in self.texts or piece[at:to].isdecimal():
                        reached.add(to)
        return False


def _starts(texts: list[str], start: str) -> bool:
    """Say whether one of some sorted texts starts so."""
    at = bisect.bisect_left(texts, start)
    return at < len(texts) and texts[at].startswith(start)


@cache
def _constants(folder: Path) -> frozenset[str]:
    return frozenset(
        node.value
        for file in folder.rglob("*.py")
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8")))
        if _is_text(node) and node.value
    )


def broken(english: str, translation: str) -> str:
    """Return what a translation lost of its English text, or an empty text."""
    kept, wanted = (sorted(set(MARKS.findall(text))) for text in (translation, english))
    if kept != wanted:
        return f"{translation!r} must keep {wanted} of {english!r}"
    if english.replace("&&", "").count("&") != translation.replace("&&", "").count("&"):
        return f"{translation!r} must mark one letter with & as {english!r} does"
    return "" if translation.strip() else f"{english!r} has an empty translation"


def main() -> None:
    """Report how much is translated, or what is left."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])  # type: ignore[union-attr]
    parser.add_argument("--missing", metavar="NAME", help="list what gui, core or a module lacks")
    parser.add_argument("--language", choices=LANGUAGES, help="only this one, and not all of them")
    parser.add_argument("--outside", action="store_true", help="list texts out of tr()")
    asked = parser.parse_args()
    if asked.outside:
        for file, texts in outside_tr().items():
            print(f"{file}: {len(texts)}")
            for text in texts:
                print(f"    {text!r}")
        return
    said = {"gui": gui_texts(), **schema_texts()}
    languages = (asked.language,) if asked.language else LANGUAGES
    if asked.missing:
        if asked.missing not in said:
            parser.error(f"no {asked.missing!r}: choose among {', '.join(said)}")
        for language in languages:
            left = sorted(said[asked.missing] - translated(asked.missing, language).keys())
            if len(languages) > 1:
                print(f"{language}:")
            print(json.dumps(dict.fromkeys(left, ""), ensure_ascii=False, indent=2))
        return
    for language in languages:
        print(f"{language}:")
        for name, texts in said.items():
            there = translated(name, language)
            gone = len(there.keys() - texts)
            note = f", {gone} orphans" if gone else ""
            print(f"{name:14}{len(texts & there.keys()):5} of {len(texts)}{note}")
    print(f"{'out of tr()':14}{sum(map(len, outside_tr().values())):5} texts of the interface")


if __name__ == "__main__":
    main()

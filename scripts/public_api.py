"""The names of a released version that programs of its users rely on (test C4).

    uv run python scripts/public_api.py write 1.6.3     # from the tag, to benchmarks/compatibility
    uv run python scripts/public_api.py compare 1.6.3   # with the code here

They are the public names of ``MODULES``, which the guides and the reference import, with the
arguments of the functions and the attributes of the classes, and the commands of ``omphys`` with
their options. A new name is no break. One that goes, or that asks for something else, is, and has
to be in ``api_intended_breaks.yaml`` with the reason: ``scripts/tests/test_public_api.py`` checks
it. The list of a version is only ever written from its tag.
"""

from __future__ import annotations

import argparse
import dataclasses
import enum
import importlib
import inspect
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "benchmarks" / "compatibility"
BREAKS = STORE / "api_intended_breaks.yaml"
SOURCES = ("core/src", "runner/src")
API = "omphys.interfaces.api"
MODULES = (
    "omphys",
    API,
    # docs/reference/index.md
    "omphys.domain.modules.manifest",
    "omphys.domain.modules.registry",
    "omphys.application.use_cases.list_modules",
    "omphys.infrastructure.plugins.entry_points",
    # docs/how-to/run-a-sensitivity-study.md and docs/reference/progress.md
    "omphys.interfaces.uq",
    "omphys.application.ports.progress",
    # docs/how-to/run-the-engine-from-python.md
    "omphys_runner",
    "omphys_runner.engine_file",
    "omphys_runner.progress",
    # docs/how-to/create-a-module.md
    "omphys.domain.physics",
    "omphys.domain.shared",
    "omphys.domain.coupling",
    "omphys.application.dto.migration",
)
BY_SYSTEM = (
    ("omphys_runner", "RunnerConfig", "mode"),
    ("omphys_runner.engine_file", "default_path", "platform"),
)
"""Arguments whose default is another on Windows and on Linux: it is not compared."""

Described = dict[str, Any]


# ------------------------------------------------------------------------------ what is there
def _default(value: object) -> str:
    """Return a default as text; one that is no plain value only says that there is one."""
    if isinstance(value, enum.Enum):
        return f"{type(value).__name__}.{value.name}"
    return repr(value) if isinstance(value, str | int | float | tuple | None) else "..."


def _parameters(called: Any) -> list[list[str | None]] | None:
    """Return name, kind and default (``None`` if there is none) of each argument."""
    try:
        found = inspect.signature(called).parameters.values()
    except (TypeError, ValueError):
        return None
    return [
        [p.name, p.kind.name, None if p.default is p.empty else _default(p.default)]
        for p in found
        if not p.name.startswith("_")
    ]


def _attributes(described: type) -> list[str]:
    """Return the public attributes, without those of Python's own classes."""
    own = {name for base in described.__mro__ if _ours(base) for name in vars(base)}
    if dataclasses.is_dataclass(described):
        own |= {field.name for field in dataclasses.fields(described)}
    return sorted(name for name in own if not name.startswith("_"))


def _ours(thing: object) -> bool:
    return str(getattr(thing, "__module__", "")).partition(".")[0] in {"omphys", "omphys_runner"}


def _describe(thing: Any) -> Described:
    if inspect.isclass(thing):
        about: Described = {"kind": "class", "attributes": _attributes(thing)}
        protocol = getattr(thing, "_is_protocol", False)
        if not issubclass(thing, enum.Enum) and not protocol:
            about["parameters"] = _parameters(thing)
        return about
    if inspect.isfunction(thing):
        return {"kind": "function", "parameters": _parameters(thing)}
    return {"kind": "value"}


def _names(module: ModuleType) -> Iterator[str]:
    """Return ``__all__``, or the public names of the module.

    The API has those that it imports from Omphys too: programs take the reports from it.
    """
    if hasattr(module, "__all__"):
        yield from module.__all__
        return
    for name, thing in vars(module).items():
        source = getattr(thing, "__module__", None) if hasattr(thing, "__name__") else None
        elsewhere = not _ours(thing) if module.__name__ == API else source != module.__name__
        imported = getattr(thing, "__name__", None) == name and elsewhere
        future = type(thing).__module__ == "__future__"
        if not (name.startswith("_") or inspect.ismodule(thing) or imported or future):
            yield name


def _commands(command: Any, path: str, parent: Any = None) -> Iterator[tuple[str, Described]]:
    """Return a command and those below it, with the arguments and the options of each."""
    options = {}
    context = command.make_context(path, [], parent=parent, resilient_parsing=True)
    for param in command.params:
        if getattr(param, "hidden", False):
            continue
        about = {
            "required": bool(param.required),
            "flag": bool(getattr(param, "is_flag", False)),
            "many": bool(getattr(param, "multiple", False)) or param.nargs == -1,
            "default": "..." if callable(param.default) else _default(param.default),
            "choices": _choices(param.display_type(context)),
        }
        option = param.param_type_name == "option"
        for name in [*param.opts, *param.secondary_opts] if option else [param.name.upper()]:
            options[name] = about
    yield path, options
    for name, sub in getattr(command, "commands", {}).items():
        if not sub.hidden:
            yield from _commands(sub, f"{path} {name}", context)


def _choices(shown: str) -> list[str]:
    """Return the words that an option takes, which its type is shown with: ``[native|wsl]``."""
    return sorted(shown.strip("[]").split("|")) if shown.startswith("[") else []


def snapshot() -> Described:
    """Return the public names of the code that this Python imports."""
    from typer.main import get_command

    from omphys.interfaces.cli.main import app

    names = {}
    for place in MODULES:
        module = importlib.import_module(place)
        names[place] = {name: _describe(getattr(module, name)) for name in sorted(_names(module))}
    for place, name, argument in BY_SYSTEM:
        for given in names[place][name]["parameters"]:
            if given[0] == argument:
                given[2] = "..."
    return {"python": names, "commands": dict(_commands(get_command(app), "omphys"))}


def of_tag(version: str) -> Described:
    """Return the public names of a version, from its tag."""
    with tempfile.TemporaryDirectory() as folder:
        git = ["git", "archive", f"v{version}", "--", *SOURCES]
        archive = subprocess.run(git, cwd=ROOT, capture_output=True, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(folder, filter="data")
        paths = os.pathsep.join(str(Path(folder, source)) for source in SOURCES)
        done = subprocess.run(
            [sys.executable, __file__, "show", "--from", folder],
            env={**os.environ, "PYTHONPATH": paths, "PYTHONIOENCODING": "utf-8"},
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
    found: Described = json.loads(done.stdout)
    return found


# ------------------------------------------------------------------------------ comparison
_BY_PLACE = ("POSITIONAL_ONLY", "POSITIONAL_OR_KEYWORD")


def _call_breaks(old: Sequence[Sequence[Any]], new: Sequence[Sequence[Any]]) -> Iterator[str]:
    """Return why a call that was good may not be, or may do something else."""
    now = {name: (kind, default) for name, kind, default in new}
    takes_any = any(kind == "VAR_KEYWORD" for _, kind, _ in new)
    for name, kind, default in old:
        if name not in now:
            if not (takes_any and kind == "KEYWORD_ONLY"):
                yield f"argument {name} is gone"
            continue
        if now[name][0] not in {kind, "POSITIONAL_OR_KEYWORD"}:
            yield f"argument {name} is {now[name][0]}, it was {kind}"
        if default != now[name][1]:
            said = "required" if now[name][1] is None else f"{now[name][1]} by default"
            if default is not None:  # one that was required may have a default now
                yield f"argument {name} is {said}, it was {default}"
    for name, kind, default in new:
        required = default is None and not kind.startswith("VAR_")
        if required and name not in {n for n, *_ in old}:
            yield f"argument {name} is new and required"
    before, after = ([n for n, k, _ in side if k in _BY_PLACE] for side in (old, new))
    for place, (was, here) in enumerate(zip(before, after, strict=False), 1):
        if was != here:  # the others moved with it
            yield f"argument {place}, given by its place, is {here}; it was {was}"
            break


def _name_breaks(old: Described, new: Described) -> Iterator[str]:
    if old["kind"] != new["kind"]:
        yield f"is a {new['kind']}, it was a {old['kind']}"
        return
    for name in old.get("attributes", ()):
        if name not in new["attributes"]:
            yield f"attribute {name} is gone"
    if old.get("parameters") is not None and new.get("parameters") is not None:
        yield from _call_breaks(old["parameters"], new["parameters"])


def _option_breaks(old: Described, new: Described) -> Iterator[str]:
    for name, before in old.items():
        now = new.get(name)
        if now is None:
            yield f"{name} is gone"
            continue
        if now["required"] and not before["required"]:
            yield f"{name} is required"
        if now["flag"] != before["flag"]:
            yield f"{name} {'takes no value' if now['flag'] else 'needs a value'}"
        if before["many"] and not now["many"]:
            yield f"{name} is given once only"
        if now["default"] != before["default"] and not before["required"]:
            yield f"{name} is {now['default']} by default, it was {before['default']}"
        gone = set(before["choices"]) - set(now["choices"]) if now["choices"] else set()
        if gone or (now["choices"] and not before["choices"]):
            yield f"{name} takes {', '.join(now['choices'])} only"
    for name, now in new.items():
        if name not in old and now["required"]:
            yield f"{name} is new and required"


def breaks(old: Described, new: Described) -> list[str]:
    """Return what a program or a command line written for one version may not find in another."""
    found = []
    for place, names in old["python"].items():
        for name, before in names.items():
            now = new["python"].get(place, {}).get(name)
            said = ["is gone"] if now is None else _name_breaks(before, now)
            found += [f"{place}.{name}: {what}" for what in said]
    for command, options in old["commands"].items():
        now = new["commands"].get(command)
        said = ["is gone"] if now is None else _option_breaks(options, now)
        found += [f"`{command}`: {what}" for what in said]
    return found


def intended() -> dict[str, Mapping[str, str]]:
    """Return the breaks that are meant, each by the text that :func:`breaks` gives."""
    import yaml

    entries = yaml.safe_load(BREAKS.read_text(encoding="utf-8"))["breaks"]
    return {entry["what"]: entry for entry in entries}


def stored(version: str) -> Described:
    """Return the public names kept of a version."""
    found: Described = json.loads((STORE / f"api_{version}.json").read_text(encoding="utf-8"))
    return found


def text_of(names: Described) -> str:
    """Return a list as JSON with one line for each name and each command."""
    lines = []
    for part, groups in names.items():
        inner = []
        for group, entries in groups.items():
            rows = [f"   {json.dumps(k)}: {json.dumps(v)}" for k, v in entries.items()]
            body = "{\n" + ",\n".join(rows) + "\n  }" if rows else "{}"
            inner.append(f"  {json.dumps(group)}: {body}")
        lines.append(f" {json.dumps(part)}: {{\n" + ",\n".join(inner) + "\n }")
    return "{\n" + ",\n".join(lines) + "\n}\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("write", "keep the names of a tag"), ("compare", "with the code here")):
        commands.add_parser(name, help=text).add_argument("version", help="such as 1.6.3")
    showing = commands.add_parser("show", help="print the names of the code that is imported")
    showing.add_argument("--from", dest="folder", type=Path, help="stop if it is not from there")
    options = parser.parse_args(argv)
    if options.command == "show":
        import omphys

        where = Path(omphys.__file__).resolve()
        if options.folder and not where.is_relative_to(options.folder.resolve()):
            raise SystemExit(f"omphys is imported from {where}")
        print(text_of(snapshot()), end="")
        return 0
    if options.command == "write":
        path = STORE / f"api_{options.version}.json"
        path.write_text(text_of(of_tag(options.version)), encoding="utf-8", newline="\n")
        return 0
    meant = intended()
    found = breaks(stored(options.version), snapshot())
    for what in found:
        print(what + (" [intended]" if what in meant else ""))
    return 1 if any(what not in meant for what in found) else 0


if __name__ == "__main__":
    sys.exit(main())

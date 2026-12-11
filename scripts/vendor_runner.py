"""Copy the engine runner into the FreeCAD add-on, or check that the copy is identical.

The add-on runs in FreeCAD's own Python, where nothing can be installed with pip offline
(ADR 0030), so it keeps a copy of ``omphys-runner`` (ADR 0036 §5, author's answer 3):
``runner/src/omphys_runner/*.py`` -> ``integrations/freecad_workbench/omphys_freecad/_runner/``.
The runner uses relative imports only, so the copy is byte for byte the same; a unit test
(``scripts/tests/test_vendor_runner.py``) fails when they differ.

Usage (from the repository root)::

    uv run python scripts/vendor_runner.py          # write the copy
    uv run python scripts/vendor_runner.py --check  # exit 1 if the copy differs

Standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "runner" / "src" / "omphys_runner"
TARGET = ROOT / "integrations" / "freecad_workbench" / "omphys_freecad" / "_runner"


def sources(source: Path = SOURCE) -> dict[str, bytes]:
    """Return the runner's Python files, by name, as bytes."""
    return {path.name: path.read_bytes() for path in sorted(source.glob("*.py"))}


def differences(source: Path = SOURCE, target: Path = TARGET) -> list[str]:
    """Return what differs between the runner and the add-on's copy; empty if identical."""
    wanted = sources(source)
    found = sources(target) if target.is_dir() else {}
    problems = [f"{name}: missing in the copy" for name in sorted(set(wanted) - set(found))]
    problems += [f"{name}: not in the runner" for name in sorted(set(found) - set(wanted))]
    problems += [
        f"{name}: differs from the runner"
        for name in sorted(set(wanted) & set(found))
        if wanted[name] != found[name]
    ]
    return problems


def vendor(source: Path = SOURCE, target: Path = TARGET) -> list[Path]:
    """Write the copy (and remove files the runner no longer has); return the files written."""
    target.mkdir(parents=True, exist_ok=True)
    wanted = sources(source)
    for stale in target.glob("*.py"):
        if stale.name not in wanted:
            stale.unlink()
    written = []
    for name, data in wanted.items():
        path = target / name
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
            written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    """Command line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only check; exit 1 on differences")
    options = parser.parse_args(argv)
    if options.check:
        problems = differences()
        for problem in problems:
            print(f"{TARGET.relative_to(ROOT)}/{problem}", file=sys.stderr)
        if problems:
            print("Run: uv run python scripts/vendor_runner.py", file=sys.stderr)
        return 1 if problems else 0
    for path in vendor():
        print(f"wrote {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

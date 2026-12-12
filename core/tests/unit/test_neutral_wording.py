"""The repository names no commercial reference code (author's decision, 2026-12-12).

Cross-checks against an independent reference solution are run internally; the public
text stays neutral and publishes only relative differences. This test scans every file
under version control for the product names that used to appear, so that they do not come
back. The names are assembled from pieces so that this file does not match itself.

``governance/`` and ``CLAUDE.md`` are excluded for now: the maintainers' session
neutralises them and then removes the exclusion.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]

# Case-insensitive patterns, built from pieces (see the module docstring).
FORBIDDEN = re.compile("|".join(["com" + "sol", r"\b" + "m" + "ph" + r"\b"]), re.IGNORECASE)

# Paths (relative to the repository, POSIX) not scanned: none, every tracked file is.
EXCLUDED_PREFIXES: tuple[str, ...] = ()
EXCLUDED_FILES: frozenset[str] = frozenset()


def tracked_files() -> list[str]:
    """Return the files under version control, or skip without git or a checkout."""
    git = shutil.which("git")
    if git is None or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    listing = subprocess.run([git, "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True)
    return [name for name in listing.stdout.decode("utf-8").split("\0") if name]


def test_tracked_files_name_no_commercial_reference_code() -> None:
    hits: list[str] = []
    for name in tracked_files():
        if name in EXCLUDED_FILES or name.startswith(EXCLUDED_PREFIXES):
            continue
        if FORBIDDEN.search(name):
            hits.append(f"{name}: in the file name")
        path = ROOT / name
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue  # binary file
        text = data.decode("utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), start=1):
            if FORBIDDEN.search(line):
                hits.append(f"{name}:{number}: {line.strip()[:80]}")
    assert not hits, "neutral wording required (2026-12-12):\n" + "\n".join(hits)

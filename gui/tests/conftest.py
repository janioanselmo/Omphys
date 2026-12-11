"""GUI tests: the document model runs in the unit job; ``qt/`` needs PySide6 and a display.

The FEM jobs (conda environment) have neither ruamel.yaml nor Qt: there nothing is collected.
The Qt tests are marked ``qt``; the GUI job runs them with ``QT_QPA_PLATFORM=offscreen``.
"""

from __future__ import annotations

import os
from importlib.util import find_spec
from pathlib import Path

import pytest

collect_ignore_glob: list[str] = []
if find_spec("ruamel") is None or find_spec("omphys_gui") is None:
    collect_ignore_glob.append("*")
elif find_spec("PySide6") is None or find_spec("pytestqt") is None:
    collect_ignore_glob.append("qt/*")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QT_FOLDER = Path(__file__).parent / "qt"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if QT_FOLDER in Path(item.path).parents:
            item.add_marker(pytest.mark.qt)


@pytest.fixture
def examples() -> Path:
    return Path(__file__).resolve().parents[2] / "examples"

"""GUI tests: the document model runs in the unit job; ``qt/`` needs PySide6 and a display.

The FEM jobs (conda environment) have neither ruamel.yaml nor Qt: there nothing is collected.
The Qt tests are marked ``qt``; the GUI job runs them with ``QT_QPA_PLATFORM=offscreen``.
"""

from __future__ import annotations

import os
from functools import cache
from importlib.util import find_spec
from pathlib import Path

import pytest

collect_ignore_glob: list[str] = []
if find_spec("ruamel") is None or find_spec("omphys_gui") is None:
    collect_ignore_glob.append("*")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

QT_FOLDER = Path(__file__).parent / "qt"


@cache
def qt_loads() -> bool:
    """Whether Qt's GUI module loads (it needs libEGL and friends on Linux)."""
    try:
        import PySide6.QtGui  # noqa: F401
    except ImportError:
        return False
    return True


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Leave the Qt tests out where pytest-qt is off (``-p no:pytest-qt``) or Qt cannot load."""
    if collection_path != QT_FOLDER and QT_FOLDER not in collection_path.parents:
        return None
    if not config.pluginmanager.has_plugin("pytest-qt") or not qt_loads():
        return True
    return None


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if QT_FOLDER in Path(item.path).parents:
            item.add_marker(pytest.mark.qt)


@pytest.fixture
def examples() -> Path:
    return Path(__file__).resolve().parents[2] / "examples"


@pytest.fixture(scope="session")
def complete_schema() -> dict[str, object]:
    """The complete model schema of the installed modules (read once: it takes seconds)."""
    from omphys.interfaces.api import model_schema

    return model_schema(modules=True)

"""The guard of the repository ``conftest.py`` sees PETSc objects held by a reference cycle."""

from __future__ import annotations

import gc
from collections.abc import Callable
from typing import Any

import pytest

pytest.importorskip("petsc4py")

pytestmark = pytest.mark.integration


@pytest.fixture
def collected(pytestconfig: pytest.Config) -> Callable[[], dict[str, int]]:
    """``collected_petsc_objects`` of the repository's ``conftest.py``, as pytest loaded it."""
    path = pytestconfig.rootpath / "conftest.py"
    for plugin in pytestconfig.pluginmanager.get_plugins():
        if getattr(plugin, "__file__", None) == str(path):
            function: Callable[[], dict[str, int]] = plugin.collected_petsc_objects
            return function
    raise AssertionError(f"{path} is not loaded")


def _vector() -> Any:
    from petsc4py import PETSc

    return PETSc.Vec().createSeq(3)


def test_a_vector_in_a_cycle_is_counted(collected: Callable[[], dict[str, int]]) -> None:
    assert not gc.isenabled()  # the guard holds the collector back during the test
    cycle: list[Any] = [_vector()]
    cycle.append(cycle)
    assert collected() == {}  # still referenced from here
    del cycle
    assert collected() == {"Vec": 1}
    assert collected() == {}


def test_vectors_freed_by_reference_or_destroyed_are_not(
    collected: Callable[[], dict[str, int]],
) -> None:
    _vector()
    cycle: list[Any] = [_vector()]
    cycle.append(cycle)
    cycle[0].destroy()
    del cycle
    assert collected() == {}

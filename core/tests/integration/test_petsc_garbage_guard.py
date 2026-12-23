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


def test_a_vector_of_a_function_in_a_compiled_form_is_counted(
    collected: Callable[[], dict[str, int]],
) -> None:
    """Also when the form comes from the cache, where FFCx leaves no cycle behind."""
    import ufl
    from dolfinx import fem, mesh
    from mpi4py import MPI

    def assemble() -> None:
        square = mesh.create_unit_square(MPI.COMM_WORLD, 2, 2)
        u = fem.Function(fem.functionspace(square, ("Lagrange", 1)))
        assert u.x.petsc_vec.handle
        fem.assemble_scalar(fem.form(u * ufl.dx))

    for _ in range(2):  # the second time the form is in the cache
        assemble()
        assert collected() == {"Vec": 1}

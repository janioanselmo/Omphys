"""PETSc's options database after a run (see ``infrastructure/fenicsx/options.py``)."""

from __future__ import annotations

import pytest

from omphys.infrastructure.fenicsx.options import options_restored

pytest.importorskip("petsc4py")

pytestmark = pytest.mark.integration


def test_the_options_are_restored_also_after_an_error() -> None:
    from petsc4py import PETSc

    database = PETSc.Options()
    try:
        database.setValue("omphys_test_kept", "1")
        database.setValue("omphys_test_flag", None)
        before = database.getAll()
        with pytest.raises(ValueError, match="stopped"), options_restored():
            database.setValue("omphys_test_kept", "2")
            database.setValue("omphys_test_new", "3")
            raise ValueError("stopped")
        assert database.getAll() == before
    finally:
        database.delValue("omphys_test_kept")
        database.delValue("omphys_test_flag")

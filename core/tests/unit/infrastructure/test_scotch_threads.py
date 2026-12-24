"""SCOTCH partitions with one thread, only during the partition and unless the user chose."""

import os

import pytest

from omphys.infrastructure.gmsh.common import SCOTCH_THREADS, single_threaded_scotch


def test_one_thread_during_the_partition_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(SCOTCH_THREADS, raising=False)
    with pytest.raises(RuntimeError), single_threaded_scotch():
        assert os.environ[SCOTCH_THREADS] == "1"
        raise RuntimeError
    assert SCOTCH_THREADS not in os.environ


def test_the_choice_of_the_user_stands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SCOTCH_THREADS, "4")
    with single_threaded_scotch():
        assert os.environ[SCOTCH_THREADS] == "4"
    assert os.environ[SCOTCH_THREADS] == "4"

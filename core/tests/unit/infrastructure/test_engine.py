import pytest

from omphys.infrastructure.engine import engine_missing, single_threaded


def test_engine_missing_names_the_package() -> None:
    error = engine_missing(ModuleNotFoundError("No module named 'dolfinx'", name="dolfinx"))
    assert "dolfinx is not installed" in str(error)
    assert "WSL2" in str(error)


def test_user_thread_choice_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    from contextlib import nullcontext

    monkeypatch.setenv("OMP_NUM_THREADS", "4")
    assert isinstance(single_threaded(), nullcontext)


def test_threads_are_limited_when_threadpoolctl_is_there(monkeypatch: pytest.MonkeyPatch) -> None:
    from contextlib import nullcontext

    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        monkeypatch.delenv(name, raising=False)
    try:
        import threadpoolctl  # noqa: F401
    except ImportError:
        assert isinstance(single_threaded(), nullcontext)
    else:
        with single_threaded() as limits:
            assert not isinstance(limits, nullcontext)

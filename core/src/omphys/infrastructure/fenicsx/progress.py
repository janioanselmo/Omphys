"""Progress events from inside the FEniCSx solve (ADR 0036 §5).

:class:`~omphys.infrastructure.fenicsx.backend.FenicsxSolverBackend` holds the
run's :class:`~omphys.application.ports.progress.ProgressReporter` and makes it
current for the duration of ``solve`` (:func:`reporting`); the time loops, the
segregated loop of coupled physics and Newton's method, deep below, send their
events with :func:`emit`, which adds the fields of the enclosing :func:`scope`
(the study, step and physics being solved). With no reporter current,
:func:`emit` does nothing and :func:`active` is ``False``, so a run without
``--progress`` pays one context-variable lookup per event.

A context variable, rather than a parameter through every solve function,
keeps the progress out of their signatures: it is an observer, not an input.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from types import MappingProxyType
from typing import Any

from omphys.application.ports.progress import ProgressReporter

_reporter: ContextVar[ProgressReporter | None] = ContextVar("omphys_progress", default=None)
_fields: ContextVar[Mapping[str, Any]] = ContextVar(
    "omphys_progress_fields", default=MappingProxyType({})
)
_warned: ContextVar[dict[Any, str] | None] = ContextVar("omphys_warned", default=None)


@contextmanager
def reporting(reporter: ProgressReporter | None) -> Iterator[None]:
    """Make ``reporter`` current inside the block (``None``: no events)."""
    token = _reporter.set(reporter)
    fields = _fields.set({})
    said = _warned.set({})
    try:
        yield
    finally:
        _warned.reset(said)
        _fields.reset(fields)
        _reporter.reset(token)


@contextmanager
def scope(**fields: Any) -> Iterator[None]:
    """Add ``fields`` to every event sent inside the block (nested scopes add up)."""
    token = _fields.set({**_fields.get(), **fields})
    try:
        yield
    finally:
        _fields.reset(token)


def update(**fields: Any) -> None:
    """Set ``fields`` for the events sent from here to the end of :func:`reporting`.

    For loops that move from one step to the next (the study and step number),
    where a ``with`` block per iteration would not fit.
    """
    _fields.set({**_fields.get(), **fields})


def active() -> bool:
    """Whether a reporter is current (to skip work done only for events)."""
    return _reporter.get() is not None


def emit(event: str, **data: Any) -> None:
    """Send ``event`` with ``data`` and the fields of the enclosing scopes (but ``None`` ones)."""
    reporter = _reporter.get()
    if reporter is not None:
        scoped = {k: v for k, v in _fields.get().items() if v is not None}
        reporter.emit(event, {**scoped, **data})


def warn_once(message: str | None, about: str = "") -> None:
    """Warn now, while the run goes on, of something that may be worth stopping it for.

    Once in each step of a study for each thing it is ``about``, whatever its physics and however
    often it is solved again on other meshes; nothing with ``None``. The warning is a Python one,
    which the terminal shows and which becomes a ``warning`` event, from the first process only.
    :func:`warned` gives them all to the notes of the run.
    """
    said = _warned.get()
    if message is None or said is None:
        return
    study, number = _fields.get().get("study"), _fields.get().get("step")
    if (study, number, about) in said:
        return
    text = f"study {study}, step {number}: {message}"
    said[study, number, about] = text
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        warnings.warn(text, RuntimeWarning, stacklevel=2)


def warned() -> tuple[str, ...]:
    """Return what :func:`warn_once` said since :func:`reporting` began."""
    return tuple((_warned.get() or {}).values())


def time_step(index: int, count: int | None, t: float, dt: float, t_end: float) -> None:
    """Send a ``time_step`` event: step ``index`` of ``count`` reached ``t`` (s) with ``dt``."""
    emit("time_step", index=index, count=count, t=t, dt=dt, t_end=t_end)


def monitor_newton(problem: Any) -> None:
    """Report every Newton iteration of a dolfinx ``NonlinearProblem`` as ``newton_iteration``.

    Installs a PETSc SNES monitor once per problem (the problem remembers it),
    only while a reporter is current; the monitor sends nothing when the
    problem is later solved without one. The residual is the SNES function norm,
    the same on every MPI process.
    """
    if not active() or getattr(problem, "_omphys_progress", False):
        return

    def report(_snes: Any, iteration: int, norm: float) -> None:
        emit("newton_iteration", iteration=int(iteration), residual=float(norm))

    problem.solver.setMonitor(report)
    problem._omphys_progress = True

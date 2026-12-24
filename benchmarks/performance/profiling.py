"""Wall time by phase and peak memory of one run, for the performance series (ADR 0055).

The same profiler times an Omphys run and the equivalent plain FEniCSx script, so the
two are measured the same way:

- ``mesh``, ``setup`` and the other phases a script marks itself are timed with
  :meth:`PhaseProfiler.phase` (a ``with`` block);
- ``forms`` (form compilation, JIT included), ``assembly`` (matrices and vectors),
  ``output`` (XDMF/VTX/VTK writes) and ``postprocess`` (derived fields) are timed by
  wrapping the library functions that do them (:meth:`PhaseProfiler.instrument`), with
  the time of nested wrapped calls and of nested linear solves left out (exclusive
  times), so that no second is counted twice;
- ``solve`` is the PETSc ``PCSetUp`` and ``KSPSolve`` events: the factorization of a direct
  solver or the setup of multigrid, and the linear solves, Newton's included. PETSc sets the
  preconditioner up before ``KSPSolve`` starts, so that event alone would leave the
  factorization, most of a direct solve, in ``other``;
- ``other`` is what is left of the run's wall time.

The iterations of the linear solves are counted too, to check that the two tools do the
same work with the iterative solver; the projections of the derived fields, which only
Omphys solves, are left out.

Peak memory is the resident set size high-water mark of each process
(``ru_maxrss``), reported as the maximum over the processes and their sum. Times are
those of rank 0 after a barrier, the slowest process deciding when a phase ends.
"""

from __future__ import annotations

import functools
import importlib
import json
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

PHASES = ("setup", "mesh", "forms", "assembly", "solve", "output", "postprocess", "other")
"""Phases of a run, in the CSV's column order."""

# (module, attribute, phase): library functions timed by wrapping. A target that does
# not exist in the installed version is skipped and listed in the record.
LIBRARY: tuple[tuple[str, str, str], ...] = (
    ("dolfinx.fem", "form", "forms"),
    ("dolfinx.fem.forms", "form", "forms"),
    ("dolfinx.fem.petsc", "_create_form", "forms"),
    ("dolfinx.fem.petsc", "assemble_matrix", "assembly"),
    ("dolfinx.fem.petsc", "assemble_vector", "assembly"),
    ("dolfinx.fem.petsc", "apply_lifting", "assembly"),
    ("dolfinx.fem", "assemble_matrix", "assembly"),
    ("dolfinx.fem", "assemble_vector", "assembly"),
    ("dolfinx.io.utils.XDMFFile", "write_mesh", "output"),
    ("dolfinx.io.utils.XDMFFile", "write_function", "output"),
    ("dolfinx.io.utils.XDMFFile", "write_meshtags", "output"),
    ("dolfinx.io.utils.XDMFFile", "close", "output"),
    ("dolfinx.io.VTXWriter", "write", "output"),
    ("dolfinx.io.VTXWriter", "close", "output"),
    ("dolfinx.io.utils.VTKFile", "write_function", "output"),
)
"""dolfinx functions, wrapped in both runs."""

OMPHYS: tuple[tuple[str, str, str], ...] = (
    ("omphys.infrastructure.gmsh.mesher.GmshMesher", "mesh", "mesh"),
    ("omphys.application.use_cases.run_model", "validate_model", "setup"),
    ("omphys.infrastructure.fenicsx.backend", "write_derived_fields", "postprocess"),
)
"""Omphys functions, wrapped in the Omphys run only (meshing, validation, derived fields)."""


def _ksp_seconds() -> float:
    """Cumulated time of the PETSc ``PCSetUp`` and ``KSPSolve`` events on this process, in s."""
    from petsc4py import PETSc

    events = (PETSc.Log.Event(name).getPerfInfo() for name in ("PCSetUp", "KSPSolve"))
    return float(sum(info["time"] for info in events))


def _ksp_count() -> int:
    from petsc4py import PETSc

    return int(PETSc.Log.Event("KSPSolve").getPerfInfo()["count"])


class PhaseProfiler:
    """Collect the wall time of each phase of one run (s) and the peak memory."""

    def __init__(self) -> None:
        from mpi4py import MPI
        from petsc4py import PETSc

        PETSc.Log.begin()
        self.iterations: list[int] = []
        self._phases: list[str] = []  # phase of each open frame
        self.comm = MPI.COMM_WORLD
        self.seconds = dict.fromkeys(PHASES, 0.0)
        self.calls = dict.fromkeys(PHASES, 0)
        self.skipped: list[str] = []
        self._stack: list[float] = []  # time of nested timed work, per open frame
        self._start = 0.0
        self._ksp_start = 0.0

        self._count_iterations()

    def _count_iterations(self) -> None:
        """Keep the iterations of each ``KSP.solve`` called from Python, but in ``postprocess``.

        ``PETSc.KSP`` is replaced by a subclass, since its methods cannot be patched. The
        solves PETSc starts itself (Newton's method in SNES, the multigrid levels) are not
        seen.
        """
        from petsc4py import PETSc

        profiler = self

        class CountingKSP(PETSc.KSP):  # type: ignore[misc]
            def solve(self, b: Any, x: Any) -> None:
                super().solve(b, x)
                if "postprocess" not in profiler._phases:
                    profiler.iterations.append(self.getIterationNumber())

        PETSc.KSP = CountingKSP

    # ----------------------------------------------------------------- wrapping
    def instrument(self, targets: tuple[tuple[str, str, str], ...] = LIBRARY) -> None:
        """Wrap the library functions of ``targets`` so their time goes to their phase."""
        for path, name, phase in targets:
            owner = _resolve(path)
            if owner is None or not hasattr(owner, name):
                self.skipped.append(f"{path}.{name}")
                continue
            original = getattr(owner, name)
            if getattr(original, "__perf_wrapped__", False):
                continue
            try:
                setattr(owner, name, self._wrap(original, phase))
            except (AttributeError, TypeError):  # a compiled class that cannot be patched
                self.skipped.append(f"{path}.{name}")

    def _wrap(self, function: Callable[..., Any], phase: str) -> Callable[..., Any]:
        @functools.wraps(function)
        def timed(*args: Any, **kwargs: Any) -> Any:
            with self._exclusive(phase):
                return function(*args, **kwargs)

        timed.__perf_wrapped__ = True  # type: ignore[attr-defined]
        return timed

    @contextmanager
    def _exclusive(self, phase: str) -> Iterator[None]:
        """Time a block, less the nested timed blocks and linear solves, into ``phase``."""
        self._stack.append(0.0)
        self._phases.append(phase)
        ksp0 = _ksp_seconds()
        t0 = time.perf_counter()
        try:
            yield
        finally:
            elapsed = time.perf_counter() - t0
            self._phases.pop()
            nested = self._stack.pop() + (_ksp_seconds() - ksp0)
            self.seconds[phase] += max(elapsed - nested, 0.0)
            self.calls[phase] += 1
            if self._stack:
                self._stack[-1] += elapsed

    # -------------------------------------------------------------- explicit phases
    @contextmanager
    def phase(self, name: str) -> Iterator[None]:
        """Time a block a script marks itself (``setup``, ``mesh``, ...), exclusive too."""
        self.comm.barrier()
        with self._exclusive(name):
            yield
            self.comm.barrier()

    def start(self) -> None:
        """Start the run's clock (after the imports)."""
        self.comm.barrier()
        self._start = time.perf_counter()
        self._ksp_start = _ksp_seconds()

    def stop(self) -> dict[str, Any]:
        """Stop the clock and return the record of this process group (rank 0 meaningful)."""
        self.comm.barrier()
        total = time.perf_counter() - self._start
        self.seconds["solve"] = _ksp_seconds() - self._ksp_start
        self.calls["solve"] = _ksp_count()
        accounted = sum(v for k, v in self.seconds.items() if k != "other")
        self.seconds["other"] = max(total - accounted, 0.0)
        import resource  # Unix only

        peak_kib = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # KiB on Linux
        peaks = self.comm.gather(peak_kib, root=0)
        seconds = {k: self.comm.allreduce(v, op=_max()) for k, v in self.seconds.items()}
        record: dict[str, Any] = {
            "processes": self.comm.size,
            "wall_s": self.comm.allreduce(total, op=_max()),
            **{f"{k}_s": round(v, 6) for k, v in seconds.items()},
            **{f"{k}_calls": v for k, v in self.calls.items() if k != "other"},
            "linear_solves": len(self.iterations),
            "linear_iterations": sum(self.iterations),
            "skipped_wrappers": self.skipped,
        }
        if self.comm.rank == 0 and peaks is not None:
            record["peak_rss_max_mib"] = round(max(peaks) / 1024, 1)
            record["peak_rss_sum_mib"] = round(sum(peaks) / 1024, 1)
        return record


def _max() -> Any:
    from mpi4py import MPI

    return MPI.MAX


def _resolve(path: str) -> Any | None:
    """Import ``a.b.c`` as a module, or ``a.b.Class`` as an attribute of module ``a.b``."""
    try:
        return importlib.import_module(path)
    except ImportError:
        module, _, attribute = path.rpartition(".")
        try:
            return getattr(importlib.import_module(module), attribute, None)
        except ImportError:
            return None


def write_record(record: dict[str, Any], destination: str | None) -> None:
    """Write the record as JSON (rank 0 only) to ``destination``, or to stdout."""
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank != 0:
        return
    text = json.dumps(record, indent=2, sort_keys=True)
    if destination:
        Path(destination).write_text(text + "\n", encoding="utf-8")
    else:
        sys.stdout.write(text + "\n")

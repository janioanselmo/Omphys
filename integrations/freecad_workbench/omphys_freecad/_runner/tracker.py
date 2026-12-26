"""Sum up the progress events of a run: its phase, how far it has gone, the latest residual.

:class:`RunProgress` takes the events of :mod:`omphys_runner.progress` one by one; the Omphys
GUI and the FreeCAD add-on show the same line and the same bar from it.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .progress import (
    CouplingIteration,
    Done,
    MeshEnd,
    MeshStart,
    NewtonIteration,
    PointEnd,
    PointStart,
    ProgressEvent,
    RunError,
    RunWarning,
    StepEnd,
    StepStart,
    SweepStart,
    TimeStep,
    Validated,
)


@dataclass(slots=True)
class RunProgress:
    """The state of a run, from its progress events (format version 1).

    ``fraction`` goes from 0 to 1: the steps of the studies share it equally, a transient
    step by its time, a sweep by its points done; meshing and validation are its start.
    """

    phase: str = "starting"
    fraction: float = 0.0
    steps: int = 1
    step: int = 0
    points: int = 0
    points_done: int = 0
    residual: float | None = None
    iteration: int | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    done: Done | None = None
    _step_fraction: float = 0.0

    def update(self, event: ProgressEvent) -> None:
        """Take one event into the state."""
        if isinstance(event, Validated):
            self.phase = f"validated {event.model}"
        elif isinstance(event, MeshStart):
            self.phase = "meshing"
        elif isinstance(event, MeshEnd):
            self.phase = f"mesh: {event.cells} cells, {event.vertices} vertices"
        elif isinstance(event, SweepStart):
            self.points = event.points
            self.phase = f"sweep of {event.points} points"
        elif isinstance(event, PointStart):
            self.points = event.points
            self.phase = _point(event)
        elif isinstance(event, PointEnd):
            self.points_done += 1
            self.phase = f"{_point(event)}: {event.status}"
        elif isinstance(event, StepStart):
            self.steps = max(event.steps, 1)
            self.step = event.step
            self._step_fraction = 0.0
            self.phase = f"{event.study}: step {event.step} of {event.steps} ({event.kind})"
        elif isinstance(event, TimeStep):
            if event.count:
                self._step_fraction = event.index / event.count
            elif event.t_end:
                self._step_fraction = event.t / event.t_end
            self.phase = f"{event.study}: t = {event.t:.6g} of {event.t_end:.6g} s"
        elif isinstance(event, NewtonIteration | CouplingIteration):
            self.iteration = event.iteration
            self.residual = event.residual
        elif isinstance(event, StepEnd):
            self._step_fraction = 1.0
            self.files.extend(str(name) for name in event.files)
        elif isinstance(event, RunWarning):
            self.warnings.append(event.message)
        elif isinstance(event, RunError):
            self.errors.append(event.message)
        elif isinstance(event, Done) and event.point is None:  # a sweep point's run ends too
            self.done = event
            self.phase = "finished" if event.ok else "failed"
            self.fraction = 1.0 if event.ok else self.fraction
            return
        self.fraction = self._estimate()

    def _estimate(self) -> float:
        if self.points:
            return min(self.points_done / self.points, 1.0)
        if self.step == 0:
            return 0.0
        done = (self.step - 1 + min(max(self._step_fraction, 0.0), 1.0)) / self.steps
        return min(max(done, self.fraction), 1.0)

    @property
    def text(self) -> str:
        """One line for the status: the phase and the latest residual."""
        if self.residual is not None and self.iteration is not None:
            return f"{self.phase}; iteration {self.iteration}, residual {self.residual:.3g}"
        return self.phase


def _point(event: PointStart | PointEnd) -> str:
    """Name a sweep point by its number, from 0 as in its folder and the sweep's table."""
    number = "?" if event.point is None else str(event.point)
    return f"point {number} (0 to {event.points - 1})"

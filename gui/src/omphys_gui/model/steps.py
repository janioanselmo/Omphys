"""The steps of making a model, and how far each one is, without Qt.

Every section of the model tree belongs to one step; the window shows those of one step at a time.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from omphys_gui.model.document import KeyPath, ModelDocument
from omphys_gui.model.outline import OutlineNode
from omphys_gui.model.validation import Finding, Severity


class Step(StrEnum):
    """The steps, in the order a model is made."""

    GEOMETRY = "geometry"
    MATERIALS = "materials"
    PHYSICS = "physics"
    MESH = "mesh"
    STUDY = "study"
    RESULTS = "results"


SECTIONS: Mapping[Step, tuple[str, ...]] = {
    Step.GEOMETRY: ("geometry", "parameters"),
    Step.MATERIALS: ("materials",),
    Step.PHYSICS: (
        *("physics", "couplings", "constraints"),
        *("state_variables", "global_variables", "events"),
    ),
    Step.MESH: ("mesh",),
    Step.STUDY: ("studies", "sweep", "co_simulation"),
    Step.RESULTS: ("views", "probes", "output", "verification"),
}
"""The sections of each step, the main one first. The model as a whole is in the first step."""

_STEP_OF = {section: step for step, sections in SECTIONS.items() for section in sections}


class Progress(StrEnum):
    """How far a step is."""

    CHECKING = "checking"
    """The model has not been checked as it is now."""
    TO_DO = "to_do"
    """Something is missing or wrong."""
    DEFAULT = "default"
    """It has nothing of the user's: the model runs with what Omphys gives."""
    READY = "ready"
    """The user has filled it in, and the check found nothing missing or wrong."""
    NOT_RUN = "not_run"
    """The results: there are none to see yet."""
    SHOWN = "shown"
    """The results: the window shows those of a run."""


@dataclass(frozen=True, slots=True)
class StepState:
    """How far a step is, and how many things are missing or wrong in it."""

    progress: Progress
    to_do: int = 0


def step_of(path: KeyPath) -> Step:
    """Return the step where a key path of the model is seen.

    Examples
    --------
    >>> [step_of(path).value for path in ((), ("events", "stop"), ("sweep", "max_runs"))]
    ['geometry', 'physics', 'study']
    """
    return _STEP_OF.get(str(path[0]), Step.GEOMETRY) if path else Step.GEOMETRY


def states(
    data: Any, findings: Sequence[Finding], *, checked: bool, results: bool = False
) -> Mapping[Step, StepState]:
    """Say how far each step is.

    Parameters
    ----------
    data : Any
        The model read as maps and lists.
    findings : sequence of Finding
        What the latest check found.
    checked : bool
        Whether that check was of the model as it is now: before it, no step is ready.
    results : bool, optional
        Whether the window has results of a run to show: only a run makes that step done.
    """
    to_do = dict.fromkeys(Step, 0)
    for finding in findings:
        if finding.severity in (Severity.ERROR, Severity.MISSING):
            to_do[step_of(finding.path)] += 1
    model = data if isinstance(data, Mapping) else {}
    new = ModelDocument().data or {}
    found = {}
    for step, sections in SECTIONS.items():
        own = any(model.get(s) and model.get(s) != new.get(s) for s in sections)
        if to_do[step]:
            progress = Progress.TO_DO
        elif step is Step.RESULTS:
            progress = Progress.SHOWN if results else Progress.NOT_RUN
        elif not checked:
            progress = Progress.CHECKING
        else:
            progress = Progress.READY if own else Progress.DEFAULT
        found[step] = StepState(progress, to_do[step])
    return found


def first_node(nodes: Sequence[OutlineNode], step: Step) -> OutlineNode | None:
    """Return the node to show on arriving at a step: the first entry of its main section."""
    shown = {node.path[0]: node for node in nodes if node.path}
    for section in SECTIONS[step]:
        node = shown.get(section)
        if node is not None:
            entries = section != "geometry" and node.children
            return entries[0] if entries else node
    return None

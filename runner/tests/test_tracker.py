"""The state of a run summed up from its progress events."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from omphys_runner import RunProgress, parse_line

RECORDED = Path(__file__).resolve().parent / "data"


def events(name: str) -> list[Any]:
    lines = (RECORDED / name).read_text(encoding="utf-8").splitlines()
    return [event for event in map(parse_line, lines) if event is not None]


def test_progress_of_a_transient_run() -> None:
    progress = RunProgress()
    fractions = []
    for event in events("ramped_wall.jsonl"):
        progress.update(event)
        fractions.append(progress.fraction)
    assert fractions == sorted(fractions)
    assert progress.fraction == 1.0
    assert progress.done is not None and progress.done.ok
    assert progress.phase == "finished"
    assert progress.files


def test_progress_of_a_sweep() -> None:
    progress = RunProgress()
    seen = []
    recorded = events("wall_sweep.jsonl")
    for event in recorded:
        progress.update(event)
        seen.append(progress.fraction)
        if event.name == "point_end":
            assert progress.phase.startswith(f"point {event.point} (0 to 11)")
    assert progress.points == 12
    assert progress.points_done == sum(event.name == "point_end" for event in recorded)
    assert seen == sorted(seen) and seen[-1] == 1.0


def test_progress_text_shows_the_residual() -> None:
    progress = RunProgress()
    newton = parse_line(
        '{"progress":1,"event":"newton_iteration","elapsed_s":1.0,"iteration":2,"residual":1e-7}'
    )
    assert newton is not None
    progress.update(newton)
    assert progress.text.endswith("iteration 2, residual 1e-07")

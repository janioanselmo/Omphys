"""``mesh.level`` in the model file, and the texts about what it became (ADR 0075)."""

from __future__ import annotations

from typing import Any

import pytest

from omphys.application.use_cases.mesh_levels import (
    MANY_CELLS,
    level_summary,
    level_warning,
    many_cells_warning,
)
from omphys.domain.geometry import MeshLevel

from .test_validate_model import base, messages, run


def with_mesh(**mesh: Any) -> dict[str, Any]:
    data = base()
    data["mesh"] = mesh
    return data


@pytest.mark.parametrize("level", ["coarse", "normal", "fine", "very_fine"])
def test_the_level_reaches_the_model(level: str) -> None:
    report = run(with_mesh(level=level))
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.mesh.level is MeshLevel(level)


def test_a_model_without_a_level_has_none() -> None:
    report = run(with_mesh(max_size="1 cm"))
    assert report.model is not None
    assert report.model.mesh.level is None


@pytest.mark.parametrize("by_hand", ["max_size", "min_size"])
def test_a_level_and_a_size_by_hand_contradict(by_hand: str) -> None:
    report = run(with_mesh(level="fine", **{by_hand: "1 cm"}))
    [problem] = report.problems
    assert problem.location == ("mesh", by_hand)
    assert f"{by_hand} gives them by hand: keep one of the two" in problem.message


def test_an_unknown_level_lists_the_levels() -> None:
    assert "'coarse', 'normal', 'fine' or 'very_fine'" in messages(run(with_mesh(level="extreme")))


def test_a_ready_made_mesh_takes_no_level() -> None:
    data = with_mesh(level="normal")
    data["geometry"]["source"] = {"mesh": "part.msh"}
    report = run(data)
    [problem] = [p for p in report.problems if p.location == ("mesh", "level")]
    assert "ready-made mesh" in problem.message


LEVEL: dict[str, Any] = {
    "name": "normal",
    "size_m": 0.08,
    "smallest_size_m": 0.005,
    "estimated_cells": 100_000,
}


def test_the_texts_of_a_level() -> None:
    assert level_summary({}) is None
    assert level_warning({}) is None
    report: dict[str, Any] = {"level": LEVEL}
    assert level_summary(report) == (
        "mesh level normal: cells from 0.005 m at the details to 0.08 m"
    )
    assert level_warning(report) is None


def test_details_left_coarser_are_said() -> None:
    limited = {"max_cells": 100_000, "wanted_size_m": 5e-4, "wanted_cells": 38_000_000}
    warning = level_warning({"level": {**LEVEL, "limited": limited}})
    assert warning is not None
    assert "cells of 0.0005 m, about 38,000,000 in all" in warning
    assert "they got 0.005 m" in warning


def test_very_many_cells_are_told_with_what_to_do() -> None:
    assert many_cells_warning(MANY_CELLS, level=False) is None
    assert many_cells_warning(0, level=False) is None
    warning = many_cells_warning(78_586_283_306, level=False)
    assert warning is not None
    assert "about 79,000,000,000 cells" in warning
    assert "mesh.max_size" in warning
    refined = many_cells_warning(1_100_000, level=True)
    assert refined is not None
    assert "mesh.refinements" in refined
    assert "mesh.max_size" not in refined

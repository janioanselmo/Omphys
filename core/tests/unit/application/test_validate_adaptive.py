"""``mesh.adaptive`` in the model file: its values and the models it refuses (ADR 0062)."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from omphys.domain.geometry import AdaptiveRefinement

from .test_validate_model import base, messages, run


def adaptive(**settings: Any) -> dict[str, Any]:
    data = base()
    data["mesh"] = {"max_size": "1 cm", "adaptive": {"target_energy_error": 0.05, **settings}}
    return data


def test_the_settings_reach_the_model() -> None:
    report = run(adaptive(max_cells=5000, max_rounds=8, marking=0.3))
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.mesh.adaptive == AdaptiveRefinement(0.05, 5000, 8, 0.3)


def test_the_target_is_required() -> None:
    data = adaptive()
    data["mesh"]["adaptive"] = {}
    assert "mesh.adaptive.target_energy_error" in messages(run(data))


def _refused(data: dict[str, Any]) -> str:
    report = run(data)
    assert not report.ok
    [problem] = [p for p in report.problems if "ADR 0062" in p.message]
    assert problem.location == ("mesh", "adaptive")
    return str(problem.message)


def test_refuses_1d() -> None:
    data = adaptive()
    data["geometry"]["space"] = "1d"
    assert "a 1d model" in _refused(data)


def test_refuses_several_physics() -> None:
    data = adaptive()
    data["physics"]["other"] = deepcopy(data["physics"]["heat"])
    assert "several physics" in _refused(data)


def test_refuses_part_of_the_regions() -> None:
    data = adaptive()
    data["geometry"]["regions"] = ["slab", "rest"]
    data["physics"]["heat"]["regions"] = ["slab"]
    data["physics"]["heat"]["sources"] = []
    assert "part of the regions" in _refused(data)


def test_refuses_a_transient_step() -> None:
    data = adaptive()
    data["materials"]["copper"] = {
        "regions": "slab",
        "properties": {"thermal_conductivity": "401 W/(m*K)", "density": "8960 kg/m^3"},
    }
    data["studies"]["main"]["steps"] = [
        {"type": "transient", "span": {"end": "1 s", "step": "0.1 s"}}
    ]
    assert "anything but one stationary step" in _refused(data)


def test_refuses_two_stationary_steps() -> None:
    data = adaptive()
    data["studies"]["main"]["steps"] *= 2
    assert "anything but one stationary step" in _refused(data)


def test_refuses_periodic_constraints() -> None:
    data = adaptive()
    data["geometry"]["boundaries"] += ["left", "right"]
    data["constraints"] = {
        "cell": {
            "type": "periodic",
            "source": "left",
            "target": "right",
            "translation": ["1 cm", "0 m", "0 m"],
        }
    }
    assert "periodic constraints" in _refused(data)


@pytest.mark.parametrize("order", [2])
def test_refuses_curved_cells(order: int) -> None:
    data = adaptive()
    data["mesh"]["geometric_order"] = order
    assert "first-order cells only" in messages(run(data))


def test_refuses_a_physics_whose_estimate_was_not_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace

    from . import test_validate_model as toys

    monkeypatch.setattr(toys, "TOY", replace(toys.TOY, adaptive_mesh=False))
    assert "toy_heat, whose error estimate was not verified," in _refused(adaptive())

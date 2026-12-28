"""``mesh.adaptive`` in the model file: its values and the models it refuses (ADR 0062)."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from typing import Any

import pytest

from omphys.domain.geometry import AdaptiveRefinement
from omphys.domain.physics import FieldRank, FieldVariable, PhysicsOption
from omphys.domain.shared import Identifier

from . import test_validate_model as toys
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


def test_takes_several_physics() -> None:
    data = adaptive()
    data["physics"]["other"] = deepcopy(data["physics"]["heat"])
    report = run(data)
    assert report.ok, messages(report)


def test_checks_every_physics_and_says_a_reason_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(toys, "TOY", replace(toys.TOY, adaptive_mesh=False))
    data = adaptive()
    data["physics"]["other"] = deepcopy(data["physics"]["heat"])
    assert "the physics type toy_heat, whose error estimate was not verified" in _refused(data)


def test_takes_a_physics_on_part_of_the_regions() -> None:
    data = adaptive()
    data["geometry"]["regions"] = ["slab", "rest"]
    data["physics"]["heat"]["regions"] = ["slab"]
    data["physics"]["heat"]["sources"] = []
    report = run(data)
    assert report.ok, messages(report)


def test_takes_a_vector_field(monkeypatch: pytest.MonkeyPatch) -> None:
    toy = replace(toys.TOY, variables=(replace(toys.TOY.variables[0], rank=FieldRank.VECTOR),))
    monkeypatch.setattr(toys, "TOY", toy)
    report = run(adaptive())
    assert report.ok, messages(report)


def test_refuses_several_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    second = FieldVariable(Identifier("pressure"), "Pa")
    toy = replace(toys.TOY, variables=(*toys.TOY.variables, second))
    monkeypatch.setattr(toys, "TOY", toy)
    assert "a physics that solves several fields" in _refused(adaptive())


def test_refuses_the_choices_of_an_option_that_were_not_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    law = PhysicsOption(Identifier("law"), ("plain", "odd"), "plain", not_adaptive=("odd",))
    monkeypatch.setattr(toys, "TOY", replace(toys.TOY, options=(law,)))
    data = adaptive()
    report = run(data)
    assert report.ok, messages(report)
    data["physics"]["heat"]["options"] = {"law": "odd"}
    assert "law odd, whose error estimate was not verified," in _refused(data)


TRANSIENT = {"type": "transient", "span": {"end": "1 s", "step": "0.1 s"}}


def _transient(monkeypatch: pytest.MonkeyPatch, **toy: Any) -> dict[str, Any]:
    monkeypatch.setattr(toys, "TOY", replace(toys.TOY, **{"adaptive_transient": True, **toy}))
    data = adaptive()
    data["materials"]["copper"] = {
        "regions": "slab",
        "properties": {"thermal_conductivity": "401 W/(m*K)", "density": "8960 kg/m^3"},
    }
    data["studies"]["main"]["steps"] = [dict(TRANSIENT)]
    return data


def test_takes_a_transient_step_and_says_what_it_leaves_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ADR 0071."""
    data = _transient(monkeypatch)
    report = run(data)
    assert report.ok, messages(report)
    [note] = [n for n in report.notes if "mesh.adaptive" in n.message]
    assert "the error of the time steps is not estimated" in note.message
    del data["mesh"]["adaptive"]
    assert not [n for n in run(data).notes if "mesh.adaptive" in n.message]


def test_refuses_a_transient_step_of_a_physics_not_verified_there(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _transient(monkeypatch, adaptive_transient=False)
    assert "a transient step with the physics type toy_heat" in _refused(data)


def test_takes_several_physics_in_a_transient_step(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _transient(monkeypatch)
    data["physics"]["other"] = deepcopy(data["physics"]["heat"])
    report = run(data)
    assert report.ok, messages(report)


def test_refuses_the_choices_that_were_not_verified_in_a_transient_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    law = PhysicsOption(
        Identifier("law"), ("plain", "odd"), "plain", not_adaptive_transient=("odd",)
    )
    data = _transient(monkeypatch, options=(law,))
    report = run(data)
    assert report.ok, messages(report)
    data["physics"]["heat"]["options"] = {"law": "odd"}
    assert "a transient step with law odd, whose error estimate" in _refused(data)
    data["studies"]["main"]["steps"] = [{"type": "stationary"}]
    report = run(data)
    assert report.ok, messages(report)


def test_refuses_inertia(monkeypatch: pytest.MonkeyPatch) -> None:
    second = replace(toys.TOY.variables[0], time_order=2)
    data = _transient(monkeypatch, variables=(second,))
    assert "inertia (a second-order time derivative)" in _refused(data)


def test_takes_events(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _transient(monkeypatch)
    data["global_variables"] = {"peak": {"unit": "K", "initial": "300 K"}}
    data["probes"] = {"at": {"point": ["0 m", "0 m", "0 m"]}}
    data["events"] = {
        "reset": {
            "physics": "heat",
            "at": {"start": "0.1 s", "period": "0.2 s"},
            "set": "peak",
            "value": "temperature",
            "probe": "at",
        }
    }
    report = run(data)
    assert report.ok, messages(report)


def test_takes_several_steps(monkeypatch: pytest.MonkeyPatch) -> None:
    data = _transient(monkeypatch)
    data["studies"]["main"]["steps"] = [{"type": "stationary"}, dict(TRANSIENT)]
    data["studies"]["other"] = {"steps": [{"type": "stationary"}]}
    report = run(data)
    assert report.ok, messages(report)


def test_refuses_in_time_only_the_physics_of_the_transient_steps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data = _transient(monkeypatch, adaptive_transient=False)
    data["studies"]["main"]["steps"] = [{"type": "stationary"}, dict(TRANSIENT)]
    assert "a transient step with the physics type toy_heat" in _refused(data)
    data["studies"]["main"]["steps"] = [{"type": "stationary"}] * 2
    report = run(data)
    assert report.ok, messages(report)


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


def test_takes_curved_cells() -> None:
    """The mesh that is refined stays straight; the one solved on follows the sides."""
    data = adaptive()
    data["mesh"]["geometric_order"] = 2
    report = run(data)
    assert report.ok, messages(report)


def test_refuses_a_physics_whose_estimate_was_not_verified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(toys, "TOY", replace(toys.TOY, adaptive_mesh=False))
    assert "toy_heat, whose error estimate was not verified," in _refused(adaptive())

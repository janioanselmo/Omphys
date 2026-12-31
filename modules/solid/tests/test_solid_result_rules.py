"""What a solved solid says of the limits of its model (ADR 0086), without a mesh."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.physics import SolvedField
from omphys.interfaces.api import validate
from omphys_solid.domain.solid_mechanics import low_degree_note


class Beam:
    """A body of 2 m with a given mean strain in each of its regions."""

    def __init__(self, **strains: float) -> None:
        self._strains = strains

    def length(self) -> float:
        return 2.0

    def strains(self) -> Mapping[str, float]:
        return self._strains


def _report(tmp_path: Path, **physics: Any) -> Any:
    data = {
        "schema_version": 1,
        "name": "beam",
        "geometry": {"space": "2d", "regions": ["beam"], "boundaries": ["left", "right"]},
        "materials": {
            "m": {
                "regions": "beam",
                "properties": {"youngs_modulus": "200 GPa", "poissons_ratio": "0.3"},
            }
        },
        "physics": {
            "solid": {
                "type": "solid_mechanics",
                "boundary_conditions": [{"type": "fixed", "boundaries": "left"}],
                **physics,
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }
    path = tmp_path / "model.yaml"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = validate(path)
    assert report.ok, report.problems
    return report


def _said(tmp_path: Path, spread: float, beam: Beam, **physics: Any) -> str:
    model = _report(tmp_path, **physics).model
    setup = model.physics[0]
    solved = SolvedField("displacement", 0.0, spread, spread, (0.0, spread), beam)  # type: ignore[arg-type]
    [rule] = setup.interface.result_rules
    return " | ".join(rule(model, setup, model.studies[0].steps[0], solved))


def test_a_displacement_like_the_body(tmp_path: Path) -> None:
    said = _said(tmp_path, 1.6, Beam(beam=0.3))
    assert said.startswith("the solid moves by 1.6 m, and its longest side has 2 m")
    assert "strain of region" not in said  # said once


def test_a_strain_out_of_the_linear_law(tmp_path: Path) -> None:
    said = _said(tmp_path, 0.01, Beam(steel=1e-3, rubber=0.2))
    assert said.startswith("the mean strain of region rubber is 20 %")


@pytest.mark.parametrize(
    ("spread", "strain", "model"),
    [
        (0.19, 0.04, "linear_elastic"),
        (1.6, 0.3, "neo_hookean"),
        (1.6, 0.3, "saint_venant_kirchhoff"),
    ],
)
def test_nothing_to_say(tmp_path: Path, spread: float, strain: float, model: str) -> None:
    beam = Beam(beam=strain)
    assert _said(tmp_path, spread, beam, options={"material_model": model}) == ""


def test_the_degree_of_the_elements(tmp_path: Path) -> None:
    for degree, spoken in ((1, True), (2, False)):
        model = _report(tmp_path, discretization={"degree": degree}).model
        note = low_degree_note(model.physics[0], model.studies[0].steps[0])
        assert (note is not None) == spoken
        assert note is None or "discretization: {degree: 2}" in note

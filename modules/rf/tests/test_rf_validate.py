"""What ``omphys validate`` says of an ``electromagnetic_waves`` physics."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys.interfaces.api import validate
from omphys_rf.domain import ELECTROMAGNETIC_WAVES

MODEL = """\
schema_version: 1
name: cavity
geometry:
  space: 3d
  regions: [air]
  boundaries: [metal, open]
  source:
    primitive: box
    size: [2 cm, 1 cm, 3 cm]
    sides: {metal: [xmin, xmax, ymin, ymax, zmin], open: zmax}
mesh: {max_size: 5 mm}
materials:
  air: {regions: air, properties: {relative_permittivity: 1}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: 2.45 GHz}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
      - {type: perfect_magnetic_conductor, boundaries: open}
    sources:
      - {type: current_density, regions: air, current_density_real_y: 1 A/m^2}
studies:
  main: {steps: [{type: stationary}]}
"""


def _problems(tmp_path: Path, *changes: tuple[str, str]) -> str:
    text = MODEL
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return " | ".join(str(p) for p in validate(path).problems)


def test_a_complete_model(tmp_path: Path) -> None:
    assert _problems(tmp_path) == ""
    assert EntryPointPhysicsCatalog().get("electromagnetic_waves") is ELECTROMAGNETIC_WAVES


def test_the_degree_is_2_unless_1_is_asked_for(tmp_path: Path) -> None:
    for block, degree in (("", 2), ("\n    discretization: {degree: 1}", 1)):
        path = tmp_path / f"degree{degree}.yaml"
        path.write_text(MODEL.replace("_waves\n", f"_waves{block}\n", 1), encoding="utf-8")
        report = validate(path)
        assert report.model is not None, report.problems
        assert report.model.physics[0].discretization.degree == degree


OPEN = "      - {type: perfect_magnetic_conductor, boundaries: open}\n"


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (OPEN, "", "no boundary condition on open: give perfect_electric_conductor"),
        ("{frequency: 2.45 GHz}", "{frequency: 0 Hz}", "frequency"),
        ("    parameters: {frequency: 2.45 GHz}\n", "", "frequency"),
        ("relative_permittivity: 1", "relative_permittivity: 0", "relative_permittivity"),
        ("relative_permittivity: 1", "relative_permeability: 1", "relative_permittivity"),
        (", current_density_real_y: 1 A/m^2", "", "current_density gives no component"),
        (
            "{type: stationary}",
            "{type: transient, span: {start: 0 s, end: 1 s, step: 1 s}}",
            "in a stationary step",
        ),
        ("{type: stationary}", "{type: stationary, solver: {linear_solver: iterative}}", "direct"),
        (
            "relative_permittivity: 1",
            'relative_permittivity: {expression: "1 + t/1[s]"}',
            "varying only in space",
        ),
    ],
)
def test_what_is_refused(old: str, new: str, said: str, tmp_path: Path) -> None:
    assert said in _problems(tmp_path, (old, new))


def test_only_3d(tmp_path: Path) -> None:
    plane = (
        ("space: 3d", "space: 2d"),
        ("primitive: box", "primitive: rectangle"),
        ("[2 cm, 1 cm, 3 cm]", "[2 cm, 1 cm]"),
        ("[xmin, xmax, ymin, ymax, zmin], open: zmax", "[xmin, xmax, ymin], open: ymax"),
    )
    assert "need a 3d model, not 2d" in _problems(tmp_path, *plane)


def test_periodic_sides_are_refused(tmp_path: Path) -> None:
    text = (
        ("boundaries: [metal, open]", "boundaries: [metal, left, right]"),
        (
            "[xmin, xmax, ymin, ymax, zmin], open: zmax",
            "[ymin, ymax, zmin, zmax], left: xmin, right: xmax",
        ),
        (OPEN, ""),
        (
            "studies:",
            "constraints:\n  cell: {type: periodic, source: left, target: right, "
            "translation: [2 cm, 0 cm, 0 cm]}\nstudies:",
        ),
    )
    assert "periodic sides (cell) are not available" in _problems(tmp_path, *text)


PART = """\
schema_version: 1
name: part
geometry:
  space: 3d
  regions: [air, block]
  boundaries: [walls]
  interfaces: {skin: {between: [air, block]}}
materials:
  air: {regions: air, properties: {relative_permittivity: 1}}
  steel: {regions: block, properties: {density: 7800 kg/m^3}}
physics:
  waves:
    type: electromagnetic_waves
    regions: [air]
    parameters: {frequency: 2.45 GHz}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: [walls, skin]}
    sources:
      - {type: current_density, regions: air, current_density_real_y: 1 A/m^2}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_an_interface_with_the_other_regions_is_an_outer_face(tmp_path: Path) -> None:
    found = []
    for name, text in (("given", PART), ("bare", PART.replace("[walls, skin]", "walls"))):
        path = tmp_path / f"{name}.yaml"
        path.write_text(text, encoding="utf-8")
        found.append(" | ".join(str(p) for p in validate(path).problems))
    assert found[0] == ""
    assert "no boundary condition on skin" in found[1]

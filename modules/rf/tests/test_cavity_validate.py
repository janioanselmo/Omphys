"""What ``omphys validate`` says of a ``cavity_modes`` physics."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: cavity
geometry:
  space: 3d
  regions: [air]
  boundaries: [metal, middle]
  source:
    primitive: box
    size: [2 cm, 1 cm, 3 cm]
    sides: {metal: [xmin, xmax, ymin, ymax, zmin], middle: zmax}
mesh: {max_size: 5 mm}
materials:
  air: {regions: air, properties: {relative_permittivity: 1}}
physics:
  box:
    type: cavity_modes
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
      - {type: perfect_magnetic_conductor, boundaries: middle}
studies:
  main: {steps: [{type: eigenfrequency, modes: 4}]}
"""
MIDDLE = "      - {type: perfect_magnetic_conductor, boundaries: middle}\n"


def _said(tmp_path: Path, old: str = "", new: str = "") -> tuple[bool, str]:
    assert old in MODEL
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.replace(old, new) if old else MODEL, encoding="utf-8")
    report = validate(path)
    return report.ok, " | ".join(str(p) for p in (*report.problems, *report.warnings))


def test_a_complete_model(tmp_path: Path) -> None:
    assert _said(tmp_path) == (True, "")


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            MIDDLE,
            "",
            "no boundary condition on middle: give perfect_electric_conductor, "
            "perfect_magnetic_conductor or surface_impedance to every outer boundary",
        ),
        ("{type: perfect_magnetic_conductor,", "{type: absorbing,", "absorbing"),
        ("{type: eigenfrequency, modes: 4}", "{type: stationary}", "by an eigenfrequency step"),
        ("{type: eigenfrequency, modes: 4}", "{type: eigenvalue, modes: 4}", "eigenfrequency"),
        ("modes: 4", "modes: 4, normalization: max", "not values of the field"),
        (
            "    type: cavity_modes\n",
            "    type: cavity_modes\n    damping: {rayleigh: {mass: 1 1/s}}\n",
            "damping is that of a solid",
        ),
        ("relative_permittivity: 1", "relative_permittivity: 0", "relative_permittivity"),
        (
            "relative_permittivity: 1",
            "relative_permittivity: {expression: '1 + 0.01[1/s] * t'}",
            "the modes are those of a fixed material",
        ),
    ],
)
def test_refusals(old: str, new: str, said: str, tmp_path: Path) -> None:
    ok, found = _said(tmp_path, old, new)
    assert not ok
    assert said in found, found


def test_losses_give_the_quality_factor(tmp_path: Path) -> None:
    given = "relative_permittivity: 1"
    lossy = f"{given}, electrical_conductivity: 0.1 S/m, dielectric_loss: 1e-3"
    assert _said(tmp_path, given, lossy) == (True, "")
    ends = "{type: perfect_electric_conductor, boundaries: metal}"
    copper = "{type: surface_impedance, boundaries: metal, electrical_conductivity: 5.8e7 S/m}"
    assert _said(tmp_path, ends, copper) == (True, "")

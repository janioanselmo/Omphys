"""What ``omphys validate`` says of ``electromagnetic_heating`` (ADR 0072).

The coupling is of ``omphys-multiphysics``; its tests are here because only this module has a
physics for its role ``electric``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: oven
geometry:
  space: 3d
  regions: [air, load]
  boundaries: [outer, face]
  source:
    shapes:
      a: {primitive: box, size: [1 cm, 1 cm, 1 cm]}
      l: {primitive: box, size: [1 cm, 1 cm, 1 cm], origin: [1 cm, 0 cm, 0 cm]}
    regions: {air: a, load: l}
    boundaries:
      outer: [a.xmin, a.ymin, a.ymax, a.zmin, a.zmax, l.ymin, l.ymax, l.zmin, l.zmax]
      face: l.xmax
mesh: {max_size: 5 mm}
materials:
  air: {regions: air, properties: {relative_permittivity: 1}}
  load:
    regions: load
    properties:
      relative_permittivity: 4
      dielectric_loss: 1
      thermal_conductivity: 1 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 2000 J/(kg*K)
physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: 2.45 GHz}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: [outer, face]}
    sources:
      - {type: current_density, regions: air, current_density_real_y: 1 A/m^2}
  heat:
    type: heat_transfer
    regions: load
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: face, temperature: 300 K}
couplings:
  microwave:
    type: electromagnetic_heating
    physics: {electric: waves, heat: heat}
studies:
  main:
    steps:
      - {type: stationary, physics: waves}
      - {type: stationary, physics: heat}
"""
STEPS = MODEL[MODEL.index("      - {type: stationary, physics: waves}") :]
TRANSIENT = "      - {type: transient, physics: heat, span: {end: 1 s, step: 1 s}}\n"


def _problems(tmp_path: Path, text: str) -> str:
    path = tmp_path / "model.yaml"
    path.write_text(text, encoding="utf-8")
    return " | ".join(str(p) for p in validate(path).problems)


@pytest.mark.parametrize(
    "steps",
    [
        STEPS,
        "      - {type: stationary}\n",
        "      - {type: stationary, physics: waves}\n" + TRANSIENT,
    ],
)
def test_the_wave_first_or_in_the_same_step(steps: str, tmp_path: Path) -> None:
    assert _problems(tmp_path, MODEL.replace(STEPS, steps)) == ""


@pytest.mark.parametrize(
    "steps",
    [
        TRANSIENT,
        "      - {type: stationary, physics: heat}\n      - {type: stationary, physics: waves}\n",
        # the fields of a study are not those of another
        "      - {type: stationary, physics: waves}\n  other:\n    steps:\n" + TRANSIENT,
    ],
    ids=["alone", "after", "another study"],
)
def test_the_wave_must_be_solved_before_the_heat(steps: str, tmp_path: Path) -> None:
    said = _problems(tmp_path, MODEL.replace(STEPS, steps))
    assert "electric_field_real" in said and "microwave" in said, said


def test_two_waves_in_a_model_are_refused(tmp_path: Path) -> None:
    """Two frequencies: the coupling reads the fields by name, and they would be of both."""
    start = MODEL.index("  waves:")
    wave = MODEL[start : MODEL.index("  heat:\n")]
    second = wave.replace("  waves:", "  second:").replace("2.45 GHz", "5.8 GHz")
    text = MODEL[:start] + second + MODEL[start:]
    text = text.replace("physics: waves}", "physics: [waves, second]}")
    said = _problems(tmp_path, text)
    assert "electric_field_real" in said and "second" in said, said


def test_two_overlapping_parts_of_the_regions_are_refused(tmp_path: Path) -> None:
    """The wave in air and load, the heat in load and wall: neither mesh holds the other."""
    text = MODEL
    for old, new in (
        ("regions: [air, load]", "regions: [air, load, wall]"),
        ("    regions: {air: a, load: l}", "    regions: {air: a, load: l, wall: w}"),
        (
            "    regions: {air: a",
            "      w: {primitive: box, size: [1 cm, 1 cm, 1 cm], origin: [2 cm, 0 cm, 0 cm]}\n"
            "    regions: {air: a",
        ),
        ("face: l.xmax", "face: w.xmax"),
        ("    regions: load\n    initial", "    regions: [load, wall]\n    initial"),
        ("    parameters:", "    regions: [air, load]\n    parameters:"),
        (
            "materials:\n",
            "materials:\n  w: {regions: wall, properties: {thermal_conductivity: 1 W/(m*K)}}\n",
        ),
    ):
        assert old in text, old
        text = text.replace(old, new, 1)
    said = _problems(tmp_path, text)
    assert "cannot read each other's fields yet; put one of them on every region" in said, said


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        (
            "      dielectric_loss: 1\n",
            "",
            "no material of load has losses, so the wave heats nothing: give dielectric_loss or "
            "electrical_conductivity",
        ),
        (
            "relative_permittivity: 4",
            "relative_permittivity: {expression: '4 + t/1[s]'}",
            "relative_permittivity reads t; a property of a wave may read",
        ),
        (
            "relative_permittivity: 4",
            "relative_permittivity: {expression: '4 + electric_field_real/1[V/m]'}",
            "relative_permittivity reads electric_field_real; a property of a wave",
        ),
        (
            "dielectric_loss: 1",
            "dielectric_loss: 1\n      relative_permeability: "
            "{table: {temperature: [300 K, 400 K], value: [1, 2]}}",
            "relative_permeability is tabulated in temperature",
        ),
        (
            "dielectric_loss: 1",
            "dielectric_loss: {table: {temperature: [300 K, 400 K], value: [1, 2]}, "
            "extrapolation: error}",
            "refuses extrapolation",
        ),
        (
            "heat: heat}\n",
            "heat: heat}\n    regions: [air, load]\n",
            "region air is outside physics heat",
        ),
        ("heat: heat}\n", "heat: heat}\n    duty_factor: 1.5\n", "duty_factor"),
        ("max_size: 5 mm", "max_size: 5 mm, adaptive: {tolerance: 0.1}", "adaptive"),
        (
            "{electric: waves, heat: heat}",
            "{electric: heat, heat: waves}",
            "needs a physics that solves electric_field_real (V/m), but heat solves temperature; "
            "the physics that solves a wave is electromagnetic_waves, of the module omphys-rf, "
            "which is in development and in no release yet",
        ),
    ],
)
def test_what_is_refused(old: str, new: str, said: str, tmp_path: Path) -> None:
    assert old in MODEL
    # one step: with the wave in an earlier one, a property in the temperature lacks it
    text = MODEL.replace(STEPS, "      - {type: stationary}\n")
    found = _problems(tmp_path, text.replace(old, new))
    assert said in found, found


TABLE = "dielectric_loss: {table: {temperature: [300 K, 400 K], value: [1, 2]}}"


@pytest.mark.parametrize(
    ("steps", "said"),
    [
        ("      - {type: stationary}\n", ""),
        ("      - {type: transient, span: {end: 1 s, step: 1 s}}\n", ""),
        (
            "      - {type: transient, span: {end: 1 s, step: 1 s}, scheme: crank_nicolson}\n",
            "scheme crank_nicolson is not available",
        ),
        (
            "      - {type: stationary, coupling_strategy: monolithic}\n",
            "use coupling_strategy: segregated",
        ),
        # the wave alone needs the temperature first
        (STEPS, "temperature"),
    ],
)
def test_losses_that_follow_the_temperature(steps: str, said: str, tmp_path: Path) -> None:
    text = MODEL.replace(STEPS, steps).replace("dielectric_loss: 1", TABLE)
    found = _problems(tmp_path, text)
    assert said in found if said else found == "", found


def test_a_wave_that_nothing_changes_in_time(tmp_path: Path) -> None:
    """Refused, with its place in the file."""
    both = "      - {type: transient, span: {end: 1 s, step: 1 s}}\n"
    said = _problems(tmp_path, MODEL.replace(STEPS, both))
    assert "studies.main.steps[0]" in said, said
    assert "the wave would be the same at every instant; solve it before" in said
    # and so with a temperature that an earlier step left
    alone = "      - {type: transient, physics: waves, span: {end: 1 s, step: 1 s}}\n"
    heat = "      - {type: stationary, physics: heat}\n"
    text = MODEL.replace(STEPS, heat + alone).replace("dielectric_loss: 1", TABLE)
    text = text[: text.index("couplings:")] + text[text.index("studies:") :]
    assert "the same at every instant" in _problems(tmp_path, text)


def test_a_matched_layer_is_constant(tmp_path: Path) -> None:
    text = MODEL.replace(
        "      - {type: current",
        "      - {type: matched_layer, regions: load}\n      - {type: current",
    )
    text = text.replace(STEPS, "      - {type: stationary}\n").replace("dielectric_loss: 1", TABLE)
    said = _problems(tmp_path, text)
    assert "dielectric_loss reads temperature in region load, a matched layer" in said, said


def _with_a_wall(wave: str, heat: str, metal: str = "") -> str:
    """The air alone in the wave, or with the load, which is then a metal behind an impedance."""
    text = MODEL.replace(
        "  boundaries: [outer, face]\n",
        ("  boundaries: [box, around, face]\n  interfaces: {wall: {between: [air, load]}}\n"),
    )
    text = text.replace(
        "      outer: [a.xmin, a.ymin, a.ymax, a.zmin, a.zmax, l.ymin, l.ymax, l.zmin, l.zmax]\n",
        "      box: [a.xmin, a.ymin, a.ymax, a.zmin, a.zmax]\n"
        "      around: [l.ymin, l.ymax, l.zmin, l.zmax]\n",
    )
    text = text.replace(
        "properties: {relative_permittivity: 1}",
        "properties: {relative_permittivity: 1, thermal_conductivity: 0.03 W/(m*K)}",
    )
    text = text.replace(
        "    parameters: {frequency", f"    regions: {wave}\n    parameters: {{frequency"
    )
    text = text.replace(
        "      - {type: perfect_electric_conductor, boundaries: [outer, face]}\n",
        f"      - {{type: perfect_electric_conductor, boundaries: [box{metal}]}}\n"
        "      - {type: surface_impedance, boundaries: wall, electrical_conductivity: 1e7 S/m}\n",
    )
    return text.replace("    regions: load\n    initial", f"    regions: {heat}\n    initial")


def test_a_wall_is_a_loss(tmp_path: Path) -> None:
    """The air has none, and the heat of the metal is enough."""
    text = _with_a_wall("air", "[air, load]")
    assert _problems(tmp_path, text) == ""
    without = text.replace(
        "surface_impedance, boundaries: wall, electrical_conductivity: 1e7 S/m",
        "perfect_electric_conductor, boundaries: wall",
    )
    assert "or a surface_impedance at a wall" in _problems(tmp_path, without)


def test_a_metal_that_the_wave_enters_has_no_impedance(tmp_path: Path) -> None:
    """So its heat never comes twice, from its volume and from its face."""
    text = _with_a_wall("[air, load]", "[air, load]", ", around, face")
    said = _problems(tmp_path, text)
    assert "wall" in said and "surface_impedance" in said, said


def test_a_metal_alone_cannot_receive_the_heat(tmp_path: Path) -> None:
    said = _problems(tmp_path, _with_a_wall("air", "load"))
    assert "share no region" in said, said

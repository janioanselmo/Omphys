r"""Matched layers against the first-order boundary and closed solutions (ADR 0072).

A mode of a guide arrives at one angle, :math:`\cos \theta = \beta / k`. A layer sends back
:math:`R^{\cos \theta}` of it, and what the mesh adds.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import product
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run
from omphys_rf.domain.constants import EPS_0, LIGHT_SPEED, MU_0

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
A, B, L, DEEP = 22.86e-3, 10.16e-3, 0.018, 0.012

GUIDE = f"""\
schema_version: 1
name: guide
geometry:
  space: 3d
  regions: [guide, end]
  boundaries: [inlet, back, walls]
  interfaces: {{joint: {{between: [guide, end]}}}}
  source:
    shapes:
      g: {{primitive: box, size: [{L} m, {A} m, {B} m]}}
      e: {{primitive: box, size: [{DEEP} m, {A} m, {B} m], origin: [{L} m, 0 m, 0 m]}}
    regions: {{guide: g, end: e}}
    boundaries:
      inlet: g.xmin
      back: e.xmax
      walls: [g.ymin, g.ymax, g.zmin, g.zmax, e.ymin, e.ymax, e.zmin, e.zmax]
mesh: {{max_size: 3 mm}}
materials:
  air: {{regions: [guide, end], properties: {{relative_permittivity: 1}}}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: FREQUENCY}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: [walls, back]}}
      - {{type: port, boundaries: inlet, number: 1, incident_power: 1 W}}
    sources:
      - {{type: matched_layer, regions: end}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _run(write_model: Write, name: str, text: str) -> tuple[dict[str, float], list[str]]:
    """Run a model; return the totals of its quantities and its notes."""
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    manifest: dict[str, Any] = report.manifest
    found = {q["name"]: q["value"] for q in manifest["region_quantities"] if q["region"] is None}
    return found, manifest["engine"]["notes"]


@pytest.mark.parametrize("frequency", [7e9, 8e9, 10e9, 13e9])
def test_a_layer_at_the_end_of_a_guide(frequency: float, write_model: Write) -> None:
    """TE10 at the angles of the test of the first-order boundary."""
    k = 2 * math.pi * frequency / LIGHT_SPEED
    cosine = math.sqrt(k**2 - (math.pi / A) ** 2) / k
    text = GUIDE.replace("FREQUENCY", f"{frequency} Hz")
    found, notes = _run(write_model, f"layer{frequency:.0f}", text)
    back, first = found["s_11_modulus"], (1 - cosine) / (1 + cosine)
    print(
        f"{math.degrees(math.acos(cosine)):.1f} degrees: layer {back}, continuous "
        f"{1e-6**cosine}, first order {first}"
    )
    assert back < 1e-6**cosine + 3e-3
    assert back < first / 20
    # what does not come back dies in the layer, by construction
    left = 1 - back**2 - found["port_1_other_modes"]
    assert found["outgoing_power"] == pytest.approx(left, rel=1e-6)
    (note,) = [n for n in notes if "matched layer beyond x" in n]
    assert "(end): 0.012 m thick" in note and "fewer than" not in note


def test_an_absorbing_boundary_behind_a_layer(write_model: Write) -> None:
    """A weak layer: the end takes the rest, and the powers of both add up."""
    text = GUIDE.replace("FREQUENCY", "10 GHz").replace(
        "boundaries: [walls, back]}",
        "boundaries: walls}\n      - {type: absorbing, boundaries: back}",
    )
    text = text.replace("regions: end}", "regions: end, reflection: 0.1}")
    path = write_model("behind", text)
    report = run(path, path.parent / "behind")
    assert report.ok, [str(p) for p in report.problems]
    values = {q["name"]: q["value"] for q in report.manifest["region_quantities"]}
    (end,) = [
        q["value"]
        for q in report.manifest["boundary_quantities"]
        if q["name"] == "outgoing_power" and q["boundary"] == "back"
    ]
    back, layer = values["s_11_modulus"], values["outgoing_power"]
    cosine = math.sqrt(1 - (LIGHT_SPEED / (2 * A * 10e9)) ** 2)
    both = 0.1**cosine * (1 - cosine) / (1 + cosine)
    print(f"sent back {back}, product of the two {both}; layer {layer}, end {end}")
    assert back == pytest.approx(both, abs=3e-3)
    assert end == pytest.approx(0.1**cosine, rel=0.05)
    assert back**2 + values["port_1_other_modes"] + layer + end == pytest.approx(1, abs=1e-6)
    # the estimate of the angle is for a wave in a real medium
    assert not [n for n in report.manifest["engine"]["notes"] if "absorbing boundary" in n]


def test_a_layer_between_two_regions_is_refused(write_model: Write) -> None:
    text = GUIDE.replace("FREQUENCY", "10 GHz").replace("max_size: 3 mm", "max_size: 8 mm")
    for old, new in (
        ("regions: [guide, end]\n  bound", "regions: [guide, end, after]\n  bound"),
        (
            "    regions: {guide: g",
            f"      f: {{primitive: box, size: [{DEEP} m, {A} m, {B} m], "
            f"origin: [{L + DEEP} m, 0 m, 0 m]}}\n    regions: {{after: f, guide: g",
        ),
        ("back: e.xmax", "back: f.xmax"),
        ("e.zmin, e.zmax]", "e.zmin, e.zmax, f.ymin, f.ymax, f.zmin, f.zmax]"),
        ("air: {regions: [guide, end]", "air: {regions: [guide, end, after]"),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    path = write_model("between", text)
    report = run(path, path.parent / "between")
    said = " | ".join(str(p) for p in report.problems)
    assert "matched layer end is not all beyond the box" in said, said


def test_a_corner_of_layers_around_a_source(write_model: Write) -> None:
    r"""A small current in open space: an eighth of it, and layers on the three other sides.

    :math:`J_z = J e^{-r^2 / w^2}` has the moment :math:`\pi^{3/2} w^3 J e^{-k^2 w^2 / 4}` in every
    direction, and radiates as a short dipole, :math:`\eta k^2 N^2 / 12 \pi`.
    """
    inner, deep, wide, frequency, current = 0.01, 0.0075, 3e-3, 10e9, 1e6
    shapes, layers, planes = [], [], {"across": [], "along": [], "far": []}
    for i, spot in enumerate(product((0, 1), repeat=3)):
        name = f"b{i}"
        size = ", ".join(f"{deep if s else inner} m" for s in spot)
        origin = ", ".join(f"{inner if s else 0} m" for s in spot)
        shapes.append(f"      {name}: {{primitive: box, size: [{size}], origin: [{origin}]}}")
        if i:
            layers.append(name)
        for axis, beyond in zip("xyz", spot, strict=True):
            if beyond:
                planes["far"].append(f"{name}.{axis}max")
            else:  # J_z is normal to the plane z = 0, and along the other two
                planes["across" if axis == "z" else "along"].append(f"{name}.{axis}min")
    faces = "\n".join(f"      {name}: [{', '.join(on)}]" for name, on in planes.items())
    text = f"""\
schema_version: 1
name: dipole
geometry:
  space: 3d
  regions: [air, {", ".join(layers)}]
  boundaries: [across, along, far]
  source:
    shapes:
{chr(10).join(shapes)}
    regions: {{air: b0, {", ".join(f"{name}: {name}" for name in layers)}}}
    boundaries:
{faces}
mesh: {{max_size: 2.5 mm}}
materials:
  air: {{regions: [air, {", ".join(layers)}], properties: {{relative_permittivity: 1}}}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: {frequency} Hz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: [across, far]}}
      - {{type: perfect_magnetic_conductor, boundaries: along}}
    sources:
      - {{type: matched_layer, regions: [{", ".join(layers)}]}}
      - type: current_density
        regions: air
        current_density_real_z:
          {{expression: "{current}[A/m^2]*exp(-(x^2 + y^2 + z^2)/{wide**2}[m^2])"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
    found, notes = _run(write_model, "dipole", text)
    k = 2 * math.pi * frequency / LIGHT_SPEED
    moment = math.pi**1.5 * wide**3 * current * math.exp(-((k * wide) ** 2) / 4)
    exact = math.sqrt(MU_0 / EPS_0) * (k * moment) ** 2 / (12 * math.pi) / 8
    print(f"radiated {found['outgoing_power']}, exact {exact}")
    assert found["outgoing_power"] == pytest.approx(exact, rel=1e-2)
    assert len([n for n in notes if "matched layer beyond" in n]) == 3


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ("regions: end}", "regions: guide}", "boundary inlet has a port on a matched layer"),
        (
            "  air: {regions: [guide, end], properties: {relative_permittivity: 1}}",
            "  air: {regions: guide, properties: {relative_permittivity: 1}}\n"
            "  other: {regions: end, properties: {relative_permittivity: 2}}",
            "the medium of a matched layer changes along the direction",
        ),
    ],
)
def test_what_the_mesh_shows_and_is_refused(
    old: str, new: str, said: str, write_model: Write
) -> None:
    text = GUIDE.replace("FREQUENCY", "10 GHz").replace("max_size: 3 mm", "max_size: 8 mm")
    assert old in text
    path = write_model("refused", text.replace(old, new))
    report = run(path, path.parent / "refused")
    assert not report.ok
    assert said in " | ".join(str(p) for p in report.problems)

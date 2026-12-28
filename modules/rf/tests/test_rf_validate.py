"""What ``omphys validate`` says of an ``electromagnetic_waves`` physics."""

from __future__ import annotations

from pathlib import Path

import numpy as np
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


FREQUENCY = "    parameters: {frequency: 2.45 GHz}\n"
METAL = "{type: perfect_electric_conductor, boundaries: metal}"
WALL = "{type: surface_impedance, boundaries: metal, electrical_conductivity: "


@pytest.mark.parametrize(
    ("wall", "said"),
    [
        (WALL + "5.8e7 S/m, thickness: 5 um}", ""),
        (WALL + "5.8e7 S/m, relative_permeability: 1}", ""),
        # 1.34 um of skin depth
        (WALL + "5.8e7 S/m, thickness: 3 um}", "less than 3 skin depths (1.335e-06 m each)"),
        (WALL + "10 S/m}", "10 S/m is less than 100 omega eps_0 (13.63 S/m), so it is not a good"),
        ("{type: surface_impedance, boundaries: metal}", "electrical_conductivity"),
        ("{type: absorbing, boundaries: [metal, open]}", "open has two conditions, absorbing"),
    ],
)
def test_walls_and_absorbing_boundaries(wall: str, said: str, tmp_path: Path) -> None:
    found = _problems(tmp_path, (METAL, wall))
    assert (said in found) if said else not found, found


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
            "reads t; a property of a wave may read",
        ),
    ],
)
def test_what_is_refused(old: str, new: str, said: str, tmp_path: Path) -> None:
    assert said in _problems(tmp_path, (old, new))


SOURCE = """\
    sources:
      - {type: current_density, regions: air, current_density_real_y: 1 A/m^2}
"""


def _with_ports(tmp_path: Path, first: str, second: str) -> str:
    """Problems of the model with a port at each end, and no source."""
    ports = "".join(
        f"      - {{type: port, boundaries: {name}, {keys}}}\n"
        for name, keys in (("open", first), ("inlet", second))
    )
    return _problems(
        tmp_path,
        (OPEN, ports),
        ("boundaries: [metal, open]", "boundaries: [metal, open, inlet]"),
        ("ymax, zmin], open: zmax", "ymax], open: zmax, inlet: zmin"),
        (SOURCE, ""),
    )


def test_ports(tmp_path: Path) -> None:
    excited = "number: 1, incident_power: 2 W"
    assert _with_ports(tmp_path, excited, "number: 2") == ""
    for first, second, said in (
        (excited, "number: 1", "ports open and inlet have the same number"),
        (excited, "number: 2, incident_power: 1 W", "both have an incident_power"),
        (excited, "number: 2.5", "the number of a port is a whole one"),
        (excited, "number: 12", "number"),
        (excited, "number: 2, incident_power: 0 W", "incident_power"),
        ("number: 1", "number: 2", "nothing makes a field"),
    ):
        assert said in _with_ports(tmp_path, first, second), said


def test_a_port_is_alone_on_one_boundary(tmp_path: Path) -> None:
    port = "      - {type: port, boundaries: WHERE, number: 1, incident_power: 1 W}\n"
    with_source = _problems(tmp_path, (OPEN, port.replace("WHERE", "open")))
    assert "the port open has an incident_power and there is a current_density" in with_source
    two = _problems(
        tmp_path,
        ("boundaries: [metal, open]", "boundaries: [metal, open, inlet]"),
        ("ymax, zmin], open: zmax", "ymax], open: zmax, inlet: zmin"),
        (OPEN, port.replace("WHERE", "[open, inlet]")),
        (SOURCE, ""),
    )
    assert "a port is one boundary" in two
    both = _problems(tmp_path, (OPEN, OPEN + port.replace("WHERE", "open")), (SOURCE, ""))
    assert "open has a port and another condition" in both


def test_a_model_without_a_source_is_refused(tmp_path: Path) -> None:
    assert "nothing makes a field: give an incident_power to a port" in _problems(
        tmp_path, (SOURCE, "")
    )


def test_the_direction_of_the_field_at_a_port() -> None:
    """The largest component is positive; of equal ones, the first in the order x, y, z."""
    from omphys_rf.infrastructure.fenicsx.ports import _pointing

    half = 0.5**0.5
    for given, wanted in (
        ([0.0, 0.0, -1.0], [0.0, 0.0, 1.0]),
        ([0.6, 0.0, -0.8], [-0.6, 0.0, 0.8]),
        ([0.0, -half, half * (1 + 1e-15)], [0.0, half, -half]),
        ([-half, half, 0.0], [half, -half, 0.0]),
    ):
        assert _pointing(np.array(given)) == pytest.approx(np.array(wanted))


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


CURRENT = "      - {type: current_density, regions: air, current_density_real_y: 1 A/m^2}\n"
AROUND = (
    ("regions: [air]", "regions: [air, around]"),
    (
        "    primitive: box\n    size: [2 cm, 1 cm, 3 cm]\n"
        "    sides: {metal: [xmin, xmax, ymin, ymax, zmin], open: zmax}\n",
        "    shapes:\n"
        "      a: {primitive: box, size: [2 cm, 1 cm, 3 cm]}\n"
        "      b: {primitive: box, size: [2 cm, 1 cm, 2 cm], origin: [0 cm, 0 cm, 3 cm]}\n"
        "    regions: {air: a, around: b}\n"
        "    boundaries:\n"
        "      metal: [a.xmin, a.xmax, a.ymin, a.ymax, a.zmin, b.xmin, b.xmax, b.ymin, b.ymax]\n"
        "      open: b.zmax\n",
    ),
    ("regions: air, properties", "regions: [air, around], properties"),
)
LAYER = "      - {type: matched_layer, regions: around}\n"


@pytest.mark.parametrize(
    ("sources", "said"),
    [
        (CURRENT + LAYER, ""),
        (LAYER, "nothing makes a field"),
        (CURRENT + LAYER + LAYER, "region around is a matched layer twice"),
        (CURRENT + LAYER.replace("around", "air"), "region air has a current_density and is a"),
        (CURRENT + LAYER.replace(", regions: around", ""), "matched_layer needs its regions"),
        (
            CURRENT.replace(" regions: air,", "") + LAYER,
            "current_density needs its regions",
        ),
        (CURRENT + LAYER.replace("around}", "around, reflection: 0.5}"), "reflection"),
    ],
)
def test_a_matched_layer(sources: str, said: str, tmp_path: Path) -> None:
    found = _problems(tmp_path, *AROUND, (CURRENT, sources))
    assert said in found if said else found == "", found

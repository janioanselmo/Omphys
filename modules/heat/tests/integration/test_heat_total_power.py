"""A total heating power over outer faces, ``total_power`` (ADR 0092); serial and ``mpirun -n 2``.

- A bar fed with P at one end and held at a temperature at the other, in 1D, 2D and 3D: the fed end
  rises by P L / (k A), with A the area of the end (1 in 1D, per metre of depth in 2D).
- One power over two faces of different areas: the same run, to round-off, as the flux
  P / (A1 + A2) written by hand, and each face takes its share.
- A tube (2d_axisymmetric) heated over the whole circle: P ln(r2/r1) / (2 pi k H).
- Curved cells: what enters is P to round-off, although their area is not integrated exactly (with
  a convection on the same face, to the quadrature: 1e-6 on a very coarse mesh).
- A face that a contact resistance splits between two bodies counts once, whole.
- A face between two regions, outer for a physics solved on one of them.
- A power that varies in time; a face on the axis, which has no area.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
K, L, P = 20.0, 0.1, 60.0  # W/(m*K), m, W

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
{geometry}
mesh: {{{mesh}}}
materials:
  m: {{regions: [{regions}], properties: {{thermal_conductivity: 20 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
{extra}    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _solve(
    write: Write,
    out: Path,
    name: str,
    conditions: list[str],
    *,
    space: str,
    boundaries: str,
    geometry: str,
    mesh: str,
    regions: str = "bar",
    extra: str = "",
) -> tuple[dict[str, float], float, list[str]]:
    """Run a model; return the heat out through each face, the highest temperature and notes."""
    text = MODEL.format(
        name=name,
        space=space,
        regions=regions,
        boundaries=boundaries,
        geometry=geometry,
        mesh=mesh,
        extra=extra,
        conditions="\n".join(f"      - {{{c}}}" for c in conditions),
    )
    report = run(write(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    [field] = [f for f in report.result.fields if f.name == "temperature"]
    return flows, field.maximum, report.manifest["engine"].get("notes", [])


COLD = "type: temperature, boundaries: cold, temperature: 300 K"


@pytest.mark.parametrize(
    ("space", "primitive", "size", "area", "over"),
    [
        ("1d", "interval", "[10 cm]", 1.0, "1 point(s); it is per square metre"),
        ("2d", "rectangle", "[10 cm, 4 cm]", 0.04, "0.04 m; it is per metre of depth"),
        ("3d", "box", "[10 cm, 4 cm, 2 cm]", 0.0008, "0.0008 m^2"),
    ],
)
def test_bar_heated_at_one_end(
    space: str,
    primitive: str,
    size: str,
    area: float,
    over: str,
    write_model: Write,
    shared_dir: Path,
) -> None:
    flows, highest, notes = _solve(
        write_model,
        shared_dir,
        f"bar_{space}",
        [COLD, f"type: total_power, boundaries: hot, power: {P} W"],
        space=space,
        boundaries="hot, cold",
        geometry=f"  source: {{primitive: {primitive}, size: {size}, "
        "sides: {hot: xmin, cold: xmax}}",
        mesh="max_size: 2 cm",
    )
    assert flows["hot"] == pytest.approx(-P, rel=1e-12)
    assert flows["cold"] == pytest.approx(P, rel=1e-9)
    assert highest - 300 == pytest.approx(P * L / (K * area), rel=1e-9)
    assert f"physics heat: total_power on hot: spread evenly over {over}" in notes


def test_two_faces_share_it_by_area(write_model: Write, shared_dir: Path) -> None:
    areas = {"hot": 0.04 * 0.02, "side": 0.10 * 0.02}  # m^2
    flux = P / sum(areas.values())
    box: dict[str, str] = {
        "space": "3d",
        "boundaries": "hot, side, cold",
        "geometry": "  source: {primitive: box, size: [10 cm, 4 cm, 2 cm], "
        "sides: {hot: xmin, side: ymin, cold: xmax}}",
        "mesh": "max_size: 1.5 cm",
    }
    total = f"type: total_power, boundaries: [hot, side], power: {P / 1000} kW"
    by_hand = f"type: heat_flux, boundaries: [hot, side], heat_flux: {flux!r} W/m^2"
    flows, highest, _ = _solve(write_model, shared_dir, "shared", [COLD, total], **box)
    same, high, _ = _solve(write_model, shared_dir, "by_hand", [COLD, by_hand], **box)
    assert flows == pytest.approx(same, rel=1e-10)
    assert highest == pytest.approx(high, rel=1e-13)
    for name, area in areas.items():
        assert flows[name] == pytest.approx(-flux * area, rel=1e-11)


def test_tube_heated_over_the_whole_circle(write_model: Write, shared_dir: Path) -> None:
    inner, outer, height = 0.01, 0.02, 0.05
    flows, highest, notes = _solve(
        write_model,
        shared_dir,
        "tube",
        [COLD, f"type: total_power, boundaries: hot, power: {P} W"],
        space="2d_axisymmetric",
        boundaries="hot, cold",
        geometry="  source: {primitive: rectangle, size: [1 cm, 5 cm], origin: [1 cm, 0 cm], "
        "sides: {hot: xmin, cold: xmax}}",
        mesh="max_size: 1 mm",
        extra="    discretization: {degree: 2}\n",
    )
    assert flows["hot"] == pytest.approx(-P, rel=1e-12)
    exact = P * math.log(outer / inner) / (2 * math.pi * K * height)
    assert highest - 300 == pytest.approx(exact, rel=1e-5)
    assert any("0.00314 m^2" in note for note in notes), notes  # 2 pi r1 H


SHELLS = {
    "2d": "  source: {primitive: annulus, inner_radius: 0.5 m, outer_radius: 1 m, "
    "sides: {hot: outer, cold: inner}}",
    "3d": """\
  source:
    shapes:
      ball: {primitive: sphere, radius: 1 m}
      hole: {primitive: sphere, radius: 0.5 m}
    regions: {bar: {difference: [ball, hole]}}
    boundaries: {hot: ball.outer, cold: hole.outer}""",
}


@pytest.mark.parametrize("space", ["2d", "3d"])
@pytest.mark.parametrize("cooled", [False, True])
def test_curved_cells_take_all_of_it(
    space: str, cooled: bool, write_model: Write, shared_dir: Path
) -> None:
    conditions = [COLD, f"type: total_power, boundaries: hot, power: {P} W"]
    if cooled:
        conditions.append(
            "type: convection, boundaries: hot, heat_transfer_coefficient: 10 W/(m^2*K), "
            "external_temperature: 300 K"
        )
    flows, _, _ = _solve(
        write_model,
        shared_dir,
        f"curved_{space}_{cooled}",
        conditions,
        space=space,
        boundaries="hot, cold",
        geometry=SHELLS[space],
        mesh="max_size: 0.5 m, geometric_order: 2",
        extra="    discretization: {degree: 2}\n",
    )
    if cooled:  # with the convection, the flow is reported at the points of a higher quadrature
        assert -flows["hot"] == pytest.approx(flows["cold"], abs=1e-5 * P)
    else:
        assert flows["hot"] == pytest.approx(-P, rel=1e-12)
        assert flows["cold"] == pytest.approx(P, rel=1e-9)


HALVES = """\
  interfaces: {joint: {between: [left, right]}}
  source:
    shapes:
      a: {primitive: rectangle, size: [3 cm, 2 cm]}
      b: {primitive: rectangle, size: [1 cm, 2 cm], origin: [3 cm, 0 cm]}
    regions: {left: a, right: b}
    boundaries: {top: [a.ymax, b.ymax], cold: [a.ymin, b.ymin]}"""


def test_a_face_split_by_a_contact_counts_whole(write_model: Write, shared_dir: Path) -> None:
    flows, highest, notes = _solve(
        write_model,
        shared_dir,
        "halves",
        [
            COLD,
            f"type: total_power, boundaries: top, power: {P} W",
            "type: thermal_contact, boundaries: joint, contact_resistance: 1e-3 m^2*K/W",
        ],
        space="2d",
        regions="left, right",
        boundaries="top, cold",
        geometry=HALVES,
        mesh="max_size: 5 mm",
    )
    assert flows["top"] == pytest.approx(-P, rel=1e-12)
    assert highest - 300 == pytest.approx(P / 0.04 * 0.02 / K, rel=1e-9)
    assert [n for n in notes if "0.04 m;" in n], notes


def test_a_face_of_the_part_that_is_solved(write_model: Write, shared_dir: Path) -> None:
    flows, highest, _ = _solve(
        write_model,
        shared_dir,
        "part",
        ["type: temperature, boundaries: cold, temperature: 300 K",
         f"type: total_power, boundaries: joint, power: {P} W"],
        space="2d",
        regions="left, right",
        boundaries="far, cold",
        geometry=HALVES.replace(
            "top: [a.ymax, b.ymax], cold: [a.ymin, b.ymin]", "far: b.xmax, cold: a.xmin"
        ),
        mesh="max_size: 5 mm",
        extra="    regions: [left]\n",
    )  # fmt: skip
    assert flows["joint"] == pytest.approx(-P, rel=1e-12)
    assert highest - 300 == pytest.approx(P / 0.02 * 0.03 / K, rel=1e-9)


TRANSIENT = """\
schema_version: 1
name: ramp
geometry:
  space: 2d
  regions: [plate]
  boundaries: [hot, cold]
  source: {primitive: rectangle, size: [2 cm, 1 cm], sides: {hot: xmin, cold: xmax}}
mesh: {max_size: 5 mm}
materials:
  m:
    regions: plate
    properties:
      thermal_conductivity: 20 W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: total_power, boundaries: hot, power: {expression: "10[W/s] * t"}}
studies:
  main: {steps: [{type: transient, span: {end: 2 s, step: 0.5 s}}]}
"""


def test_a_power_that_varies_in_time(write_model: Write, shared_dir: Path) -> None:
    report = run(write_model("ramp", TRANSIENT), shared_dir / "ramp")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    flows = {q.boundary: q.value for q in report.result.boundary_quantities}
    assert flows["hot"] == pytest.approx(-20.0, rel=1e-9)  # at the end, 2 s


def test_a_face_on_the_axis_is_refused(write_model: Write, shared_dir: Path) -> None:
    text = MODEL.format(
        name="axis",
        space="2d_axisymmetric",
        regions="bar",
        boundaries="hot, cold",
        geometry="  source: {primitive: rectangle, size: [1 cm, 5 cm], "
        "sides: {hot: xmin, cold: xmax}}",
        mesh="max_size: 5 mm",
        extra="",
        conditions=f"      - {{{COLD}}}\n"
        "      - {type: total_power, boundaries: hot, power: 1 W}",
    )
    report = run(write_model("axis", text), shared_dir / "axis")
    assert not report.ok
    assert any("total_power on hot: no area to spread" in str(p) for p in report.problems)

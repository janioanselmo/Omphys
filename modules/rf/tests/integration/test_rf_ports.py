r"""Rectangular ports and S-parameters against closed and modal solutions (ADR 0072).

A guide WR-90 along x, of width a (y) and height b (z), at 10 GHz unless said. Time factor
:math:`e^{+j \omega t}`; reference planes at the faces of the ports.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, sweep
from omphys_rf.infrastructure.fenicsx.medium import LIGHT_SPEED

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
A, B = 22.86e-3, 10.16e-3

GUIDE = """\
schema_version: 1
name: guide
geometry:
  space: 3d
  regions: REGIONS
  boundaries: [inlet, outlet, metal]
  source:
    shapes:
SHAPES
    regions: BUILT
    boundaries:
      inlet: FIRST.xmin
      outlet: LAST.xmax
      metal: [METAL]
mesh: {max_size: SIZE}
materials:
MATERIALS
physics:
  waves:
    type: electromagnetic_waves
    parameters: {frequency: FREQUENCY}
    boundary_conditions:
      - {type: perfect_electric_conductor, boundaries: metal}
      - {type: port, boundaries: inlet, number: 1IN}
      - {type: port, boundaries: outlet, number: 2OUT}
studies:
  main: {steps: [{type: stationary}]}
"""


def _guide(
    parts: list[tuple[float, str]],
    *,
    excited: int = 1,
    size: str = "6 mm",
    frequency: str = "10 GHz",
    turn: str = "",
    section: tuple[float, float] = (A, B),
) -> str:
    """Model of a guide of several lengths (m), each with the properties of its material."""
    names = [f"part{i}" for i in range(len(parts))]
    shapes, materials, start = [], [], 0.0
    for name, (length, properties) in zip(names, parts, strict=True):
        shapes.append(
            f"      {name}: {{primitive: box, size: [{length} m, {section[0]} m, {section[1]} m], "
            f"origin: [{start} m, 0 m, 0 m]{turn}}}"
        )
        materials.append(f"  m_{name}: {{regions: {name}, properties: {{{properties}}}}}")
        start += length
    text = GUIDE
    for old, new in {
        "REGIONS": f"[{', '.join(names)}]",
        "BUILT": f"{{{', '.join(f'{n}: {n}' for n in names)}}}",
        "SHAPES": "\n".join(shapes),
        "MATERIALS": "\n".join(materials),
        "FIRST": names[0],
        "LAST": names[-1],
        "METAL": ", ".join(f"{n}.{s}" for n in names for s in ("ymin", "ymax", "zmin", "zmax")),
        "SIZE": size,
        "FREQUENCY": frequency,
        "1IN": "1, incident_power: 1 W" if excited == 1 else "1",
        "2OUT": "2, incident_power: 3 W" if excited == 2 else "2",
    }.items():
        text = text.replace(old, new)
    return text


def _solve(write_model: Write, name: str, text: str) -> tuple[dict[str, complex], dict[str, Any]]:
    """Run a model; return its S-parameters, by ``ij``, and the manifest."""
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    values = {q["name"]: q["value"] for q in report.manifest["region_quantities"]}
    found = {}
    for key in (k[2:4] for k in values if k.endswith("_real")):
        s = complex(values[f"s_{key}_real"], values[f"s_{key}_imag"])
        assert values[f"s_{key}_modulus"] == pytest.approx(abs(s))
        assert values[f"s_{key}_db"] == pytest.approx(20 * math.log10(abs(s)))
        assert values[f"s_{key}_phase"] == pytest.approx(cmath.phase(s))
        found[key] = s
    others = sum(v for k, v in values.items() if k.endswith("_other_modes"))
    print(f"{name}: {found}, other modes {others:.2e}")
    return found, report.manifest


def _refusal(write_model: Write, name: str, text: str) -> str:
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert not report.ok
    return " | ".join(str(p) for p in report.problems)


def _beta(permittivity: complex, frequency: float = 1e10, permeability: float = 1.0) -> complex:
    k0 = 2 * math.pi * frequency / LIGHT_SPEED
    beta = cmath.sqrt(permittivity * permeability * k0**2 - (math.pi / A) ** 2)
    return beta if beta.imag <= 0 else -beta


AIR = "relative_permittivity: 1"


def test_a_straight_guide_from_each_end(write_model: Write) -> None:
    exact = cmath.exp(-1j * _beta(1) * 0.03)
    found = {}
    for excited in (1, 2):
        s, _ = _solve(
            write_model,
            f"straight{excited}",
            _guide([(0.03, AIR)], excited=excited, size="4.5 mm"),
        )
        found.update(s)
    assert set(found) == {"11", "21", "12", "22"}
    assert abs(found["21"] - exact) < 3e-3
    assert abs(found["12"] - found["21"]) < 1e-10  # reciprocity, whatever the powers
    assert abs(found["11"]) < 3e-3 and abs(found["22"]) < 3e-3


def _slab(permittivity: complex, before: float, d: float, after: float) -> tuple[complex, complex]:
    """S11 and S21 of a slab that fills the guide, from the transmission line."""
    outside, inside = _beta(1), _beta(permittivity)
    r = (outside - inside) / (outside + inside)
    turn = cmath.exp(-2j * inside * d)
    s11 = r * (1 - turn) / (1 - r * r * turn) * cmath.exp(-2j * outside * before)
    s21 = (1 - r * r) * cmath.exp(-1j * inside * d) / (1 - r * r * turn)
    return s11, s21 * cmath.exp(-1j * outside * (before + after))


@pytest.mark.parametrize("loss", [0.0, 0.4])
def test_a_slab_against_the_transmission_line(loss: float, write_model: Write) -> None:
    slab = f"relative_permittivity: 4, dielectric_loss: {loss}"
    text = _guide([(0.012, AIR), (0.006, slab), (0.018, AIR)], size="3 mm")
    s, manifest = _solve(write_model, f"slab{loss}", text)
    exact = _slab(4 - 1j * loss, 0.012, 0.006, 0.018)
    print("exact", exact)
    assert abs(s["11"] - exact[0]) < 5e-3 and abs(s["21"] - exact[1]) < 5e-3
    absorbed = 1 - abs(s["11"]) ** 2 - abs(s["21"]) ** 2
    assert absorbed == pytest.approx(1 - abs(exact[0]) ** 2 - abs(exact[1]) ** 2, abs=5e-3)
    # the losses integrated over the slab are what does not leave by the ports, in any mode: an
    # identity of the discrete problem, so it checks the expression of the losses, not the mesh
    values = {(q["name"], q.get("region")): q["value"] for q in manifest["region_quantities"]}
    others = sum(v for (name, _), v in values.items() if name.endswith("_other_modes"))
    assert ("dissipated_power", None) in values or not loss
    if loss:
        assert values["dissipated_power", None] == pytest.approx(absorbed - others, rel=1e-6)
        assert values["dissipated_power", "part1"] == values["dissipated_power", None]


def test_a_frequency_response(write_model: Write) -> None:
    """A sweep of the frequency, with S-parameters in its table; notes of ports not repeated."""
    import csv

    from mpi4py import MPI

    text = _guide([(0.03, AIR)], size="4.5 mm", frequency="$f")
    text = text.replace("mesh: {", "parameters: {f: 10 GHz}\nmesh: {", 1) + (
        "sweep:\n  parameters: {f: [9 GHz, 11 GHz]}\n"
        '  results: ["total.waves.s_21_real", "total.waves.s_21_imag"]\n'
    )
    path = write_model("response", text)
    _, manifest = _solve(write_model, "one", text.replace("name: guide", "name: one"))
    ports = [n for n in manifest["engine"]["notes"] if "electric field along" in n]
    assert len(ports) == len(set(ports)) == 2
    if MPI.COMM_WORLD.size > 1:
        return  # the sweep starts its own processes
    folder = path.parent / "response"
    assert sweep(path, folder).ok
    with (folder / "sweep.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    for row, frequency in zip(rows, (9e9, 11e9), strict=True):
        found = complex(*(float(row[f"total.waves.s_21_{part} [1]"]) for part in ("real", "imag")))
        assert abs(found - cmath.exp(-1j * _beta(1, frequency) * 0.03)) < 3e-3


def test_ports_with_different_media(write_model: Write) -> None:
    """The waves are of unit power, so the matrix stays symmetric between unequal guides."""
    parts = [(0.012, AIR), (0.01, "relative_permittivity: 2, relative_permeability: 1.5")]
    first, _ = _solve(write_model, "media1", _guide(parts, excited=1, size="3 mm"))
    second, _ = _solve(write_model, "media2", _guide(parts, excited=2, size="3 mm"))
    b1, b2 = _beta(1), _beta(2, permeability=1.5)
    y1, y2 = b1, b2 / 1.5
    r = (y1 - y2) / (y1 + y2)
    through = cmath.exp(-1j * (b1 * 0.012 + b2 * 0.01))
    assert abs(first["11"] - r * cmath.exp(-2j * b1 * 0.012)) < 5e-3
    assert abs(second["22"] + r * cmath.exp(-2j * b2 * 0.01)) < 5e-3
    assert abs(first["21"] - cmath.sqrt(1 - r * r) * through) < 5e-3
    assert abs(first["21"] - second["12"]) < 1e-10


def _modal_iris(window: float, t: float, frequency: float = 1e10) -> tuple[complex, complex]:
    """S11 and S21 of a centred slot of a wall of thickness t, across the height of the guide.

    Mode matching at the face of the wall, in TE_m0 modes (odd m); the wall is halved by a
    magnetic and by an electric plane. Reference planes at its faces.
    """
    import numpy as np

    k0, count = 2 * math.pi * frequency / LIGHT_SPEED, 60
    m = 2 * np.arange(round(count * A / window)) + 1
    n = 2 * np.arange(count) + 1
    km, kn = m * math.pi / A, n * math.pi / window
    outside, inside = (np.sqrt(k.astype(complex) ** 2 - k0**2) for k in (km, kn))
    start, end = (A - window) / 2, (A + window) / 2
    # the integral over the slot of sin(km y) sin(kn (y - start)), for both normalised
    ends = np.sin(np.outer(km, [start, end])) @ np.array([1, 1])  # cos(kn w) = -1 for odd n
    overlap = 2 / math.sqrt(A * window) * ends[:, None] * kn / (kn**2 - km[:, None] ** 2)
    incident = np.eye(len(m))[0]
    reflected = []
    for half in (np.tanh(inside * t / 2), 1 / np.tanh(inside * t / 2)):
        matrix = overlap.T @ (outside[:, None] * overlap) + np.diag(inside * half)
        slot = np.linalg.solve(matrix, 2 * overlap.T @ (outside * incident))
        reflected.append((overlap @ slot)[0] - 1)
    even, odd = reflected
    return complex(even + odd) / 2, complex(even - odd) / 2


def _iris(
    distance: float, *, size: str = "3 mm", frequency: str = "10 GHz", shift: float = 0.0
) -> str:
    """A slot of 12 mm in a wall of 2 mm, between two ports at a distance (m) from it."""
    text = _guide([(distance, AIR), (0.002, AIR), (distance, AIR)], size=size, frequency=frequency)
    box = f"part1: {{primitive: box, size: [0.002 m, {A} m, {B} m], origin: [{distance} m, 0 m"
    assert box in text
    start = (A - 0.012) / 2 + shift
    return text.replace(
        box,
        f"part1: {{primitive: box, size: [0.002 m, 0.012 m, {B} m], "
        f"origin: [{distance} m, {start} m",
    ).replace("metal: [", "metal: [part0.xmax, part2.xmin, ")


def test_an_iris_against_mode_matching(write_model: Write) -> None:
    """The field is singular at the edges of the slot, so the error falls slowly there."""
    exact = [value * cmath.exp(-2j * _beta(1) * 0.015) for value in _modal_iris(0.012, 0.002)]
    assert sum(abs(value) ** 2 for value in exact) == pytest.approx(1)
    errors = []
    for name, zones in (
        ("even", ""),
        ("fine", "\n  refinements: {slot: {regions: part1, size: 1 mm}}"),
    ):
        text = _iris(0.015).replace("mesh: {max_size: 3 mm}", f"mesh:\n  max_size: 3 mm{zones}")
        s, manifest = _solve(write_model, f"iris_{name}", text)
        errors.append(max(abs(s["11"] - exact[0]), abs(s["21"] - exact[1])))
        assert "modes other than TE10" not in " ".join(manifest["engine"]["notes"])
    print(f"exact {exact}, errors {errors}")
    assert errors[1] < min(1.2e-2, errors[0] / 2)


def test_other_modes_at_the_ports_are_noted(write_model: Write) -> None:
    """A port too near, and a second mode: the powers add up to 1 all the same."""
    for name, text, second in (
        ("near", _iris(0.0035), False),
        ("second", _iris(0.012, frequency="15 GHz", shift=0.004), True),
    ):
        s, manifest = _solve(write_model, name, text)
        values = {q["name"]: q["value"] for q in manifest["region_quantities"]}
        others = values["port_1_other_modes"] + values["port_2_other_modes"]
        assert others > 0.05
        assert abs(s["11"]) ** 2 + abs(s["21"]) ** 2 + others == pytest.approx(1, abs=1e-6)
        notes = " ".join(manifest["engine"]["notes"])
        assert "of the incident power reaches the ports in modes other than TE10" in notes
        assert ("a second mode propagates above 13.11" in notes) == second


def test_a_turned_guide(write_model: Write) -> None:
    """At 45 degrees the field is as near to y as to z: y counts, and is positive."""
    slab = [(0.012, AIR), (0.006, "relative_permittivity: 4"), (0.012, AIR)]
    turn = ", rotate: {angle: 45 deg, axis: x}"
    s, manifest = _solve(write_model, "turned", _guide(slab, turn=turn, size="3 mm"))
    exact = _slab(4, 0.012, 0.006, 0.012)
    assert abs(s["11"] - exact[0]) < 5e-3 and abs(s["21"] - exact[1]) < 5e-3
    directions = [n for n in manifest["engine"]["notes"] if "electric field along" in n]
    assert len(directions) == 2
    assert all("electric field along (0, 0.7071, -0.7071)" in n for n in directions)


def test_turning_a_bend_changes_only_the_documented_sign(write_model: Write) -> None:
    """From x to z in the plane of the field; a quarter of a turn about y points it to -z."""
    found = []
    for name, turn in (("bend", ""), ("bend_turned", ", rotate: {angle: 90 deg, axis: y}")):
        text = _guide([(0.02, AIR), (0.01, AIR)], turn=turn, size="4.5 mm")
        old = f"size: [0.01 m, {A} m, {B} m], origin: [0.02 m, 0 m, 0 m]"
        assert old in text
        text = text.replace(
            old, f"size: [{B} m, {A} m, 0.01 m], origin: [{0.02 - B} m, 0 m, {B} m]"
        )
        text = text.replace("outlet: part1.xmax", "outlet: part1.zmax")
        i = text.index("      metal: [")
        text = (
            text[:i]
            + "      metal: [part0.ymin, part0.ymax, part0.zmin, part0.zmax, part0.xmax,\n"
            + "              part1.ymin, part1.ymax, part1.xmin, part1.xmax]\n"
            + text[text.index("mesh:") :]
        )
        found.append(_solve(write_model, name, text)[0])
    assert abs(found[0]["11"] - found[1]["11"]) < 1e-2
    assert abs(found[0]["21"] + found[1]["21"]) < 1e-2
    assert abs(found[0]["21"]) > 0.3


def test_what_cannot_be_a_port(write_model: Write) -> None:
    straight = _guide([(0.01, AIR)])
    lossy = _guide([(0.01, f"{AIR}, electrical_conductivity: 0.1 S/m")])
    varying = _guide([(0.01, 'relative_permittivity: {expression: "2 + y/1[cm]"}')])
    half = straight.replace("metal: [part0.ymin, ", "metal: [").replace(
        "      metal:", "      middle: part0.ymin\n      metal:"
    )
    half = half.replace("outlet, metal]", "outlet, middle, metal]").replace(
        "      - {type: port, boundaries: inlet",
        "      - {type: perfect_magnetic_conductor, boundaries: middle}\n"
        "      - {type: port, boundaries: inlet",
    )
    i, j = straight.index("      part0:"), straight.index("mesh:")
    round_ = (
        straight[:i]
        + """      part0: {primitive: cylinder, radius: 1 cm, height: 1 cm}
    regions: {part0: part0}
    boundaries: {inlet: part0.bottom, outlet: part0.top, metal: part0.outer}
"""
        + straight[j:]
    )
    for name, text, said in (
        (
            "low",
            _guide([(0.01, AIR)], frequency="6 GHz"),
            "6 GHz is not above the cut-off of TE10, 6.55",
        ),
        ("lossy", lossy, "the material has losses there"),
        ("varying", varying, "the material is not the same over the face"),
        ("half", half, "touch no perfect_electric_conductor"),
        ("square", _guide([(0.01, AIR)], section=(0.02, 0.02)), "the section is square"),
        ("round", round_, "the face is not one rectangle"),
    ):
        found = _refusal(write_model, name, text)
        assert "port inlet: " in found and said in found, found

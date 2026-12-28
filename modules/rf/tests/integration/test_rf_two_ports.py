r"""Every column of the S-matrix of a guide of layers, against the transmission line (ADR 0072).

A guide WR-90 along x at 10 GHz. Each length is a line of impedance :math:`1 / \beta` in TE10;
the product of their matrices gives the whole S-matrix, also between ports in unequal media.
Time factor :math:`e^{+j \omega t}`; reference planes at the faces of the ports.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run
from omphys_rf.domain.constants import LIGHT_SPEED

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
Layer = tuple[float, complex]
"""Length (m) and relative permittivity."""
A, B = 22.86e-3, 10.16e-3


def _model(layers: list[Layer], excited: int, size: str = "3 mm", half: bool = False) -> str:
    """Guide of layers; with ``half`` the last one fills the lower half of the height only."""
    names = [f"part{i}" for i in range(len(layers))]
    regions = [*names, "above"] if half else names
    shapes, materials, start = [], [], 0.0
    for name, (length, permittivity) in zip(names, layers, strict=True):
        height = B / 2 if half and name == names[-1] else B
        place = f"size: [{length} m, {A} m, {height} m], origin: [{start} m, 0 m, 0 m]"
        shapes.append(f"      {name}: {{primitive: box, {place}}}")
        materials.append(
            f"  m_{name}: {{regions: {name}, properties: {{relative_permittivity: "
            f"{permittivity.real}, dielectric_loss: {-permittivity.imag}}}}}"
        )
        start += length
    if half:
        place = f"size: [{layers[-1][0]} m, {A} m, {B / 2} m], origin: "
        place += f"[{start - layers[-1][0]} m, 0 m, {B / 2} m]"
        shapes.append(f"      above: {{primitive: box, {place}}}")
        materials.append("  m_above: {regions: above, properties: {relative_permittivity: 1}}")
    sides = [f"{n}.{s}" for n in names for s in ("ymin", "ymax", "zmin", "zmax")]
    outlet = f"{names[-1]}.xmax"
    if half:
        sides.remove(f"{names[-1]}.zmax")
        sides += ["above.ymin", "above.ymax", "above.zmax"]
        outlet = f"[{outlet}, above.xmax]"
    lines = "\n".join
    power = {i: ", incident_power: 1 W" if i == excited else "" for i in (1, 2)}
    return f"""\
schema_version: 1
name: layers
geometry:
  space: 3d
  regions: [{", ".join(regions)}]
  boundaries: [inlet, outlet, metal]
  source:
    shapes:
{lines(shapes)}
    regions: {{{", ".join(f"{n}: {n}" for n in regions)}}}
    boundaries:
      inlet: part0.xmin
      outlet: {outlet}
      metal: [{", ".join(sides)}]
mesh: {{max_size: {size}}}
materials:
{lines(materials)}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: 10 GHz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: metal}}
      - {{type: port, boundaries: inlet, number: 1{power[1]}}}
      - {{type: port, boundaries: outlet, number: 2{power[2]}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _exact(layers: list[Layer]) -> dict[str, complex]:
    """S-matrix of lines in series, each port in the medium of the layer at it."""

    def beta(permittivity: complex) -> complex:
        k0 = 2 * math.pi * 1e10 / LIGHT_SPEED
        root = cmath.sqrt(permittivity * k0**2 - (math.pi / A) ** 2)
        return root if root.imag <= 0 else -root

    a, b, c, d = 1 + 0j, 0j, 0j, 1 + 0j
    for length, permittivity in layers:
        z, angle = 1 / beta(permittivity), beta(permittivity) * length
        cos, sin = cmath.cos(angle), 1j * cmath.sin(angle)
        a, b, c, d = (
            a * cos + b * sin / z,
            a * z * sin + b * cos,
            c * cos + d * sin / z,
            c * z * sin + d * cos,
        )
    z1, z2 = (1 / beta(layers[i][1]) for i in (0, -1))
    whole = a * z2 + b + c * z1 * z2 + d * z1
    across = 2 * cmath.sqrt(z1 * z2) / whole
    return {
        "11": (a * z2 + b - c * z1 * z2 - d * z1) / whole,
        "22": (-a * z2 + b - c * z1 * z2 + d * z1) / whole,
        "21": across,
        "12": across,
    }


def _solve(write_model: Write, name: str, layers: list[Layer]) -> tuple[dict[str, complex], str]:
    """The four S-parameters, from a run for each port, and the notes of the first run."""
    found, notes, elements = {}, "", []
    for excited in (1, 2):
        path = write_model(f"{name}{excited}", _model(layers, excited))
        report = run(path, path.parent / f"{name}{excited}")
        assert report.ok, [str(p) for p in report.problems]
        values = {q["name"]: q["value"] for q in report.manifest["region_quantities"]}
        for i in (1, 2):
            key = f"s_{i}{excited}"
            found[f"{i}{excited}"] = complex(values[f"{key}_real"], values[f"{key}_imag"])
        elements = report.manifest["engine"]["elements"]
        notes = notes or " ".join(report.manifest["engine"]["notes"])
    fields = ["electric_field_real", "electric_field_imag"]
    nedelec = {"family": "Nédélec (first kind)", "degree": 2, "fields": fields}
    assert elements == [{"physics": "waves", "elements": [nedelec]}]  # not Lagrange
    return found, notes


def test_a_device_that_is_not_symmetric(write_model: Write) -> None:
    """Two slabs, only one with losses: each end reflects its own part of the power."""
    layers = [(0.012, 1), (0.005, 4 - 0.8j), (0.004, 2.5), (0.017, 1)]
    exact = _exact(layers)
    assert abs(abs(exact["11"]) - abs(exact["22"])) > 0.1  # the ends are told apart
    found, _ = _solve(write_model, "slabs", layers)
    print(found, exact, {k: abs(found[k] - exact[k]) for k in exact})
    assert abs(found["12"] - found["21"]) < 1e-10  # reciprocity, on any mesh
    for key, value in exact.items():
        assert abs(found[key] - value) < 5e-3, key


def test_a_dielectric_against_a_port(write_model: Write) -> None:
    """The port is then that of a guide full of the dielectric: its S-matrix refers to it."""
    layers = [(0.012, 1), (0.003, 4)]
    exact = _exact(layers)
    found, notes = _solve(write_model, "flush", layers)
    print(found, exact, {k: abs(found[k] - exact[k]) for k in exact}, notes)
    assert abs(found["12"] - found["21"]) < 1e-10
    for key, value in exact.items():
        assert abs(found[key] - value) < 5e-3, key
    assert "cut-off 3.27857 GHz" in notes  # that of the guide full of the dielectric
    assert "a second mode propagates above 6.55" in notes


def test_a_dielectric_that_a_port_does_not_take(write_model: Write) -> None:
    for name, text, said in (
        ("lossy", _model([(0.012, 1), (0.003, 4 - 0.4j)], 1), "the material has losses there"),
        (
            "half",
            _model([(0.012, 1), (0.003, 4)], 1, half=True),
            "the material is not the same over the face",
        ),
    ):
        path = write_model(name, text)
        report = run(path, path.parent / name)
        found = " | ".join(str(p) for p in report.problems)
        assert not report.ok
        assert "port outlet: " in found and said in found, found

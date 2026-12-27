r"""Contacts that are not along the axes: ``electrical_contact`` and ``thin_dielectric_layer``.

Both conditions are the same integral over an interface, ``g (V_a - V_b)`` with ``g = 1 / R_c``
(conduction, ADR 0020) or ``g = eps_0 eps_l / d`` (electrostatics, ADR 0049), so each case is
solved with one physics and the other, or with both.

- **Oblique plane**, 2D and 3D: two blocks turned by 30 degrees (in 3D about ``[1, 2, 3]``),
  with a field that also has a part along the interface, the same on both sides. The potential
  is linear in each block and P1 is exact: the potential on each side, the flow through the
  contact, and what it dissipates or stores.
- **Curved**: a cylinder (2D) and a sphere (axisymmetric) with the contact between two shells,
  ``U / (R_1 + R_contact + R_2)``. Straight cells: the error falls as ``h^2``; curved cells
  (``geometric_order: 2``), P2: under 1e-3 on the coarse mesh, 50 times less.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
Write = Callable[[str, str], Path]

KINDS = {  # type, property, its values, contact, names of the flow and power, unit of the flow
    "conduction": (
        "electric_currents",
        "electrical_conductivity",
        ("2 S/m", "5 S/m"),
        "{type: electrical_contact, boundaries: joint, contact_resistance: 0.25 ohm*m^2}",
        ("current", "contact_power"),
        1.0,
    ),
    "dielectric": (
        "electrostatics",
        "relative_permittivity",
        ("2", "5"),
        "{type: thin_dielectric_layer, boundaries: joint, thickness: 0.5 m, "
        "relative_permittivity: 2}",
        ("charge", "layer_energy"),
        EPS0,
    ),
}
"""``g`` is 4 times the last number in both, which is the unit of ``k`` = 2 and 5."""
G, K_A, K_B = 4.0, 2.0, 5.0

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [a, b]
  boundaries: [{boundaries}]
  interfaces: {{joint: {{between: [{between}]}}}}
  source:
{source}
mesh: {{max_size: {size!r} m, geometric_order: {order}}}
materials:
  a: {{regions: a, properties: {{{property}: {first}}}}}
  b: {{regions: b, properties: {{{property}: {second}}}}}
physics:
  e:
    type: {type}
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
      - {contact}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: []}}
{probes}"""


def _solve(kind: str, name: str, write: Write, out: Path, **given: Any) -> Any:
    type_, property_, (first, second), contact, _, _ = KINDS[kind]
    values = {"between": "a, b", "order": 1, "degree": 1, "probes": "", **given}
    text = MODEL.format(
        name=name,
        type=type_,
        property=property_,
        first=first,
        second=second,
        contact=contact,
        **values,
    )
    report = run(write(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    return report.result


def _through(result: Any, kind: str) -> tuple[dict[tuple[str, str], float], float]:
    """Flow through the joint by (from, to), and the power or energy of the contact.

    The ``charge`` of a side is that of an electrode there: minus what ``D`` carries across it.
    """
    flow, stored = KINDS[kind][4]
    sign = -1.0 if flow == "charge" else 1.0
    flows = {
        (str(q.sides[0]), str(q.sides[1])): sign * q.value
        for q in result.boundary_quantities
        if q.name == flow and q.boundary == "joint" and q.sides is not None
    }
    [value] = [q.value for q in result.boundary_quantities if q.name == stored]
    return flows, value


def _turn(space: str) -> np.ndarray:
    """Rotation matrix of the blocks: its columns are the turned axes."""
    if space == "2d":
        c, s = math.cos(math.pi / 6), math.sin(math.pi / 6)
        return np.array([[c, -s], [s, c]])
    n = np.array([1.0, 2.0, 3.0]) / math.sqrt(14)
    cross = np.array([[0, -n[2], n[1]], [n[2], 0, -n[0]], [-n[1], n[0], 0]])
    return np.eye(3) + math.sin(math.pi / 6) * cross + (1 - math.cos(math.pi / 6)) * cross @ cross


BLOCKS = {
    "2d": ("rectangle", "1 m, 1 m", "1 m, 0 m", "angle: 30 deg", ("ymin", "ymax")),
    "3d": (
        "box",
        "1 m, 1 m, 1 m",
        "1 m, 0 m, 0 m",
        "angle: 30 deg, axis: [1, 2, 3]",
        ("ymin", "ymax", "zmin", "zmax"),
    ),
}
FLUX = 10.0  # from a into b, in units of k
ALONG = {"2d": (3.0,), "3d": (3.0, -2.0)}  # slope of the potential along the interface, V/m


def _potential(space: str, block: str, local: np.ndarray) -> float:
    """Exact potential (V) at a point given in the turned axes: linear in each block."""
    across = 8 - FLUX / K_A * local[0]
    if block == "b":
        across = 8 - FLUX / K_A - FLUX / G - FLUX / K_B * (local[0] - 1)
    return float(across + np.dot(ALONG[space], local[1:]))


@pytest.mark.parametrize(("space", "between"), [("2d", "a, b"), ("3d", "b, a")])
@pytest.mark.parametrize("kind", sorted(KINDS))
def test_an_oblique_plane(
    kind: str,
    space: str,
    between: str,
    write_model: Write,
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    shape, size, origin, turned, sides = BLOCKS[space]
    turn, n = _turn(space), len(ALONG[space]) + 1
    conditions, probes = [], ["probes:"]
    points: dict[str, float] = {}
    for block in "ab":
        at_0 = _potential(space, block, np.zeros(n))
        unit = np.eye(n)
        slope = turn @ [_potential(space, block, unit[i]) - at_0 for i in range(n)]
        linear = " + ".join(
            f"({g!r})*{x}/1[m]" for g, x in zip(slope.tolist(), "xyz", strict=False)
        )
        conditions.append(
            f"      - {{type: electric_potential, boundaries: out_{block}, electric_potential: "
            f'{{expression: "({at_0!r} + {linear})*1[V]"}}}}'
        )
        for k, tangent in enumerate((0.3, 0.6)):  # next to the interface, on this side
            local = np.array([0.999 if block == "a" else 1.001, tangent, 0.45][:n])
            place = ", ".join(f"{x!r} m" for x in (turn @ local).tolist())
            probes.append(f"  {block}_{k}: {{point: [{place}]}}")
            points[f"{block}_{k}"] = _potential(space, block, local)
    source = (
        f"    shapes:\n"
        f"      s_a: {{primitive: {shape}, size: [{size}], rotate: {{{turned}}}}}\n"
        f"      s_b: {{primitive: {shape}, size: [{size}], origin: [{origin}], "
        f"rotate: {{{turned}}}}}\n"
        "    regions: {a: s_a, b: s_b}\n    boundaries: {"
        f"out_a: [{', '.join(f's_a.{s}' for s in ('xmin', *sides))}], "
        f"out_b: [{', '.join(f's_b.{s}' for s in ('xmax', *sides))}]}}"
    )
    name = f"oblique_{kind}_{space}_{between[0]}"
    result = _solve(
        kind, name, write_model, shared_dir, space=space, boundaries="out_a, out_b",
        between=between, source=source, size=0.5, conditions="\n".join(conditions),
        probes="\n".join(probes),
    )  # fmt: skip
    unit_flow = KINDS[kind][5]
    rows = probe_rows(shared_dir / name / "main_e_probes.csv")
    assert len(rows) == 4
    errors = [abs(float(r["electric_potential [V]"]) - points[r["probe"]]) for r in rows]
    flows, stored = _through(result, kind)
    total = FLUX * unit_flow  # on 1 m or 1 m^2
    print(name, max(errors), flows, stored)
    assert max(errors) < 1e-11
    assert flows["a", "b"] == pytest.approx(total, rel=1e-10)
    assert flows["b", "a"] == pytest.approx(-total, rel=1e-10)
    power = FLUX**2 / G * unit_flow * (1.0 if kind == "conduction" else 0.5)
    assert stored == pytest.approx(power, rel=1e-10)


def _series(space: str) -> tuple[float, float]:
    """Total flow (in units of k) for 1 V across the shells, and the area of the contact."""
    if space == "2d":  # per metre of depth
        area = 2 * math.pi * 2
        shells = math.log(2) / (2 * math.pi) * (1 / K_A + 1 / K_B)
    else:
        area = 4 * math.pi * 2**2
        shells = ((1 - 1 / 2) / K_A + (1 / 2 - 1 / 4) / K_B) / (4 * math.pi)
    return 1 / (shells + 1 / (G * area)), area


@pytest.mark.parametrize(
    ("kind", "space"), [("conduction", "2d"), ("dielectric", "2d_axisymmetric")]
)
def test_a_curved_contact(kind: str, space: str, write_model: Write, shared_dir: Path) -> None:
    flow, area = _series(space)
    source = (
        "    primitive: disk\n    inner_radius: 1 m\n    layers: {a: 1 m, b: 2 m}\n"
        "    sides: {hot: inner, cold: outer}"
    )
    conditions = (
        "      - {type: electric_potential, boundaries: hot, electric_potential: 1 V}\n"
        "      - {type: ground, boundaries: cold}"
    )

    def errors(size: float, order: int) -> tuple[float, float]:
        name = f"curved_{kind}_{space}_{round(100 * size)}_{order}"
        result = _solve(
            kind, name, write_model, shared_dir, space=space, boundaries="hot, cold",
            source=source, size=size, order=order, degree=2, conditions=conditions,
        )  # fmt: skip
        flows, stored = _through(result, kind)
        unit_flow = KINDS[kind][5]
        assert flows["a", "b"] == pytest.approx(-flows["b", "a"], rel=1e-9)
        power = flow**2 / (G * area) * unit_flow * (1.0 if kind == "conduction" else 0.5)
        return flows["a", "b"] / (flow * unit_flow) - 1, stored / power - 1

    straight = [errors(size, 1) for size in (0.5, 0.25)]
    curved = errors(0.5, 2)
    print(f"{kind}, {space}: straight {straight}, curved {curved}")
    for coarse, fine, better in zip(*straight, curved, strict=True):
        assert 2.5 < coarse / fine < 6  # h^2, on meshes that are not nested
        assert abs(better) < 1e-3

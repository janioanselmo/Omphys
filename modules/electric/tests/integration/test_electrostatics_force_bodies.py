r"""Maxwell force on dielectric bodies, groups of regions named under ``bodies`` (ADR 0049).

Closed forms:

- **Slab partly inserted** between two plates, which it touches (2D, 3D):
  ``eps_0 (eps_r - 1) U^2 / (2 d)`` per unit width, pulled in; the component across the contact
  is not reported and a note says so.
- **Layers in series** (1D): ``(D_2^2 / eps_2 - D_1^2 / eps_1) / 2`` with the permittivities
  just outside the body: different on the two sides, graded, with a space charge in the body and
  with a thin layer on its surface; zero in a uniform field, wherever the layer is.

**Virtual work**, at given potentials the derivative of the energy with the position of the
body: a rod near a wire in a grounded shell, a particle with a coating (one body made of two
regions) and a ball near a charged ball (axisymmetric). There, nothing but the body and the
conductors carries a force, so their forces add up to zero (to round-off: the weights add up
to 1).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
U = 100.0  # V
PREFIX = "maxwell_force_"
Write = Callable[[str, str], Path]

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [hot, cold]
{interfaces}  source:
{source}
mesh: {{max_size: {size}}}
materials:
{materials}
physics:
  es:
    type: electrostatics
    options: {{maxwell_force: conductors}}
    discretization: {{degree: {degree}}}
    bodies: {{{bodies}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: hot, electric_potential: 100 V}}
      - {{type: ground, boundaries: cold}}
{extra}studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: []}}
"""


def _model(
    name: str,
    space: str,
    source: str,
    regions: dict[str, float | str],
    bodies: str,
    size: str,
    degree: int = 2,
    interfaces: str = "",
    extra: str = "",
) -> str:
    def permittivity(value: float | str) -> str:
        return f'{{expression: "{value}"}}' if isinstance(value, str) else repr(value)

    return MODEL.format(
        name=name,
        space=space,
        regions=", ".join(regions),
        interfaces=interfaces,
        source=source,
        size=size,
        degree=degree,
        bodies=bodies,
        extra=extra,
        materials="\n".join(
            f"  m_{region}: {{regions: {region}, "
            f"properties: {{relative_permittivity: {permittivity(value)}}}}}"
            for region, value in regions.items()
        ),
    )


class _Solved:
    """Forces on the bodies and the conductors by (axis, name), energy, charges and notes."""

    def __init__(self, path: Path, out: Path) -> None:
        report = run(path, out)
        assert report.ok, [str(p) for p in report.problems]
        result: Any = report.result
        self.bodies = {
            (q.name.removeprefix(PREFIX), q.region): q.value
            for q in result.region_quantities
            if q.name.startswith(PREFIX)
        }
        self.conductors = {
            (q.name.removeprefix(PREFIX), q.boundary): q.value
            for q in result.boundary_quantities
            if q.name.startswith(PREFIX)
        }
        self.units = {q.unit for q in result.region_quantities if q.name.startswith(PREFIX)}
        self.charge = {
            q.boundary: q.value for q in result.boundary_quantities if q.name == "charge"
        }
        [self.energy] = [
            q.value
            for q in result.region_quantities
            if q.name == "electric_energy" and q.region is None
        ]
        self.notes = " ".join(result.info.get("notes", []))

    def total(self, axis: str) -> float:
        return sum(
            v for (a, _), v in [*self.bodies.items(), *self.conductors.items()] if a == axis
        )


# ------------------------------------------------------------------------- closed forms

SLABS = {
    "2d": (
        "      box: {primitive: rectangle, size: [10 mm, 1 mm]}\n"
        "      part: {primitive: rectangle, size: [4 mm, 1 mm]}\n",
        "{hot: box.ymax, cold: box.ymin}",
        1.0,
        "N/m",
        "y",
    ),
    "3d": (
        "      box: {primitive: box, size: [10 mm, 2 mm, 1 mm]}\n"
        "      part: {primitive: box, size: [4 mm, 2 mm, 1 mm]}\n",
        "{hot: box.zmax, cold: box.zmin}",
        2e-3,
        "N",
        "z",
    ),
}


@pytest.mark.parametrize("space", sorted(SLABS))
def test_slab_partly_inserted_between_plates(
    space: str, write_model: Write, shared_dir: Path
) -> None:
    shapes, boundaries, width, unit, across = SLABS[space]
    source = (
        f"    shapes:\n{shapes}"
        "    regions: {air: {difference: [box, part]}, slab: part}\n"
        f"    boundaries: {boundaries}"
    )
    name = f"body_slab_{space}"
    text = _model(name, space, source, {"air": 1.0, "slab": 4.0}, "slab: slab", "0.7 mm")
    solved = _Solved(write_model(name, text), shared_dir / name)
    exact = EPS0 * 3 * U**2 / (2 * 1e-3) * width
    print(f"{name}: {solved.bodies}, exact {exact!r}")
    assert solved.bodies["x", "slab"] == pytest.approx(exact, rel=1e-9)
    assert solved.units == {unit}
    assert (across, "slab") not in solved.bodies
    assert f"maxwell_force_{across} on body slab is not reported: it touches hot, cold" in (
        solved.notes
    )
    if space == "3d":
        assert abs(solved.bodies["y", "slab"]) < 1e-9 * exact
    assert set(solved.bodies) <= {("x", "slab"), ("y", "slab")}  # no total


SERIES = (
    "    primitive: interval\n    layers: {first: 1 mm, body: 2 mm, second: 3 mm}\n"
    "    sides: {hot: xmin, cold: xmax}"
)


@pytest.mark.parametrize("case", ["uniform", "different", "graded", "charged", "film"])
def test_a_layer_in_series(case: str, write_model: Write, shared_dir: Path) -> None:
    """The layer lies from 1 mm to 3 mm in a gap of 6 mm."""
    regions: dict[str, float | str] = {"first": 1.0, "body": 4.0, "second": 1.0}
    interfaces = extra = ""
    before, after = 1.0, 1.0  # eps_r just outside
    if case == "different":
        regions["second"] = after = 3.0
    elif case == "graded":
        regions |= {"first": "1 + x/1[mm]", "second": "x/1[mm]"}
        before, after = 2.0, 3.0
    elif case == "charged":
        extra = (
            "    sources:\n      - {type: space_charge_density, regions: body, "
            "space_charge_density: 1e-3 C/m^3}\n"
        )
    elif case == "film":
        interfaces = "  interfaces: {film: {between: [body, second]}}\n"
        regions["second"] = after = 3.0
        extra = (
            "      - {type: thin_dielectric_layer, boundaries: film, thickness: 0.1 mm, "
            "relative_permittivity: 2}\n"
        )
    name = f"body_layer_{case}"
    text = _model(name, "1d", SERIES, regions, "layer: [body]", "0.05 mm", 3, interfaces, extra)
    solved = _Solved(write_model(name, text), shared_dir / name)
    d_1, d_2 = solved.charge["hot"], -solved.charge["cold"]
    exact = (d_2**2 / after - d_1**2 / before) / (2 * EPS0)
    scale = max(d_1**2, d_2**2) / (2 * EPS0)
    print(f"{name}: {solved.bodies}, exact {exact!r}, scale {scale!r}")
    assert solved.units == {"N/m^2"}
    assert solved.bodies["x", "layer"] == pytest.approx(exact, abs=1e-6 * scale)
    if case == "uniform":
        assert abs(exact) < 1e-9 * scale  # no gradient, no force
    else:
        assert abs(exact) > 0.05 * scale
    if case == "charged":  # the free charge in the mean field
        mean = (d_1 + d_2) / (2 * EPS0)
        assert solved.bodies["x", "layer"] == pytest.approx(1e-3 * 2e-3 * mean, rel=1e-6)


# ------------------------------------------------------------------------- virtual work


def _rod(x: float, coated: bool) -> str:
    """A rod (1 mm) at (x, 1) mm, or a core (0.6 mm) with a coating, near a wire in a shell."""
    core = f"      core: {{primitive: disk, radius: 0.6 mm, center: [{x!r} mm, 1 mm]}}\n"
    parts = "coat: {difference: [rod, core]}, core: core" if coated else "rod: rod"
    return (
        "    shapes:\n"
        "      shell: {primitive: disk, radius: 6 mm}\n"
        "      wire: {primitive: disk, radius: 1 mm, center: [-2 mm, 0 mm]}\n"
        f"      rod: {{primitive: disk, radius: 1 mm, center: [{x!r} mm, 1 mm]}}\n"
        f"{core if coated else ''}"
        f"    regions: {{air: {{difference: [shell, wire, rod]}}, {parts}}}\n"
        "    boundaries: {hot: wire.outer, cold: shell.outer}"
    )


def _balls(z: float) -> str:
    """A ball (1 mm) at height z (mm) above a charged one, in a grounded can (r, z)."""
    return (
        "    shapes:\n"
        "      can: {primitive: rectangle, origin: [0 mm, -5 mm], size: [6 mm, 12 mm]}\n"
        "      source: {primitive: disk, radius: 1 mm, center: [0 mm, -1.5 mm]}\n"
        f"      ball: {{primitive: disk, radius: 1 mm, center: [0 mm, {z!r} mm]}}\n"
        "    regions:\n"
        "      air: {difference: [can, source, ball]}\n"
        "      ball: {intersection: [ball, can]}\n"
        "    boundaries: {hot: source.outer, cold: [can.xmax, can.ymin, can.ymax]}"
    )


CASES: dict[str, tuple[str, dict[str, float | str], str, Callable[[float], str], str]] = {
    "rod": ("2d", {"air": 1.0, "rod": 4.0}, "rod: rod", lambda x: _rod(x, False), "x"),
    "coated": (
        "2d",
        {"air": 1.5, "coat": 6.0, "core": 2.0},
        "particle: [core, coat]",
        lambda x: _rod(x, True),
        "x",
    ),
    "ball": ("2d_axisymmetric", {"air": 1.0, "ball": 4.0}, "drop: ball", _balls, "z"),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_virtual_work_and_reaction(case: str, write_model: Write, shared_dir: Path) -> None:
    space, regions, bodies, source, axis = CASES[case]
    body = bodies.split(":")[0]

    def solve(at: float, size: float) -> _Solved:
        name = f"body_{case}_{round(1000 * at)}_{round(100 * size)}"
        text = _model(name, space, source(at), regions, bodies, f"{size} mm")
        return _Solved(write_model(name, text), shared_dir / name)

    # mm; fourth-order central difference. The ball is half a radius from the other one, where
    # the energy bends more: with 0.2 mm the difference itself is 2 % off, on any mesh.
    step = 0.1 if case == "ball" else 0.2
    w = {k: solve(1.0 + k * step, 0.15).energy for k in (-2, -1, 1, 2)}
    slope = (8 * (w[1] - w[-1]) - (w[2] - w[-2])) / (12 * step * 1e-3)
    errors = []
    for size in (0.6, 0.3, 0.15):
        solved = solve(1.0, size)
        force = solved.bodies[axis, body]  # at given potentials F = + dW/dx
        errors.append(force / slope - 1)
        for a in {a for a, _ in solved.bodies}:
            assert abs(solved.total(a)) < 1e-9 * abs(force)  # action and reaction
        assert {name for _, name in solved.bodies} == {body}
    print(f"virtual work, {case}: dW {slope!r}, relative errors {errors}")
    assert slope < 0  # pulled to the stronger field
    assert abs(errors[-1]) < 5e-3
    assert abs(errors[-1]) < abs(errors[0]) / 8


def test_a_rod_in_the_middle_of_a_uniform_field(write_model: Write, shared_dir: Path) -> None:
    source = (
        "    shapes:\n"
        "      box: {primitive: rectangle, size: [10 mm, 10 mm]}\n"
        "      rod: {primitive: disk, radius: 1 mm, center: [5 mm, 5 mm]}\n"
        "    regions: {air: {difference: [box, rod]}, rod: rod}\n"
        "    boundaries: {hot: box.ymax, cold: box.ymin}"
    )
    text = _model("body_middle", "2d", source, {"air": 1.0, "rod": 4.0}, "rod: rod", "0.4 mm")
    solved = _Solved(write_model("body_middle", text), shared_dir / "body_middle")
    scale = EPS0 * (U / 1e-2) ** 2 * 1e-3
    print(f"rod in the middle: {solved.bodies}, scale {scale!r}")
    for value in solved.bodies.values():
        assert abs(value) < 1e-3 * scale


# ------------------------------------------------------------------------- not reported


def test_a_layer_on_an_electrode_has_no_force_reported(
    write_model: Write, shared_dir: Path
) -> None:
    regions: dict[str, float | str] = {"first": 1.0, "body": 4.0, "second": 1.0}
    text = _model("body_contact", "1d", SERIES, regions, "a: [first, body], b: body", "0.5 mm")
    solved = _Solved(write_model("body_contact", text), shared_dir / "body_contact")
    assert set(solved.bodies) == {("x", "b")}
    assert "maxwell_force_x on body a is not reported: it touches hot," in solved.notes


def test_a_body_with_a_charged_outer_boundary(write_model: Write, shared_dir: Path) -> None:
    source = SLABS["2d"][0]
    text = _model(
        "body_charged",
        "2d",
        f"    shapes:\n{source}"
        "    regions: {air: {difference: [box, part]}, slab: part}\n"
        "    boundaries: {hot: box.ymax, cold: box.ymin, end: box.xmin}",
        {"air": 1.0, "slab": 4.0},
        "slab: slab",
        "0.5 mm",
        extra=(
            "      - {type: surface_charge_density, boundaries: end, "
            "surface_charge_density: 1e-7 C/m^2}\n"
        ),
    ).replace("[hot, cold]", "[hot, cold, end]")
    solved = _Solved(write_model("body_charged", text), shared_dir / "body_charged")
    assert not solved.bodies
    assert "maxwell_force_x on body slab is not reported: it touches end" in solved.notes
    assert "the charge there is pulled by the field too" in solved.notes


def test_a_permittivity_that_reads_the_field_is_refused(
    write_model: Write, shared_dir: Path
) -> None:
    regions: dict[str, float | str] = {
        "first": 1.0,
        "body": "2 + abs(electric_potential)/1[V]",
        "second": 1.0,
    }
    text = _model("body_nonlinear", "1d", SERIES, regions, "b: body", "0.5 mm").replace(
        "    options: {maxwell_force: conductors}\n", ""
    )
    report = run(write_model("body_nonlinear", text), shared_dir / "body_nonlinear")
    assert not report.ok
    assert "responds nonlinearly" in " ".join(str(p) for p in report.problems)

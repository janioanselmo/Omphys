"""The von Mises stress where the stress passes through zero (ADR 0079).

- Pure bending: with P2 elements the stress of the solution is exact, ``S y / c``. So are the von
  Mises stress at the nodes (its range), at probes on and off the neutral axis and its mean, with
  both choices of ``stress_field``; never below zero. The projection of the root, used before,
  went to -13 % of the peak on the coarse mesh here.
- The same beam cut by an elastic interface: each half has the same stress, and the ends of the
  joint open in proportion to it. The components are then projected group by group.
- Flexure of an incompressible neo-Hookean block into a sector of a ring (Rivlin), whose stress
  passes through zero inside the block, against the closed form.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Rows = Callable[[Path], list[dict[str, str]]]
FIELDS = ("continuous", "discontinuous")
LENGTH, HALF = 1.0, 0.05  # m, of the beam: its length and half its height
S, E, NU = 100e6, 200e9, 0.3  # Pa, largest stress and Young's modulus; Poisson's ratio
HEIGHTS = (0.05, 0.025, 0.0123, 0.001, 0.0, -0.0077, -0.05)  # m, of the probes

BEAM = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [{regions}]
  boundaries: [left, right]
{interfaces}  source:
    shapes:
{shapes}
    regions: {{{pieces}}}
    boundaries: {{left: a.xmin, right: {last}.xmax}}
mesh: {{max_size: {size} m}}
materials:
  steel: {{regions: [{regions}], properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics_plane_stress
    discretization: {{degree: 2}}
    options: {{stress_field: {field}}}
    boundary_conditions:
      - type: prescribed_displacement
        boundaries: left
        displacement_x: 0 m
        displacement_y: {{expression: "-{sag!r}[1/m]*y^2"}}
      - {{type: traction, boundaries: right, traction_x: {{expression: "{slope!r}[Pa/m]*y"}}}}
{joint}studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{region_aggregates: [von_mises_stress]}}
probes:
{probes}
"""


def _beam(name: str, field: str, size: float, joint: bool) -> str:
    cut = 0.4 if joint else LENGTH  # m, where the joint is
    shape = "      {}: {{primitive: rectangle, origin: [{} m, {} m], size: [{!r} m, {} m]}}"
    shapes = [shape.format("a", 0, -HALF, cut, 2 * HALF)]
    if joint:
        shapes.append(shape.format("b", cut, -HALF, LENGTH - cut, 2 * HALF))
    return BEAM.format(
        name=name,
        regions="one, two" if joint else "one",
        interfaces="  interfaces: {cut: {between: [one, two]}}\n" if joint else "",
        shapes="\n".join(shapes),
        pieces="one: a, two: b" if joint else "one: a",
        last="b" if joint else "a",
        size=size,
        e=E,
        nu=NU,
        field=field,
        sag=NU * S / (HALF * E) / 2,
        slope=S / HALF,
        joint=(
            "      - {type: elastic_interface, boundaries: cut, "
            "normal_stiffness: 1e13 N/m^3, tangential_stiffness: 1e13 N/m^3}\n"
            if joint
            else ""
        ),
        probes="\n".join(
            f"  {side}{k}: {{point: [{x} m, {y!r} m]}}"
            for side, x in (("a", 0.2033), ("b", 0.7031))
            for k, y in enumerate(HEIGHTS)
        ),
    )


def _solve(write: Callable[[str, str], Path], folder: Path, name: str, text: str) -> Any:
    report = run(write(name, text), folder / name)
    assert report.ok, [str(p) for p in report.problems]
    return report.manifest


def _aggregates(manifest: dict[str, Any]) -> dict[tuple[str, str | None], float]:
    return {
        (q["name"].removeprefix("von_mises_stress_"), q["region"]): q["value"]
        for q in manifest["region_quantities"]
        if q["name"].startswith("von_mises_stress_")
    }


@pytest.mark.parametrize("joint", [False, True], ids=["whole", "jointed"])
@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("cells", [2, 4])
def test_pure_bending_is_exact_everywhere(
    cells: int,
    field: str,
    joint: bool,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    name = f"bent_{field}_{cells}_{'jointed' if joint else 'whole'}"
    text = _beam(name, field, 2 * HALF / cells, joint)
    manifest = _solve(write_model, shared_dir, name, text)
    found = _aggregates(manifest)
    rows = probe_rows(shared_dir / name / "main_solid_von_mises_stress_probes.csv")
    values = {row["probe"]: float(row["von_mises_stress [Pa]"]) for row in rows}
    worst = max(
        abs(values[f"{side}{k}"] - S * abs(y) / HALF)
        for side in "ab"
        for k, y in enumerate(HEIGHTS)
    )
    means = {region: found[("mean", region)] / (S / 2) - 1 for _, region in found}
    print(f"{name}: {found}, probes within {worst / S:.1e} of the peak, means {means}")
    [stress] = [f for f in manifest["fields"] if f["name"] == "von_mises_stress"]
    assert stress["min"] >= 0
    assert stress["max"] == pytest.approx(S, rel=1e-8)
    assert worst < 1e-8 * S
    regions = ("one", "two", None) if joint else ("one", None)
    for region in regions:
        assert 0 <= found[("min", region)]
        assert found[("max", region)] == pytest.approx(S, rel=1e-8)
        # The kink lies inside some cells, where the quadrature is not exact.
        assert found[("mean", region)] == pytest.approx(S / 2, rel=2e-3)


# ---------------------------------------------------------------------- flexure of a rubber block

MU = 1e6  # Pa, shear modulus
THICK, SPAN = 0.1, 0.1  # m, across the bending and half the length along it
CURVATURE = 4.0  # 1/m: the angle turned per metre of length

BLOCK = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [block]
  boundaries: [bottom, top]
  source:
    primitive: rectangle
    origin: [{x0} m, 0 m]
    size: [{thick} m, {span} m]
    sides: {{bottom: ymin, top: ymax}}
mesh: {{max_size: {size} m}}
materials:
  rubber: {{regions: block, properties: {{youngs_modulus: {young} Pa, poissons_ratio: 0.5}}}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
    options:
      material_model: incompressible_neo_hookean
      formulation: mixed
      stress_field: {field}
    boundary_conditions:
      - type: prescribed_displacement
        boundaries: bottom
        displacement_x: {{expression: "({radius} - {middle!r}[m] - x)*t/1[s]"}}
        displacement_y: 0 m
      - type: prescribed_displacement
        boundaries: top
        displacement_x: {{expression: "(({radius})*{cos!r} - {middle!r}[m] - x)*t/1[s]"}}
        displacement_y: {{expression: "(({radius})*{sin!r} - y)*t/1[s]"}}
studies:  # bent little by little, for Newton's method
  main: {{steps: [{{type: transient, span: {{end: 1 s, step: 0.1 s}}}}]}}
output: {{region_aggregates: [von_mises_stress]}}
probes:
{probes}
"""


def _flexure() -> tuple[float, Callable[[float], float], Callable[[float], float]]:
    """Square of the radius at x = 0, radius at x (m) and von Mises stress at x (Pa).

    ``r^2 = 2 x / k + b`` keeps the volume; both curved sides are free, so the stretches there
    multiply to one, which gives ``b``. The hoop stretch is ``k r`` and the radial ``1 / (k r)``.
    """
    k = CURVATURE
    b = math.sqrt(1 / k**4 + (THICK / k) ** 2)

    def radius(x: float) -> float:
        return math.sqrt(2 * x / k + b)

    def von_mises(x: float) -> float:
        hoop = (k * radius(x)) ** 2
        radial = 1 / hoop
        squares = (hoop - radial) ** 2 + (radial - 1) ** 2 + (1 - hoop) ** 2
        return MU * math.sqrt(squares / 2)

    return b, radius, von_mises


@pytest.mark.parametrize("field", FIELDS)
def test_flexure_of_a_rubber_block(
    field: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    b, radius, exact = _flexure()
    neutral = (1 / CURVATURE**2 - b) * CURVATURE / 2  # m, where the hoop stretch is one
    places = [-0.05, -0.03, neutral - 0.002, neutral, neutral + 0.002, 0.021, 0.05]
    errors = {}
    for size in (0.025, 0.0125):
        name = f"flexure_{field}_{round(THICK / size)}"
        text = BLOCK.format(
            name=name,
            x0=-THICK / 2,
            thick=THICK,
            span=SPAN,
            size=size,
            young=3 * MU,
            field=field,
            radius=f"sqrt({2 / CURVATURE!r}[m]*x + {b!r}[m^2])",
            middle=radius(0.0),
            cos=math.cos(CURVATURE * SPAN),
            sin=math.sin(CURVATURE * SPAN),
            probes="\n".join(
                f"  p{k}: {{point: [{x!r} m, 0.0503 m]}}" for k, x in enumerate(places)
            ),
        )
        manifest = _solve(write_model, shared_dir, name, text)
        rows = probe_rows(shared_dir / name / "main_solid_von_mises_stress_probes.csv")
        peak = max(exact(-THICK / 2), exact(THICK / 2))
        off = [
            abs(float(row["von_mises_stress [Pa]"]) - exact(x)) / peak
            for row, x in zip(rows, places, strict=True)
        ]
        [stress] = [f for f in manifest["fields"] if f["name"] == "von_mises_stress"]
        mean = sum(exact(-THICK / 2 + (i + 0.5) * THICK / 4000) for i in range(4000)) / 4000
        errors[size] = (
            max(off),
            abs(stress["max"] / peak - 1),
            abs(_aggregates(manifest)[("mean", "block")] / mean - 1),
        )
        print(f"{name}: probes {off}, range {stress['min'] / peak} {stress['max'] / peak}")
        assert stress["min"] >= 0
    print(f"flexure {field}: worst probe, peak, mean {errors}")
    coarse, fine = errors.values()
    assert all(b < a for a, b in zip(coarse, fine, strict=True))
    assert fine[0] < 5e-3
    assert fine[1] < 1e-2
    assert fine[2] < 2e-3

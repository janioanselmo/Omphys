"""The pressure level of an incompressible solid held on its whole boundary (ADR 0037).

With ``formulation: mixed``, nu = 0.5 and the normal displacement prescribed on every
side, a uniform pressure does no work: the equations leave it undetermined. The run gives
the pressure with zero mean over each such body and says so. Shear modulus 1 Pa throughout.

- Manufactured solution on the fixed unit square (stream function ``A sin^2 sin^2``,
  pressure ``y cos(pi x)``): the pressure and the reactions converge, on unrelated meshes.
- A uniform body force on rollers, exact on any mesh: ``u = 0`` and ``p = f x`` less its
  mean (over the solid of revolution on axisymmetric models), linear and neo-Hookean, 2D,
  3D and on a curved mesh; separate bodies, each with its own mean.
- With a free side or a compressible region the level is determined: no note, exact values.
- Prescribed displacements that keep the volume, or do not (refused, with the excess), also
  in finite strain and at the instant of a transient step where it happens.
- Natural frequencies of separate bodies, only some of them held on every side.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
{interfaces}
  source: {source}
mesh: {{max_size: {h} m{mesh}}}
materials:
{materials}
physics:
  solid:
    type: solid_mechanics
    options: {{formulation: mixed, material_model: {model}{options}}}
    discretization: {{degree: 2}}
    boundary_conditions:
{conditions}
    sources: [{sources}]
probes: {{{probes}}}
output: {{formats: []{output}}}
studies:
  main: {{steps: [{steps}]}}
"""

NOTE = "known up to a constant"
RUBBER = "incompressible_neo_hookean"
SQUARE = (
    "{primitive: rectangle, size: [1 m, 1 m], "
    "sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}}"
)
SIDES = "left, right, bottom, top"


def roller(sides: str, axis: str) -> str:
    return f"{{type: prescribed_displacement, boundaries: [{sides}], displacement_{axis}: 0 m}}"


def moved(x: str, y: str) -> str:
    """The displacement ``(x, y)``, expressions in m, prescribed on the whole square."""
    return (
        f"{{type: prescribed_displacement, boundaries: [{SIDES}], "
        f'displacement_x: {{expression: "({x})*1[m]"}}, '
        f'displacement_y: {{expression: "({y})*1[m]"}}}}'
    )


def push(axis: str = "x", value: str = "1 N/m^3") -> str:
    return f"{{type: body_force, regions: {{regions}}, force_density_{axis}: {value}}}"


ROLLERS = [roller("left, right", "x"), roller("bottom, top", "y")]


def _run(write_model: Write, out: Path, name: str, **given: Any) -> Any:
    """Run a model; ``nu`` is one value or one per region."""
    regions = given.get("regions", ["body"])
    nu = given.get("nu", 0.5)
    ratios = nu if isinstance(nu, dict) else dict.fromkeys(regions, nu)
    materials = "\n".join(
        f"  m_{r}: {{regions: {r}, properties: {{youngs_modulus: {2 * (1 + v)!r} Pa, "
        f"poissons_ratio: {v}, density: 1 kg/m^3}}}}"
        for r, v in ratios.items()
    )
    values = {
        "space": "2d",
        "boundaries": SIDES,
        "interfaces": "",
        "source": SQUARE,
        "h": 0.25,
        "mesh": "",
        "model": "linear_elastic",
        "options": "",
        "probes": "",
        "output": "",
        "steps": "{type: stationary}",
        **given,
        "name": name,
        "regions": ", ".join(regions),
        "materials": materials,
        "conditions": "\n".join(f"      - {c}" for c in given["conditions"]),
        "sources": ", ".join(given.get("sources", [])).replace(
            "{regions}", "[" + ", ".join(regions) + "]"
        ),
    }
    values.pop("nu", None)
    return run(write_model(name, MODEL.format(**values)), out / name)


def _solved(*args: Any, **given: Any) -> Any:
    report = _run(*args, **given)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return report.result


def _notes(result: Any) -> list[str]:
    return [n for n in result.info.get("notes", ()) if NOTE in n]


def _at(result: Any, probe: str, name: str = "pressure") -> float:
    [found] = [p for p in result.probes if str(p.probe) == probe and p.field == name]
    assert found.minimum == found.maximum
    return float(found.minimum)


def _reaction(result: Any, boundary: str, axis: str = "x") -> float:
    [found] = [
        q.value
        for q in result.boundary_quantities
        if q.name == f"reaction_force_{axis}" and q.boundary == boundary
    ]
    return float(found)


def _points(points: dict[str, tuple[float, ...]]) -> str:
    return ", ".join(
        f"{name}: {{point: [{', '.join(f'{c} m' for c in at)}]}}" for name, at in points.items()
    )


GRID = {f"p{i}{j}": (0.1 + 0.2 * i, 0.1 + 0.2 * j) for i in range(5) for j in range(5)}


def test_manufactured_pressure_converges_whatever_the_mesh(
    write_model: Write, shared_dir: Path
) -> None:
    x, y, amplitude = "(x/1[m])", "(y/1[m])", 0.1
    c = 2 * amplitude * math.pi**3
    fx = f"-{c}*sin(2*pi*{y})*(2*cos(2*pi*{x})-1) - pi*sin(pi*{x})*{y}"
    fy = f"{c}*sin(2*pi*{x})*(2*cos(2*pi*{y})-1) + cos(pi*{x})"
    force = (
        "{type: body_force, regions: body, "
        f'force_density_x: {{expression: "({fx})*1[N/m^3]"}}, '
        f'force_density_y: {{expression: "({fy})*1[N/m^3]"}}}}'
    )
    errors, reactions = [], []
    for h in (0.2, 0.1, 0.05):
        result = _solved(
            write_model,
            shared_dir,
            f"mms_{h}".replace(".", ""),
            h=h,
            conditions=[f"{{type: fixed, boundaries: [{SIDES}]}}"],
            sources=[force],
            probes=_points(GRID),
        )
        [note] = _notes(result)
        assert "zero mean" in note
        off = [_at(result, k) - b * math.cos(math.pi * a) for k, (a, b) in GRID.items()]
        errors.append(math.sqrt(sum(e**2 for e in off) / len(off)))
        reactions.append((_reaction(result, "left"), _reaction(result, "right")))
    rates = [math.log2(a / b) for a, b in itertools.pairwise(errors)]
    print(f"manufactured pressure: rms errors {errors} Pa, rates {rates}; {reactions} N/m")
    assert errors[-1] < 5e-3
    assert math.log2(errors[0] / errors[-1]) / 2 > 1.8
    assert reactions[-1] == pytest.approx((0.5, 0.5), abs=5e-3)  # the traction p on x = 0, 1


@pytest.mark.parametrize("model", ["linear_elastic", RUBBER])
def test_level_is_that_of_the_zero_mean_only_where_nothing_else_fixes_it(
    write_model: Write, shared_dir: Path, model: str
) -> None:
    probes = _points({"a": (0.1, 0.4), "b": (0.9, 0.7)})
    for h in (0.5, 0.3, 0.13):
        name = f"rollers_{model}_{h}".replace(".", "")
        given = {"h": h, "model": model, "sources": [push()], "probes": probes}
        held = _solved(write_model, shared_dir, name, conditions=ROLLERS, **given)
        assert len(_notes(held)) == 1
        assert (_at(held, "a"), _at(held, "b")) == pytest.approx((-0.4, 0.4), abs=1e-9)
        assert _reaction(held, "left") == pytest.approx(-0.5, abs=1e-9)
        assert _reaction(held, "right") == pytest.approx(-0.5, abs=1e-9)
        free = [roller("left", "x"), ROLLERS[1]]  # nothing on the right side: p = 0 there
        open_ = _solved(write_model, shared_dir, name + "_open", conditions=free, **given)
        assert not _notes(open_)
        assert (_at(open_, "a"), _at(open_, "b")) == pytest.approx((-0.9, -0.1), abs=1e-9)
        assert _reaction(open_, "left") == pytest.approx(-1.0, abs=1e-9)


def test_almost_incompressible_body_keeps_its_own_level(
    write_model: Write, shared_dir: Path
) -> None:
    result = _solved(
        write_model,
        shared_dir,
        "almost",
        nu=0.4999,
        conditions=ROLLERS,
        sources=[push()],
        probes=_points({"a": (0.1, 0.4)}),
    )
    assert not _notes(result)  # the volume of the held body is kept, so its mean is zero too
    assert _at(result, "a") == pytest.approx(-0.4, abs=2e-2)


def _boxes(widths: list[float], gap: float) -> tuple[list[str], str, str]:
    """Rectangles ``b0, b1, ...`` of height 1 m in a row, ``gap`` apart, with their sides."""
    names = [f"b{i}" for i in range(len(widths))]
    shapes, sides, start = [], [], 0.0
    for name, width in zip(names, widths, strict=True):
        shapes.append(
            f"s{name}: {{primitive: rectangle, size: [{width} m, 1 m], origin: [{start} m, 0 m]}}"
        )
        sides += [
            f"{name}_{side}: [s{name}.{at}]"
            for side, at in (("x0", "xmin"), ("x1", "xmax"), ("y0", "ymin"), ("y1", "ymax"))
            if gap > 0 or side[0] == "y" or (name, side) in ((names[0], "x0"), (names[-1], "x1"))
        ]
        start += width + gap
    source = (
        f"{{shapes: {{{', '.join(shapes)}}}, "
        f"regions: {{{', '.join(f'{n}: s{n}' for n in names)}}}, "
        f"boundaries: {{{', '.join(sides)}}}}}"
    )
    return names, ", ".join(s.split(":")[0] for s in sides), source


def test_each_separate_body_has_its_own_mean(write_model: Write, shared_dir: Path) -> None:
    names, boundaries, source = _boxes([1.0, 0.6, 0.8], 0.2)  # from x = 0, 1.2 and 2 m
    given = {
        "regions": names,
        "boundaries": boundaries,
        "source": source,
        "h": 0.2,
        "sources": [push()],
        "probes": _points({"a": (0.1, 0.5), "b": (1.3, 0.5), "c": (2.1, 0.5)}),
    }
    across = roller(", ".join(f"{n}_y0, {n}_y1" for n in names), "y")
    along = roller("b0_x0, b0_x1, b1_x0, b1_x1, b2_x0", "x")  # b2 is free on its right
    result = _solved(write_model, shared_dir, "bodies", conditions=[across, along], **given)
    [note] = _notes(result)
    assert "b0" in note and "b1" in note and "b2" not in note
    found = [_at(result, k) for k in "abc"]
    assert found == pytest.approx([0.1 - 0.5, 1.3 - 1.5, 2.1 - 2.8], abs=1e-9)


def test_a_compressible_region_fixes_the_level(write_model: Write, shared_dir: Path) -> None:
    names, boundaries, source = _boxes([0.5, 0.5], 0.0)
    result = _solved(
        write_model,
        shared_dir,
        "part",
        regions=names,
        boundaries=boundaries,
        interfaces="  interfaces: {joint: {between: [b0, b1]}}",
        source=source,
        nu={"b0": 0.5, "b1": 0.3},
        h=0.05,
        conditions=[roller("b0_x0, b1_x1", "x"), roller("b0_y0, b0_y1, b1_y0, b1_y1", "y")],
        sources=[push()],
    )
    assert not _notes(result)
    ends = _reaction(result, "b0_x0"), _reaction(result, "b1_x1")
    print(f"incompressible half: end reactions {ends}, exact (-0.75, -0.25) N/m")
    assert sum(ends) == pytest.approx(-1.0, abs=1e-9)
    assert ends[0] == pytest.approx(-0.75, rel=2e-2)  # the left half does not move


@pytest.mark.parametrize(
    ("case", "given", "probe", "exact"),
    [
        (
            "cube",
            {
                "space": "3d",
                "boundaries": SIDES + ", back, front",
                "source": "{primitive: box, size: [1 m, 1 m, 1 m], sides: {left: xmin, "
                "right: xmax, bottom: ymin, top: ymax, back: zmin, front: zmax}}",
                "h": 0.5,
                "conditions": [*ROLLERS, roller("back, front", "z")],
                "sources": [push("z")],
            },
            (0.3, 0.4, 0.2),
            -0.3,
        ),
        (
            "cylinder",
            {
                "space": "2d_axisymmetric",
                "conditions": [roller("left, right", "r"), roller("bottom, top", "z")],
                "sources": [push("r")],
            },
            (0.2, 0.4),
            0.2 - 2 / 3,  # the mean of r over the cylinder of radius 1 m
        ),
        (
            "curved",
            {
                "boundaries": "rim",
                "source": "{primitive: disk, radius: 1 m, sides: {rim: outer}}",
                "mesh": ", geometric_order: 2",
                "h": 0.5,
                "conditions": ["{type: fixed, boundaries: rim}"],
                "sources": [push()],
            },
            (0.3, 0.2),
            0.3,
        ),
    ],
    ids=["cube", "cylinder", "curved"],
)
@pytest.mark.parametrize("model", ["linear_elastic", RUBBER])
def test_level_in_other_spaces(
    write_model: Write,
    shared_dir: Path,
    case: str,
    given: dict[str, Any],
    probe: tuple[float, ...],
    exact: float,
    model: str,
) -> None:
    result = _solved(
        write_model,
        shared_dir,
        f"{case}_{model}",
        model=model,
        probes=_points({"a": probe}),
        **given,
    )
    print(f"{case}, {model}: {_at(result, 'a')}, exact {exact}")
    assert len(_notes(result)) == 1
    # a curved cell holds a field linear in x only to the order of its geometry
    assert _at(result, "a") == pytest.approx(exact, abs=2e-3 if case == "curved" else 1e-8)


X, Y = "x/1[m]", "y/1[m]"


@pytest.mark.parametrize(
    ("model", "x", "y"),
    [
        ("linear_elastic", f"0.2*{X}", f"-0.2*{Y}"),
        ("linear_elastic", f"0.1*sin(2*{X})*cos(3*{Y})", f"-0.2/3*cos(2*{X})*sin(3*{Y})"),
        (RUBBER, f"0.05*{X}", f"(1/1.05-1)*{Y}"),
    ],
    ids=["stretch", "varying", "rubber"],
)
def test_prescribed_displacement_that_keeps_the_volume(
    write_model: Write, shared_dir: Path, model: str, x: str, y: str
) -> None:
    result = _solved(
        write_model,
        shared_dir,
        "keeps",
        model=model,
        conditions=[moved(x, y)],
        probes=_points({"a": (0.3, 0.6)}),
    )
    assert len(_notes(result)) == 1
    if "sin" not in x:  # a uniform strain: the pressure is uniform, so zero
        assert _at(result, "a") == pytest.approx(0.0, abs=1e-8)
        field = next(f for f in result.fields if f.name == "displacement")
        stretch = 0.2 if model == "linear_elastic" else 0.05
        assert field.maximum == pytest.approx(stretch)


@pytest.mark.parametrize(
    ("model", "excess"), [("linear_elastic", None), (RUBBER, "-0.04")], ids=["linear", "rubber"]
)
def test_prescribed_displacement_that_changes_the_volume_is_refused(
    write_model: Write, shared_dir: Path, model: str, excess: str | None
) -> None:
    # (0.2 x, -0.2 y) keeps the volume for small strains; 1.2 * 0.8 = 0.96 in finite strain
    y = f"0.1*{Y}" if excess is None else f"-0.2*{Y}"
    report = _run(
        write_model, shared_dir, "changes", model=model, conditions=[moved(f"0.2*{X}", y)]
    )
    assert not report.ok
    text = " ".join(str(p) for p in report.problems)
    assert "change the volume" in text
    assert f"{excess or '0.3'} m^2" in text


@pytest.mark.parametrize("model", ["linear_elastic", RUBBER])
def test_level_at_every_instant_of_a_transient_step(
    write_model: Write, shared_dir: Path, model: str
) -> None:
    """The sides move, normal to themselves, under a force ``f = 1 + t``: a uniform stretch.

    The end reactions are ``S - f / 2`` and ``-S - f / 2``, ``S`` the nominal stress of the
    stretch without pressure: the halves of the force are equal because the mean is zero.
    """
    linear = model == "linear_elastic"
    t = "(t/1[s])"
    ends = {
        "right": ("x", f"0.1*{t}"),
        "top": ("y", f"-0.1*{t}" if linear else f"1/(1+0.1*{t})-1"),
    }
    moving = [
        f"{{type: prescribed_displacement, boundaries: {side}, "
        f'displacement_{axis}: {{expression: "({value})*1[m]"}}}}'
        for side, (axis, value) in ends.items()
    ]
    result = _solved(
        write_model,
        shared_dir,
        f"history_{model}",
        model=model,
        conditions=[roller("left", "x"), roller("bottom", "y"), *moving],
        sources=[push(value=f'{{expression: "(1+{t})*1[N/m^3]"}}')],
        probes=_points({"a": (0.1, 0.4)}),
        output=", boundary_series: true",
        steps="{type: transient, span: {start: 0 s, end: 1 s, step: 0.25 s}}",
    )
    assert len(_notes(result)) == 1
    left, right = (
        next(
            s
            for s in result.boundary_series
            if s.name == "reaction_force_x" and s.boundary == side
        )
        for side in ("left", "right")
    )
    assert len(left.times) == 5
    for at, a, b in zip(right.times, left.values, right.values, strict=True):
        stretch, force = 1 + 0.1 * at, 1 + at
        first = stretch**2 + stretch**-2 + 1
        nominal = 0.2 * at if linear else stretch - first / (3 * stretch)
        assert (a, b) == pytest.approx((-nominal - force / 2, nominal - force / 2), abs=1e-7)
    # p / stretch balances the force per unit of reference volume
    assert _at(result, "a") == pytest.approx(-0.4 * 2 * (1 if linear else 1.1), abs=1e-7)


def test_volume_changed_later_in_a_transient_step_is_refused(
    write_model: Write, shared_dir: Path
) -> None:
    report = _run(
        write_model,
        shared_dir,
        "later",
        conditions=[moved(f"0.1*(t/1[s])*{X}", "0")],
        steps="{type: transient, span: {start: 0 s, end: 1 s, step: 0.5 s}}",
    )
    assert not report.ok
    text = " ".join(str(p) for p in report.problems)
    assert "change the volume" in text and "0.05 m^2" in text and "t = 0.5 s" in text


def test_modes_of_separate_bodies_are_those_of_each(write_model: Write, shared_dir: Path) -> None:
    widths = [1.0, 0.6, 0.8]
    modes = "{type: eigenfrequency, modes: %d}"

    def conditions(name: str, held: bool) -> list[str]:
        ends = f"{name}_x0, {name}_x1" if held else f"{name}_x0"
        return [roller(ends, "x"), roller(f"{name}_y0, {name}_y1", "y")]

    held = [True, True, False]
    alone: list[float] = []
    for width, whole in zip(widths, held, strict=True):
        names, boundaries, source = _boxes([width], 0.2)
        result = _solved(
            write_model,
            shared_dir,
            f"alone_{width}".replace(".", ""),
            regions=names,
            boundaries=boundaries,
            source=source,
            h=0.1,
            conditions=conditions("b0", whole),
            steps=modes % 6,
        )
        alone += [m.eigenvalue for m in result.modes]
    names, boundaries, source = _boxes(widths, 0.2)
    together = _solved(
        write_model,
        shared_dir,
        "together",
        regions=names,
        boundaries=boundaries,
        source=source,
        h=0.1,
        conditions=[c for n, w in zip(names, held, strict=True) for c in conditions(n, w)],
        steps=modes % 6,
    )
    found = [m.eigenvalue for m in together.modes]
    print(f"modes together {found}, alone {sorted(alone)[:6]}")
    assert found == pytest.approx(sorted(alone)[:6], rel=2e-3)
    assert all(m.residual < 1e-6 for m in together.modes)

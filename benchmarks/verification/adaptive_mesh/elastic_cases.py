"""Linear elasticity with exact solutions for the adaptive mesh (ADR 0062).

- ``corner``: the L-shaped body with its re-entrant sides free of load. The displacement is
  ``r^0.544 f(phi)``, so uniform meshes give a rate of 0.27 (the singular function is in
  J. Alberty, C. Carstensen, S. A. Funken, R. Klose, "Matlab implementation of the finite
  element method in elasticity", *Computing* 69 (2002) 239-263). ``corner-3d`` is the same
  extruded, between two rollers.
- ``filled``: the same, with the notch of the L a region without the physics.
- ``smooth``: products of sines and cosines, with rollers on two sides, shear tractions on the
  others and a body force; ``smooth-3d`` is the same extruded.
- ``column``: two materials between rollers, with a body force; the stress is linear.
- ``tube``: a thick tube (Lamé), axisymmetric, with pressure on its two walls; ``ring`` is the same
  in plane strain, between circles.

Used by ``run_study.py`` and by the integration tests of the solid module.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from adaptive_cases import CORNER_ANGLE, L_SHAPE, PART_REGIONS, PARTS, Rounds, measure, to_ufl
from curved_cases import SOURCES as CURVED

TYPES = ("solid_mechanics", "solid_mechanics_plane_stress")
"""The physics these cases are for."""

EXPONENT = 0.5444837367824622
"""Root of ``a sin(2 w) + sin(2 w a) = 0`` with ``w = 3 pi/4``, half the angle of the body."""

SQUARE = """\
  space: 2d
  regions: [body]
  boundaries: [left, right, low, high]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, low: ymin, high: ymax}
"""
CUBE = """\
  space: 3d
  regions: [body]
  boundaries: [left, right, low, high, ends]
  source:
    primitive: box
    size: [1 m, 1 m, 1 m]
    sides: {left: xmin, right: xmax, low: ymin, high: ymax, ends: [zmin, zmax]}
"""
TUBE = SQUARE.replace("2d", "2d_axisymmetric").replace(
    "    sides", "    origin: [1 m, 0 m]\n    sides"
)
RING = f"""\
  space: 2d
  regions: [body]
  boundaries: [hot, cold]
  source: {CURVED["ring"][2]}
"""
COLUMN = """\
  space: 2d
  regions: [first, second]
  boundaries: [walls, low]
  source:
    shapes:
      a: {primitive: rectangle, size: [1 m, 1 m], origin: [0 m, 0 m]}
      b: {primitive: rectangle, size: [1 m, 1 m], origin: [0 m, 1 m]}
    regions: {first: a, second: b}
    boundaries: {walls: [a.xmin, a.xmax, b.xmin, b.xmax], low: a.ymin}
"""
CORNER, CORNER_SOLID = (
    text.replace(", notch.xmin, notch.ymax", "")
    .replace("[plate]", "[body]")
    .replace("{plate:", "{body:")
    for text in (
        L_SHAPE.format(space="2d", kind="rectangle", height="", base="", ends=""),
        L_SHAPE.format(space="3d", kind="box", height=", 1 m", base=", 0 m", ends="")
        .replace("[outer]", "[outer, ends]")
        .rstrip()
        + "\n      ends: [square.zmin, square.zmax]\n",
    )
)


@dataclass
class Case:
    """A model: its geometry, exact displacement (by component, in m) and data."""

    geometry: str
    exact: tuple[str, ...]
    conditions: list[str]
    sources: list[str] = field(default_factory=list)


def lame(young: float, poisson: float, *, plane_stress: bool = False) -> tuple[float, float]:
    """Lamé parameters (Pa) of the plane or 3D law."""
    mu = young / (2 * (1 + poisson))
    lam = young * poisson / ((1 + poisson) * (1 - 2 * poisson))
    return (2 * lam * mu / (lam + 2 * mu) if plane_stress else lam), mu


def _expressions(**values: str) -> str:
    return "{" + ", ".join(f'{key}: {{expression: "{v}"}}' for key, v in values.items()) + "}"


def _condition(kind: str, boundaries: str, **values: str) -> str:
    data = _expressions(**values)[1:-1]
    return f"{{type: {kind}, boundaries: [{boundaries}]{', ' if data else ''}{data}}}"


def _corner(lam: float, mu: float, geometry: str, *, solid: bool = False) -> Case:
    a, half = EXPONENT, 3 * math.pi / 4
    first = -math.cos((a + 1) * half) / math.cos((a - 1) * half)
    second = 2 * (lam + 2 * mu) / (lam + mu)
    phi = f"({CORNER_ANGLE} - {half!r})"
    size = f"(sqrt(x^2 + y^2)/1[m])^{a}"
    radial = f"(-{a + 1}*cos({a + 1}*{phi}) + ({(second - a - 1) * first!r})*cos(({a - 1})*{phi}))"
    along = f"({a + 1}*sin({a + 1}*{phi}) + ({(second + a - 1) * first!r})*sin(({a - 1})*{phi}))"
    cos, sin = f"cos({CORNER_ANGLE})", f"sin({CORNER_ANGLE})"
    # with mu u of order one: a displacement of the size of the strain times 1 m
    exact = (
        f"{size}/{2 * mu!r}*({radial}*{cos} - {along}*{sin})",
        f"{size}/{2 * mu!r}*({radial}*{sin} + {along}*{cos})",
    )
    given = {f"displacement_{c}": f"1[m]*{e}" for c, e in zip("xy", exact, strict=True)}
    conditions = [_condition("prescribed_displacement", "outer", **given)]
    if solid:
        conditions.append(_condition("prescribed_displacement", "ends", displacement_z="0[m]"))
        return Case(geometry, (*exact, "0*x/1[m]"), conditions)
    return Case(geometry, exact, conditions)


def _smooth(lam: float, mu: float, other: float, *, solid: bool = False) -> Case:
    """``(sin(ax) cos(ay), other cos(ax) sin(ay))`` with ``a = pi/2``."""
    a = math.pi / 2
    sx, cx, sy, cy = (f"{f}({a!r}*{c}/1[m])" for c in "xy" for f in ("sin", "cos"))
    total = 1 + other
    shear = f"1[Pa]*({-mu * total * a!r})"
    exact = [f"{sx}*{cy}", f"({other})*{cx}*{sy}"]
    conditions = [
        _condition("prescribed_displacement", "left", displacement_x="0[m]"),
        _condition("prescribed_displacement", "low", displacement_y="0[m]"),
        _condition("traction", "right", traction_y=f"{shear}*{sy}"),
        _condition("traction", "high", traction_x=f"{shear}*{sx}"),
    ]
    if solid:
        exact.append("0*x/1[m]")
        conditions.append(_condition("prescribed_displacement", "ends", displacement_z="0[m]"))
    force = {
        f"force_density_{axis}": (
            f"1[N/m^3]*({(lam * total + 2 * mu * own + mu * total) * a * a!r})*{shape}"
        )
        for axis, own, shape in (("x", 1.0, f"{sx}*{cy}"), ("y", other, f"{cx}*{sy}"))
    }
    source = "{type: body_force, " + _expressions(**force)[1:]
    return Case(CUBE if solid else SQUARE, tuple(exact), conditions, [source])


def _column(lam: float, mu: float) -> Case:
    """Two layers, the second ten times stiffer, under a body force of 1 N/m^3."""
    modulus = lam + 2 * mu
    y = "(y/1[m])"
    low = f"(2*{y} - {y}^2/2)/{modulus!r}"
    high = f"(1.5/{modulus!r} + (2*{y} - {y}^2/2 - 1.5)/{10 * modulus!r})"
    return Case(
        COLUMN,
        ("0*x/1[m]", f"if(y < 1[m], {low}, {high})"),
        [
            _condition("prescribed_displacement", "walls", displacement_x="0[m]"),
            _condition("fixed", "low"),
        ],
        ["{type: body_force, force_density_y: 1 N/m^3}"],
    )


def _tube(lam: float, mu: float) -> Case:
    """``u_r = r/5 + 1/r``, between two plates."""

    def pressure(r: float) -> str:
        return f"1[Pa]*({-(2 * (lam + mu) * 0.2 - 2 * mu / r**2)!r})"

    return Case(
        TUBE,
        ("(0.2*r/1[m] + 1[m]/r)", "0*r/1[m]"),
        [
            _condition("prescribed_displacement", "low, high", displacement_z="0[m]"),
            _condition("pressure", "left", pressure=pressure(1.0)),
            _condition("pressure", "right", pressure=pressure(2.0)),
        ],
    )


def _ring(lam: float, mu: float) -> Case:
    """``u_r = r/5 + 1/r`` between circles: displaced at 0.2 m, under a pressure at 1 m."""
    exact = tuple(f"{c}/1[m]*(0.2 + 1[m^2]/(x^2 + y^2))" for c in "xy")
    given = {f"displacement_{c}": f"1[m]*{e}" for c, e in zip("xy", exact, strict=True)}
    pressure = f"1[Pa]*({-(2 * (lam + mu) * 0.2 - 2 * mu)!r})"
    return Case(
        RING,
        exact,
        [
            _condition("prescribed_displacement", "hot", **given),
            _condition("pressure", "cold", pressure=pressure),
        ],
    )


def case_of(name: str, lam: float, mu: float) -> Case:
    """Build a case of the module's list for the Lamé parameters of its law."""
    build: dict[str, Callable[[], Case]] = {
        "corner": lambda: _corner(lam, mu, CORNER),
        "corner-3d": lambda: _corner(lam, mu, CORNER_SOLID, solid=True),
        "filled": lambda: _corner(lam, mu, PARTS["cut"]),
        "smooth": lambda: _smooth(lam, mu, 0.5),
        "smooth-3d": lambda: _smooth(lam, mu, 0.5, solid=True),
        "column": lambda: _column(lam, mu),
        "tube": lambda: _tube(lam, mu),
        "ring": lambda: _ring(lam, mu),
    }
    return build[name]()


def solve_elastic(
    write: Callable[[str, str], Path],
    output: Path,
    case: str,
    degree: int = 1,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
    *,
    poisson: float = 0.3,
    plane_stress: bool = False,
) -> tuple[Rounds, dict[str, Any]]:
    """Run an elastic case (E = 1 Pa) and measure its true error at each round.

    Parameters
    ----------
    write, output, degree, size, settings
        As in :func:`adaptive_cases.solve`.
    case, poisson, plane_stress
        As in :func:`elastic_model`.
    """
    model = elastic_model(case, degree, size, settings, poisson=poisson, plane_stress=plane_stress)
    return measure(write, output, *model)


def elastic_model(
    case: str,
    degree: int,
    size: float,
    settings: str,
    *,
    poisson: float = 0.3,
    plane_stress: bool = False,
) -> tuple[str, str, Callable[..., Any]]:
    """Return the name, the model file and twice the energy of the error of a case.

    Parameters
    ----------
    case : str
        A case of the module's list.
    degree, size, settings
        As in :func:`adaptive_cases.solve`.
    poisson : float
        Poisson's ratio.
    plane_stress : bool
        Plane stress in place of plane strain.
    """
    lam, mu = lame(1.0, poisson, plane_stress=plane_stress)
    of = case_of(case, lam, mu)
    materials = {"body": 1.0}
    if case == "column":
        materials = {"first": 1.0, "second": 10.0}
    elif case == "filled":
        materials = {PART_REGIONS: 1.0}
    name = f"elastic_{case}_{degree}"
    lines = [
        "schema_version: 1",
        f"name: {name}".replace("-", "_"),
        "geometry:",
        of.geometry.rstrip(),
        f"mesh: {{max_size: {size} m, adaptive: {{{settings}}}}}",
        "materials:",
        *(
            f"  m{n}: {{regions: [{region}], properties: "
            f"{{youngs_modulus: {young} Pa, poissons_ratio: {poisson}}}}}"
            for n, (region, young) in enumerate(materials.items())
        ),
        "physics:",
        "  solid:",
        f"    type: {TYPES[plane_stress]}",
        f"    regions: [{', '.join(materials)}]",
        f"    discretization: {{degree: {degree}}}",
        "    boundary_conditions:",
        *(f"      - {c}" for c in of.conditions),
        *(["    sources:"] if of.sources else []),
        *(f"      - {s}" for s in of.sources),
        "studies: {main: {steps: [{type: stationary}]}}",
        "output: {formats: []}",
    ]

    def density(context: Any, uh: Any, growth: Any = 1.0) -> Any:
        import ufl

        x = ufl.SpatialCoordinate(context.mesh)
        error = growth * ufl.as_vector([to_ufl(text, x) for text in of.exact]) - uh
        strain = ufl.sym(ufl.grad(error))
        stiffness: Any = 1.0
        hoop: Any = 0.0
        if case == "column":
            stiffness = ufl.conditional(ufl.lt(x[1], 1.0), 1.0, 10.0)
        if context.axisymmetric:
            hoop = error[0] / x[0]
        trace = ufl.tr(strain) + hoop
        return stiffness * (lam * trace**2 + 2 * mu * (ufl.inner(strain, strain) + hoop**2))

    return name, "\n".join(lines) + "\n", density

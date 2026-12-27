"""Models with exact solutions for the adaptive mesh (ADR 0062), and their true errors.

- ``corner``: ``r^(2/3) sin(2 phi/3)`` in an L-shaped plate.
- ``edge``: the same, extruded: an edge singularity in 3D.
- ``quadrants``: ``r^(1/2) mu(phi)`` where four quadrants of coefficients ``R, 1, R, 1``
  meet (Kellogg 1974): a singularity and a jump of the coefficient.
- ``smooth``: ``sin(pi x) exp(y)``, with its source (heat transfer only).
- ``decay``: ``exp(2.5 y)``, from diffusion against a reaction and, where the physics
  has one, a velocity.
- ``filled``: ``corner``, with the notch of the L a region without the physics (ADR 0025)
  and the field given on the interfaces with it.
- ``cut``: the same with ``r^(2/3) cos(2 phi/3)``, whose flux into the notch is zero;
  no condition, and no name, there.
- ``filled-edge``: ``filled``, extruded.
- ``filled-decay``: ``decay`` in the regions of ``filled``.

Used by ``run_study.py`` and by the integration tests of the core.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

ANGLE = "(atan2(y, x) + if(y < 0[m], 2*pi, 0))"
CORNER_ANGLE = "(3*pi/4 + atan2(-x - y, y - x))"
"""The same angle outside the notch of the L, with its jump in the middle of the notch."""
GAMMA = 0.5
RATIO = 1 / math.tan(math.pi * GAMMA / 4) ** 2
RHO, SIGMA = math.pi / 4, math.pi / 4 - math.pi / (2 * GAMMA)


def _quadrants() -> str:
    half, full = math.pi / 2, math.pi
    parts = [
        (math.cos((half - SIGMA) * GAMMA), half - RHO),
        (math.cos(RHO * GAMMA), full - SIGMA),
        (math.cos(SIGMA * GAMMA), full + RHO),
        (math.cos((half - RHO) * GAMMA), 3 * half + SIGMA),
    ]
    first, second, third, fourth = (
        f"({size!r})*cos(({ANGLE} - ({shift!r}))*{GAMMA})" for size, shift in parts
    )
    upper = f"if(x > 0[m], {first}, {second})"
    lower = f"if(x < 0[m], {third}, {fourth})"
    return f"(sqrt(x^2 + y^2)/1[m])^{GAMMA}*if(y >= 0[m], {upper}, {lower})"


CORNER = f"(sqrt(x^2 + y^2)/1[m])^(2/3)*sin(2/3*{CORNER_ANGLE})"
EXACT = {
    "corner": CORNER,
    "filled": CORNER,
    "filled-edge": CORNER,
    "cut": CORNER.replace("sin", "cos"),
    "edge": CORNER,
    "quadrants": _quadrants(),
    "smooth": "sin(pi*x/1[m])*exp(y/1[m])",
    "decay": "exp(2.5*y/1[m])",
    "filled-decay": "exp(2.5*y/1[m])",
}
"""The exact field, as the model file has it, times one unit of the field."""

SLOPE, SPEED = 2.5, 2.0
REACTION = SLOPE**2 - SPEED * SLOPE
"""``-u'' + v u' + k u = 0`` with ``u = exp(2.5 y)``; ``k`` is 6.25 with no velocity."""


@dataclass(frozen=True)
class Physics:
    """How a physics writes ``-div(k grad u) = 0`` with ``u`` given on ``outer``."""

    type: str
    key: str
    unit: str
    condition: str = ""
    coefficient: str = ""
    coefficient_unit: str = "1"
    offset: float = 0.0
    scale: float = 1.0
    decay: str = ""
    decay_reaction: float = REACTION
    decay_properties: str = ""
    storage: str = ""
    """Properties (or coefficients) that make the capacity 1; empty for a quasi-static physics."""
    source: str = ""
    """Source ``f`` of ``du/dt - div(k grad u) = f``, with its unit after it."""


HEAT = {
    "storage": ", density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)",
    "source": "heat_source, power_density, W/m^3",
}
PHYSICS = {
    "heat": Physics(
        "heat_transfer",
        "temperature",
        "K",
        "temperature",
        "thermal_conductivity",
        "W/(m*K)",
        300.0,
        **HEAT,
    ),
    "bioheat": Physics(
        "bioheat",
        "temperature",
        "K",
        "temperature",
        "thermal_conductivity",
        "W/(m*K)",
        300.0,
        decay=(
            "    parameters: {blood_density: 1 kg/m^3, blood_heat_capacity: 1 J/(kg*K), "
            "arterial_temperature: 300 K}\n"
        ),
        decay_reaction=SLOPE**2,
        decay_properties=f", blood_perfusion_rate: {SLOPE**2} 1/s",
        **HEAT,
    ),
    "currents": Physics(
        "electric_currents",
        "electric_potential",
        "V",
        "electric_potential",
        "electrical_conductivity",
        "S/m",
    ),
    "electrostatics": Physics(
        "electrostatics",
        "electric_potential",
        "V",
        "electric_potential",
        "relative_permittivity",
        scale=8.8541878128e-12,
    ),
    "species": Physics(
        "species_transport",
        "concentration",
        "mol/m^3",
        "concentration",
        "diffusivity",
        "m^2/s",
        decay=(
            "    sources:\n"
            f"      - {{type: advection, velocity_y: {SPEED} m/s}}\n"
            f"      - {{type: reaction, rate_constant: {REACTION} 1/s}}\n"
        ),
        source="species_source, production_rate, mol/(m^3*s)",
    ),
    "pde": Physics("pde", "u", "mol/m^3", "dirichlet", source=", source, mol/(m^3*s)"),
    "pde-quasi-static": Physics("pde", "u", "mol/m^3", "dirichlet"),
}

L_SHAPE = """\
  space: {space}
  regions: [plate]
  boundaries: [outer]
  source:
    shapes:
      square: {{primitive: {kind}, size: [2 m, 2 m{height}], origin: [-1 m, -1 m{base}]}}
      notch: {{primitive: {kind}, size: [1 m, 1 m{height}], origin: [0 m, -1 m{base}]}}
    regions: {{plate: {{difference: [square, notch]}}}}
    boundaries:
      outer: [square.xmin, square.xmax, square.ymin, square.ymax, notch.xmin, notch.ymax{ends}]
"""
FLAT = L_SHAPE.format(space="2d", kind="rectangle", height="", base="", ends="")
SOLID = L_SHAPE.format(
    space="3d", kind="box", height=", 1 m", base=", 0 m", ends=", square.zmin, square.zmax"
)
QUADRANTS = """\
  space: 2d
  regions: [first, second, third, fourth]
  boundaries: [outer]
  source:
    shapes:
      a: {primitive: rectangle, size: [1 m, 1 m], origin: [0 m, 0 m]}
      b: {primitive: rectangle, size: [1 m, 1 m], origin: [-1 m, 0 m]}
      c: {primitive: rectangle, size: [1 m, 1 m], origin: [-1 m, -1 m]}
      d: {primitive: rectangle, size: [1 m, 1 m], origin: [0 m, -1 m]}
    regions: {first: a, second: b, third: c, fourth: d}
    boundaries:
      outer: [a.xmax, a.ymax, b.xmin, b.ymax, c.xmin, c.ymin, d.xmax, d.ymin]
"""
PART_REGIONS = "first, second, third"
"""The three squares of an L; the fourth fills its notch and has no physics."""
CUT = QUADRANTS.replace(", d.xmax, d.ymin", "")
WALLS = "\n  interfaces: {right: {between: [third, fourth]}, top: {between: [first, fourth]}}"
FILLED = CUT.replace("[outer]", "[outer]" + WALLS)
FILLED_SOLID = (
    FILLED.replace("2d", "3d")
    .replace("rectangle", "box")
    .replace("1 m]", "1 m, 1 m]")
    .replace("0 m]}", "0 m, 0 m]}")
    .replace("-1 m, 1 m]}", "-1 m, 0 m]}")
    .replace("c.ymin]", "c.ymin, a.zmin, a.zmax, b.zmin, b.zmax, c.zmin, c.zmax]")
)
PARTS = {"cut": CUT, "filled": FILLED, "filled-decay": FILLED, "filled-edge": FILLED_SOLID}
PDE = """\
    equation:
      form: coefficient
      field: u
      unit: mol/m^3
      source_unit: mol/(m^3*s)
      coefficients: {{diffusion: 1 m^2/s{more}}}
"""
BY_REGION = """\
      by_region:
        - {{regions: [first, third], coefficients: {{diffusion: {ratio!r} m^2/s}}}}
"""


GROWING = "(0.5 + t/1[s])"
"""Factor in time of the cases in a transient step; the steps follow it exactly."""


def model_text(
    case: str, physics: str, degree: int, size: float, settings: str, step: str = ""
) -> str:
    """Write the model file of a case; ``settings`` go in ``mesh.adaptive``.

    ``step`` is the rest of a transient step, where the field is ``GROWING`` times the exact
    one (not for ``smooth``); stationary without it.
    """
    of = PHYSICS[physics]
    stored = bool(step and of.source)
    given = f"{GROWING}*{EXACT[case]}" if step else EXACT[case]
    regions = {"first, third": RATIO, "second, fourth": 1.0}
    if case != "quadrants":
        regions = {PART_REGIONS if case in PARTS else "plate": 1.0}
    lines = [
        "schema_version: 1",
        f"name: {case}_{physics}_{degree}",
        "geometry:",
        {"quadrants": QUADRANTS, "edge": SOLID, **PARTS}.get(case, FLAT).rstrip(),
        f"mesh: {{max_size: {size} m, adaptive: {{{settings}}}}}",
    ]
    if of.coefficient:
        more = of.decay_properties if case.endswith("decay") else ""
        more += of.storage if stored else ""
        lines.append("materials:")
        lines += [
            f"  m{number}: {{regions: [{names}], "
            f"properties: {{{of.coefficient}: {value!r} {of.coefficient_unit}{more}}}}}"
            for number, (names, value) in enumerate(regions.items())
        ]
    lines += ["physics:", "  one:", f"    type: {of.type}"]
    if case in PARTS:
        lines.append(f"    regions: [{PART_REGIONS}]")
    if of.type == "pde":
        terms = f", convection: [0 m/s, {SPEED} m/s], absorption: {REACTION} 1/s"
        terms = terms if case.endswith("decay") else ""
        if stored:
            source = f"1[mol/(m^3*s)]*({EXACT[case]})"
            terms += f', damping: 1, source: {{expression: "{source}"}}'
        lines.append(PDE.format(more=terms).rstrip())
        if case == "quadrants":
            lines.append(BY_REGION.format(ratio=RATIO).rstrip())
    if case.endswith("decay") and of.decay:
        lines.append(of.decay.rstrip())
    if case == "smooth":
        source = f"(pi^2 - 1)*1[W/m^3]*({EXACT['smooth']})"
        lines += [
            "    sources:",
            f'      - {{type: heat_source, power_density: {{expression: "{source}"}}}}',
        ]
    kind, key, unit = of.source.split(", ") if stored else ("", "", "")
    if kind:
        if not (case.endswith("decay") and "sources:" in of.decay):
            lines.append("    sources:")
        source = f"1[{unit}]*({EXACT[case]})"
        lines.append(f'      - {{type: {kind}, {key}: {{expression: "{source}"}}}}')
    time = f"transient, {step}" if step else "stationary"
    value = f"{of.offset}[{of.unit}] + 1[{of.unit}]*({given})"
    if stored:
        start = value.replace("t/1[s]", "0")
        lines.append(f'    initial: {{{of.key}: {{expression: "{start}"}}}}')
    lines += [
        f"    discretization: {{degree: {degree}}}",
        "    boundary_conditions:",
        f"      - type: {of.condition}",
        f"        boundaries: {'[outer, right, top]' if case.startswith('filled') else 'outer'}",
        f'        {of.key}: {{expression: "{value}"}}',
        f"studies: {{main: {{steps: [{{type: {time}}}]}}}}",
        "output: {formats: []}",
    ]
    return "\n".join(lines) + "\n"


def exact(case: str, x: Any) -> Any:
    """Return the exact field in UFL, without its offset, from the text the model gets."""
    return to_ufl(EXACT[case], x)


def to_ufl(expression: str, x: Any, **more: Any) -> Any:
    """Read an expression of a model file, with lengths in m, at the coordinates ``x``.

    ``more`` are other names it may read (``t``).
    """
    import ufl

    text = expression.replace("^", "**").replace("if(", "choose(")
    text = text.replace("[m]", "").replace("[m**2]", "").replace("[s]", "")
    names = {
        "x": x[0],
        "r": x[0],
        "y": x[1],
        "z": x[len(x) - 1],
        "pi": math.pi,
        "sqrt": ufl.sqrt,
        "sin": ufl.sin,
        "cos": ufl.cos,
        "tan": ufl.tan,
        "log": ufl.ln,
        "exp": ufl.exp,
        "atan2": ufl.atan2,
        "choose": ufl.conditional,
        **more,
    }
    return eval(text, {"__builtins__": {}}, names)


@dataclass
class Rounds:
    """Unknowns, true error and estimated error (energy norm) of each round."""

    unknowns: list[int] = field(default_factory=list)
    errors: list[float] = field(default_factory=list)
    estimates: list[float] = field(default_factory=list)

    @property
    def rate(self) -> float:
        """Least-squares ``r`` of ``error ~ N^-r`` over the second half of the rounds."""
        half = len(self.unknowns) // 2
        points = [
            (math.log(n), math.log(e))
            for n, e in zip(self.unknowns[half:], self.errors[half:], strict=True)
        ]
        if len(points) < 2:
            return math.nan
        mean_n = sum(n for n, _ in points) / len(points)
        mean_e = sum(e for _, e in points) / len(points)
        spread = sum((n - mean_n) ** 2 for n, _ in points)
        return -sum((n - mean_n) * (e - mean_e) for n, e in points) / spread

    @property
    def efficiency(self) -> list[float]:
        """Estimated over true error, round by round."""
        return [a / b for a, b in zip(self.estimates, self.errors, strict=True)]


def measure(
    write: Callable[[str, str], Path],
    output: Path,
    name: str,
    text: str,
    density: Callable[[Any, Any], Any],
) -> tuple[Rounds, dict[str, Any]]:
    """Run a model and measure its true error at each round.

    Parameters
    ----------
    write : callable
        ``write(name, text)`` writes a model file and returns its path.
    output : Path
        Folder of the results.
    name, text : str
        The model file.
    density : callable
        ``density(context, uh)``: twice the energy of the error per unit volume (or area
        of the half plane, without the circumference), in UFL.

    Returns
    -------
    Rounds, dict
        The rounds and the run manifest.
    """
    from omphys.infrastructure.fenicsx import adaptive
    from omphys.interfaces.api import run

    estimate, rounds = adaptive.estimate_error, Rounds()

    def measured(context: Any, forms: Any, residual: Any, setup: Any, uh: Any) -> Any:
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        found = estimate(context, forms, residual, setup, uh)
        dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
        around = 2 * math.pi * ufl.SpatialCoordinate(context.mesh)[0]
        energy = (around if context.axisymmetric else 1.0) * density(context, uh)
        squared = context.mesh.comm.allreduce(
            fem.assemble_scalar(fem.form(energy * dx)), op=MPI.SUM
        )
        rounds.errors.append(math.sqrt(squared))
        rounds.estimates.append(found.energy)
        rounds.unknowns.append(found.unknowns)
        return found

    path = write(name, text)
    with mock.patch.object(adaptive, "estimate_error", measured):
        report = run(path, output)
    if not report.ok:
        raise RuntimeError("; ".join(str(p) for p in report.problems))
    return rounds, report.manifest


def solve(
    write: Callable[[str, str], Path],
    output: Path,
    case: str,
    physics: str = "heat",
    degree: int = 1,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
) -> tuple[Rounds, dict[str, Any]]:
    """Run a case and measure its true error at each round.

    Parameters
    ----------
    write : callable
        ``write(name, text)`` writes a model file and returns its path.
    output : Path
        Folder of the results.
    case, physics, degree, size, settings
        As in :func:`model_text`.

    Returns
    -------
    Rounds, dict
        The rounds and the run manifest.
    """
    text = model_text(case, physics, degree, size, settings)
    return measure(write, output, f"{case}_{physics}_{degree}", text, density_of(case, physics))


def density_of(case: str, physics: str) -> Callable[..., Any]:
    """Return twice the energy of the error of a case per unit volume, in UFL."""
    of = PHYSICS[physics]

    def density(context: Any, uh: Any, growth: Any = 1.0) -> Any:
        import ufl

        x = ufl.SpatialCoordinate(context.mesh)
        coefficient = of.scale
        if case == "quadrants":
            coefficient *= ufl.conditional(ufl.gt(x[0] * x[1], 0), RATIO, 1.0)
        error = of.offset + growth * exact(case, x) - uh
        found = coefficient * ufl.inner(ufl.grad(error), ufl.grad(error))
        return found + of.decay_reaction * error**2 if case.endswith("decay") else found

    return density

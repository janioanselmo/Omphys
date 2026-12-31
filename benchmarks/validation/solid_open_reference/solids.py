"""The data of these cases, written once: sizes, materials, loads and points.

NGSolve (``reference_open/solve_ngsolve.py``) and the exact solutions
(``reference_open/exact_solids.py``) import the numbers from here; the Omphys models are written
from the same numbers, by this script::

    python solids.py            # models/<case>.yaml
    python solids.py --runs     # every variant (cells and steps), in runs/, for run_variants.sh

Lengths in mm, stresses in MPa, times in s, unless a name says otherwise.
"""

from __future__ import annotations

import argparse
import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
Point = tuple[float, ...]


@dataclass(frozen=True, slots=True)
class Material:
    """Isotropic: Young's modulus (MPa), Poisson's ratio and density (kg/m^3)."""

    young: float
    poisson: float
    density: float = 0.0

    @property
    def shear(self) -> float:
        """Shear modulus, MPa."""
        return self.young / (2 * (1 + self.poisson))

    @property
    def lame(self) -> float:
        """Lame's first constant, MPa."""
        return self.young * self.poisson / ((1 + self.poisson) * (1 - 2 * self.poisson))

    @property
    def bulk(self) -> float:
        """Bulk modulus, MPa."""
        return self.young / (3 * (1 - 2 * self.poisson))


STEEL = Material(210e3, 0.3, 7850.0)

# --- linear buckling: the load of the model is the reference load ---------------------------
RING_RADII = (98.0, 102.0)  # a quarter of a long pipe
RING_PRESSURE = 1.0  # outside
SHELL_LENGTH = 100.0  # half of a short pipe of the same wall, its ends kept round
BEAM = (200.0, 2.0, 20.0)  # length x, thickness y, height z; clamped at x = 0
BEAM_SHEAR = 1.0  # along z, on the end x = 200
PLATE, PLATE_THICKNESS, PLATE_HOLE = 50.0, 2.0, 20.0  # a quarter: half side, thickness, radius
PLATE_COMPRESSION = 100.0
PLATE_MODES = 3

# --- large strains: rubber (neo-Hookean), the load grows in increments ----------------------
RUBBER = Material(3.0, 0.5)  # incompressible, shear modulus 1 MPa
SOFT = Material(3.0, 0.3)
TUBE_RADII, TUBE_LENGTH = (10.0, 20.0), 5.0  # its length is held
TUBE_PRESSURE = 0.55  # above ln 2 the tube has no equilibrium: it grows without limit
CYLINDER_PRESSURE = 0.6
TUBE_POINTS = {"bore": (10.0, 2.5), "near": (12.0, 2.5), "middle": (15.0, 2.5), "out": (20.0, 2.5)}
COOK = ((0.0, 0.0), (48.0, 44.0), (48.0, 60.0), (0.0, 44.0))  # clamped at x = 0
COOK_SHEAR = 6.25  # MPa on the end, 100 N per mm of depth
COOK_SOFT = Material(240.565, 0.3)
COOK_RUBBER = Material(240.565, 0.4999)
COOK_POINTS = {
    "tip": (48.0, 52.0),
    "top": (48.0, 60.0),
    "middle": (24.0, 37.0),
    "low": (12.0, 16.0),
    "high": (12.0, 40.0),
}
BAR = (10.0, 40.0)  # side of the square section, length z; both ends glued to rigid plates
BAR_TURN, BAR_PULL = math.pi / 2, 10.0  # of the upper end
BAR_RUBBER = Material(3.0, 0.4999)
BAR_POINTS = {
    "axis": (0.0, 0.0, 10.0),
    "inside": (2.5, 1.0, 20.0),
    "side": (5.0, 0.0, 15.0),
    "edge": (5.0, 5.0, 20.0),
    "above": (3.0, -2.0, 28.0),
}

# --- motion ---------------------------------------------------------------------------------
MEMBRANE = ((0.0, -2500.0), (10000.0, -500.0), (10000.0, 500.0), (0.0, 2500.0))  # plane stress
MEMBRANE_STEEL = Material(200e3, 0.3, 8000.0)
MEMBRANE_MODES = 6
KNOCK_SHEAR, KNOCK_TIME, KNOCK_END = 10.0, 0.01, 0.06  # along y on the narrow end
KNOCK_DAMPING = ((45.0, 0.02), (250.0, 0.02))  # (Hz, ratio), Rayleigh
KNOCK_POINTS = {"tip": (10000.0, 500.0), "middle": (5000.0, 0.0), "side": (7500.0, 1000.0)}
KNOCK_INSTANTS = (0.01, 0.02, 0.03, 0.04, 0.05, 0.06)
PULSE_RADII, PULSE_LENGTH = (20.0, 60.0), 5.0  # a long cylinder, its length held
PULSE_PRESSURE, PULSE_TIME, PULSE_END = 100.0, 20e-6, 60e-6  # inside
PULSE_POINTS = {"bore": (20.0, 2.5), "middle": (40.0, 2.5), "out": (60.0, 2.5)}
PULSE_INSTANTS = (10e-6, 20e-6, 30e-6, 40e-6, 50e-6, 60e-6)
SWING = (100.0, 10.0)  # length and height of a rubber beam clamped at x = 0, plane strain
SWING_SOFT = Material(3.0, 0.3, 1100.0)
SWING_RUBBER = Material(3.0, 0.4999, 1100.0)
SWING_SHEAR, SWING_TIME, SWING_END = 6e-3, 0.06, 0.2  # along y on the free end
SWING_POINTS = {"tip": (100.0, 5.0), "middle": (50.0, 5.0)}
SWING_INSTANTS = (0.04, 0.08, 0.12, 0.16, 0.2)


def rayleigh(pairs: tuple[tuple[float, float], ...]) -> tuple[float, float]:
    """Mass (1/s) and stiffness (s) coefficients of two (frequency, ratio) pairs."""
    (f0, z0), (f1, z1) = pairs
    a, b = 2 * math.pi * f0, 2 * math.pi * f1
    stiffness = 2 * (z1 * b - z0 * a) / (b * b - a * a)
    return 2 * z0 * a - stiffness * a * a, stiffness


# --- the Omphys models ----------------------------------------------------------------------


def _mm(values: Point) -> str:
    return "[" + ", ".join(f"{v:g} mm" for v in values) + "]"


def _shape(space: str, shapes: list[str], region: str, sides: dict[str, str]) -> str:
    text = f"  space: {space}\n  regions: [body]\n  boundaries: [{', '.join(sides)}]\n"
    text += "  source:\n    shapes:\n" + "".join(f"      {s}\n" for s in shapes)
    text += f"    regions: {{body: {region}}}\n    boundaries:\n"
    return text + "".join(f"      {side}: [{faces}]\n" for side, faces in sides.items())


def _held(boundary: str, axes: str) -> str:
    moves = ", ".join(f"displacement_{a}: 0 m" for a in axes)
    return f"      - {{type: prescribed_displacement, boundaries: {boundary}, {moves}}}\n"


def _load(kind: str, boundary: str, name: str, value: str) -> str:
    return f"      - {{type: {kind}, boundaries: {boundary}, {name}: {value}}}\n"


def _hit(size: float, length: float) -> str:
    """One smooth push, ``size sin^2(pi t / length)`` while ``t < length``, then nothing."""
    push = f"{size!r}[MPa]*sin(pi*t/{length!r}[s])^2"
    return f'{{expression: "if(t < {length!r}[s], {push}, 0[MPa])"}}'


def _refined(corners: tuple[Point, ...], size: float, coarse: float) -> str:
    """Smaller cells at corners where the stress has no limit."""
    if size >= coarse:
        return ""
    text = "  refinements:\n"
    for n, corner in enumerate(corners, start=1):
        low, high = (tuple(c + s * size for c in corner) for s in (-1, 1))
        box = f"[{_mm(low)}, {_mm(high)}]"
        text += f"    corner{n}: {{box: {box}, size: {size:g} mm}}\n"
    return text


def _model(
    name: str,
    about: str,
    geometry: str,
    mesh: str,
    material: Material,
    conditions: str,
    steps: list[str],
    points: dict[str, Point] | None = None,
    options: str = "",
    physics: str = "solid_mechanics",
    more: str = "",
) -> str:
    density = f", density: {material.density:g} kg/m^3" if material.density else ""
    probes = "".join(f"  {p}: {{point: {_mm(at)}}}\n" for p, at in (points or {}).items())
    text = f"# {about}\n# Written by solids.py, which has the data. See README.md.\n"
    text += f"schema_version: 1\nname: {name}\ngeometry:\n{geometry}mesh:\n{mesh}"
    text += "materials:\n  material:\n    regions: body\n    properties: "
    text += f"{{youngs_modulus: {material.young:g} MPa, poissons_ratio: {material.poisson}"
    text += f"{density}}}\nphysics:\n  solid:\n    type: {physics}\n"
    text += "    discretization: {degree: 2}\n"
    text += f"    options: {{{options}}}\n" if options else ""
    text += f"{more}    boundary_conditions:\n{conditions}studies:\n  main:\n    steps:\n"
    text += "".join(f"      - {step}\n" for step in steps)
    return text + (f"probes:\n{probes}" if probes else "") + "output: {formats: []}\n"


NEO, MIXED = (
    "material_model: neo_hookean",
    "material_model: incompressible_neo_hookean, formulation: mixed",
)


def _march(end: float, step: float, every: int = 1, more: str = "") -> str:
    each = f", output_every: {every}" if every > 1 else ""
    return f"{{type: transient, span: {{end: {end!r} s, step: {step!r} s}}{each}{more}}}"


DEAD, FLUID = "pressure_direction: fixed", "pressure_direction: follows_surface"


def ring(name: str = "ring", size: float = 2.0, options: str = DEAD) -> str:
    """Quarter of a thin pipe under pressure from outside (plane strain, linear buckling)."""
    way = "follows the wall" if options == FLUID else "keeps its direction"
    a, b = RING_RADII
    shapes = [
        f"outer: {{primitive: disk, radius: {b:g} mm, center: [0 mm, 0 mm]}}",
        f"inner: {{primitive: disk, radius: {a:g} mm, center: [0 mm, 0 mm]}}",
        f"quarter: {{primitive: rectangle, size: {_mm((2 * b, 2 * b))}}}",
    ]
    return _model(
        name,
        f"Thin pipe pressed from outside: linear buckling, the pressure {way}.",
        _shape(
            "2d",
            shapes,
            "{intersection: [{difference: [outer, inner]}, quarter]}",
            {"cut_x": "quarter.xmin", "cut_y": "quarter.ymin", "outside": "outer.outer"},
        ),
        f"  max_size: {size:g} mm\n  geometric_order: 2\n",
        STEEL,
        _held("cut_x", "x")
        + _held("cut_y", "y")
        + _load("pressure", "outside", "pressure", f"{RING_PRESSURE:g} MPa"),
        ["{type: stationary}", "{type: buckling, modes: 2}"],
        options=options,
    )


def ring_fluid(name: str = "ring_fluid", size: float = 2.0) -> str:
    """Return the same pipe under a pressure that follows the wall."""
    return ring(name, size, FLUID)


def shell_fluid(name: str = "shell_fluid", size: float = 10.0) -> str:
    """Eighth of a short pipe pressed from outside, whose ends stay round (3D)."""
    a, b = RING_RADII
    height = f"height: {SHELL_LENGTH:g} mm"
    return _model(
        name,
        "Short pipe pressed from outside, its ends kept round: the pressure follows the wall.",
        _shape(
            "3d",
            [
                f"outer: {{primitive: cylinder, radius: {b:g} mm, {height}}}",
                f"inner: {{primitive: cylinder, radius: {a:g} mm, {height}}}",
                f"eighth: {{primitive: box, size: {_mm((2 * b, 2 * b, SHELL_LENGTH))}}}",
            ],
            "{intersection: [{difference: [outer, inner]}, eighth]}",
            {
                "cut_x": "eighth.xmin",
                "cut_y": "eighth.ymin",
                "middle": "eighth.zmin",
                "end": "eighth.zmax",
                "outside": "outer.outer",
            },
        ),
        f"  max_size: {size:g} mm\n  geometric_order: 2\n",
        STEEL,
        _held("cut_x", "x")
        + _held("cut_y", "y")
        + _held("middle", "z")
        + _held("end", "xy")
        + _load("pressure", "outside", "pressure", f"{RING_PRESSURE:g} MPa"),
        ["{type: stationary}", "{type: buckling, modes: 2}"],
        options=FLUID,
    )


def beam(name: str = "beam", size: float = 4.0, clamp: float = 1.0) -> str:
    """Narrow cantilever loaded at its end along its height: it buckles sideways (3D)."""
    mesh = f"  max_size: {size:g} mm\n"
    if clamp < size:
        box = f"[{_mm((0.0, 0.0, 0.0))}, {_mm((2 * clamp, *BEAM[1:]))}]"
        mesh += f"  refinements:\n    clamp: {{box: {box}, size: {clamp:g} mm}}\n"
    return _model(
        name,
        "Narrow cantilever with a load at its end: it buckles sideways and turns.",
        _shape(
            "3d",
            [f"b: {{primitive: box, size: {_mm(BEAM)}}}"],
            "b",
            {"clamped": "b.xmin", "end": "b.xmax"},
        ),
        mesh,
        STEEL,
        "      - {type: fixed, boundaries: clamped}\n"
        + _load("traction", "end", "traction_z", f"{BEAM_SHEAR:g} MPa"),
        ["{type: stationary}", "{type: buckling, modes: 2}"],
    )


def plate(name: str = "plate", size: float = 4.0) -> str:
    """Quarter of a square plate with a hole, pressed along x, its edges held along z (3D)."""
    side, t = PLATE, PLATE_THICKNESS
    shapes = [
        f"sheet: {{primitive: box, size: {_mm((side, side, t))}}}",
        f"bore: {{primitive: cylinder, radius: {PLATE_HOLE:g} mm, height: {t:g} mm}}",
    ]
    modes = f"modes: {PLATE_MODES}"
    return _model(
        name,
        "Plate with a hole, pressed: buckling, and natural frequencies without and with the load.",
        _shape(
            "3d",
            shapes,
            "{difference: [sheet, bore]}",
            {
                "cut_x": "sheet.xmin",
                "cut_y": "sheet.ymin",
                "pressed": "sheet.xmax",
                "beside": "sheet.ymax",
            },
        ),
        f"  max_size: {size:g} mm\n  geometric_order: 2\n",
        STEEL,
        _held("cut_x", "x")
        + _held("cut_y", "y")
        + _held("pressed", "z")
        + _held("beside", "z")
        + _load("traction", "pressed", "traction_x", f"-{PLATE_COMPRESSION:g} MPa"),
        [
            "{type: stationary}",
            f"{{type: buckling, {modes}}}",
            f"{{type: eigenfrequency, {modes}}}",
            f"{{type: eigenfrequency, {modes}, prestress: previous}}",
        ],
    )


def _tube(name: str, about: str, material: Material, pressure: float, options: str, size: float):
    a, b = TUBE_RADII
    rectangle = f"size: {_mm((b - a, TUBE_LENGTH))}, origin: {_mm((a, 0.0))}"
    grows = f'{{expression: "{pressure:g}[MPa]*t/1[s]"}}'
    return _model(
        name,
        about,
        _shape(
            "2d_axisymmetric",
            [f"b: {{primitive: rectangle, {rectangle}}}"],
            "b",
            {"inside": "b.xmin", "bottom": "b.ymin", "top": "b.ymax"},
        ),
        f"  max_size: {size:g} mm\n",
        material,
        _held("bottom", "z") + _held("top", "z") + _load("pressure", "inside", "pressure", grows),
        [_march(1.0, 0.05, 20)],
        TUBE_POINTS,
        options,
    )


def tube(name: str = "tube", size: float = 1.0) -> str:
    """Tube of incompressible rubber blown up by a pressure that follows its wall."""
    about = "Tube of incompressible rubber blown up to about twice its bore (exact solution)."
    return _tube(name, about, RUBBER, TUBE_PRESSURE, MIXED, size)


def cylinder(name: str = "cylinder", size: float = 1.0) -> str:
    """Tube of a compressible neo-Hookean material, blown up."""
    about = "Tube of a compressible soft material blown up (exact solution)."
    return _tube(name, about, SOFT, CYLINDER_PRESSURE, NEO, size)


def _cook(name: str, material: Material, options: str, size: float, corner: float) -> str:
    points = ", ".join(_mm(p) for p in COOK)
    return _model(
        name,
        "Cook's membrane, plane strain, neo-Hookean: a clamped panel sheared at its end.",
        _shape(
            "2d",
            [f"b: {{primitive: polygon, points: [{points}]}}"],
            "b",
            {"clamped": "b.side4", "end": "b.side2"},
        ),
        f"  max_size: {size:g} mm\n" + _refined(COOK, corner, size),
        material,
        "      - {type: fixed, boundaries: clamped}\n"
        + _load("traction", "end", "traction_y", f'{{expression: "{COOK_SHEAR:g}[MPa]*t/1[s]"}}'),
        [_march(1.0, 0.1, 10)],
        COOK_POINTS,
        options,
    )


def cook(name: str = "cook", size: float = 2.0, corner: float = 0.25) -> str:
    """Cook's membrane of a compressible material."""
    return _cook(name, COOK_SOFT, NEO, size, corner)


def cook_rubber(name: str = "cook_rubber", size: float = 2.0, corner: float = 0.25) -> str:
    """Cook's membrane, nearly incompressible, in displacement and pressure."""
    return _cook(name, COOK_RUBBER, MIXED, size, corner)


def _bar(name: str, material: Material, options: str, size: float) -> str:
    side, length = BAR
    turn = f"{BAR_TURN!r}*t/1[s]"
    moves = {
        "x": f"x*(cos({turn}) - 1) - y*sin({turn})",
        "y": f"x*sin({turn}) + y*(cos({turn}) - 1)",
        "z": f"{BAR_PULL:g}[mm]*t/1[s]",
    }
    moved = ",\n         ".join(
        f'displacement_{a}: {{expression: "{value}"}}' for a, value in moves.items()
    )
    half = -side / 2
    box = f"size: {_mm((side, side, length))}, origin: {_mm((half, half, 0.0))}"
    return _model(
        name,
        "Square bar glued to two rigid plates; one turns by 90 degrees and moves away (3D).",
        _shape(
            "3d",
            [f"b: {{primitive: box, {box}}}"],
            "b",
            {"still": "b.zmin", "turned": "b.zmax"},
        ),
        f"  max_size: {size:g} mm\n",
        material,
        "      - {type: fixed, boundaries: still}\n"
        f"      - {{type: prescribed_displacement, boundaries: turned,\n         {moved}}}\n",
        [_march(1.0, 0.05, 20)],
        BAR_POINTS,
        options,
    )


def bar(name: str = "bar", size: float = 2.5) -> str:
    """Square bar stretched and twisted, compressible."""
    return _bar(name, SOFT, NEO, size)


def bar_rubber(name: str = "bar_rubber", size: float = 2.5) -> str:
    """Square bar stretched and twisted, nearly incompressible."""
    return _bar(name, BAR_RUBBER, MIXED, size)


def _membrane(name: str, about: str, size: float, corner: float, **rest: object) -> str:
    points = ", ".join(_mm(p) for p in MEMBRANE)
    conditions = "      - {type: fixed, boundaries: clamped}\n" + str(rest.pop("load", ""))
    return _model(
        name,
        about,
        _shape(
            "2d",
            [f"b: {{primitive: polygon, points: [{points}]}}"],
            "b",
            {"clamped": "b.side4", "end": "b.side2"},
        ),
        f"  max_size: {size:g} mm\n" + _refined((MEMBRANE[0], MEMBRANE[3]), corner, size),
        MEMBRANE_STEEL,
        conditions,
        physics="solid_mechanics_plane_stress",
        **rest,  # type: ignore[arg-type]
    )


def membrane(name: str = "membrane", size: float = 500.0, corner: float = 50.0) -> str:
    """Tapered membrane, natural frequencies (NAFEMS FV32)."""
    about = "Cantilevered tapered membrane, natural frequencies (NAFEMS test FV32)."
    return _membrane(
        name, about, size, corner, steps=[f"{{type: eigenfrequency, modes: {MEMBRANE_MODES}}}"]
    )


def knock(
    name: str = "knock", size: float = 500.0, corner: float = 50.0, step: float = 5e-4
) -> str:
    """Tapered membrane struck at its end, with damping."""
    pairs = ", ".join(f"{{frequency: {f:g} Hz, ratio: {r:g}}}" for f, r in KNOCK_DAMPING)
    return _membrane(
        name,
        "The tapered membrane struck at its narrow end, with Rayleigh damping.",
        size,
        corner,
        steps=[_march(KNOCK_END, step, round(KNOCK_INSTANTS[0] / step))],
        points=KNOCK_POINTS,
        more=f"    dynamics: dynamic\n    damping: {{rayleigh: {{ratios: [{pairs}]}}}}\n",
        load=_load("traction", "end", "traction_y", _hit(KNOCK_SHEAR, KNOCK_TIME)),
    )


def pulse(name: str = "pulse", size: float = 2.0, step: float = 5e-7) -> str:
    """Thick cylinder with one push of pressure inside (linear, axisymmetric)."""
    a, b = PULSE_RADII
    rectangle = f"size: {_mm((b - a, PULSE_LENGTH))}, origin: {_mm((a, 0.0))}"
    return _model(
        name,
        "Thick steel cylinder with one push of pressure inside: waves in its wall.",
        _shape(
            "2d_axisymmetric",
            [f"b: {{primitive: rectangle, {rectangle}}}"],
            "b",
            {"inside": "b.xmin", "bottom": "b.ymin", "top": "b.ymax"},
        ),
        f"  max_size: {size:g} mm\n",
        STEEL,
        _held("bottom", "z")
        + _held("top", "z")
        + _load("pressure", "inside", "pressure", _hit(PULSE_PRESSURE, PULSE_TIME)),
        [_march(PULSE_END, step, round(PULSE_INSTANTS[0] / step))],
        PULSE_POINTS,
        more="    dynamics: dynamic\n",
    )


def _swing(
    name: str, material: Material, options: str, size: float, corner: float, step: float
) -> str:
    height = SWING[1]
    return _model(
        name,
        "Rubber beam struck at its free end: it swings by more than half of its length.",
        _shape(
            "2d",
            [f"b: {{primitive: rectangle, size: {_mm(SWING)}}}"],
            "b",
            {"clamped": "b.xmin", "end": "b.xmax"},
        ),
        f"  max_size: {size:g} mm\n" + _refined(((0.0, 0.0), (0.0, height)), corner, size),
        material,
        "      - {type: fixed, boundaries: clamped}\n"
        + _load("traction", "end", "traction_y", _hit(SWING_SHEAR, SWING_TIME)),
        [_march(SWING_END, step, round(SWING_INSTANTS[0] / step))],
        SWING_POINTS,
        options,
        more="    dynamics: dynamic\n",
    )


def swing(name: str = "swing", size: float = 2.5, corner: float = 0.5, step: float = 2e-3) -> str:
    """Rubber beam that swings, compressible."""
    return _swing(name, SWING_SOFT, NEO, size, corner, step)


def swing_rubber(
    name: str = "swing_rubber", size: float = 2.5, corner: float = 0.5, step: float = 2e-3
) -> str:
    """Rubber beam that swings, nearly incompressible, in displacement and pressure."""
    return _swing(name, SWING_RUBBER, MIXED, size, corner, step)


MODELS: dict[str, Callable[..., str]] = {
    "ring": ring,
    "ring_fluid": ring_fluid,
    "shell_fluid": shell_fluid,
    "beam": beam,
    "plate": plate,
    "tube": tube,
    "cylinder": cylinder,
    "cook": cook,
    "cook_rubber": cook_rubber,
    "bar": bar,
    "bar_rubber": bar_rubber,
    "membrane": membrane,
    "pulse": pulse,
    "knock": knock,
    "swing": swing,
    "swing_rubber": swing_rubber,
}
# case -> name of the variant -> cells (mm), cells at the corners (mm), step (s)
VARIANTS: dict[str, dict[str, tuple[float, ...]]] = {
    "ring": {"h4": (4,), "h2": (2,), "h1": (1,)},
    "ring_fluid": {"h4": (4,), "h2": (2,), "h1": (1,)},
    "shell_fluid": {"h20": (20,), "h10": (10,), "h7": (7,)},
    "beam": {"h8": (8, 8), "h4": (4, 4), "h2": (2, 2), "h2_clamp0.5": (2, 0.5)},
    "plate": {"h8": (8,), "h4": (4,), "h2": (2,), "h1.4": (1.4,)},
    "tube": {"h2": (2,), "h1": (1,), "h0.5": (0.5,)},
    "cylinder": {"h2": (2,), "h1": (1,), "h0.5": (0.5,)},
    "cook": {"h4": (4, 0.5), "h2": (2, 0.1), "h1": (1, 0.02)},
    "cook_rubber": {"h4": (4, 0.5), "h2": (2, 0.1), "h1": (1, 0.02)},
    "bar": {"h5": (5,), "h2.5": (2.5,), "h1.5": (1.5,)},
    "bar_rubber": {"h5": (5,), "h2.5": (2.5,), "h1.5": (1.5,)},
    "membrane": {"h1000": (1000, 250), "h500": (500, 50), "h250": (250, 10)},
    "pulse": {"h4": (4, 1e-6), "h2": (2, 5e-7), "h1": (1, 2.5e-7), "h1_dt": (1, 1.25e-7)},
    "knock": {
        "h1000": (1000, 250, 1e-3),
        "h500": (500, 50, 5e-4),
        "h500_dt": (500, 50, 2.5e-4),
        "h500_dt2": (500, 50, 1.25e-4),
    },
    "swing": {
        "h5": (5, 1, 4e-3),
        "h2.5": (2.5, 0.25, 2e-3),
        "h2.5_dt": (2.5, 0.25, 1e-3),
        "h2.5_dt2": (2.5, 0.25, 5e-4),
    },
    "swing_rubber": {
        "h5": (5, 1, 4e-3),
        "h2.5": (2.5, 0.25, 2e-3),
        "h2.5_dt": (2.5, 0.25, 1e-3),
        "h2.5_dt2": (2.5, 0.25, 5e-4),
    },
}


def variant(case: str, name: str) -> str:
    """Return the model of one variant, named ``<case>_<name>``."""
    return MODELS[case](f"{case}_{name}", *VARIANTS[case][name])


def main() -> None:
    """Write the models."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", action="store_true", help="every variant, in runs/")
    if parser.parse_args().runs:
        folder = HERE / "runs"
        texts = {f"{c}_{n}": variant(c, n) for c, names in VARIANTS.items() for n in names}
    else:
        folder = HERE / "models"
        texts = {case: make() for case, make in MODELS.items()}
    folder.mkdir(exist_ok=True)
    for name, text in texts.items():
        (folder / f"{name}.yaml").write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

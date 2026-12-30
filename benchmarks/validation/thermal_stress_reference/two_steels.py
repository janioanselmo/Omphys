"""The data of this case, written once: sizes, materials, conditions and points.

NGSolve (``reference_open/solve_ngsolve.py``) and the exact solutions
(``reference_open/exact.py``) import the numbers from here; the Omphys models are written from
the same numbers, by this script::

    python two_steels.py            # joint.yaml, pad.yaml, strip.yaml and cylinder.yaml
    python two_steels.py --runs     # every variant (mesh sizes), in runs/, for run_variants.sh

Two steels bonded to each other, with the properties of EN 1993-1-2:2005 as they follow the
temperature (theta in degC): carbon steel (3.2, 3.4.1) and austenitic stainless steel 1.4301
(annex C). Moduli at 20 degC: EN 1993-1-1:2005, 3.2.6, and EN 1993-1-4:2006, 2.1.3. Every
temperature stays between 120 and 400 degC, where all of them are smooth.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
STRESS_FREE = 20.0  # degC, the temperature of the standard's elongations
HOT, COOL = 400.0, 120.0  # degC
MIDDLE = 260.0  # degC, where the constant properties of the cylinder are taken
H_HOT, H_COOL = 2000.0, 1000.0  # W/(m^2 K)
POISSON = 0.3  # both steels


@dataclass(frozen=True, slots=True)
class Steel:
    """One steel; theta in degC."""

    young: float  # Pa, at 20 degC
    reduction: tuple[tuple[float, float], ...]  # (theta, E(theta) / E(20 degC)), linear between
    conductivity: tuple[float, float]  # W/(m K): c0 + c1 theta
    expansion: tuple[tuple[float, float], ...]  # (theta, 1/K), secant from 20 degC, linear between

    def young_at(self) -> tuple[float, float]:
        """``(e0, e1)`` of ``E = e0 + e1 theta`` (Pa) between 100 and 500 degC, a line."""
        (t0, f0), (t1, f1) = self.reduction[1], self.reduction[-1]
        slope = (f1 - f0) / (t1 - t0)
        return self.young * (f0 - slope * t0), self.young * slope

    def expansion_at(self) -> tuple[float, float]:
        """``(a0, a1)`` of the secant expansion ``a0 + a1 theta`` (1/K), 100 to 400 degC."""
        (t0, a0), (t1, a1) = self.expansion
        slope = (a1 - a0) / (t1 - t0)
        return a0 - slope * t0, slope

    def constants(self) -> tuple[float, float, float]:
        """Young's modulus (Pa), conductivity and expansion at ``MIDDLE``, for the cylinder."""
        (e0, e1), (c0, c1), (a0, a1) = self.young_at(), self.conductivity, self.expansion_at()
        young, k, alpha = e0 + e1 * MIDDLE, c0 + c1 * MIDDLE, a0 + a1 * MIDDLE
        return round(young, 0), round(k, 6), round(alpha, 10)


CARBON = Steel(
    young=210e9,
    reduction=((20, 1.0), (100, 1.0), (200, 0.9), (300, 0.8), (400, 0.7), (500, 0.6)),
    conductivity=(54.0, -3.33e-2),
    # The standard gives the elongation, 1.2e-5 theta + 0.4e-8 theta^2 - 2.416e-4, which is
    # (theta - 20) (1.2e-5 + 0.4e-8 (theta + 20)): exactly a line.
    expansion=((100, 12.48e-6), (400, 13.68e-6)),
)
STAINLESS = Steel(
    young=200e9,
    reduction=((20, 1.0), (100, 0.96), (200, 0.92), (300, 0.88), (400, 0.84), (500, 0.80)),
    conductivity=(14.6, 1.27e-2),
    # (16 + 4.79e-3 theta - 1.243e-6 theta^2) 1e-6 at both ends; the line is within 0.17 % of it.
    expansion=((100, 16.46657e-6), (400, 17.71712e-6)),
)
STEELS = {"carbon": CARBON, "stainless": STAINLESS}

# --- sizes (mm) and the points compared: away from the ends of the joint between
# the steels, where the stress has no limit, and from where it is nearly zero
STRIP_LENGTH, STRIP_CARBON, STRIP_STAINLESS = 100.0, 6.0, 4.0
STRIP_POINTS = {
    "bottom": (0.0, 0.0),
    "carbon": (0.0, 5.0),
    "stainless": (0.0, 9.0),
    "top": (0.0, 10.0),
    "away_bottom": (20.0, 0.0),
    "away_carbon": (20.0, 5.0),
    "away_stainless": (20.0, 9.0),
    "away_top": (20.0, 10.0),
}
CYLINDER_RADII, CYLINDER_HEIGHT = (40.0, 44.0, 50.0), 5.0  # stainless liner, carbon outside
CYLINDER_POINTS = {
    "bore": (40.0, 2.5),
    "stainless": (42.0, 2.5),
    "carbon": (47.0, 2.5),
    "outside": (50.0, 2.5),
}
PIPE_BORE, PIPE_OUTSIDE, PIPE_HALF = 40.0, 50.0, 100.0  # carbon below z = 0, stainless above
JOINT_POINTS = {
    "carbon_far": (40.0, -60.0),
    "carbon_bore": (40.0, -40.0),
    "carbon_outside": (50.0, -10.0),
    "carbon_near": (45.0, -5.0),
    "stainless_near": (45.0, 5.0),
    "stainless_bore": (40.0, 10.0),  # the largest stress of the bore away from the joint
    "stainless_outside": (50.0, 22.0),  # and of the outside
    "stainless_far": (40.0, 60.0),
}
PLATE, PLATE_THICKNESS, PAD, PAD_THICKNESS = 30.0, 10.0, 15.0, 5.0  # quarter of plate and pad
PAD_POINTS = {
    "bottom_centre": (0.0, 0.0, 0.0),
    "plate_centre": (0.0, 0.0, 6.0),
    "plate_beside": (22.0, 8.0, 5.0),
    "plate_top": (22.0, 22.0, 10.0),
    "pad_middle": (5.0, 5.0, 12.5),
    "pad_centre": (0.0, 0.0, 12.5),
    "pad_top": (0.0, 0.0, 15.0),
    "pad_side": (15.0, 5.0, 13.0),
}

# --- the Omphys models


def _materials(constant: bool = False) -> str:
    """Return the ``materials`` section; the cylinder takes constants."""
    text = "materials:\n"
    for name, steel in STEELS.items():
        c0, c1 = steel.conductivity
        if constant:
            young, k, alpha = steel.constants()
            young_text = f"{young / 1e9:g} GPa"
            k_text, alpha_text = f"{k!r} W/(m*K)", f"{alpha!r} 1/K"
        else:
            theta = ", ".join(f"{t:g} degC" for t, _ in steel.reduction)
            values = ", ".join(f"{f * steel.young / 1e9:g} GPa" for _, f in steel.reduction)
            young_text = f"{{table: {{temperature: [{theta}], value: [{values}]}}}}"
            k_text = f'{{expression: "{c0!r}[W/(m*K)] + ({c1!r}[W/(m*K^2)])*({THETA})"}}'
            theta = ", ".join(f"{t:g} degC" for t, _ in steel.expansion)
            values = ", ".join(f"{a!r} 1/K" for _, a in steel.expansion)
            alpha_text = f"{{table: {{temperature: [{theta}], value: [{values}]}}}}"
        text += (
            f"  {name}:\n    regions: {name}\n    properties:\n"
            f"      youngs_modulus: {young_text}\n      poissons_ratio: {POISSON}\n"
            f"      thermal_conductivity: {k_text}\n"
            f"      thermal_expansion_coefficient: {alpha_text}\n"
        )
    return text


THETA = "temperature - 273.15[K]"


def _mm(values: tuple[float, ...]) -> str:
    return "[" + ", ".join(f"{v:g} mm" for v in values) + "]"


def _hoop(name: str) -> str:
    """Hoop stress of one steel as an expression, for its mean over the region (signed)."""
    (e0, e1), (a0, a1) = STEELS[name].young_at(), STEELS[name].expansion_at()
    young = f"({e0:.12g}[Pa] + ({e1:.12g}[Pa/K])*({THETA}))"
    alpha = f"({a0:.12g}[1/K] + {a1:.12g}[1/K^2]*({THETA}))"
    hoop, trace = "displacement_r/r", "(diff(displacement_r, r) + displacement_r/r"
    trace += " + diff(displacement_z, z))"
    free = f"{alpha}*({THETA} - {STRESS_FREE:g}[K])"
    nu = POISSON
    return (
        f"{young}*(({hoop} + {nu / (1 - 2 * nu):.12g}*{trace})/{1 + nu:g} - {free}/{1 - 2 * nu:g})"
    )


def _model(
    name: str,
    header: str,
    geometry: str,
    mesh: str,
    heat: str,
    solid: str,
    points: dict[str, tuple[float, ...]],
    output: str = "",
    physics: str = "solid_mechanics",
    stress: str = "discontinuous",
    constant: bool = False,
) -> str:
    probes = "".join(f"  {p}: {{point: {_mm(at)}}}\n" for p, at in points.items())
    note = "# Written by two_steels.py, which has the data and its sources. See README.md.\n"
    return f"""{header}{note}schema_version: 1
name: {name}
geometry:
{geometry}mesh:
{mesh}{_materials(constant)}physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
{heat}  solid:
    type: {physics}
    discretization: {{degree: 2}}
    options: {{stress_field: {stress}}}
    boundary_conditions:
{solid}couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {STRESS_FREE:g} degC
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
{probes}output:
  formats: []
{output}"""


CONVECTION = "".join(
    f"      - {{type: convection, boundaries: {side},"
    f" heat_transfer_coefficient: {h:g} W/(m^2*K),\n"
    f"         external_temperature: {t:g} degC}}\n"
    for side, h, t in (("hot", H_HOT, HOT), ("cool", H_COOL, COOL))
)
PRESCRIBED = (
    f"      - {{type: temperature, boundaries: hot, temperature: {HOT:g} degC}}\n"
    f"      - {{type: temperature, boundaries: cool, temperature: {COOL:g} degC}}\n"
)


def _held(boundary: str, axis: str) -> str:
    return (
        f"      - {{type: prescribed_displacement, boundaries: {boundary}, "
        f"displacement_{axis}: 0 m}}\n"
    )


def _layers(space: str, shapes: list[str], sides: dict[str, str]) -> str:
    text = f"  space: {space}\n  regions: [carbon, stainless]\n"
    text += f"  boundaries: [{', '.join(sides)}]\n  source:\n    shapes:\n"
    text += "".join(f"      {shape}\n" for shape in shapes)
    text += "    regions: {carbon: a, stainless: b}\n    boundaries:\n"
    return text + "".join(f"      {side}: [{faces}]\n" for side, faces in sides.items())


def strip(size: float = 1.0, name: str = "thermal_stress_strip") -> str:
    """Strip of two steels, plane stress, a given temperature on each face (exact solution)."""
    return _model(
        name,
        "# Strip of carbon and stainless steel, 400 degC on one face and 120 degC on the other.\n",
        _layers(
            "2d",
            [
                f"a: {{primitive: rectangle, size: {_mm((STRIP_LENGTH, STRIP_CARBON))}}}",
                f"b: {{primitive: rectangle, size: {_mm((STRIP_LENGTH, STRIP_STAINLESS))},"
                f" origin: {_mm((0.0, STRIP_CARBON))}}}",
            ],
            {
                "cool": "a.ymin",
                "hot": "b.ymax",
                "middle": "a.xmin, b.xmin",
                "end": "a.xmax, b.xmax",
            },
        ),
        f"  max_size: {size:g} mm\n",
        PRESCRIBED,
        _held("middle", "x") + _held("end", "y"),
        STRIP_POINTS,
        physics="solid_mechanics_plane_stress",
    )


def cylinder(size: float = 1.0, name: str = "thermal_stress_cylinder") -> str:
    """Compound cylinder with its length held, constant properties (exact solution)."""
    a, c, b = CYLINDER_RADII
    return _model(
        name,
        "# Long cylinder of two steels, hot inside, its length held; constant properties.\n",
        _layers(
            "2d_axisymmetric",
            [
                f"a: {{primitive: rectangle, size: {_mm((b - c, CYLINDER_HEIGHT))},"
                f" origin: {_mm((c, 0.0))}}}",
                f"b: {{primitive: rectangle, size: {_mm((c - a, CYLINDER_HEIGHT))},"
                f" origin: {_mm((a, 0.0))}}}",
            ],
            {
                "hot": "b.xmin",
                "cool": "a.xmax",
                "bottom": "a.ymin, b.ymin",
                "top": "a.ymax, b.ymax",
            },
        ),
        f"  max_size: {size:g} mm\n",
        PRESCRIBED,
        _held("bottom", "z") + _held("top", "z"),
        CYLINDER_POINTS,
        constant=True,
    )


def joint(
    size: float = 1.0,
    corner: float = 0.1,
    name: str = "thermal_stress_joint",
    stress: str = "discontinuous",
) -> str:
    """Pipe of carbon steel welded to one of stainless steel, hot inside and cooler outside."""
    wall, length = PIPE_OUTSIDE - PIPE_BORE, PIPE_HALF
    mesh = f"  max_size: {size:g} mm\n"
    if corner < size:
        mesh += "  refinements:               # where the joint meets a surface\n"
        for side, r in (("inside", PIPE_BORE), ("outside", PIPE_OUTSIDE)):
            box = f"[{_mm((r - 0.2, -0.2))}, {_mm((r + 0.2, 0.2))}]"
            mesh += f"    {side}: {{box: {box}, size: {corner:g} mm, transition: 5 mm}}\n"
    return _model(
        name,
        "# Pipe of carbon steel (z < 0) joined to stainless steel (z > 0); hot fluid inside.\n",
        _layers(
            "2d_axisymmetric",
            [
                f"a: {{primitive: rectangle, size: {_mm((wall, length))},"
                f" origin: {_mm((PIPE_BORE, -length))}}}",
                f"b: {{primitive: rectangle, size: {_mm((wall, length))},"
                f" origin: {_mm((PIPE_BORE, 0.0))}}}",
            ],
            {"hot": "a.xmin, b.xmin", "cool": "a.xmax, b.xmax", "bottom": "a.ymin"},
        ),
        mesh,
        CONVECTION,
        _held("bottom", "z"),
        JOINT_POINTS,
        "  region_integrals:              # signed stresses, from the fields\n"
        + "".join(
            f"    hoop_{steel}:\n      operation: mean\n      physics: solid\n"
            f"      regions: [{steel}]\n"
            f'      expression: "{_hoop(steel)}"\n'
            for steel in STEELS
        ),
        stress=stress,
    )


def pad(size: float = 2.5, edge: float = 0.75, name: str = "thermal_stress_pad") -> str:
    """Quarter of a square stainless pad on a carbon steel plate, heated from above (3D)."""
    mesh = f"  max_size: {size:g} mm\n"
    if edge < size:
        mesh += "  refinements:               # the border of the joint between the steels\n"
        z = PLATE_THICKNESS
        for side, low, high in (
            ("border_x", (PAD - 0.2, 0.0, z - 0.2), (PAD + 0.2, PAD + 0.2, z + 0.2)),
            ("border_y", (0.0, PAD - 0.2, z - 0.2), (PAD + 0.2, PAD + 0.2, z + 0.2)),
        ):
            box = f"[{_mm(low)}, {_mm(high)}]"
            mesh += f"    {side}: {{box: {box}, size: {edge:g} mm}}\n"
    return _model(
        name,
        "# Stainless steel pad on a carbon steel plate, hot above, on a flat cold bed.\n",
        _layers(
            "3d",
            [
                f"a: {{primitive: box, size: {_mm((PLATE, PLATE, PLATE_THICKNESS))}}}",
                f"b: {{primitive: box, size: {_mm((PAD, PAD, PAD_THICKNESS))},"
                f" origin: {_mm((0.0, 0.0, PLATE_THICKNESS))}}}",
            ],
            {
                "hot": "b.zmax",
                "cool": "a.zmin",
                "symmetry_x": "a.xmin, b.xmin",
                "symmetry_y": "a.ymin, b.ymin",
            },
        ),
        mesh,
        CONVECTION,
        _held("symmetry_x", "x") + _held("symmetry_y", "y") + _held("cool", "z"),
        PAD_POINTS,
    )


VARIANTS = {
    "strip_h2": lambda n: strip(2, n),
    "strip_h1": lambda n: strip(1, n),
    "strip_h0.5": lambda n: strip(0.5, n),
    "cylinder_h2": lambda n: cylinder(2, n),
    "cylinder_h1": lambda n: cylinder(1, n),
    "cylinder_h0.5": lambda n: cylinder(0.5, n),
    "joint_h2": lambda n: joint(2, 0.2, n),
    "joint_h1": lambda n: joint(1, 0.1, n),
    "joint_h0.5": lambda n: joint(0.5, 0.05, n),
    "joint_h0.5_continuous": lambda n: joint(0.5, 0.05, n, "continuous"),
    "pad_h5": lambda n: pad(5, 1.5, n),
    "pad_h2.5": lambda n: pad(2.5, 0.75, n),
    "pad_h1.5": lambda n: pad(1.5, 0.4, n),
    "pad_h2.5_edge0.25": lambda n: pad(2.5, 0.25, n),
}
MODELS = {"strip": strip, "cylinder": cylinder, "joint": joint, "pad": pad}


def main() -> None:
    """Write the models."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--runs", action="store_true", help="every variant, in runs/")
    if parser.parse_args().runs:
        (HERE / "runs").mkdir(exist_ok=True)
        texts = {f"runs/{name}.yaml": make(name) for name, make in VARIANTS.items()}
    else:
        texts = {f"{name}.yaml": make() for name, make in MODELS.items()}
    for path, text in texts.items():
        (HERE / path).write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

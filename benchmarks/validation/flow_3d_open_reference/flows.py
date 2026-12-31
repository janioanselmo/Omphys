"""Two laminar flows in 3D: the data, and the Omphys models written from them.

``duct``: a cylinder across a square duct at Re 20, case 3D-1Z of Schaefer and Turek (1996).
``cube``: air in a cube heated on one side (Boussinesq), Rayleigh number 1e3 to 1e5.

``reference_open/solve_ngsolve.py`` reads the same numbers from here. ::

    python flows.py          # write the committed models, duct.yaml and cube.yaml
    python flows.py --runs   # write every run of the comparison to runs/
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True, slots=True)
class Duct:
    """Cylinder with its axis along z in a duct of square section, flow along x (SI units)."""

    length: float = 2.5
    height: float = 0.41  # and width; the plane z = height / 2 is one of symmetry
    centre: tuple[float, float] = (0.5, 0.2)
    radius: float = 0.05
    viscosity: float = 1e-3  # Pa s
    density: float = 1.0
    peak: float = 0.45  # m/s: u = 16 peak y z (H - y) (H - z) / H^4 at the inlet

    @property
    def coefficient(self) -> float:
        """Force coefficient per newton: 2 / (density * mean velocity^2 * diameter * width)."""
        mean = 4 * self.peak / 9
        return 2 / (self.density * mean**2 * 2 * self.radius * self.height)


@dataclass(frozen=True, slots=True)
class Cube:
    """Cube of side 1, warm (1) at x = 0 and cold (0) at x = 1; units of L, alpha / L."""

    prandtl: float = 0.71
    reference: float = 0.5  # temperature without buoyancy
    samples: int = 401  # on each centre line of the plane of symmetry y = 1/2


DUCT = Duct()
CUBE = Cube()
# Points where the velocity (duct) and the temperature (cube) are compared.
DUCT_POINTS = {
    "above": (0.5, 0.33, 0.205),
    "wake": (0.7, 0.2, 0.205),
    "side": (0.65, 0.3, 0.1),
    "far": (1.5, 0.205, 0.205),
}
CUBE_POINTS = {
    "low": (0.25, 0.5, 0.25),
    "high": (0.25, 0.5, 0.75),
    "aside": (0.25, 0.125, 0.75),
}
# run -> cells (m) at the cylinder, behind it, elsewhere; linear solver
DUCT_RUNS: dict[str, tuple[float, float, float, str]] = {
    "h20": (0.02, 0.05, 0.1, "direct"),
    "h14": (0.014, 0.035, 0.07, "iterative"),
    "h10": (0.010, 0.025, 0.05, "iterative"),
    "h7": (0.007, 0.018, 0.035, "iterative"),
    "h14n5": (0.005, 0.035, 0.07, "iterative"),
}
# run -> cells per side inside and at the warm and cold sides
CUBE_RUNS: dict[str, dict[str, tuple[int, int]]] = {
    "cube_1e3": {"n4": (4, 6), "n6": (6, 8), "n8": (8, 12), "n10": (10, 16)},
    "cube_1e4": {"n4": (4, 6), "n6": (6, 8), "n8": (8, 12), "n10": (10, 16)},
    "cube_1e5": {"n6": (6, 12), "n8": (8, 16), "n8w": (8, 24), "n10": (10, 30)},
}
VARIANTS: dict[str, list[str]] = {
    "duct": list(DUCT_RUNS),
    **{case: list(runs) for case, runs in CUBE_RUNS.items()},
}


def probes(points: dict[str, tuple[float, float, float]]) -> str:
    """Return the point probes of a model."""
    return "\n".join(
        f"  {name}: {{point: [{x:g} m, {y:g} m, {z:g} m]}}" for name, (x, y, z) in points.items()
    )


def duct(near: float, wake: float, far: float, solver: str) -> str:
    """Return the model of the cylinder in the duct."""
    d = DUCT
    x, y = d.centre
    half = d.height / 2
    size = f"{d.height:g}[m]"
    return f"""\
# Laminar flow past a cylinder in a square duct at Re 20, steady: case 3D-1Z of Schaefer and
# Turek (1996), see README.md. Half of the duct, up to the plane of symmetry z = {half:g} m.
# Written by flows.py.
schema_version: 1
name: flow_3d_duct
geometry:
  space: 3d
  regions: [fluid]
  boundaries: [inlet, outlet, walls, cylinder, middle]
  source:
    shapes:
      channel: {{primitive: box, size: [{d.length:g} m, {d.height:g} m, {half:g} m]}}
      body:
        primitive: cylinder
        radius: {d.radius:g} m
        height: {half:g} m
        axis: z
        origin: [{x:g} m, {y:g} m, 0 m]
    regions:
      fluid: {{difference: [channel, body]}}
    boundaries:
      inlet: channel.xmin
      outlet: channel.xmax
      walls: [channel.ymin, channel.ymax, channel.zmin]
      cylinder: body.outer
      middle: channel.zmax
mesh:
  max_size: {far:g} m
  geometric_order: 2
  refinements:
    near: {{boundaries: cylinder, size: {near:g} m, transition: 0.15 m}}
    wake: {{box: [[0.4 m, 0.1 m, 0 m], [0.9 m, 0.3 m, {half:g} m]], size: {wake:g} m,
           transition: 0.3 m}}
materials:
  fluid:
    regions: fluid
    properties: {{density: {d.density:g} kg/m^3, dynamic_viscosity: {d.viscosity:g} Pa*s}}
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - type: inlet_velocity
        boundaries: inlet
        velocity_x:
          expression: "16*{d.peak:g}[m/s]*y*z*({size}-y)*({size}-z)/{size}^4"
      - {{type: outlet, boundaries: outlet}}
      - {{type: symmetry, boundaries: middle}}
      - {{type: wall, boundaries: [walls, cylinder]}}
probes:
  front: {{point: [{x - d.radius:g} m, {y:g} m, {half:g} m]}}
  back: {{point: [{x + d.radius:g} m, {y:g} m, {half:g} m]}}
{probes(DUCT_POINTS)}
studies:
  steady: {{steps: [{{type: stationary, solver: {{linear_solver: {solver}}}}}]}}
output: {{formats: []}}
"""


def cube(rayleigh: float, inside: int, sides: int) -> str:
    """Return the model of the heated cube."""
    last = f"points: {CUBE.samples}"
    return f"""\
# Air in a cube, warm at x = 0 and cold at x = 1, the other sides insulated (Boussinesq), at the
# Rayleigh number {rayleigh:.0e}. Units of the side L and of alpha / L: every property but the
# viscosity is 1. Half of the cube, up to the plane of symmetry y = L/2. See README.md.
# Written by flows.py.
schema_version: 1
name: flow_3d_cube
geometry:
  space: 3d
  regions: [air]
  boundaries: [warm, cold, insulated, middle]
  source:
    primitive: box
    size: [1 m, 0.5 m, 1 m]
    sides: {{warm: xmin, cold: xmax, insulated: [ymin, zmin, zmax], middle: ymax}}
mesh:
  max_size: {1 / inside:.6g} m
  refinements:
    sides: {{boundaries: [warm, cold], size: {1 / sides:.6g} m, transition: 0.3 m}}
materials:
  air:
    regions: air
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: {CUBE.prandtl:g} Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    initial: {{velocity: 0 m/s}}
    sources:
      - type: body_force
        force_density_z:
          expression: "{rayleigh * CUBE.prandtl:g}[N/m^3]*(temperature/1[K] - {CUBE.reference:g})"
    boundary_conditions:
      - {{type: wall, boundaries: [warm, cold, insulated]}}
      - {{type: symmetry, boundaries: middle}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    initial: {{temperature: {CUBE.reference:g} K}}
    sources:
      - type: advection
        velocity_x: {{expression: velocity_x}}
        velocity_y: {{expression: velocity_y}}
        velocity_z: {{expression: velocity_z}}
    boundary_conditions:
      - {{type: temperature, boundaries: warm, temperature: 1 K}}
      - {{type: temperature, boundaries: cold, temperature: 0 K}}
probes:
  vertical: {{line: {{from: [0.5 m, 0.5 m, 0 m], to: [0.5 m, 0.5 m, 1 m], {last}}}}}
  horizontal: {{line: {{from: [0 m, 0.5 m, 0.5 m], to: [1 m, 0.5 m, 0.5 m], {last}}}}}
{probes(CUBE_POINTS)}
studies:
  steady: {{steps: [{{type: stationary, coupling_strategy: monolithic}}]}}
output: {{formats: []}}
"""


def variant(case: str, name: str) -> str:
    """Return the model of one run of the comparison."""
    if case == "duct":
        return duct(*DUCT_RUNS[name])
    return cube(float(case.removeprefix("cube_")), *CUBE_RUNS[case][name])


MODELS = {"duct": variant("duct", "h20"), "cube": variant("cube_1e4", "n6")}
"""The committed models, which are also runs of the comparison."""


def main() -> None:
    """Write the committed models or every run."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--runs", action="store_true", help="write every run to runs/")
    texts = MODELS
    folder = HERE
    if parser.parse_args().runs:
        folder = HERE / "runs"
        folder.mkdir(exist_ok=True)
        texts = {f"{c}_{n}": variant(c, n) for c, names in VARIANTS.items() for n in names}
    for name, text in texts.items():
        (folder / f"{name}.yaml").write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()

"""Cases of the performance series (ADR 0055): one Omphys model per case, and its constants.

A case is a physics on the unit square (2D) or the unit cube (3D), meshed by Gmsh with
``mesh.max_size = h``, solved with Lagrange elements of degree ``degree`` and a direct
(LU, MUMPS) or iterative (CG + GAMG) linear solver. The constants are shared with the
plain FEniCSx script (``run_fenicsx.py``), so both solve the same problem.

Sides: ``hot`` is ``xmin`` and ``cooled`` is ``xmax``; the other sides are free.
"""

from __future__ import annotations

from dataclasses import dataclass

PHYSICS = ("heat", "electric", "solid", "joule", "transient")
"""Physics of the series: steady heat, electric currents, linear elasticity, Joule
heating (two-way coupled) and transient heat."""

PRIMARY_FIELD = {
    "heat": "temperature",
    "transient": "temperature",
    "electric": "electric_potential",
    "solid": "displacement",
    "joule": "temperature",
}
"""Field compared between the two tools (extremes over all components, as the manifest)."""

# Constants, in SI.
CONDUCTIVITY = 50.0  # thermal conductivity, W/(m K)
HOT = 373.15  # temperature on xmin, K
COOLING = 10.0  # heat transfer coefficient on xmax, W/(m^2 K)
AMBIENT = 293.15  # external temperature, K
DENSITY = 7800.0  # kg/m^3
HEAT_CAPACITY = 500.0  # J/(kg K)
TIME_STEP = 100.0  # s
TIME_STEPS = 10
SIGMA = 1.0e6  # electrical conductivity, S/m
VOLTAGE = 1.0  # potential on xmin, V (ground on xmax)
YOUNG = 200.0e9  # Pa
POISSON = 0.3
TRACTION = -1.0e6  # traction along y on xmax, Pa
JOULE_VOLTAGE = 1.0e-3  # V, a few kelvin of rise in the coupled case
JOULE_TABLE_T = (293.0, 313.0, 333.0, 353.0)  # K
JOULE_TABLE_SIGMA = (5.96e7, 5.52e7, 5.14e7, 4.81e7)  # S/m (copper)


@dataclass(frozen=True, slots=True)
class Case:
    """One point of the series."""

    physics: str
    dimension: int
    degree: int
    size: float  # mesh.max_size, m
    solver: str = "direct"  # direct | iterative

    def __post_init__(self) -> None:
        """Check the values."""
        if self.physics not in PHYSICS:
            msg = f"unknown physics {self.physics!r}; use one of {', '.join(PHYSICS)}"
            raise ValueError(msg)
        if self.dimension not in (2, 3) or self.degree not in (1, 2):
            msg = "dimension must be 2 or 3 and degree 1 or 2"
            raise ValueError(msg)
        if self.solver not in ("direct", "iterative"):
            msg = "solver must be direct or iterative"
            raise ValueError(msg)

    @property
    def key(self) -> str:
        """Identifier of the case, used in file names and in the CSV."""
        return f"{self.physics}-{self.dimension}d-p{self.degree}-h{self.size:g}-{self.solver}"

    @property
    def has_plain_equivalent(self) -> bool:
        """Whether ``run_fenicsx.py`` has the plain FEniCSx script of this case."""
        return self.physics != "joule"

    @classmethod
    def from_key(cls, key: str) -> Case:
        """Inverse of :attr:`key`."""
        physics, dim, degree, size, solver = key.split("-")
        return cls(physics, int(dim[:-1]), int(degree[1:]), float(size[1:]), solver)


def _geometry(case: Case) -> str:
    if case.dimension == 2:
        space, primitive, size = "2d", "rectangle", "[1 m, 1 m]"
    else:
        space, primitive, size = "3d", "box", "[1 m, 1 m, 1 m]"
    return f"""geometry:
  space: {space}
  regions: [body]
  boundaries: [hot, cooled]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{hot: xmin, cooled: xmax}}

mesh:
  max_size: {case.size!r} m
"""


def _heat(case: Case, *, transient: bool = False) -> str:
    initial = f"\n    initial: {{temperature: {AMBIENT!r} K}}" if transient else ""
    return f"""  heat:
    type: heat_transfer
    discretization: {{degree: {case.degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: {HOT!r} K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: {COOLING!r} W/(m^2*K)
        external_temperature: {AMBIENT!r} K{initial}
"""


def _electric(case: Case, voltage: float) -> str:
    return f"""  electric:
    type: electric_currents
    discretization: {{degree: {case.degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: hot, electric_potential: {voltage!r} V}}
      - {{type: ground, boundaries: cooled}}
"""


def _solid(case: Case) -> str:
    kind = "solid_mechanics" if case.dimension == 3 else "solid_mechanics_plane_stress"
    return f"""  solid:
    type: {kind}
    discretization: {{degree: {case.degree}}}
    boundary_conditions:
      - {{type: fixed, boundaries: hot}}
      - {{type: traction, boundaries: cooled, traction_y: {TRACTION!r} Pa}}
"""


def _materials(case: Case) -> str:
    if case.physics == "solid":
        props = f"youngs_modulus: {YOUNG!r} Pa\n      poissons_ratio: {POISSON!r}"
    elif case.physics == "electric":
        props = f"electrical_conductivity: {SIGMA!r} S/m"
    elif case.physics == "joule":
        temps = ", ".join(f"{t!r} K" for t in JOULE_TABLE_T)
        values = ", ".join(f"{s!r} S/m" for s in JOULE_TABLE_SIGMA)
        props = (
            f"thermal_conductivity: {CONDUCTIVITY!r} W/(m*K)\n"
            "      electrical_conductivity:\n"
            "        table:\n"
            f"          temperature: [{temps}]\n"
            f"          value: [{values}]"
        )
    else:
        props = f"thermal_conductivity: {CONDUCTIVITY!r} W/(m*K)"
        if case.physics == "transient":
            props += (
                f"\n      density: {DENSITY!r} kg/m^3"
                f"\n      heat_capacity: {HEAT_CAPACITY!r} J/(kg*K)"
            )
    return f"""materials:
  body:
    regions: body
    properties:
      {props}
"""


def _study(case: Case) -> str:
    solver = f"solver: {{linear_solver: {case.solver}, relative_tolerance: 1.0e-8}}"
    if case.physics == "transient":
        end = TIME_STEP * TIME_STEPS
        return f"""studies:
  run:
    steps:
      - type: transient
        span: {{end: {end!r} s, step: {TIME_STEP!r} s}}
        scheme: backward_euler
        output_every: {TIME_STEPS}
        {solver}
"""
    coupling = "\n        coupling: {tolerance: 1.0e-8}" if case.physics == "joule" else ""
    return f"""studies:
  run:
    steps:
      - type: stationary
        {solver}{coupling}
"""


def model_yaml(case: Case) -> str:
    """Return the Omphys model file (YAML text) of ``case``."""
    if case.physics in ("heat", "transient"):
        physics = _heat(case, transient=case.physics == "transient")
    elif case.physics == "electric":
        physics = _electric(case, VOLTAGE)
    elif case.physics == "solid":
        physics = _solid(case)
    else:
        physics = _electric(case, JOULE_VOLTAGE) + _heat(case)
    couplings = (
        "\ncouplings:\n  joule:\n    type: joule_heating\n"
        "    physics: {electric: electric, heat: heat}\n"
        if case.physics == "joule"
        else ""
    )
    return (
        "schema_version: 1\n"
        f"name: perf_{case.physics}\n"
        f"description: Performance series case {case.key} (ADR 0055).\n\n"
        f"{_geometry(case)}\n{_materials(case)}\nphysics:\n{physics}{couplings}\n{_study(case)}"
    )

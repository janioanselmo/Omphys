"""Heat and species carried by a velocity that ``laminar_flow`` solves (ADR 0063).

One way: the flow is solved first, the advection reads ``velocity_x``, ``velocity_y``.

- **Exact flow, the same result:** Poiseuille flow is in the discrete space, so the
  temperature and the concentration equal those of the parabola given as an expression,
  in one stationary step and in a transient step after the flow's.
- **Analytic, a pipe with a uniform wall flux** (axisymmetric; Shah and London 1978,
  *Laminar Flow Forced Convection in Ducts*): developed flow, T = A z + (q R / k)
  (s^2 - s^4 / 4) with s = r / R and A = 2 q / (rho c_p U R); Nusselt number 48/11.
- **Manufactured, on Kovasznay flow** (an exact Navier-Stokes solution that is not in the
  discrete space): L2 rates 2 for P1 and 3 for P2, temperature and concentration.
- **Manufactured, on a potential flow**, in 3D and axisymmetric: the gradient of a harmonic
  function has no viscous force and Bernoulli's pressure balances the inertia, so it is an
  exact Navier-Stokes solution too, and not in the discrete space. The same rates. The inertia
  changes only the pressure here, so the pressure is compared too (rate 2 for its P1).
- **Conservation in an entrance flow**, whose discrete divergence is zero only against
  the pressure space: a uniform concentration stays uniform and the energy balance closes,
  at round-off with P1 on P2-P1 and P2 on P3-P2; P2 on P2-P1 is only close, and the run
  notes it.
- **Conjugate:** the flow on part of the regions, the temperature on all of them.
- What is refused.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

Writer = Callable[[str, str], Path]

COMPUTED = "velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}"
PARABOLA = '{expression: "6[mm/s]*(y/1[cm])*(1 - y/1[cm])"}'
STATIONARY = "{type: stationary}"

CHANNEL = """\
schema_version: 2
name: {name}
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: rectangle
    size: [4 cm, 1 cm]
    sides: {{inlet: xmin, outlet: xmax, walls: [ymin, ymax]}}
mesh: {{max_size: {max_size} mm}}
materials:
  water:
    regions: fluid
    properties:
      density: 1000 kg/m^3
      dynamic_viscosity: 1 mPa*s
      thermal_conductivity: 0.6 W/(m*K)
      heat_capacity: 4180 J/(kg*K)
      diffusivity: 1e-7 m^2/s
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    initial: {{temperature: 300 K}}
    boundary_conditions:
      - {{type: temperature, boundaries: inlet, temperature: 300 K}}
      - {{type: heat_flux, boundaries: walls, heat_flux: 1000 W/m^2}}
    sources:
      - {{type: advection, {velocity}}}
  species:
    type: species_transport
    discretization: {{degree: {degree}}}
    initial: {{concentration: 0 mol/m^3}}
    boundary_conditions:
      - {{type: concentration, boundaries: inlet, concentration: {fed}}}
      - {{type: outflow, boundaries: outlet}}
    sources:
      - {{type: advection, {velocity}}}
  flow:
    type: laminar_flow
    discretization: {{degree: {flow_degree}}}
    boundary_conditions:
      - {{type: inlet_velocity, boundaries: inlet, normal_velocity: {inlet}}}
      - {{type: outlet, boundaries: outlet}}
      - {{type: wall, boundaries: walls}}
studies:
  main: {{steps: [{steps}]}}
"""


def _channel(name: str, **changes: Any) -> str:
    values: dict[str, Any] = {
        "max_size": 2.5,
        "degree": 1,
        "flow_degree": 2,
        "velocity": COMPUTED,
        "fed": "5 mol/m^3",
        "inlet": PARABOLA,
        "steps": STATIONARY,
        **changes,
    }
    return CHANNEL.format(name=name, **values)


def _run(path: Path, out: Path) -> tuple[dict[tuple[str, str], float], dict[str, Any], str]:
    """Run a model; return the boundary quantities, the ranges of the fields and the manifest."""
    from mpi4py import MPI

    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    comm = MPI.COMM_WORLD
    comm.barrier()
    manifest = (out / "manifest.json").read_text(encoding="utf-8") if comm.rank == 0 else None
    quantities = {(q.name, q.boundary): q.value for q in report.result.boundary_quantities}
    fields = {f.name: (f.minimum, f.maximum) for f in report.result.fields}
    print(path.stem, fields, quantities)
    return quantities, fields, str(comm.bcast(manifest, root=0))


def _energy(quantities: dict[tuple[str, str], float]) -> float:
    """Heat and enthalpy that leave through all the boundaries, in W per metre of depth."""
    return sum(v for (name, _), v in quantities.items() if name in ("heat_flow", "enthalpy_flow"))


@pytest.mark.parametrize(
    "steps",
    [
        STATIONARY,
        "{type: stationary, physics: [flow]}, {type: transient, physics: [heat, species], "
        "span: {end: 4 s, step: 1 s}}",
    ],
    ids=["one_stationary_step", "transient_after_the_flow"],
)
@pytest.mark.parametrize("degree", [1, 2])
def test_exact_flow_carries_as_the_given_velocity(
    degree: int, steps: str, write_model: Writer, shared_dir: Path
) -> None:
    fed = '{expression: "5[mol/m^3]*(1 + y/1[cm])"}'
    found = []
    for name, velocity in (("computed", COMPUTED), ("given", f"velocity_x: {PARABOLA}")):
        text = _channel(name, degree=degree, velocity=velocity, fed=fed, steps=steps)
        found.append(_run(write_model(name, text), shared_dir / name)[:2])
    (q, fields), (q_given, fields_given) = found
    for field in ("temperature", "concentration"):
        assert fields[field] == pytest.approx(fields_given[field], rel=1e-9)
    for (name, boundary), value in q_given.items():
        if name in ("heat_flow", "enthalpy_flow", "molar_flow"):
            scale = max(abs(v) for (n, _), v in q_given.items() if n == name)
            assert q[(name, boundary)] == pytest.approx(value, abs=1e-9 * scale)


# --------------------------------------------------------------------------- pipe

RHO_CP, K = 1000.0 * 4180.0, 0.6  # J/(m^3 K), W/(m K)
RADIUS, PIPE, MEAN, FLUX = 0.01, 0.04, 5e-4, 100.0  # m, m, m/s, W/m^2
SLOPE = 2 * FLUX / (RHO_CP * MEAN * RADIUS)  # K/m
SCALE = FLUX * RADIUS / K  # K

PIPE_MODEL = f"""\
schema_version: 2
name: pipe
geometry:
  space: 2d_axisymmetric
  regions: [fluid]
  boundaries: [inlet, outlet, wall]
  source:
    primitive: rectangle
    size: [1 cm, 4 cm]
    sides: {{inlet: ymin, outlet: ymax, wall: xmax}}
mesh: {{max_size: MAX_SIZE mm}}
materials:
  water:
    regions: fluid
    properties:
      density: 1000 kg/m^3
      dynamic_viscosity: 1 mPa*s
      thermal_conductivity: 0.6 W/(m*K)
      heat_capacity: 4180 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - type: inlet_velocity
        boundaries: inlet
        normal_velocity: {{expression: "1[mm/s]*(1 - (r/1[cm])^2)"}}
      - {{type: outlet, boundaries: outlet}}
      - {{type: wall, boundaries: wall}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - type: temperature
        boundaries: inlet
        temperature: {{expression: "{SCALE!r}[K]*((r/1[cm])^2 - (r/1[cm])^4/4)"}}
      - {{type: heat_flux, boundaries: wall, heat_flux: {FLUX} W/m^2}}
      - {{type: heat_flux, boundaries: outlet, heat_flux: {K * SLOPE!r} W/m^2}}
    sources:
      - type: advection
        velocity_r: {{expression: velocity_r}}
        velocity_z: {{expression: velocity_z}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def test_nusselt_number_of_a_pipe_with_uniform_wall_flux(
    write_model: Writer, shared_dir: Path
) -> None:
    errors, walls = [], []
    for size in (2, 1):
        name = f"pipe{size}"
        path = write_model(name, PIPE_MODEL.replace("MAX_SIZE", str(size)))
        q, fields, _ = _run(path, shared_dir / name)
        rate = math.pi * RADIUS**2 * MEAN
        assert q[("volumetric_flow", "outlet")] == pytest.approx(rate, rel=1e-8)
        wall = fields["temperature"][1]  # hottest: the wall at the outlet
        walls.append(abs(wall / (SLOPE * PIPE + 0.75 * SCALE) - 1))
        bulk = q[("enthalpy_flow", "outlet")] / (RHO_CP * rate)
        nusselt = 2 * FLUX * RADIUS / (K * (wall - bulk))
        errors.append(abs(nusselt / (48 / 11) - 1))
        assert abs(_energy(q)) < 1e-9 * FLUX * 2 * math.pi * RADIUS * PIPE
    print("relative errors: Nusselt number", errors, "wall temperature", walls)
    for coarse, fine in (errors, walls):
        assert fine < 1e-4
        assert fine < coarse / 4


# ------------------------------------------------------------------- manufactured

LAMBDA = 20 - math.sqrt(400 + 4 * math.pi**2)  # 1/m, Kovasznay flow at Re = 40
E = f"exp({LAMBDA!r}*(x/1[m] - 0.5))"
TURN = "2*pi*(y/1[m] - 0.5)"
U = f"(1 - {E}*cos({TURN}))"
V = f"({LAMBDA / (2 * math.pi)!r}*{E}*sin({TURN}))"
WAVE = "sin(pi*x/1[m])*cos(pi*y/1[m])"
DIFFUSIVITY = 0.05  # m^2/s, of the heat (rho c_p = 1 J/(m^3 K)) and of the species
SOURCE = (
    f"({U}*pi*cos(pi*x/1[m])*cos(pi*y/1[m]) - {V}*pi*sin(pi*x/1[m])*sin(pi*y/1[m]) "
    f"+ {2 * DIFFUSIVITY}*pi^2*{WAVE})"
)

MANUFACTURED = f"""\
schema_version: 2
name: manufactured
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [all]
  source: {{primitive: rectangle, size: [1.5 m, 2 m], sides: {{all: [xmin, xmax, ymin, ymax]}}}}
mesh: {{max_size: MAX_SIZE m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 0.025 Pa*s
      thermal_conductivity: {DIFFUSIVITY} W/(m*K)
      heat_capacity: 1 J/(kg*K)
      diffusivity: {DIFFUSIVITY} m^2/s
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - type: inlet_velocity
        boundaries: all
        velocity_x: {{expression: "1[m/s]*{U}"}}
        velocity_y: {{expression: "1[m/s]*{V}"}}
  heat:
    type: heat_transfer
    discretization: {{degree: DEGREE}}
    boundary_conditions:
      - {{type: temperature, boundaries: all, temperature: {{expression: "1[K]*(2 + {WAVE})"}}}}
    sources:
      - {{type: advection, {COMPUTED}}}
      - {{type: heat_source, power_density: {{expression: "1[W/m^3]*{SOURCE}"}}}}
  species:
    type: species_transport
    discretization: {{degree: DEGREE}}
    boundary_conditions:
      - type: concentration
        boundaries: all
        concentration: {{expression: "1[mol/m^3]*(2 + {WAVE})"}}
    sources:
      - {{type: advection, {COMPUTED}}}
      - {{type: species_source, production_rate: {{expression: "1[mol/(m^3*s)]*{SOURCE}"}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output:
  region_integrals:
    heat_error: {{expression: "(temperature/1[K] - 2 - {WAVE})^2"}}
    species_error: {{expression: "(concentration/1[mol/m^3] - 2 - {WAVE})^2"}}
"""


@pytest.mark.parametrize("degree", [1, 2])
def test_manufactured_fields_on_kovasznay_flow(
    degree: int, write_model: Writer, shared_dir: Path
) -> None:
    errors: dict[str, list[float]] = {"heat_error": [], "species_error": []}
    for size in (0.1, 0.05):
        name = f"manufactured{degree}_{int(1000 * size)}"
        text = MANUFACTURED.replace("MAX_SIZE", str(size)).replace("DEGREE", str(degree))
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        for quantity in report.result.region_quantities:
            if quantity.region is None:
                errors[quantity.name].append(math.sqrt(quantity.value))
    rates = {name: math.log2(coarse / fine) for name, (coarse, fine) in errors.items()}
    print(f"degree {degree}: errors {errors}, rates {rates}")
    for rate in rates.values():
        assert rate > degree + 0.85  # P2 species: 3.26, still above the 3 of theory
    heat, species = errors["heat_error"][1], errors["species_error"][1]
    assert species == pytest.approx(heat, rel=0.1)  # the same equation, in two forms


# Potential flows u = grad(phi), in m/s, and a wave W with its Laplacian; c = T = 2 + W.
# 3D: phi = exp(x) sin(0.6 y) sin(0.8 z) / 2, harmonic because 0.6^2 + 0.8^2 = 1.
# Axisymmetric: phi = (z^4 - 3 z^2 r^2 + 3 r^4 / 8) / 8, the harmonic polynomial of degree 4; its
# u_r is zero on the axis. W = (1 - r^2)^2 cos(pi z) is flat there, so the axis has no condition.
X, Y, Z, R = "(x/1[m])", "(y/1[m])", "(z/1[m])", "(r/1[m])"
POTENTIAL: dict[str, dict[str, Any]] = {
    "3d": {
        "source": "{primitive: box, size: [1 m, 1 m, 1 m], "
        "sides: {all: [xmin, xmax, ymin, ymax, zmin, zmax]}}",
        "velocity": {
            "x": f"0.5*exp({X})*sin(0.6*{Y})*sin(0.8*{Z})",
            "y": f"0.3*exp({X})*cos(0.6*{Y})*sin(0.8*{Z})",
            "z": f"0.4*exp({X})*sin(0.6*{Y})*cos(0.8*{Z})",
        },
        "wave": f"sin(pi*{X})*cos(pi*{Y})*cos(pi*{Z})",
        "slopes": {
            "x": f"pi*cos(pi*{X})*cos(pi*{Y})*cos(pi*{Z})",
            "y": f"(-pi)*sin(pi*{X})*sin(pi*{Y})*cos(pi*{Z})",
            "z": f"(-pi)*sin(pi*{X})*cos(pi*{Y})*sin(pi*{Z})",
        },
        "laplacian": f"(-3)*pi^2*sin(pi*{X})*cos(pi*{Y})*cos(pi*{Z})",
        "sizes": (1 / 4, 1 / 6),
    },
    "2d_axisymmetric": {
        "source": "{primitive: rectangle, size: [1 m, 1 m], sides: {all: [xmax, ymin, ymax]}}",
        "velocity": {
            "r": f"(1.5*{R}^3 - 6*{Z}^2*{R})/8",
            "z": f"(4*{Z}^3 - 6*{Z}*{R}^2)/8",
        },
        "wave": f"(1 - {R}^2)^2*cos(pi*{Z})",
        "slopes": {
            "r": f"(-4)*{R}*(1 - {R}^2)*cos(pi*{Z})",
            "z": f"(-pi)*(1 - {R}^2)^2*sin(pi*{Z})",
        },
        "laplacian": f"(16*{R}^2 - 8 - pi^2*(1 - {R}^2)^2)*cos(pi*{Z})",
        "sizes": (1 / 12, 1 / 24),
    },
}


def _on_potential_flow(space: str, degree: int, size: float) -> str:
    """Heat and a species on the potential flow of ``space``, their sources written by hand."""
    case = POTENTIAL[space]
    given = "".join(
        f'        velocity_{axis}: {{expression: "1[m/s]*({value})"}}\n'
        for axis, value in case["velocity"].items()
    )
    read = ", ".join(
        f"velocity_{axis}: {{expression: velocity_{axis}}}" for axis in case["slopes"]
    )
    carried = " + ".join(f"({u})*({case['slopes'][a]})" for a, u in case["velocity"].items())
    made = f"{carried} - {DIFFUSIVITY}*({case['laplacian']})"
    # Bernoulli: p + |u|^2 / 2 is a constant (1 kg/m^3), whatever the level of the pressure is.
    head = f"pressure/1[Pa] + ({' + '.join(f'({u})^2' for u in case['velocity'].values())})/2"
    return f"""\
schema_version: 2
name: potential
geometry:
  space: {space}
  regions: [fluid]
  boundaries: [all]
  source: {case["source"]}
mesh: {{max_size: {size!r} m}}
materials:
  m:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 0.05 Pa*s
      thermal_conductivity: {DIFFUSIVITY} W/(m*K)
      heat_capacity: 1 J/(kg*K)
      diffusivity: {DIFFUSIVITY} m^2/s
physics:
  flow:
    type: laminar_flow
    boundary_conditions:
      - type: inlet_velocity
        boundaries: all
{given}  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - type: temperature
        boundaries: all
        temperature: {{expression: "1[K]*(2 + {case["wave"]})"}}
    sources:
      - {{type: advection, {read}}}
      - {{type: heat_source, power_density: {{expression: "1[W/m^3]*({made})"}}}}
  species:
    type: species_transport
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - type: concentration
        boundaries: all
        concentration: {{expression: "1[mol/m^3]*(2 + {case["wave"]})"}}
    sources:
      - {{type: advection, {read}}}
      - {{type: species_source, production_rate: {{expression: "1[mol/(m^3*s)]*({made})"}}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output:
  region_integrals:
    heat_error: {{expression: "(temperature/1[K] - 2 - {case["wave"]})^2"}}
    species_error: {{expression: "(concentration/1[mol/m^3] - 2 - {case["wave"]})^2"}}
    head: {{expression: "{head}"}}
    head_squared: {{expression: "({head})^2"}}
"""


@pytest.mark.parametrize("space", list(POTENTIAL))
@pytest.mark.parametrize("degree", [1, 2])
def test_manufactured_fields_on_a_potential_flow(
    degree: int, space: str, write_model: Writer, shared_dir: Path
) -> None:
    """Manufactured solution: the order of the elements, with the flow solved and not given."""
    errors: dict[str, list[float]] = {"heat_error": [], "species_error": [], "pressure": []}
    volume = 1.0 if space == "3d" else math.pi  # m^3
    sizes = POTENTIAL[space]["sizes"]
    for size in sizes:
        name = f"potential_{space}_{degree}_{round(1 / size)}"
        report = run(write_model(name, _on_potential_flow(space, degree, size)), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        found = {q.name: q.value for q in report.result.region_quantities if q.region is None}
        for field in ("heat_error", "species_error"):
            errors[field].append(math.sqrt(found[field]))
        errors["pressure"].append(math.sqrt(found["head_squared"] - found["head"] ** 2 / volume))
    ratio = math.log(sizes[0] / sizes[1])
    rates = {name: math.log(coarse / fine) / ratio for name, (coarse, fine) in errors.items()}
    print(f"potential flow {space} P{degree}: errors {errors}, rates {rates}")
    assert rates["heat_error"] == pytest.approx(degree + 1, abs=0.3)
    assert rates["species_error"] == pytest.approx(degree + 1, abs=0.3)
    assert rates["pressure"] > 1.7  # coarse meshes may still fall faster than the order 2


# ------------------------------------------------------------------- conservation

HEAT_FED = 80.0  # W/m: 1000 W/m^2 on two walls of 4 cm


@pytest.mark.parametrize(("degree", "flow_degree"), [(1, 2), (2, 3)])
def test_entrance_flow_conserves_and_keeps_a_uniform_state(
    degree: int, flow_degree: int, write_model: Writer, shared_dir: Path
) -> None:
    name = f"entrance{degree}"
    text = _channel(name, degree=degree, flow_degree=flow_degree, inlet="1 mm/s")
    q, fields, manifest = _run(write_model(name, text), shared_dir / name)
    assert fields["concentration"] == pytest.approx((5, 5), rel=1e-10)  # SUPG on
    molar = [v for (n, _), v in q.items() if n == "molar_flow"]
    assert abs(sum(molar)) < 1e-10 * max(molar)
    assert abs(_energy(q)) < 1e-9 * HEAT_FED
    assert "whose divergence is zero only against" not in manifest


DIFFUSIVE = "      diffusivity: 1e-7 m^2/s\n      heat_capacity"


def _species(boundaries: str, velocity: str, regions: str = "") -> str:
    """A species fed at 5 mol/m^3 at the inlet and carried by the flow."""
    return f"""\
  species:
    type: species_transport
    {f"regions: [{regions}]" if regions else ""}
    initial: {{concentration: 0 mol/m^3}}
    boundary_conditions:
      - {{type: concentration, boundaries: inlet, concentration: 5 mol/m^3}}
      - {{type: outflow, boundaries: {boundaries}}}
    sources:
      - {{type: advection, {"regions: [fluid], " if "slab" in regions else ""}{velocity}}}
studies:"""


def test_a_uniform_concentration_in_a_pipe(write_model: Writer, shared_dir: Path) -> None:
    """Axisymmetric, entrance flow: the divergence has u_r / r too."""
    text = PIPE_MODEL.replace("MAX_SIZE", "2.5")
    text = text.replace("      heat_capacity", DIFFUSIVE)
    text = text.replace('{expression: "1[mm/s]*(1 - (r/1[cm])^2)"}', "0.5 mm/s")
    velocity = "velocity_r: {expression: velocity_r}, velocity_z: {expression: velocity_z}"
    text = text.replace("studies:", _species("outlet", velocity))
    q, fields, _ = _run(write_model("pipe_species", text), shared_dir / "pipe_species")
    assert fields["concentration"] == pytest.approx((5, 5), rel=1e-10)
    molar = [v for (n, _), v in q.items() if n == "molar_flow"]
    assert abs(sum(molar)) < 1e-10 * max(molar)


def test_too_high_a_degree_is_noted(write_model: Writer, shared_dir: Path) -> None:
    path = write_model("entrance_high", _channel("entrance_high", degree=2, inlet="1 mm/s"))
    q, fields, manifest = _run(path, shared_dir / "entrance_high")
    low, high = fields["concentration"]
    assert 0.01 < max(5 - low, high - 5) / 5 < 0.2  # what the note is about: 11 % when written
    molar = [v for (n, _), v in q.items() if n == "molar_flow"]
    assert abs(sum(molar)) < 1e-10 * max(molar)  # the conservative form, at any degree
    assert 1e-6 * HEAT_FED < abs(_energy(q)) < 1e-2 * HEAT_FED
    notes = [
        n for n in json.loads(manifest)["engine"]["notes"] if "whose divergence is zero only" in n
    ]
    assert len(notes) == 2
    assert "degree 1 here, or 3 for the velocity" in notes[0]
    assert sorted(notes) == sorted(w.message for w in validate(path).warnings)


@pytest.mark.parametrize("cell", ["triangle", "quadrilateral", "tetrahedron", "hexahedron"])
def test_the_degree_the_note_reads_is_that_of_the_model(cell: str) -> None:
    """The note reads the degree of the velocity from its element, the validation from the model.

    On quadrilaterals and hexahedra too, which no mesh of the core has yet: the element of
    degree 2 holds x^2 y^2 there, but its ``embedded_superdegree`` is 2.
    """
    import basix.ufl

    size = 2 if cell in ("triangle", "quadrilateral") else 3
    for degree in (2, 3):
        element = basix.ufl.element("Lagrange", cell, degree, shape=(size,))
        assert element.embedded_superdegree == degree


# ---------------------------------------------------------------------- conjugate

CONJUGATE = """\
schema_version: 2
name: conjugate
geometry:
  space: 2d
  regions: [fluid, slab]
  boundaries: [inlet, outlet, bottom, top]
  interfaces:
    wet: {between: [fluid, slab]}
  source:
    shapes:
      duct: {primitive: rectangle, size: [4 cm, 1 cm]}
      plate: {primitive: rectangle, size: [4 cm, 0.2 cm], origin: [0 cm, 1 cm]}
    regions: {fluid: duct, slab: plate}
    boundaries: {inlet: duct.xmin, outlet: duct.xmax, bottom: duct.ymin, top: plate.ymax}
mesh: {max_size: 2 mm}
materials:
  water:
    regions: fluid
    properties:
      density: 1000 kg/m^3
      dynamic_viscosity: 1 mPa*s
      thermal_conductivity: 0.6 W/(m*K)
      heat_capacity: 4180 J/(kg*K)
  steel:
    regions: slab
    properties:
      density: 7800 kg/m^3
      thermal_conductivity: 15 W/(m*K)
      heat_capacity: 500 J/(kg*K)
physics:
  flow:
    type: laminar_flow
    regions: [fluid]
    boundary_conditions:
      - {type: inlet_velocity, boundaries: inlet, normal_velocity: PARABOLA}
      - {type: outlet, boundaries: outlet}
      - {type: wall, boundaries: [bottom, wet]}
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: inlet, temperature: 300 K}
      - {type: heat_flux, boundaries: top, heat_flux: 1000 W/m^2}
    sources:
      - {type: advection, regions: [fluid], VELOCITY}
studies:
  main: {steps: [{type: stationary}]}
"""


def test_flow_on_part_of_the_regions(write_model: Writer, shared_dir: Path) -> None:
    found = []
    text = CONJUGATE.replace("PARABOLA", PARABOLA)
    for name, velocity in (("conj", COMPUTED), ("conj_given", f"velocity_x: {PARABOLA}")):
        path = write_model(name, text.replace("VELOCITY", velocity))
        found.append(_run(path, shared_dir / name))
    (q, fields, manifest), (_, fields_given, _) = found
    assert fields["temperature"] == pytest.approx(fields_given["temperature"], rel=1e-9)
    total = sum(
        q[(n, b)]
        for n in ("heat_flow", "enthalpy_flow")
        for b in ("inlet", "outlet", "bottom", "top")
    )
    assert abs(total) < 1e-9 * HEAT_FED
    assert "largest cell Péclet number" in " ".join(json.loads(manifest)["engine"]["notes"])


def test_a_species_with_the_flow_on_part_of_its_regions(
    write_model: Writer, shared_dir: Path
) -> None:
    """The slab holds the species at rest; its end has the ``outflow`` condition too."""
    text = CONJUGATE.replace("PARABOLA", "1 mm/s").replace("VELOCITY", COMPUTED)
    text = text.replace("      heat_capacity", DIFFUSIVE)
    text = text.replace("bottom, top]", "bottom, top, end]", 1)
    text = text.replace("outlet: duct.xmax", "outlet: duct.xmax, end: plate.xmax")
    text = text.replace("studies:", _species("[outlet, end]", COMPUTED, "fluid, slab"))
    q, fields, _ = _run(write_model("conj_species", text), shared_dir / "conj_species")
    assert fields["concentration"] == pytest.approx((5, 5), rel=1e-9)
    molar = {b: v for (n, b), v in q.items() if n == "molar_flow"}
    assert abs(sum(molar.values())) < 1e-9 * molar["outlet"]
    assert abs(molar["end"]) < 1e-9 * molar["outlet"]


# ------------------------------------------------------------------------ refusals


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"velocity": "velocity_x: {expression: velocity}, velocity_y: 0 m/s"},
            "is a vector, a number is needed; read a component (velocity_x, velocity_y)",
        ),
        (
            {"velocity": 'velocity_x: {expression: "velocity + 1[m/s]"}, velocity_y: 0 m/s'},
            "uses a vector, a number is needed; read a component (velocity_x, velocity_y)",
        ),
        (
            {"steps": "{type: transient, scheme: crank_nicolson, span: {end: 2 s, step: 1 s}}"},
            "choose backward_euler or bdf2",
        ),
    ],
    ids=["whole_vector", "vector_in_a_sum", "averaged_pressure"],
)
def test_refusals(
    changes: dict[str, str], message: str, write_model: Writer, shared_dir: Path
) -> None:
    text = _channel("refused", **changes)
    if "transient" in changes.get("steps", ""):
        text = text.replace(
            "type: laminar_flow", "type: laminar_flow\n    initial: {velocity: 0 m/s}"
        )
    report = run(write_model("refused", text), shared_dir / "refused")
    assert not report.ok
    assert message in " ".join(str(p) for p in report.problems)

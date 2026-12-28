"""Salt in water beside a warm wall: a layer much thinner than that of the heat (ADR 0063).

A vertical plate, warm and with a dissolved species on it, both lifting the fluid with the same
force. Prandtl number 7, Schmidt number 700: the Lewis number is 100 and the species keeps to a
layer about six times thinner than that of the heat, meshed by a refinement at the plate.

**Reference.** The boundary layer of Ostrach (NACA Report 1111, 1953,
<https://ntrs.nasa.gov/citations/19930092147>) with a second scalar. With
``eta = (Gr_x / 4)^(1/4) y / x``, the velocity along the plate ``4 nu / x (Gr_x / 4)^(1/2) F'``,
the temperature ``H`` and the concentration ``C`` between 1 at the plate and 0 far from it::

    F''' + 3 F F'' - 2 F'^2 + H + C = 0,   H'' + 3 Pr F H' = 0,   C'' + 3 Sc F C' = 0

The equations are integrated here, and give the values of Ostrach's table I without the species.
The model starts at a height where the layer is already there: its profiles come in below, and
what the layer draws comes in from the side. A boundary layer is the limit of a large Grashof
number, so the two differ also on the finest mesh. With cells of 20, 10, 7 (the size here) and
4 mm at the plate, the flow of the species out of it is 7.0, 1.1, 0.6 and 0.3 % too large; those
of heat and the drag are within 0.1 % on the last three.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import pytest

from omphys.interfaces.api import RunReport

pytestmark = pytest.mark.integration

np = pytest.importorskip("numpy")

Solve = Callable[[str, str], tuple[RunReport, dict[str, Any]]]

PRANDTL, SCHMIDT = 7.0, 700.0


@dataclass(frozen=True)
class Layer:
    """The similar solution at the points ``eta``; ``stream`` is F and ``speed`` is F'."""

    eta: Any
    stream: Any
    speed: Any
    warm: Any
    salt: Any
    slopes: tuple[float, float, float]
    """At the plate: F'', -H' and -C'."""


def _similar(prandtl: float, schmidt: float, lift: float, reach: float = 12.0) -> Layer:
    """Integrate the equations, ``lift`` the ratio of the species' buoyancy to the heat's.

    The scalars by quadrature for a given F, then F' by finite differences for given scalars,
    in turn.
    """
    eta = reach * np.linspace(0, 1, 401) ** 2
    h = np.diff(eta)
    inner = np.arange(1, len(eta) - 1)
    left, right = h[:-1], h[1:]

    def integral(values: Any) -> Any:
        return np.concatenate([[0.0], np.cumsum((values[1:] + values[:-1]) / 2 * h)])

    def scalar(stream: Any, number: float) -> tuple[Any, float]:
        area = integral(np.exp(-3 * number * integral(stream)))
        return 1 - area / area[-1], 1 / area[-1]

    speed = 0.5 * eta * np.exp(-eta)
    for _ in range(100):
        stream = integral(speed)
        (warm, heat), (salt, mass) = scalar(stream, prandtl), scalar(stream, schmidt)
        carried = 3 * stream[inner]
        matrix = np.zeros((len(eta), len(eta)))
        matrix[0, 0] = matrix[-1, -1] = 1.0
        matrix[inner, inner - 1] = (2 - carried * right) / (left * (left + right))
        matrix[inner, inner + 1] = (2 + carried * left) / (right * (left + right))
        matrix[inner, inner] = (carried * (right - left) - 2) / (left * right) - 2 * speed[inner]
        load = np.zeros(len(eta))
        load[inner] = -(warm + lift * salt)[inner]
        change = np.linalg.solve(matrix, load) - speed
        speed = speed + change / 2
        if np.abs(change).max() < 1e-10:
            break
    # F' at the plate, of second order: F''(0) from F' = F''(0) eta - (1 + lift) eta^2 / 2
    shear = speed[1] / eta[1] + (1 + lift) * eta[1] / 2
    return Layer(eta, integral(speed), speed, warm, salt, (float(shear), float(heat), float(mass)))


@pytest.mark.parametrize(
    ("prandtl", "shear", "heat"), [(1, 0.6421, 0.5671), (10, 0.4192, 1.1694), (100, 0.2517, 2.191)]
)
def test_the_reference_gives_the_published_table(
    prandtl: float, shear: float, heat: float
) -> None:
    """Table I of the report, printed to four digits."""
    found = _similar(prandtl, 1.0, 0.0, reach=24.0 if prandtl > 50 else 14.0).slopes
    print(f"Pr {prandtl}: F''(0), -H'(0) = {found[:2]} against {shear, heat}")
    assert found[:2] == pytest.approx((shear, heat), rel=5e-4)


# Heights from 1 m, the foot of the plate being at 0, to 2 m; unit density and viscosity. The
# Grashof number is GRASHOF at 1 m, for each of the two buoyancies.
GRASHOF, TOP, WIDTH = 4e4, 1.0, 0.8

PLATE = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [fluid]
  boundaries: [plate, below, above, side]
  source:
    primitive: rectangle
    size: [{width} m, {top} m]
    sides: {{plate: xmin, below: ymin, above: ymax, side: xmax}}
mesh:
  max_size: 0.1 m
  refinements: {{layer: {{boundaries: plate, distance: 0.1 m, size: 0.007 m, transition: 0.4 m}}}}
materials:
  water:
    regions: fluid
    properties:
      density: 1 kg/m^3
      dynamic_viscosity: 1 Pa*s
      heat_capacity: 1 J/(kg*K)
      thermal_conductivity: {conductivity} W/(m*K)
      diffusivity: {diffusivity} m^2/s
physics:
  flow:
    type: laminar_flow
    sources:
      - type: body_force
        force_density_y:
          expression: "{grashof}[N/m^3]*(temperature/1[K] + salt/1[mol/m^3])"
    boundary_conditions:
      - {{type: wall, boundaries: plate}}
      - {{type: inlet_velocity, boundaries: below, velocity_x: {across}, velocity_y: {along}}}
      - type: inlet_velocity
        boundaries: side
        velocity_x: {{expression: "{drawn}[m/s]*(1 + y/1[m])^(-0.25)"}}
        velocity_y: 0 m/s
      - {{type: outlet, boundaries: above}}
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    sources: [{{type: advection, {carried}}}]
    boundary_conditions:
      - {{type: temperature, boundaries: plate, temperature: 1 K}}
      - {{type: temperature, boundaries: side, temperature: 0 K}}
      - {{type: temperature, boundaries: below, temperature: {warm}}}
  species:
    type: species_transport
    field: salt
    discretization: {{degree: 2}}
    sources: [{{type: advection, {carried}}}]
    boundary_conditions:
      - {{type: concentration, boundaries: plate, concentration: 1 mol/m^3}}
      - {{type: concentration, boundaries: side, concentration: 0 mol/m^3}}
      - {{type: concentration, boundaries: below, concentration: {salt}}}
      - {{type: outflow, boundaries: above}}
studies:
  main: {{steps: [{{type: stationary, {strategy}}}]}}
output: {{formats: []}}
"""


def _table(x: Sequence[float], values: Sequence[float], unit: str) -> str:
    places = ", ".join(f"{a:.6g} m" for a in x)
    given = ", ".join(f"{b:.7g} {unit}" for b in values)
    return f"{{table: {{x: [{places}], value: [{given}]}}}}"


@pytest.mark.parametrize(
    "strategy",
    ["coupling: {tolerance: 1e-6}", "coupling_strategy: monolithic"],
    ids=["segregated", "monolithic"],
)
def test_a_species_in_a_layer_thinner_than_that_of_the_heat(strategy: str, solve: Solve) -> None:
    layer = _similar(PRANDTL, SCHMIDT, 1.0)
    scale = (GRASHOF / 4) ** 0.25  # eta over the distance to the plate, 1 m above its foot
    eta = np.concatenate([np.linspace(0, 1, 21), np.linspace(1.1, 3, 20), np.linspace(3.5, 8, 10)])
    near = np.append(np.linspace(0, 0.9, 31), 1.2)

    def at(values: Any, points: Any = eta) -> Any:
        return np.interp(points, layer.eta, values)

    text = PLATE.format(
        width=WIDTH,
        top=TOP,
        grashof=GRASHOF,
        conductivity=1 / PRANDTL,
        diffusivity=1 / SCHMIDT,
        carried="velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}",
        along=_table(eta / scale, 4 * scale**2 * at(layer.speed), "m/s"),
        across=_table(eta / scale, scale * (eta * at(layer.speed) - 3 * at(layer.stream)), "m/s"),
        drawn=-3 * scale * layer.stream[-1],
        warm=_table(eta / scale, at(layer.warm), "K"),
        salt=_table(near / scale, [*at(layer.salt, near[:-1]), 0.0], "mol/m^3"),
        strategy=strategy,
    )
    report, _ = solve("plate", text)
    [entry] = report.manifest["engine"]["coupling"]
    assert sorted(entry["groups"][0]) == ["flow", "heat", "species"]
    assert report.result is not None
    found = {q.name: q.value for q in report.result.boundary_quantities if q.boundary == "plate"}
    shear, heat, mass = layer.slopes
    # the local values go with the power -1/4 (what leaves the plate) and 1/4 (the shear) of the
    # height: integrated over the plate
    leaves = scale * (4 / 3) * ((1 + TOP) ** 0.75 - 1)
    exact = {
        "force_y": 4 * scale**3 * shear * 0.8 * ((1 + TOP) ** 1.25 - 1),
        "heat_flow": -heat * leaves / PRANDTL,
        "molar_flow": -mass * leaves / SCHMIDT,
    }
    apart = {name: found[name] / value - 1 for name, value in exact.items()}
    print(f"plate, {strategy}: {apart}, slopes {layer.slopes}, {entry['iterations']} iterations")
    assert abs(apart["force_y"]) < 2e-3
    assert abs(apart["heat_flow"]) < 2e-3
    assert abs(apart["molar_flow"]) < 1e-2

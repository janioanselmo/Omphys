"""Models of several physics with exact solutions, for the adaptive mesh (ADR 0062).

The electric potential is a harmonic function ``V`` times ``volts``, and heats the body:

- **Joule heating.** ``k (T - T0) = -sigma V^2/2``, since ``div(grad(V^2/2)) = |grad V|^2``.
- **Thermal expansion** (plane strain). ``u = grad(phi)`` with
  ``div(grad(phi)) = alpha (1 + nu)/(1 - nu) (T - T0)`` balances with no force.
- **Both ways** (``wiedemann``). With ``sigma(T) = k/(L T)`` and a harmonic ``h``,
  ``T = Tm cos(h)`` and ``V = Tm sqrt(L) sin(h)`` solve both equations.

``corner`` has ``V = r^(2/3) sin(2 phi/3)`` in an L-shaped plate, a singularity that the
temperature does not share; ``edge`` is the same extruded. ``smooth`` has ``V = exp(y) cos(x)``
in a square. ``parts`` has the same ``V`` in four squares, with the heat in three of them only.
``point`` has the potential of a small electrode outside the body, ``V = d/R`` with ``R`` the
distance to it: the gradients are large next to it, and ``phi`` goes with ``log(R)``. It is a
cube, or with ``axis`` a cylinder in an axisymmetric model.

``runaway`` is a bar between two electrodes at 300 K, with ``sigma = sigma0 exp(b (T - 300 K))``.
With a harmonic ``h`` that goes from ``-H`` to ``H``, ``T - 300 K = (2/b) log(cos(h)/cos(H))``
and ``V`` goes with ``tan(h)``. The square of the voltage is ``sin(H)^2`` of the one at which the
temperature has no bound (``fraction``).

With ``timed``, the same fields in a transient step (ADR 0071): the voltage grows as
``sqrt(1/2 + t)``, so the heat, the temperature and the displacement are linear in time, which
backward Euler and Crank-Nicolson follow exactly. Both ways, ``h`` is linear in time, and the
error of the time steps is small only if they are. A heat source holds what the heat capacity,
of 1 J/(m^3 K), takes.

Used by ``run_study.py``, ``run_transient.py`` and by the integration tests of the
multiphysics module.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

from adaptive_cases import CORNER, FILLED, FLAT, GROWING, PART_REGIONS, SOLID, Rounds, to_ufl
from curved_cases import SOURCES as CURVED
from elastic_cases import CUBE, SQUARE, lame
from transient_cases import TransientRounds, measure_in_time

SMOOTH = "exp(y/1[m])*cos(x/1[m])"
POISSON = 0.3
EXPANSION = 1e-5
"""Thermal expansion coefficient, in 1/K."""

LORENZ = 1e-4
MIDDLE = 400.0
"""``L`` (V^2/K^2) and ``Tm`` (K) of the case coupled both ways; ``h`` is ``V/2``."""

DISTANCE = 0.3
"""From the electrode of ``point`` to the body, in m."""

GROWTH = 0.01
"""``b`` of ``runaway``, in 1/K."""

POINT = f"{DISTANCE}/sqrt(x^2/1[m^2] + y^2/1[m^2] + (z/1[m] + {DISTANCE})^2)"
AXIS_POINT = POINT.replace("x^2/1[m^2] + y^2/1[m^2]", "r^2/1[m^2]")
PAIR = {
    "corner": CORNER,
    "edge": CORNER,
    "smooth": SMOOTH,
    "parts": SMOOTH,
    "point": POINT,
    "axis": AXIS_POINT,
    "ring": "log(sqrt(x^2 + y^2)/1[m])",
}
GEOMETRY = {
    "corner": FLAT,
    "edge": SOLID,
    "smooth": SQUARE,
    "point": CUBE,
    "axis": SQUARE.replace("2d", "2d_axisymmetric"),
    "runaway": SQUARE,
    "ring": f"  space: 2d\n  regions: [body]\n  boundaries: [hot, cold]\n"
    f"  source: {CURVED['ring'][2]}\n",
    "parts": FILLED.replace("[outer]", "[outer, rest]").rstrip()
    + "\n      rest: [d.xmax, d.ymin]\n",
}
WALLS = {
    "corner": "outer",
    "edge": "outer",
    "smooth": "left, right, low, high",
    "point": "left, right, low, high, ends",
    "axis": "right, low, high",
    "runaway": "left, right",
    "ring": "hot, cold",
    "parts": "outer, right, top",
}
REGIONS = {"corner": "plate", "edge": "plate", "parts": f"{PART_REGIONS}, fourth"}
COMPONENTS = {"point": "xyz", "axis": "rz"}


@dataclass
class Chain:
    """Data of a run.

    Parameters
    ----------
    case : str
        ``corner``, ``edge``, ``smooth``, ``parts``, ``point``, ``axis``, ``ring`` or
        ``runaway``.
    degrees : tuple of int
        Degree of the elements of the potential, the temperature and the displacement;
        without the last, no solid.
    volts, conductivity, thermal : float
        Factor of the potential, electrical (S/m) and thermal (W/(m K)) conductivities.
    young : float
        Young's modulus, in Pa.
    both_ways : bool
        The ``wiedemann`` case, without ``volts``, ``conductivity`` or a solid.
    strategy : str
        ``segregated`` or ``monolithic``.
    fraction : float
        Of ``runaway``: squared voltage over the largest one with a solution.
    timed : str
        The rest of a transient step; stationary without it. Not for ``runaway``.
    """

    case: str
    degrees: tuple[int, ...] = (1, 1)
    volts: float = 1.0
    conductivity: float = 1.0
    thermal: float = 1.0
    young: float = 1.0
    both_ways: bool = False
    strategy: str = "segregated"
    fraction: float = 0.5
    timed: str = ""

    @property
    def rise(self) -> float:
        """``sigma volts^2 / k``, in K."""
        return self.conductivity * self.volts**2 / self.thermal

    def exact(self) -> dict[str, tuple[str, ...]]:
        """Exact fields, as a model file has them, without their units."""
        if self.case == "runaway":
            end = math.asin(math.sqrt(self.fraction))
            volts, h = math.sqrt(2 / GROWTH), f"({end!r}*(2*x/1[m] - 1))"
            return {
                "electric": (f"{volts * math.cos(end)!r}*tan{h}",),
                "heat": (f"(300 + {2 / GROWTH!r}*log(cos{h}/{math.cos(end)!r}))",),
            }
        shape = PAIR[self.case]
        growth = f"{GROWING}*" if self.timed else ""
        if self.both_ways:
            return {
                "electric": (f"{MIDDLE * math.sqrt(LORENZ)!r}*sin(0.5*{growth}{shape})",),
                "heat": (f"{MIDDLE!r}*cos(0.5*{growth}{shape})",),
            }
        root = f"sqrt({GROWING})*" if self.timed else ""
        found: dict[str, tuple[str, ...]] = {
            "electric": (f"{self.volts!r}*{root}{shape}",),
            "heat": (f"(300 - {self.rise / 2!r}*{growth}({shape})^2)",),
        }
        if len(self.degrees) == 3:  # V^2 = exp(2y) (1 + cos(2x))/2 on ``smooth``
            size = -EXPANSION * (1 + POISSON) / (1 - POISSON) * self.rise / 2
            found["solid"] = tuple(growth + text for text in self._displacement(size))
        return found

    def _displacement(self, size: float) -> tuple[str, ...]:
        if names := COMPONENTS.get(self.case):  # phi = size d^2 log(R)
            shape = PAIR[self.case]
            return tuple(
                f"({size!r})*({shape})^2*({x}/1[m]{f' + {DISTANCE}' if x == 'z' else ''})"
                for x in names
            )
        x, y, wave = "x/1[m]", "y/1[m]", "exp(2*y/1[m])"
        return (
            f"({-size / 4!r})*({y})*{wave}*sin(2*{x})",
            f"({size / 4!r})*{wave}*(1 + cos(2*{x})*({y} + 0.5))",
        )

    def stored(self) -> str:
        """Rate of the temperature of a ``timed`` case, in K/s."""
        shape = PAIR[self.case]
        if self.both_ways:
            return f"{-MIDDLE / 2!r}*{shape}*sin(0.5*{GROWING}*{shape})"
        return f"{-self.rise / 2!r}*({shape})^2"


def chain_text(chain: Chain, size: float, settings: str) -> str:
    """Write the model file of a chain; ``settings`` go in ``mesh.adaptive``."""
    exact = chain.exact()
    regions = REGIONS.get(chain.case, "body")
    sigma = f"{chain.conductivity!r} S/m"
    k = chain.thermal
    if chain.both_ways:
        cold = "if(temperature < 100[K], 100[K], temperature)"  # Newton starts from zero
        sigma = f'{{expression: "{k / LORENZ!r}[S*K/m]/{cold}"}}'
    if chain.case == "runaway":
        most = 300 + (0.3 - math.log(1 - chain.fraction)) / GROWTH  # above every exact value
        warm = f"if(temperature > {most!r}[K], {most!r}[K], temperature)"  # holds Newton back
        sigma = f'{{expression: "1[S/m]*exp({GROWTH}[1/K]*({warm} - 300[K]))"}}'
    lines = [
        "schema_version: 1",
        "name: chain",
        "geometry:",
        GEOMETRY[chain.case].rstrip(),
        f"mesh: {{max_size: {size} m, adaptive: {{{settings}}}}}",
        "materials:",
        "  m:",
        f"    regions: [{regions}]",
        "    properties:",
        f"      electrical_conductivity: {sigma}",
        f"      thermal_conductivity: {k!r} W/(m*K)",
        f"      youngs_modulus: {chain.young!r} Pa",
        f"      poissons_ratio: {POISSON}",
        f"      thermal_expansion_coefficient: {EXPANSION} 1/K",
        *(["      density: 1 kg/m^3", "      heat_capacity: 1 J/(kg*K)"] if chain.timed else []),
        "physics:",
    ]
    kinds = {
        "electric": ("electric_currents", "electric_potential", ("electric_potential",), "V"),
        "heat": ("heat_transfer", "temperature", ("temperature",), "K"),
        "solid": (
            "solid_mechanics",
            "prescribed_displacement",
            tuple(f"displacement_{x}" for x in COMPONENTS.get(chain.case, "xy")),
            "m",
        ),
    }
    for (label, fields), degree in zip(exact.items(), chain.degrees, strict=True):
        kind, condition, keys, unit = kinds[label]
        part = chain.case == "parts" and label == "heat"
        walls = "outer, rest" if chain.case == "parts" and not part else WALLS[chain.case]
        lines += [
            f"  {label}:",
            f"    type: {kind}",
            *([f"    regions: [{PART_REGIONS}]"] if part else []),
            f"    discretization: {{degree: {degree}}}",
            "    boundary_conditions:",
            f"      - type: {condition}",
            f"        boundaries: [{walls}]",
            *(
                f'        {key}: {{expression: "1[{unit}]*{text}"}}'
                for key, text in zip(keys, fields, strict=True)
            ),
        ]
        if chain.timed and label == "heat":
            start = fields[0].replace("t/1[s]", "0")
            lines += [
                f'    initial: {{temperature: {{expression: "1[K]*{start}"}}}}',
                "    sources:",
                "      - type: heat_source",
                f'        power_density: {{expression: "1[W/m^3]*({chain.stored()})"}}',
            ]
    lines += [
        "couplings:",
        "  joule: {type: joule_heating, physics: {electric: electric, heat: heat}}",
    ]
    if "solid" in exact:
        lines += [
            "  expansion:",
            "    type: thermal_expansion",
            "    physics: {heat: heat, solid: solid}",
            "    reference_temperature: 300 K",
        ]
    lines += [
        "studies:",
        "  main:",
        "    steps:",
        f"      - type: {'transient' if chain.timed else 'stationary'}",
        *(f"        {line}" for line in chain.timed.splitlines()),
        f"        coupling_strategy: {chain.strategy}",
        "output: {formats: []}",
    ]
    return "\n".join(lines) + "\n"


def chain_density(chain: Chain) -> Callable[..., Any]:
    """Return twice the energy of the error of a physics per unit volume, in UFL."""
    exact = chain.exact()
    lam, mu = lame(chain.young, POISSON)

    def density(label: str, context: Any, uh: Any, t: Any = 0.0) -> Any:
        import ufl

        x = ufl.SpatialCoordinate(context.mesh)
        fields = [to_ufl(text, x, t=t) for text in exact[label]]
        if label == "solid":
            error = ufl.as_vector(fields) - uh
            strain = ufl.sym(ufl.grad(error))
            hoop = error[0] / x[0] if context.axisymmetric else 0.0
            energy = 2 * mu * (ufl.inner(strain, strain) + hoop**2)
            return lam * (ufl.tr(strain) + hoop) ** 2 + energy
        slope = ufl.grad(fields[0] - uh)
        if label == "electric":
            sigma: Any = chain.conductivity
            if chain.case == "runaway":
                sigma = ufl.exp(GROWTH * (to_ufl(exact["heat"][0], x, t=t) - 300))
            if chain.both_ways:
                sigma = chain.thermal / LORENZ / to_ufl(exact["heat"][0], x, t=t)
            return sigma * ufl.inner(slope, slope)
        found = chain.thermal * ufl.inner(slope, slope)
        if chain.both_ways:  # the source falls as the temperature rises
            potential, temperature = (to_ufl(exact[k][0], x, t=t) for k in ("electric", "heat"))
            joule = chain.thermal / LORENZ * ufl.inner(ufl.grad(potential), ufl.grad(potential))
            found += joule / temperature**2 * (fields[0] - uh) ** 2
        return found

    return density


def solve_chain_in_time(
    write: Callable[[str, str], Path],
    output: Path,
    chain: Chain,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
) -> tuple[dict[str, TransientRounds], dict[str, Any]]:
    """Run a ``timed`` chain and measure the true error of each physics on each mesh."""
    text = chain_text(chain, size, settings)
    return measure_in_time(write, output, "chain", text, chain_density(chain))


def solve_chain(
    write: Callable[[str, str], Path],
    output: Path,
    chain: Chain,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
) -> tuple[dict[str, Rounds], dict[str, Any]]:
    """Run a chain and measure the true error of each physics at each round.

    The errors are in the energy norm of each physics, the others held; ``unknowns`` counts
    those of the physics alone. In ``runaway`` the one of the temperature is only that of its
    gradient, since the source grows with the temperature and takes from the energy.
    """
    from omphys.infrastructure.fenicsx import adaptive
    from omphys.interfaces.api import run

    estimate, density = adaptive.estimate_error, chain_density(chain)
    rounds = {label: Rounds() for label in chain.exact()}

    def measured(context: Any, forms: Any, residual: Any, setup: Any, uh: Any) -> Any:
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        found = estimate(context, forms, residual, setup, uh)
        label = str(setup.label)
        dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
        around = 1.0
        if context.axisymmetric:
            around = 2 * math.pi * ufl.SpatialCoordinate(context.mesh)[0]
        squared = context.mesh.comm.allreduce(
            fem.assemble_scalar(fem.form(around * density(label, context, uh) * dx)), op=MPI.SUM
        )
        rounds[label].errors.append(math.sqrt(squared))
        rounds[label].estimates.append(found.energy)
        rounds[label].unknowns.append(found.unknowns)
        return found

    path = write("chain", chain_text(chain, size, settings))
    with mock.patch.object(adaptive, "estimate_error", measured):
        report = run(path, output)
    if not report.ok:
        raise RuntimeError("; ".join(str(p) for p in report.problems))
    return rounds, report.manifest

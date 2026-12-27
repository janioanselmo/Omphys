"""Models of several physics with exact solutions, for the adaptive mesh (ADR 0062).

The electric potential is a harmonic function ``V`` times ``volts``, and heats the body:

- **Joule heating.** ``k (T - T0) = -sigma V^2/2``, since ``div(grad(V^2/2)) = |grad V|^2``.
- **Thermal expansion** (plane strain). ``u = grad(phi)`` with
  ``div(grad(phi)) = alpha (1 + nu)/(1 - nu) (T - T0)`` balances with no force.
- **Both ways** (``wiedemann``). With ``sigma(T) = k/(L T)`` and a harmonic ``h``,
  ``T = Tm cos(h)`` and ``V = Tm sqrt(L) sin(h)`` solve both equations.

``corner`` has ``V = r^(2/3) sin(2 phi/3)`` in an L-shaped plate, a singularity that the
temperature does not share. ``smooth`` has ``V = exp(y) cos(x)`` in a square. ``parts`` has the
same ``V`` in four squares, with the heat in three of them only.

Used by ``run_study.py`` and by the integration tests of the multiphysics module.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

from adaptive_cases import CORNER, FILLED, FLAT, PART_REGIONS, Rounds, to_ufl
from elastic_cases import SQUARE, lame

SMOOTH = "exp(y/1[m])*cos(x/1[m])"
POISSON = 0.3
EXPANSION = 1e-5
"""Thermal expansion coefficient, in 1/K."""

LORENZ = 1e-4
MIDDLE = 400.0
"""``L`` (V^2/K^2) and ``Tm`` (K) of the case coupled both ways; ``h`` is ``V/2``."""

PAIR = {"corner": CORNER, "smooth": SMOOTH, "parts": SMOOTH}
GEOMETRY = {
    "corner": FLAT,
    "smooth": SQUARE,
    "parts": FILLED.replace("[outer]", "[outer, rest]").rstrip()
    + "\n      rest: [d.xmax, d.ymin]\n",
}
WALLS = {"corner": "outer", "smooth": "left, right, low, high", "parts": "outer, right, top"}


@dataclass
class Chain:
    """Data of a run.

    Parameters
    ----------
    case : str
        ``corner``, ``smooth`` or ``parts``.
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
    """

    case: str
    degrees: tuple[int, ...] = (1, 1)
    volts: float = 1.0
    conductivity: float = 1.0
    thermal: float = 1.0
    young: float = 1.0
    both_ways: bool = False
    strategy: str = "segregated"

    @property
    def rise(self) -> float:
        """``sigma volts^2 / k``, in K."""
        return self.conductivity * self.volts**2 / self.thermal

    def exact(self) -> dict[str, tuple[str, ...]]:
        """Exact fields, as a model file has them, without their units."""
        shape = PAIR[self.case]
        if self.both_ways:
            return {
                "electric": (f"{MIDDLE * math.sqrt(LORENZ)!r}*sin(0.5*{shape})",),
                "heat": (f"{MIDDLE!r}*cos(0.5*{shape})",),
            }
        found: dict[str, tuple[str, ...]] = {
            "electric": (f"{self.volts!r}*{shape}",),
            "heat": (f"(300 - {self.rise / 2!r}*({shape})^2)",),
        }
        if len(self.degrees) == 3:  # V^2 = exp(2y) (1 + cos(2x))/2 on ``smooth``
            size = -EXPANSION * (1 + POISSON) / (1 - POISSON) * self.rise / 2
            x, y, wave = "x/1[m]", "y/1[m]", "exp(2*y/1[m])"
            found["solid"] = (
                f"({-size / 4!r})*({y})*{wave}*sin(2*{x})",
                f"({size / 4!r})*{wave}*(1 + cos(2*{x})*({y} + 0.5))",
            )
        return found


def chain_text(chain: Chain, size: float, settings: str) -> str:
    """Write the model file of a chain; ``settings`` go in ``mesh.adaptive``."""
    exact = chain.exact()
    regions = {"corner": "plate", "smooth": "body", "parts": f"{PART_REGIONS}, fourth"}[chain.case]
    sigma = f"{chain.conductivity!r} S/m"
    k = chain.thermal
    if chain.both_ways:
        cold = "if(temperature < 100[K], 100[K], temperature)"  # Newton starts from zero
        sigma = f'{{expression: "{k / LORENZ!r}[S*K/m]/{cold}"}}'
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
        "physics:",
    ]
    kinds = {
        "electric": ("electric_currents", "electric_potential", ("electric_potential",), "V"),
        "heat": ("heat_transfer", "temperature", ("temperature",), "K"),
        "solid": (
            "solid_mechanics",
            "prescribed_displacement",
            ("displacement_x", "displacement_y"),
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
        "      - type: stationary",
        f"        coupling_strategy: {chain.strategy}",
        "output: {formats: []}",
    ]
    return "\n".join(lines) + "\n"


def solve_chain(
    write: Callable[[str, str], Path],
    output: Path,
    chain: Chain,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
) -> tuple[dict[str, Rounds], dict[str, Any]]:
    """Run a chain and measure the true error of each physics at each round.

    The errors are in the energy norm of each physics, the others held; ``unknowns`` counts
    those of the physics alone.
    """
    from omphys.infrastructure.fenicsx import adaptive
    from omphys.interfaces.api import run

    estimate, exact = adaptive.estimate_error, chain.exact()
    rounds = {label: Rounds() for label in exact}
    lam, mu = lame(chain.young, POISSON)

    def density(label: str, context: Any, uh: Any) -> Any:
        import ufl

        x = ufl.SpatialCoordinate(context.mesh)
        fields = [to_ufl(text, x) for text in exact[label]]
        if label == "solid":
            strain = ufl.sym(ufl.grad(ufl.as_vector(fields) - uh))
            return lam * ufl.tr(strain) ** 2 + 2 * mu * ufl.inner(strain, strain)
        slope = ufl.grad(fields[0] - uh)
        if label == "electric":
            sigma = chain.conductivity
            if chain.both_ways:
                sigma = chain.thermal / LORENZ / to_ufl(exact["heat"][0], x)
            return sigma * ufl.inner(slope, slope)
        found = chain.thermal * ufl.inner(slope, slope)
        if chain.both_ways:  # the source falls as the temperature rises
            potential, temperature = (to_ufl(exact[k][0], x) for k in ("electric", "heat"))
            joule = chain.thermal / LORENZ * ufl.inner(ufl.grad(potential), ufl.grad(potential))
            found += joule / temperature**2 * (fields[0] - uh) ** 2
        return found

    def measured(context: Any, forms: Any, residual: Any, setup: Any, uh: Any) -> Any:
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        found = estimate(context, forms, residual, setup, uh)
        label = str(setup.label)
        dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
        squared = context.mesh.comm.allreduce(
            fem.assemble_scalar(fem.form(density(label, context, uh) * dx)), op=MPI.SUM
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

"""Tissue whose perfusion stops as heat damages it, with an exact solution (ADR 0071).

The Arrhenius rate ``k = A exp(-theta/T)`` is chosen first, a hot spot that grows as
``exp(GROWTH t)``; then the temperature is ``T = theta/(ln A - ln k)``, the damage
``Omega = k(x, 0) (exp(GROWTH t) - 1)/GROWTH``, and the source follows from the equation::

    q = rho c dT/dt - k_t laplacian(T) + h f(Omega) (T - T_a)

With ``stasis`` the perfusion, and the source with it, jumps where the damage reaches 1: a
front that moves out from the hot spot. Used by ``run_damage.py`` and by the integration tests.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

from transient_cases import TransientRounds, measure_in_time

SIDE = 0.1
SPOT = 0.006
"""Side of the plate and radius of the hot spot, in m."""

ACTIVATION, GAS = 4.3e5, 8.31446261815324
THETA = ACTIVATION / GAS
HOTTEST, DROP = 370.0, 25.0
"""Temperature of the centre at the start (K), where the rate is 1/s, and ``-ln k`` far away."""

GROWTH = 0.05
LOG_A = THETA / HOTTEST
CONDUCTIVITY, STORAGE = 0.5, 3.6e6
BLOOD_DENSITY, BLOOD_HEAT, PERFUSION, ARTERIAL = 1000.0, 4000.0, 0.02, 310.0
EXCHANGE = BLOOD_DENSITY * BLOOD_HEAT * PERFUSION
SQUARED = f"(((x/1[m])-{SIDE / 2})^2 + ((y/1[m])-{SIDE / 2})^2)"
BELL = f"exp(-{SQUARED}/{SPOT**2!r})"
LEVEL = f"({LOG_A!r} + {DROP}*(1 - {BELL}) - {GROWTH}*(t/1[s]))"
"""``ln A - ln k``."""

TEMPERATURE = f"({THETA!r}/{LEVEL})"
OMEGA = f"(exp({GROWTH}*(t/1[s])) - 1)/{GROWTH}*exp(-{DROP}*(1 - {BELL}))"
FACTOR = {"exponential": f"exp(-{OMEGA})", "stasis": f"if({OMEGA} < 1, 1, 0)", "none": "1"}


def damage_text(feedback: str, step: str, degree: int, size: float, settings: str) -> str:
    """Write the model file; ``feedback`` is the option ``perfusion_damage``."""
    squared_slope = f"(4*{DROP**2}*{BELL}^2*{SQUARED}/{SPOT**4!r})"
    laplacian = f"({DROP}*{BELL}*(4*{SQUARED}/{SPOT**4!r} - 4/{SPOT**2!r}))"  # of ln k
    source = (
        f"{STORAGE * GROWTH * THETA!r}/{LEVEL}^2"
        f" - {CONDUCTIVITY * THETA!r}*(2*{squared_slope}/{LEVEL}^3 + {laplacian}/{LEVEL}^2)"
        f" + {EXCHANGE!r}*{FACTOR[feedback]}*({TEMPERATURE} - {ARTERIAL})"
    )
    start = TEMPERATURE.replace("(t/1[s])", "0")
    return f"""\
schema_version: 1
name: damaged
geometry:
  space: 2d
  regions: [tissue]
  boundaries: [skin]
  source:
    primitive: rectangle
    size: [{SIDE} m, {SIDE} m]
    sides: {{skin: [xmin, xmax, ymin, ymax]}}
mesh: {{max_size: {size} m, adaptive: {{{settings}}}}}
materials:
  m:
    regions: tissue
    properties:
      thermal_conductivity: {CONDUCTIVITY} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: {STORAGE / 1000} J/(kg*K)
      blood_perfusion_rate: {PERFUSION} 1/s
      damage_frequency_factor: {math.exp(LOG_A)!r} 1/s
      damage_activation_energy: {ACTIVATION} J/mol
physics:
  heat:
    type: bioheat
    options: {{thermal_damage: arrhenius, perfusion_damage: {feedback}}}
    parameters:
      blood_density: {BLOOD_DENSITY} kg/m^3
      blood_heat_capacity: {BLOOD_HEAT} J/(kg*K)
      arterial_temperature: {ARTERIAL} K
    discretization: {{degree: {degree}}}
    initial: {{temperature: {{expression: "1[K]*{start}"}}}}
    boundary_conditions:
      - {{type: temperature, boundaries: skin, temperature: {{expression: "1[K]*{TEMPERATURE}"}}}}
    sources:
      - {{type: heat_source, power_density: {{expression: "1[W/m^3]*({source})"}}}}
studies: {{main: {{steps: [{{type: transient, {step}}}]}}}}
output: {{formats: []}}
"""


def solve_damage(
    write: Callable[[str, str], Path],
    output: Path,
    feedback: str,
    step: str,
    degree: int = 1,
    size: float = 0.01,
    settings: str = "target_energy_error: 0.05",
) -> tuple[TransientRounds, dict[str, Any]]:
    """Run a case; its error is that of the conduction and of the perfusion that is left."""

    def density(label: str, context: Any, uh: Any, t: Any) -> Any:
        import ufl

        x = ufl.SpatialCoordinate(context.mesh)
        squared = (x[0] - SIDE / 2) ** 2 + (x[1] - SIDE / 2) ** 2
        away = 1 - ufl.exp(-squared / SPOT**2)
        exact = THETA / (LOG_A + DROP * away - GROWTH * t)
        omega = (ufl.exp(GROWTH * t) - 1) / GROWTH * ufl.exp(-DROP * away)
        left = {
            "exponential": ufl.exp(-omega),
            "stasis": ufl.conditional(ufl.lt(omega, 1.0), 1.0, 0.0),
            "none": 1.0,
        }[feedback]
        slope = ufl.grad(uh - exact)
        return CONDUCTIVITY * ufl.inner(slope, slope) + EXCHANGE * left * (uh - exact) ** 2

    text = damage_text(feedback, step, degree, size, settings)
    rounds, manifest = measure_in_time(write, output, "damaged", text, density)
    return rounds["heat"], manifest


def exact_lesion(t: float) -> float:
    """Area where the damage reached 1 after ``t`` (s), in m^2: a circle."""
    level = math.log((math.exp(GROWTH * t) - 1) / GROWTH) / DROP
    return -math.pi * SPOT**2 * math.log(1 - level)

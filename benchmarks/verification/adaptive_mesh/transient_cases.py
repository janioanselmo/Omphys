"""Transient heat with exact solutions, for one adaptive mesh over the time (ADR 0071).

In the unit square, with a heat capacity of 1 J/(m^3*K):

- ``linear``: ``(1/2 + t) sin(pi x) exp(y)``. Backward Euler and Crank-Nicolson follow it
  exactly, so all of the error is that of the mesh, whatever the step.
- ``corner``: ``(1/2 + t) r^(2/3) sin(2 phi/3)`` in an L-shaped plate: the same, singular.
- ``nonlinear``: that of ``linear``, with the conductivity ``1 + T - 300 K``.
- ``advected``: that of ``linear``, carried by a velocity of ``SPEED`` along x and y.
- ``layer``: ``exp(-x/d) cos(2 pi t - x/d)``, the layer under a wall whose temperature
  oscillates.
- ``still``: a source of radius ``S`` that stays where it is and pulses.
- ``moving``: the same source, on half a turn around the middle of the plate.

Used by ``run_transient.py`` and by the integration tests.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

from adaptive_cases import CORNER, FLAT, to_ufl

DEPTH, S, SPEED = 0.02, 0.04, 20.0
SMOOTH = "sin(pi*x)*exp(y)"
GROWTH = "(0.5 + t)"
PULSE = "(1 + sin(2*pi*t)/2)"
AWAY = f"((x - 0.5)^2 + (y - 0.5)^2)/{S}^2"
BUMP = f"exp(-{AWAY}/2)"
TURN = "(pi*t)"
DX, DY = f"(x - 0.5 - 0.25*cos({TURN}))", f"(y - 0.5 - 0.25*sin({TURN}))"
GONE = f"(({DX})^2 + ({DY})^2)/{S}^2"
TRAVELLING = f"exp(-{GONE}/2)"
ALONG = f"pi*0.25/{S}^2*(-({DX})*sin({TURN}) + ({DY})*cos({TURN}))"
CORNER_SHAPE = CORNER.replace("/1[m]", "")

CONDUCTIVITY = {
    "linear": 1.0,
    "nonlinear": 1.0,  # at 300 K
    "advected": 1.0,
    "corner": 1.0,
    "layer": math.pi * DEPTH**2,
    "still": 0.01,
    "moving": 0.01,
}
EXACT = {
    "linear": f"{GROWTH}*{SMOOTH}",
    "nonlinear": f"{GROWTH}*{SMOOTH}",
    "advected": f"{GROWTH}*{SMOOTH}",
    "corner": f"{GROWTH}*{CORNER_SHAPE}",
    "layer": f"exp(-x/{DEPTH})*cos(2*pi*t - x/{DEPTH})",
    "still": f"{PULSE}*{BUMP}",
    "moving": TRAVELLING,
}
"""The exact field, in K above 300 K, with lengths in m and times in s."""

SOURCE = {
    "linear": f"{SMOOTH}*(1 + {GROWTH}*(pi^2 - 1))",
    "nonlinear": f"({SMOOTH}*(1 + (1 + {GROWTH}*{SMOOTH})*{GROWTH}*(pi^2 - 1))"
    f" - ({GROWTH}*exp(y))^2*(pi^2*cos(pi*x)^2 + sin(pi*x)^2))",
    "advected": f"({SMOOTH}*(1 + {GROWTH}*(pi^2 - 1 + {SPEED}))"
    f" + {SPEED}*{GROWTH}*pi*cos(pi*x)*exp(y))",
    "corner": CORNER_SHAPE,
    "still": f"{BUMP}*(pi*cos(2*pi*t) + 0.01*{PULSE}*(2 - {AWAY})/{S}^2)",
    "moving": f"{TRAVELLING}*({ALONG} + 0.01*(2 - {GONE})/{S}^2)",
}

PLATE = """\
  space: 2d
  regions: [plate]
  boundaries: [wall, sides, outer]
  source:
    shapes:
      plate: {primitive: rectangle, size: [1 m, 1 m]}
    regions: {plate: plate}
    boundaries: {wall: plate.xmin, sides: [plate.ymin, plate.ymax], outer: plate.xmax}
"""
GIVEN = {
    **dict.fromkeys(("linear", "nonlinear", "advected"), "wall, sides, outer"),
    "corner": "outer",
    "layer": "wall, outer",
}


def in_units(expression: str) -> str:
    """Give the coordinates and the time of an expression their units taken away."""
    import re

    unit = {"x": "m", "y": "m", "t": "s"}
    return re.sub(r"\b([xyt])\b", lambda m: f"({m[1]}/1[{unit[m[1]]}])", expression)


def model_text(
    case: str, step: str, degree: int = 1, size: float = 0.25, settings: str = "", more: str = ""
) -> str:
    """Write the model file; without ``settings`` the mesh is not adaptive.

    ``step`` is the rest of the study step, ``more`` other blocks of the file.
    """
    adaptive = f", adaptive: {{{settings}}}" if settings else ""
    conductivity = f"{CONDUCTIVITY[case]!r} W/(m*K)"
    if case == "nonlinear":
        conductivity = '{expression: "1[W/(m*K)]*(1 + (temperature - 300[K])/1[K])"}'
    value = f"300[K] + 1[K]*({in_units(EXACT[case])})"
    lines = [
        "schema_version: 1",
        f"name: {case}",
        "geometry:",
        (FLAT if case == "corner" else PLATE).rstrip(),
        f"mesh: {{max_size: {size!r} m{adaptive}}}",
        "materials:",
        f"  m: {{regions: plate, properties: {{thermal_conductivity: {conductivity}, "
        "density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)}}",
        "physics:",
        "  heat:",
        "    type: heat_transfer",
        f"    discretization: {{degree: {degree}}}",
        f'    initial: {{temperature: {{expression: "{value.replace("(t/1[s])", "0")}"}}}}',
    ]
    if case in SOURCE:
        density = f"1[W/m^3]*({in_units(SOURCE[case])})"
        lines += [
            "    sources:",
            f'      - {{type: heat_source, power_density: {{expression: "{density}"}}}}',
        ]
    if case == "advected":
        lines.append(
            f"      - {{type: advection, velocity_x: {SPEED!r} m/s, velocity_y: {SPEED!r} m/s}}"
        )
    if case in GIVEN:
        lines += [
            "    boundary_conditions:",
            "      - type: temperature",
            f"        boundaries: [{GIVEN[case]}]",
            f'        temperature: {{expression: "{value}"}}',
        ]
    lines += [
        f"studies: {{main: {{steps: [{{type: transient, {step}}}]}}}}",
        "output: {formats: []}",
    ]
    return "\n".join(lines) + "\n" + more


@dataclass
class TransientRounds:
    """What each round gives: errors in the energy norm, integrated over the time."""

    unknowns: list[int] = field(default_factory=list)
    steps: list[int] = field(default_factory=list)
    errors: list[float] = field(default_factory=list)
    estimates: list[float] = field(default_factory=list)
    norms: list[float] = field(default_factory=list)

    @property
    def efficiency(self) -> list[float]:
        """Estimated over true error, round by round."""
        return [a / b for a, b in zip(self.estimates, self.errors, strict=True)]

    @property
    def work(self) -> int:
        """Unknowns times time steps, of all the rounds."""
        return sum(n * s for n, s in zip(self.unknowns, self.steps, strict=True))


def solve_transient(
    write: Callable[[str, str], Path], output: Path, case: str, text: str
) -> tuple[TransientRounds, dict[str, Any]]:
    """Run a case and measure its true error on each mesh, at the end of every step."""
    from omphys.infrastructure.fenicsx import adaptive
    from omphys.interfaces.api import run

    rounds = TransientRounds()
    add, result = adaptive.TimeEstimate.add, adaptive.TimeEstimate.result
    true: dict[int, list[Any]] = {}

    def measured(self: Any, at: float, residual: Any, dt: float) -> None:
        import ufl
        from dolfinx import fem
        from mpi4py import MPI

        mesh, uh = self.estimator.context.mesh, self.estimator.uh
        if id(self) not in true:
            time = fem.Constant(mesh, at)
            x = ufl.SpatialCoordinate(mesh)
            wanted = to_ufl(EXACT[case].replace("/1[m]", ""), x, t=time)
            error = ufl.grad(uh - 300 - wanted)
            dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
            coefficient = CONDUCTIVITY[case] + (uh - 300 if case == "nonlinear" else 0)
            form = fem.form(coefficient * ufl.inner(error, error) * dx)
            true[id(self)] = [time, form, 0.0, 0]
        entry = true[id(self)]
        entry[0].value = at
        squared = mesh.comm.allreduce(fem.assemble_scalar(entry[1]), op=MPI.SUM)
        entry[2] += (at - self.last) * squared
        entry[3] += 1
        add(self, at, residual, dt)

    def finished(self: Any) -> Any:
        found = result(self)
        _, _, squared, steps = true.pop(id(self))
        rounds.errors.append(math.sqrt(squared))
        rounds.steps.append(steps)
        rounds.estimates.append(found.energy)
        rounds.norms.append(math.sqrt(self.norm_squared))
        rounds.unknowns.append(found.unknowns)
        return found

    path = write(case, text)
    with (
        mock.patch.object(adaptive.TimeEstimate, "add", measured),
        mock.patch.object(adaptive.TimeEstimate, "result", finished),
    ):
        report = run(path, output)
    if not report.ok:
        raise RuntimeError("; ".join(str(p) for p in report.problems))
    return rounds, report.manifest

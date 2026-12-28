"""Transient heat with exact solutions, for one adaptive mesh over the time (ADR 0071).

In the unit square, with a heat capacity of 1 J/(m^3*K):

- ``linear``: ``(1/2 + t) sin(pi x) exp(y)``. Backward Euler and Crank-Nicolson follow it
  exactly, so all of the error is that of the mesh, whatever the step.
- ``corner``: ``(1/2 + t) r^(2/3) sin(2 phi/3)`` in an L-shaped plate: the same, singular.
- ``nonlinear``: that of ``linear``, with the conductivity ``1 + T - 300 K``.
- ``advected``: that of ``linear``, carried by a velocity of ``SPEED`` along x and y.
- ``radiating``: that of ``linear``, with a side that radiates to the surroundings.
- ``axisymmetric``: ``(1/2 + t) r^2 exp(z)`` in a cylinder.
- ``ring``: ``(1/2 + t) log(r)`` between two circles.
- ``layer``: ``exp(-x/d) cos(2 pi t - x/d)``, the layer under a wall whose temperature
  oscillates.
- ``still``: a source of radius ``S`` that stays where it is and pulses.
- ``moving``: the same source, on half a turn around the middle of the plate.
- ``switched``: two sources; at ``SWITCH`` an event turns the first off and the second on, and
  the exact solution, linear in time on each side of it, only holds if the event does it.

:func:`solve_field` and :func:`solve_solid` run the cases of ``adaptive_cases.py`` and
``elastic_cases.py`` with the field times ``1/2 + t``, for the other physics.

Used by ``run_transient.py`` and by the integration tests.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

from adaptive_cases import CORNER, FLAT, GROWING, density_of, to_ufl
from adaptive_cases import model_text as field_text
from curved_cases import SOURCES as CURVED
from elastic_cases import elastic_model

DEPTH, S, SPEED = 0.02, 0.04, 20.0
RADIATION = 5.670374419e-8  # of a black side, W/(m^2*K^4)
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

SWITCH = 0.9  # s
FIRST, SECOND = (f"exp(-((x - {c})^2 + (y - {c})^2)/(2*{S}^2))" for c in (0.25, 0.75))
SPREAD = {c: f"(0.01*(2 - ((x - {c})^2 + (y - {c})^2)/{S}^2)/{S}^2)" for c in (0.25, 0.75)}
"""What conduction takes from each spot, over its height."""

SWITCHED = f"""\
global_variables:
  second: {{unit: "1", initial: 0}}
probes:
  here: {{point: [0.25 m, 0.25 m]}}
events:
  change: {{physics: heat, at: {{times: [{SWITCH} s]}}, set: second, value: "1", probe: here}}
"""
"""The rest of the model file of ``switched``."""

THERMOSTAT = """\
schema_version: 1
name: thermostat
geometry:
  space: 2d
  regions: [plate]
  boundaries: [outer]
  source: {primitive: rectangle, size: [1 m, 1 m], sides: {outer: [xmin, xmax, ymin, ymax]}}
mesh: {max_size: SIZE m, adaptive: {SETTINGS}}
materials:
  m: {regions: plate, properties: {thermal_conductivity: 0.01 W/(m*K), density: 1 kg/m^3,
      heat_capacity: 1 J/(kg*K)}}
physics:
  heat:
    type: heat_transfer
    initial: {temperature: 300 K}
    boundary_conditions:
      - {type: temperature, boundaries: outer, temperature: 300 K}
    sources:
      - type: heat_source
        power_density:
          expression: "10[W/m^3]*heating*exp(-((x - 0.5[m])^2 + (y - 0.5[m])^2)/0.0032[m^2])"
global_variables:
  heating: {unit: "1", initial: 1}
probes:
  middle: {point: [0.5 m, 0.5 m]}
events:
  look:
    physics: heat
    at: {start: 0.05 s, period: 0.05 s}
    set: heating
    value: "if(temperature < 301[K], 1, 0)"
    probe: middle
studies: {main: {steps: [{type: transient, span: {end: 1 s, step: 0.05 s}}]}}
output: {formats: []}
"""
"""A source that an event turns off above 301 K, so that the mesh may change when."""

CONDUCTIVITY = {
    **dict.fromkeys(("radiating", "axisymmetric", "ring"), 1.0),
    "linear": 1.0,
    "nonlinear": 1.0,  # at 300 K
    "advected": 1.0,
    "corner": 1.0,
    "layer": math.pi * DEPTH**2,
    "still": 0.01,
    "moving": 0.01,
    "switched": 0.01,
}
EXACT = {
    "linear": f"{GROWTH}*{SMOOTH}",
    "radiating": f"{GROWTH}*{SMOOTH}",
    "axisymmetric": f"{GROWTH}*r^2*exp(z)",
    "ring": f"{GROWTH}*log(sqrt(x^2 + y^2))",
    "nonlinear": f"{GROWTH}*{SMOOTH}",
    "advected": f"{GROWTH}*{SMOOTH}",
    "corner": f"{GROWTH}*{CORNER_SHAPE}",
    "layer": f"exp(-x/{DEPTH})*cos(2*pi*t - x/{DEPTH})",
    "still": f"{PULSE}*{BUMP}",
    "moving": TRAVELLING,
    "switched": f"if(t < {SWITCH}, t, {SWITCH})*{FIRST}"
    f" + if(t > {SWITCH}, 9*(t - {SWITCH}), 0)*{SECOND}",
}
"""The exact field, in K above 300 K, with lengths in m and times in s."""

SOURCE = {
    "radiating": f"{SMOOTH}*(1 + {GROWTH}*(pi^2 - 1))",
    "axisymmetric": f"exp(z)*(r^2 - {GROWTH}*(4 + r^2))",
    "ring": "log(sqrt(x^2 + y^2))",
    "linear": f"{SMOOTH}*(1 + {GROWTH}*(pi^2 - 1))",
    "nonlinear": f"({SMOOTH}*(1 + (1 + {GROWTH}*{SMOOTH})*{GROWTH}*(pi^2 - 1))"
    f" - ({GROWTH}*exp(y))^2*(pi^2*cos(pi*x)^2 + sin(pi*x)^2))",
    "advected": f"({SMOOTH}*(1 + {GROWTH}*(pi^2 - 1 + {SPEED}))"
    f" + {SPEED}*{GROWTH}*pi*cos(pi*x)*exp(y))",
    "corner": CORNER_SHAPE,
    "still": f"{BUMP}*(pi*cos(2*pi*t) + 0.01*{PULSE}*(2 - {AWAY})/{S}^2)",
    "moving": f"{TRAVELLING}*({ALONG} + 0.01*(2 - {GONE})/{S}^2)",
    "switched": f"{FIRST}*(1 - second + ((1 - second)*t + second*{SWITCH})*{SPREAD[0.25]})"
    f" + 9*{SECOND}*second*(1 + (t - {SWITCH})*{SPREAD[0.75]})",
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
GEOMETRY = {
    "corner": FLAT,
    "axisymmetric": PLATE.replace("2d", "2d_axisymmetric")
    .replace("wall, ", "", 1)
    .replace("wall: plate.xmin, ", ""),
    "radiating": PLATE.replace("sides, outer]", "sides, outer, top]").replace(
        "[plate.ymin, plate.ymax]", "plate.ymin, top: plate.ymax"
    ),
    "ring": "  space: 2d\n  regions: [plate]\n  boundaries: [hot, cold]\n"
    f"  source: {CURVED['ring'][2]}\n",
}
GIVEN = {
    "radiating": "wall, sides, outer",
    "axisymmetric": "sides, outer",
    "ring": "hot, cold",
    **dict.fromkeys(("linear", "nonlinear", "advected"), "wall, sides, outer"),
    "corner": "outer",
    "layer": "wall, outer",
}


def in_units(expression: str) -> str:
    """Give the coordinates and the time of an expression their units taken away."""
    unit = {**dict.fromkeys("xyrz", "m"), "t": "s"}
    return re.sub(r"\b([xyrzt])\b", lambda m: f"({m[1]}/1[{unit[m[1]]}])", expression)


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
        GEOMETRY.get(case, PLATE).rstrip(),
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
    if case == "radiating":
        flux = f"1[K^4]*{in_units(EXACT[case])}/{RADIATION!r}"
        lines += [
            "      - type: radiation",
            "        boundaries: top",
            "        emissivity: 1",
            f'        ambient_temperature: {{expression: "(({value})^4 + {flux})^0.25"}}',
        ]
    lines += [
        f"studies: {{main: {{steps: [{{type: transient, {step}}}]}}}}",
        "output: {formats: []}",
    ]
    if case == "switched":
        lines.append(SWITCHED.rstrip())
    return "\n".join(lines) + "\n" + more


def two_steps(case: str, first: str, second: str, size: float, settings: str) -> str:
    """Write ``linear`` or ``switched`` as two steps of a study, without the event.

    ``first`` and ``second`` are the ``span`` of each. ``switched`` needs backward Euler, which
    reads the source at the end of its steps, and the end of the first at ``SWITCH``.
    """
    text = model_text(case, "SPAN", size=size, settings=settings)
    [step] = [line for line in text.splitlines() if line.startswith("studies:")]
    one = step[step.index("[") + 1 : step.rindex("]")]
    both = ", ".join(one.replace("SPAN", f"span: {{{span}}}") for span in (first, second))
    text = text.replace(one, both)
    if case == "switched":
        text = text.replace(SWITCHED.rstrip(), "")
        text = re.sub(r"\bsecond\b", f"if(t > {SWITCH + 1e-6}[s], 1, 0)", text)
    return text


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

    def density(label: str, context: Any, uh: Any, t: Any) -> Any:
        import ufl

        x = ufl.SpatialCoordinate(context.mesh)
        error = ufl.grad(uh - 300 - to_ufl(EXACT[case].replace("/1[m]", ""), x, t=t))
        coefficient = CONDUCTIVITY[case] + (uh - 300 if case == "nonlinear" else 0)
        found = coefficient * ufl.inner(error, error)
        if case == "radiating":  # the side takes part in the energy, linearised at uh
            wanted = 300 + to_ufl(EXACT[case].replace("/1[m]", ""), x, t=t)
            return found, ("top", 4 * RADIATION * uh**3 * (uh - wanted) ** 2)
        return found

    rounds, manifest = measure_in_time(write, output, case, text, density)
    return rounds["heat"], manifest


def solve_field(
    write: Callable[[str, str], Path],
    output: Path,
    case: str,
    physics: str,
    step: str,
    degree: int = 1,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
) -> tuple[TransientRounds, dict[str, Any]]:
    """Run a case of ``adaptive_cases.py`` in a transient step, with its field times 1/2 + t."""
    density = density_of(case, physics)
    rounds, manifest = measure_in_time(
        write,
        output,
        f"{case}_{physics}",
        field_text(case, physics, degree, size, settings, step),
        lambda label, context, uh, t: density(context, uh, 0.5 + t),
    )
    return rounds["one"], manifest


def solve_solid(
    write: Callable[[str, str], Path],
    output: Path,
    case: str,
    step: str,
    degree: int = 1,
    size: float = 0.5,
    settings: str = "target_energy_error: 0.01",
    *,
    plane_stress: bool = False,
) -> tuple[TransientRounds, dict[str, Any]]:
    """Run a case of ``elastic_cases.py`` whose load grows as 1/2 + t (not ``column``)."""
    name, text, density = elastic_model(case, degree, size, settings, plane_stress=plane_stress)
    text = re.sub(r'expression: "(.*?)"', rf'expression: "{GROWING}*(\1)"', text)
    text = text.replace("type: stationary", f"type: transient, {step}")
    rounds, manifest = measure_in_time(
        write, output, name, text, lambda label, context, uh, t: density(context, uh, 0.5 + t)
    )
    return rounds["solid"], manifest


def measure_in_time(
    write: Callable[[str, str], Path],
    output: Path,
    name: str,
    text: str,
    density: Callable[[str, Any, Any, Any], Any],
) -> tuple[dict[str, TransientRounds], dict[str, Any]]:
    """Run a transient model and measure the true error of each physics on each mesh.

    Parameters
    ----------
    write : callable
        ``write(name, text)`` writes a model file and returns its path.
    output : Path
        Folder of the results.
    name, text : str
        The model file.
    density : callable
        ``density(label, context, uh, t)``: twice the energy of the error per unit volume (or
        area of the half plane, without the circumference), in UFL. A tuple has that of a
        boundary too: its name and the energy per unit area.

    Returns
    -------
    dict of str to TransientRounds, dict
        The rounds of each physics and the run manifest.
    """
    from omphys.infrastructure.fenicsx import adaptive
    from omphys.interfaces.api import run

    rounds: dict[str, TransientRounds] = {}
    add, result = adaptive.TimeEstimate.add, adaptive.TimeEstimate.result
    true: dict[int, list[Any]] = {}

    def form_of(estimator: Any, time: Any) -> Any:
        import ufl
        from dolfinx import fem

        from omphys.domain.shared import Identifier

        context, uh = estimator.context, estimator.uh
        found = density(estimator.label, context, uh, time)
        volume, *sides = found if isinstance(found, tuple) else (found,)
        around = 2 * math.pi * ufl.SpatialCoordinate(context.mesh)[0]
        around = around if context.axisymmetric else 1.0
        degree = {"quadrature_degree": 8}
        form = around * volume * ufl.dx(domain=context.mesh, metadata=degree)
        for boundary, energy in sides:
            form += around * energy * context.ds((Identifier(boundary),))
        return fem.form(form, entity_maps=context.entity_maps)

    def measured(self: Any, at: float, residual: Any, dt: float | None) -> None:
        from dolfinx import fem
        from mpi4py import MPI

        mesh = self.estimator.context.mesh
        always = self.content is None  # a quasi-static physics: from the start, trapezoidal rule
        if at > self.last or always:
            if id(self) not in true:
                time = fem.Constant(mesh, at)
                true[id(self)] = [time, form_of(self.estimator, time), 0.0, 0, 0.0]
            entry = true[id(self)]
            entry[0].value = at
            squared = mesh.comm.allreduce(fem.assemble_scalar(entry[1]), op=MPI.SUM)
            weighed = (entry[4] + squared) / 2 if always else squared
            entry[2] += (at - self.last) * weighed
            entry[3] += at > self.last
            entry[4] = squared
        add(self, at, residual, dt)

    def finished(self: Any) -> Any:
        found = result(self)
        _, _, squared, steps, _ = true.pop(id(self))
        own = rounds.setdefault(found.label, TransientRounds())
        own.errors.append(math.sqrt(squared))
        own.steps.append(steps)
        own.estimates.append(found.energy)
        own.norms.append(math.sqrt(self.norm_squared))
        own.unknowns.append(found.unknowns)
        return found

    path = write(name, text)
    with (
        mock.patch.object(adaptive.TimeEstimate, "add", measured),
        mock.patch.object(adaptive.TimeEstimate, "result", finished),
    ):
        report = run(path, output)
    if not report.ok:
        raise RuntimeError("; ".join(str(p) for p in report.problems))
    return rounds, report.manifest

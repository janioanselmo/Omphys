"""The mixed displacement-pressure form with inertia (ADR 0028, ADR 0037).

A unit square in plane strain, with a field the Taylor-Hood elements hold exactly, so only the
error of the time scheme is seen, at every step, start included:

- Linear: ``u = g(t) (y^2, x^2) + C h(t) (-x^2 / 2, y^2)``, ``p = h(t) (x - 2 y)``, ``C = 1/K``:
  ``div u = -C p`` for any Poisson's ratio up to 0.5. The body forces and tractions follow.
- ``incompressible_neo_hookean``: the stretches ``L(t)`` and ``1/L(t)``, with the same pressure.

Order 2 of the displacement and of the pressure; the energies balance to round-off with
``rho_inf = 1``. The pressure neither oscillates nor drifts over many steps, nor from an initial
displacement and velocity compatible only up to the mesh. Reactions, adaptive steps, and the
closed body whose pressure is known up to a constant. Also under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
MODEL = """\
schema_version: 1
name: @NAME@
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {left: xmin, right: xmax, bottom: ymin, top: ymax}
mesh: {max_size: 0.5 m}
materials:
  m:
    regions: body
    properties: {youngs_modulus: @E@ Pa, poissons_ratio: @NU@, density: 1 kg/m^3}
physics:
  solid:
    type: solid_mechanics
    options: {material_model: @MATERIAL@, formulation: mixed}
    discretization: {degree: 2}
    dynamics: dynamic
@BODY@
studies:
  main:
    steps:
@BEFORE@
      - type: transient
        span: {end: @END@ s, step: @STEP@ s}
        spectral_radius: @RADIUS@
@STUDY@
output:
  formats: []
  boundary_series: true
"""
G = "(sin(3[1/s]*t) + cos(2[1/s]*t))"
H = "(cos(2[1/s]*t) + 0.5*sin(5[1/s]*t))"
G2 = "(-9*sin(3[1/s]*t) - 4*cos(2[1/s]*t))"
H2 = "(-4*cos(2[1/s]*t) - 12.5*sin(5[1/s]*t))"
X, Y = "(x/1[m])", "(y/1[m])"
FACES = {"right": "", "top": "", "left": "-", "bottom": "-"}  # sign of the outward normal


def _expression(unit: str, text: str) -> str:
    return f'{{expression: "1[{unit}]*({text})"}}'


def _condition(face: str, moving: bool, u: tuple[str, str], stress: dict[str, str]) -> str:
    if moving and face != "right":
        kind, name, unit, values = "prescribed_displacement", "displacement", "m", u
    else:
        sign, normal = FACES[face], "x" if face in ("left", "right") else "y"
        kind, name, unit = "traction", "traction", "Pa"
        values = tuple(f"{sign}({stress[normal + axis]})" for axis in "xy")  # type: ignore[assignment]
    parts = ", ".join(
        f"{name}_{a}: {_expression(unit, v)}" for a, v in zip("xy", values, strict=True)
    )
    return f"      - {{type: {kind}, boundaries: {face}, {parts}}}"


def _body(
    moving: bool,
    u: tuple[str, str],
    force: tuple[str, str],
    stress: dict[str, str],
    initial: dict[str, str],
) -> str:
    start = "\n".join(
        f"      {name}: {_expression('m/s' if 'velocity' in name else 'm', value)}"
        for name, value in initial.items()
    )
    faces = "\n".join(_condition(face, moving, u, stress) for face in FACES)
    forces = ", ".join(
        f"force_density_{a}: {_expression('N/m^3', v)}" for a, v in zip("xy", force, strict=True)
    )
    return (
        f"    initial:\n{start}\n    sources:\n      - {{type: body_force, regions: body, "
        f"{forces}}}\n    boundary_conditions:\n{faces}"
    )


def _linear(nu: float, moving: bool) -> tuple[str, Callable[[float, Any, Any], Any]]:
    """The model's body and the exact ``(u_x, u_y, p)`` of a point."""
    young = 3.0
    mu, c = young / 2 / (1 + nu), 3 * (1 - 2 * nu) / young
    two = repr(2 * mu)

    def fields(g: str, h: str) -> tuple[str, str]:
        return f"{Y}^2*{g} - {c!r}*{X}^2/2*{h}", f"{X}^2*{g} + {c!r}*{Y}^2*{h}"

    pressure, u, a = f"({X} - 2*{Y})*{H}", fields(G, H), fields(G2, H2)
    trace = f"({X} - 2*{Y})/3"
    stress = {
        "xx": f"{two}*{c!r}*{H}*(-{X} + {trace}) - {pressure}",
        "yy": f"{two}*{c!r}*{H}*(2*{Y} + {trace}) - {pressure}",
        "xy": f"{two}*{G}*({X} + {Y})",
    }
    stress["yx"] = stress["xy"]
    force = (
        f"{a[0]} - {two}*({G} - 2*{c!r}*{H}/3) + {H}",
        f"{a[1]} - {two}*({G} + 4*{c!r}*{H}/3) - 2*{H}",
    )
    u0, v0 = fields("1", "1"), fields("3", "2.5")
    initial = dict(
        zip(
            ("displacement_x", "displacement_y", "velocity_x", "velocity_y"),
            (*u0, *v0),
            strict=True,
        )
    )

    def exact(t: float, x: Any, y: Any) -> Any:
        g = math.sin(3 * t) + math.cos(2 * t)
        h = math.cos(2 * t) + 0.5 * math.sin(5 * t)
        return y**2 * g - c * x**2 / 2 * h, x**2 * g + c * y**2 * h, (x - 2 * y) * h

    return _body(moving, u, force, stress, initial), exact


SHEAR = 5.0  # Pa, of the neo-Hookean


def _stretched(moving: bool) -> tuple[str, Callable[[float, Any, Any], Any]]:
    """As :func:`_linear`, for the incompressible neo-Hookean."""
    s = "sin(2[1/s]*t)"
    stretch, rate, second = f"(1 + 0.2*{s})", "(0.4*cos(2[1/s]*t))", f"(-0.8*{s})"
    pressure = f"({X} - 2*{Y})*{H}"
    trace = f"({stretch}^2 + 1/{stretch}^2 + 1)/3"
    stress = {
        "xx": f"{SHEAR}*({stretch} - {trace}/{stretch}) - {pressure}/{stretch}",
        "yy": f"{SHEAR}*(1/{stretch} - {trace}*{stretch}) - {pressure}*{stretch}",
        "xy": "0",
        "yx": "0",
    }
    force = (
        f"{X}*{second} + {H}/{stretch}",
        f"{Y}*(2*{rate}^2/{stretch}^3 - {second}/{stretch}^2) - 2*{H}*{stretch}",
    )
    u = (f"{X}*({stretch} - 1)", f"{Y}*(1/{stretch} - 1)")
    initial = {
        "displacement_x": "0",
        "displacement_y": "0",
        "velocity_x": f"0.4*{X}",
        "velocity_y": f"-0.4*{Y}",
    }

    def exact(t: float, x: Any, y: Any) -> Any:
        value = 1 + 0.2 * math.sin(2 * t)
        h = math.cos(2 * t) + 0.5 * math.sin(5 * t)
        return x * (value - 1), y * (1 / value - 1), (x - 2 * y) * h

    return _body(moving, u, force, stress, initial), exact


def _text(name: str, body: str, **given: Any) -> str:
    values = {"E": 3.0, "NU": 0.5, "MATERIAL": "linear_elastic", "BEFORE": "", "STUDY": ""}
    text = MODEL.replace("@NAME@", name).replace("@BODY@", body)
    for key, value in {**values, **given}.items():
        text = text.replace(f"@{key}@", str(value))
    return text


@pytest.fixture
def steps(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Every level of the next run: time, points, displacement, pressure and energies."""
    import numpy as np

    from omphys.infrastructure.fenicsx import transient

    kept: list[dict[str, Any]] = []

    def keep(stepper: Any) -> None:
        space = stepper.state.function_space
        level: dict[str, Any] = {"t": float(stepper.time.value)}
        for name, index in (("u", 0), ("p", 1)):
            part, dofs = space.sub(index).collapse()
            count = part.dofmap.index_map.size_local
            level[f"{name}_at"] = part.tabulate_dof_coordinates()[:count]
            values = stepper.state.x.array[np.asarray(dofs).reshape(-1)]
            level[name] = values.reshape(-1, 2 if name == "u" else 1)[:count]
        kinetic, stored = stepper.energies()
        level["lost"] = kinetic + stored + stepper.dissipated - stepper.work
        level["kinetic"] = kinetic
        kept.append(level)

    for kind in (transient.GeneralizedAlphaStepper, transient.NewtonAlphaStepper):

        def advance(self: Any, *given: Any, _was: Any = kind.advance) -> Any:
            result = _was(self, *given)
            keep(self)
            return result

        def start(self: Any, at: float, _was: Any = kind.start) -> None:
            _was(self, at)
            keep(self)

        monkeypatch.setattr(kind, "advance", advance)
        monkeypatch.setattr(kind, "start", start)
    return kept


def _largest(values: Any) -> float:
    """Largest absolute value over the processes."""
    import numpy as np
    from mpi4py import MPI

    local = float(np.max(np.abs(values), initial=0.0))
    return float(MPI.COMM_WORLD.allreduce(local, op=MPI.MAX))


def _errors(levels: list[dict[str, Any]], exact: Callable[[float, Any, Any], Any]) -> Any:
    """Largest errors of the displacement and of the pressure at each level."""
    import numpy as np

    found = []
    for level in levels:
        x, y = level["u_at"][:, 0], level["u_at"][:, 1]
        ux, uy, _ = exact(level["t"], x, y)
        p = exact(level["t"], level["p_at"][:, 0], level["p_at"][:, 1])[2]
        found.append(
            (
                _largest(level["u"] - np.stack([ux, uy], axis=1)),
                _largest(level["p"][:, 0] - p),
            )
        )
    return np.array(found)


def _run(write: Write, out: Path, name: str, text: str) -> Any:
    report = run(write(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    return report


@pytest.mark.parametrize(
    ("nu", "radius", "moving"),
    [(0.5, 1, False), (0.5, 0.5, False), (0.4999, 0.8, False), (0.3, 0.8, True), (0.5, 0.8, True)],
)
def test_order_in_time(
    write_model: Write,
    shared_dir: Path,
    steps: list[dict[str, Any]],
    nu: float,
    radius: float,
    moving: bool,
) -> None:
    """With moving supports the pressure is judged after the first steps, which damp its start."""
    body, exact = _linear(nu, moving)
    errors = []
    for count in (40, 80):
        steps.clear()
        name = f"order_{nu}_{radius}_{moving}_{count}"
        text = _text(name, body, NU=nu, RADIUS=radius, END=2, STEP=2 / count)
        report = _run(write_model, shared_dir, name, text)
        notes = report.manifest["engine"].get("notes", [])
        assert any("pressure of the first steps" in note for note in notes) is moving
        assert len(steps) == count + 1
        found = _errors(steps, exact)
        errors.append(
            (float(found[:, 0].max()), float(found[count // 2 if moving else 0 :, 1].max()))
        )
        if radius == 1:
            lost = _largest([level["lost"] - steps[0]["lost"] for level in steps])
            assert lost < 1e-11 * max(level["kinetic"] for level in steps)
    rates = [math.log2(a / b) for a, b in zip(*errors, strict=True)]
    print(f"nu {nu}, rho {radius}, moving {moving}: errors {errors}, rates {rates}")
    assert rates[0] == pytest.approx(2, abs=0.15)
    assert rates[1] > 1.0 if nu == 0.4999 else rates[1] > 1.8


@pytest.mark.parametrize("moving", [False, True], ids=["loaded", "moving"])
def test_order_of_the_neo_hookean(
    write_model: Write, shared_dir: Path, steps: list[dict[str, Any]], moving: bool
) -> None:
    body, exact = _stretched(moving)
    errors = []
    for count in (20, 40):
        steps.clear()
        name = f"stretched_{moving}_{count}"
        text = _text(
            name,
            body,
            MATERIAL="incompressible_neo_hookean",
            E=3 * SHEAR,
            RADIUS=0.8,
            END=2,
            STEP=2 / count,
            STUDY="        solver: {relative_tolerance: 1e-10}",
        )
        _run(write_model, shared_dir, name, text)
        found = _errors(steps, exact)
        errors.append(
            (float(found[:, 0].max()), float(found[count // 2 if moving else 0 :, 1].max()))
        )
    rates = [math.log2(a / b) for a, b in zip(*errors, strict=True)]
    print(f"neo-Hookean, moving {moving}: errors {errors}, rates {rates}")
    assert rates[0] == pytest.approx(2, abs=0.15)
    assert rates[1] > 1.8


SWUNG = """\
    initial:
      velocity_x: {expression: "0.1[m/s]*sin(pi*x/1[m])*cos(pi*y/1[m])"}
      velocity_y: {expression: "-0.1[m/s]*cos(pi*x/1[m])*sin(pi*y/1[m])"}
    boundary_conditions:
      - {type: prescribed_displacement, boundaries: [left, right], displacement_x: 0 m}
      - {type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}"""
"""A box with sliding walls: the pressure is known up to a constant. The velocity is free of
divergence, but not once interpolated."""


@pytest.mark.parametrize("radius", [1, 0.8])
def test_the_pressure_neither_oscillates_nor_drifts(
    write_model: Write, shared_dir: Path, steps: list[dict[str, Any]], radius: float
) -> None:
    """A standing shear wave over about 10 periods: the pressure is zero, up to the mesh.

    ``u = V / w sin(w t) (sin cos, -cos sin)``, ``w = pi sqrt(2 mu / rho)``.
    """
    name = f"swung_{radius}"
    _run(write_model, shared_dir, name, _text(name, SWUNG, RADIUS=radius, END=14, STEP=0.05))
    size = [_largest(level["p"]) for level in steps]
    turn = [
        _largest(after["p"] - 2 * now["p"] + before["p"])
        for before, now, after in zip(steps, steps[1:], steps[2:], strict=False)
    ]
    quarter = len(size) // 4
    first, last = max(size[: 2 * quarter]), max(size[-quarter:])
    print(f"box, rho {radius}: pressure {first:.2e} then {last:.2e} Pa, second difference "
          f"{max(turn):.2e} Pa")  # fmt: skip
    assert last < 1.2 * first
    assert first < 0.15 * 0.1 * math.pi * math.sqrt(2)  # rho w V / k, the scale of the forces
    assert max(turn) < first  # 4 times it if it alternated
    if radius == 1:
        lost = [abs(level["lost"] - steps[0]["lost"]) for level in steps]
        assert max(lost) < 1e-10 * steps[0]["kinetic"]


def test_adaptive_steps(write_model: Write, shared_dir: Path, steps: list[dict[str, Any]]) -> None:
    """The estimate is that of the displacement: the steps follow the tolerance."""
    body, exact = _linear(0.5, False)
    errors, counts = [], []
    for tolerance in (1e-3, 1e-4):
        steps.clear()
        name = f"adaptive_{tolerance}"
        given = f"        adaptive: {{tolerance: {tolerance}}}"
        text = _text(name, body, RADIUS=0.8, END=2, STEP=0.5, STUDY=given)
        report = _run(write_model, shared_dir, name, text)
        counts.append(report.manifest["engine"]["time_steps"])
        errors.append(_errors(steps, exact)[-1])
    print(f"adaptive: steps {counts}, last errors {errors}")
    assert 1.8 < counts[1] / counts[0] < 2.6  # the power 1/3 of the tolerance
    assert errors[1][0] < 0.4 * errors[0][0]


def test_the_reactions(write_model: Write, shared_dir: Path) -> None:
    """A closed box shaken as a rigid body: its walls give ``m a``, their work ``m v^2 / 2``."""
    amplitude, omega = 0.01, 3.0
    move = f"{amplitude}[m]*(1 - cos({omega}[1/s]*t))"
    body = (
        "    boundary_conditions:\n      - {type: prescribed_displacement, boundaries: [left, "
        f'right, bottom, top], displacement_x: {{expression: "{move}"}}, displacement_y: 0 m}}'
    )
    lost = []
    for count in (40, 80):
        name = f"box_{count}"
        text = _text(name, body, RADIUS=0.5, END=2, STEP=2 / count)
        report = _run(write_model, shared_dir, name, text)
        series = [s for s in report.result.boundary_series if s.name == "reaction_force_x"]
        times = series[0].times
        total = [sum(s.values[i] for s in series) for i in range(len(times))]
        exact = [amplitude * omega**2 * math.cos(omega * t) for t in times]
        gaps = [abs(a - b) / (amplitude * omega**2) for a, b in zip(total, exact, strict=True)]
        [record] = report.manifest["engine"]["dynamics"]
        rows = record["energies"]
        largest = max(row["kinetic_J"] for row in rows)
        assert largest == pytest.approx((amplitude * omega) ** 2 / 2, rel=0.01)
        lost.append(max(abs(r["kinetic_J"] - r["work_J"]) for r in rows) / largest)
        print(f"box, {count} steps: force {max(gaps):.2e}, energy less work {lost[-1]:.2e}")
        assert max(gaps) < 0.02
    assert lost[0] / lost[1] == pytest.approx(2, abs=0.3)  # of first order, with rho_inf < 1


def test_a_step_that_follows_a_static_one(
    write_model: Write, shared_dir: Path, steps: list[dict[str, Any]]
) -> None:
    """The body in equilibrium stays as it is, pressure included."""
    body = """\
    sources:
      - {type: gravity, regions: body, acceleration_x: 0 m/s^2, acceleration_y: -1 m/s^2}
    boundary_conditions:
      - {type: fixed, boundaries: bottom}
      - {type: pressure, boundaries: right, pressure: 0.1 Pa}"""
    text = _text(
        "held", body, NU=0.49, RADIUS=1, END=1, STEP=0.05, BEFORE="      - {type: stationary}"
    )
    _run(write_model, shared_dir, "held", text)
    for name in ("u", "p"):
        gap = _largest(steps[-1][name] - steps[0][name]) / _largest(steps[0][name])
        print(f"held: {name} changes by {gap:.1e}")
        assert gap < 1e-8
    assert steps[-1]["kinetic"] < 1e-16


def test_mixed_steps_in_sequence(write_model: Write, shared_dir: Path) -> None:
    """A second step starts from the displacement and the pressure of the first, inertia or not."""
    body = (
        "    boundary_conditions:\n      - {type: fixed, boundaries: bottom}\n"
        "      - {type: pressure, boundaries: right, pressure: 0.1 Pa}"
    )
    text = _text(
        "sequence", body, RADIUS=0.8, END=1, STEP=0.5, BEFORE="      - {type: stationary}"
    ).replace("dynamics: dynamic", "dynamics: quasi_static")
    report = _run(write_model, shared_dir, "sequence", text)
    assert [f.name for f in report.result.fields if f.name == "pressure"]

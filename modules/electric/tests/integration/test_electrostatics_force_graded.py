r"""Maxwell force on conductors next to a permittivity that varies in space (ADR 0049).

The field pulls a graded dielectric along with the conductor; the force on the conductor is
only its share, ``D^2 / (2 eps)`` per unit area with the permittivity **at its surface**.
Closed forms, for the option ``maxwell_force: conductors``:

- **Plates, graded across the gap** (1D): ``D = eps_0 U / integral(dx / eps_r)``, the two
  forces differ; the permittivity an expression of ``x`` or of the temperature of another
  physics (also broken by a thermal contact), or a table in it. Rate ``2p`` with the mesh.
- **Plates, graded along them** (2D, 3D): the field stays uniform, ``eps_0 U^2 / (2 d^2)``
  times the integral of ``eps_r`` over the plate, and nothing along the plates.
- **Half of a coaxial line** (plane 2D), ``eps_r = c / r``, and **half of a spherical
  capacitor** (axisymmetric), ``eps_r = c / r^2``: ``eps E_a^2 a`` and ``pi a^2 eps E_a^2 / 2``.
- **Quasi-static**: a permittivity that grows in time.

Without a closed form, **virtual work**: a wire off the centre of a shell, with a permittivity
tensor that varies along both axes (principal values and axes that vary; constant values on
axes that turn). At given potentials the force is the derivative of the energy with the
position of the wire, the permittivity staying where it is.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EPS0 = 8.8541878188e-12  # F/m
U = 100.0  # V

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [gap]
  boundaries: [{boundaries}]
  source:
{source}
mesh: {{max_size: {size}}}
materials:
  dielectric:
    regions: gap
{material}
physics:
  es:
    type: electrostatics
    options: {{maxwell_force: conductors}}
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: {fed}, electric_potential: 100 V}}
      - {{type: ground, boundaries: {ground}}}
studies:
  main: {{steps: [{{type: stationary}}]}}
output: {{formats: []}}
"""

INTERVAL = "    primitive: interval\n    size: [1 cm]\n    sides: {left: xmin, right: xmax}"
Write = Callable[[str, str], Path]


def _expression(text: str) -> str:
    return f'    properties: {{relative_permittivity: {{expression: "{text}"}}}}'


def _model(
    name: str,
    material: str,
    size: str,
    degree: int = 1,
    space: str = "1d",
    source: str = INTERVAL,
    fed: str = "left",
    ground: str = "right",
) -> str:
    return MODEL.format(
        name=name,
        space=space,
        boundaries=f"{fed}, {ground}",
        source=source,
        size=size,
        material=material,
        degree=degree,
        fed=fed,
        ground=ground,
    )


def _solve(path: Path, out: Path) -> tuple[dict[tuple[str, str], float], float]:
    """Run a model; return the forces by (axis, boundary) and the energy."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    prefix = "maxwell_force_"
    forces = {
        (q.name.removeprefix(prefix), q.boundary): q.value
        for q in report.result.boundary_quantities
        if q.name.startswith(prefix)
    }
    energies = [
        q.value
        for q in report.result.region_quantities
        if q.name == "electric_energy" and q.region is None
    ]
    return forces, energies[-1]


def _plates(first: float, last: float) -> tuple[float, float]:
    """Force per unit area on two plates 1 cm apart, eps_r linear between them."""
    d = EPS0 * U * (last - first) / (0.01 * math.log(last / first))
    return d**2 / (2 * EPS0 * first), -(d**2) / (2 * EPS0 * last)


@pytest.mark.parametrize("degree", [1, 2])
def test_plates_graded_across_the_gap(degree: int, write_model: Write, shared_dir: Path) -> None:
    left, right = _plates(1.0, 4.0)
    errors = []
    for n in (4, 8, 16):
        name = f"graded_across_p{degree}_{n}"
        text = _model(name, _expression("1 + 3*x/1[cm]"), f"{10 / n} mm", degree)
        forces, _ = _solve(write_model(name, text), shared_dir / name)
        errors.append(
            max(abs(forces["x", "left"] / left - 1), abs(forces["x", "right"] / right - 1))
        )
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"graded across, P{degree}: errors {errors}, rates {rates}")
    assert rates[-1] > 2 * degree - 0.2
    assert errors[-1] < (2e-2 if degree == 1 else 2e-4)


def test_a_ramp_written_with_min_and_max(write_model: Write, shared_dir: Path) -> None:
    """eps_r 1 up to 2.5 mm, 3 from 7.5 mm on, linear in between."""
    ramp = _expression("1 + 2*min(max((x - 2.5[mm])/5[mm], 0), 1)")
    text = _model("graded_ramp", ramp, "0.25 mm", 2)
    forces, _ = _solve(write_model("graded_ramp", text), shared_dir / "graded_ramp")
    d = EPS0 * U / (2.5e-3 + 5e-3 * math.log(3) / 2 + 2.5e-3 / 3)
    assert forces["x", "left"] == pytest.approx(d**2 / (2 * EPS0), rel=1e-5)
    assert forces["x", "right"] == pytest.approx(-(d**2) / (6 * EPS0), rel=1e-5)


HEAT = """\
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 300 K}
      - {type: temperature, boundaries: right, temperature: 400 K}
"""


def test_a_table_in_the_temperature(write_model: Write, shared_dir: Path) -> None:
    """T is linear in x, so the table gives the permittivity of the graded plates."""
    table = (
        "    properties:\n"
        "      thermal_conductivity: 1 W/(m*K)\n"
        "      relative_permittivity: {table: {temperature: [300 K, 400 K], value: [1, 4]}}"
    )
    text = _model("graded_table", table, "0.5 mm", 2).replace("physics:\n", HEAT, 1)
    forces, _ = _solve(write_model("graded_table", text), shared_dir / "graded_table")
    left, right = _plates(1.0, 4.0)
    assert forces["x", "left"] == pytest.approx(left, rel=1e-5)
    assert forces["x", "right"] == pytest.approx(right, rel=1e-5)


JOINT = (
    "    primitive: interval\n    layers: {gap: 5 mm, rest: 5 mm}\n"
    "    sides: {left: xmin, right: xmax}\n"
    "  interfaces: {joint: {between: [gap, rest]}}"
)


def test_a_temperature_broken_by_a_contact(write_model: Write, shared_dir: Path) -> None:
    """eps_r = T / 300 K, with T linear on each side of a thermal contact and a jump on it."""
    material = (
        "    properties:\n      thermal_conductivity: 1 W/(m*K)\n"
        '      relative_permittivity: {expression: "temperature/300[K]"}'
    )
    contact = (
        "      - {type: thermal_contact, boundaries: joint, contact_resistance: 1e-3 K*m^2/W}\n"
    )
    text = _model("graded_contact", material, "0.25 mm", 2, source=JOINT)
    text = text.replace("physics:\n", HEAT + contact, 1)
    text = text.replace("regions: [gap]", "regions: [gap, rest]")
    text = text.replace("regions: gap", "regions: [gap, rest]")
    forces, _ = _solve(write_model("graded_contact", text), shared_dir / "graded_contact")
    drop = 100 / 11 * 5  # K, over each 5 mm: 100 K / (0.01 + 0.001) m^2 K/W, 1 W/(m K)
    layers = math.log((300 + drop) / 300) + math.log(400 / (400 - drop))
    d = EPS0 * U / (300 * 5e-3 / drop * layers)
    assert forces["x", "left"] == pytest.approx(d**2 / (2 * EPS0), rel=1e-6)
    assert forces["x", "right"] == pytest.approx(-(d**2) / (2 * EPS0 * 4 / 3), rel=1e-6)


@pytest.mark.parametrize("space", ["2d", "3d"])
def test_plates_graded_along_them(space: str, write_model: Write, shared_dir: Path) -> None:
    primitive, extent, size, depth = {
        "2d": ("rectangle", "[1 cm, 4 cm]", "3 mm", 1.0),
        "3d": ("box", "[1 cm, 4 cm, 2 cm]", "6 mm", 0.02),
    }[space]
    source = (
        f"    primitive: {primitive}\n    size: {extent}\n    sides: {{left: xmin, right: xmax}}"
    )
    name = f"graded_along_{space}"
    text = _model(name, _expression("1 + 3*(y/4[cm])^2"), size, space=space, source=source)
    forces, _ = _solve(write_model(name, text), shared_dir / name)
    exact = EPS0 * 0.04 * 2 * depth * (U / 0.01) ** 2 / 2  # the mean of eps_r is 2
    assert forces["x", "left"] == pytest.approx(exact, rel=1e-9)
    assert forces["x", "right"] == pytest.approx(-exact, rel=1e-9)
    for (axis, _), value in forces.items():
        assert axis == "x" or abs(value) < 1e-9 * exact


def _shell(e: float, f: float, cut: bool = False) -> str:
    """Region between a wire (1 mm) centred at (e, f) (mm) and a shell (4 mm), whole or y > 0."""
    low = "      low: {primitive: rectangle, origin: [-5 mm, -5 mm], size: [10 mm, 5 mm]}\n"
    return (
        "    shapes:\n"
        "      shell: {primitive: disk, radius: 4 mm}\n"
        f"      wire: {{primitive: disk, radius: 1 mm, center: [{e!r} mm, {f!r} mm]}}\n"
        f"{low if cut else ''}"
        f"    regions: {{gap: {{difference: [shell, wire{', low' if cut else ''}]}}}}\n"
        "    boundaries: {inner: wire.outer, outer: shell.outer}"
    )


def test_half_of_a_graded_coaxial_line(write_model: Write, shared_dir: Path) -> None:
    a, b = 1e-3, 4e-3
    material = _expression("2*1[mm]/sqrt(x^2 + y^2)")  # the field is uniform along the radius
    name = "graded_coax"
    text = _model(name, material, "0.1 mm", 2, "2d", _shell(0.0, 0.0, True), "inner", "outer")
    forces, _ = _solve(write_model(name, text), shared_dir / name)
    exact = 2 * EPS0 * (U / (b - a)) ** 2 * a
    print(f"{name}: F_y {forces['y', 'inner'] / exact - 1:.2e}")
    assert forces["y", "inner"] == pytest.approx(exact, rel=5e-3)
    assert abs(forces["x", "inner"]) < 5e-3 * exact


SPHERES = (
    "    shapes:\n"
    "      shell: {primitive: disk, radius: 4 mm}\n"
    "      ball: {primitive: disk, radius: 1 mm}\n"
    "      quarter: {primitive: rectangle, size: [5 mm, 5 mm]}\n"
    "    regions: {gap: {difference: [{intersection: [shell, quarter]}, ball]}}\n"
    "    boundaries: {inner: ball.outer, outer: shell.outer}"
)


def test_half_of_a_graded_spherical_capacitor(write_model: Write, shared_dir: Path) -> None:
    material = _expression("2*(1[mm])^2/(r^2 + z^2)")  # the field is uniform along the radius
    text = _model(
        "graded_ball", material, "0.1 mm", 2, "2d_axisymmetric", SPHERES, "inner", "outer"
    )
    forces, _ = _solve(write_model("graded_ball", text), shared_dir / "graded_ball")
    exact = math.pi * 1e-6 * 2 * EPS0 * (U / 3e-3) ** 2 / 2
    print(f"graded_ball: F_z {forces['z', 'inner'] / exact - 1:.2e}")
    assert forces["z", "inner"] == pytest.approx(exact, rel=5e-3)


def test_a_permittivity_that_grows_in_time(write_model: Write, shared_dir: Path) -> None:
    text = _model("graded_time", _expression("2 + t/1[s]"), "2 mm").replace(
        "{type: stationary}", "{type: transient, span: {end: 1 s, step: 0.5 s}}"
    )
    forces, _ = _solve(write_model("graded_time", text), shared_dir / "graded_time")
    exact = 3 * EPS0 * (U / 0.01) ** 2 / 2
    assert forces["x", "left"] == pytest.approx(exact, rel=1e-9)


VARYING = {
    "tensor": (
        '    orientation: {angle: {expression: "0.5 + x/5[mm] - y/4[mm]"}}\n'
        "    properties:\n"
        "      relative_permittivity:\n"
        '        principal: [{expression: "5 + y/2[mm]"}, 2]'
    ),
    "axes": (
        '    orientation: {angle: {expression: "0.5 + x/5[mm] - y/4[mm]"}}\n'
        "    properties: {relative_permittivity: {principal: [6, 2]}}"
    ),
}


@pytest.mark.parametrize("kind", sorted(VARYING))
def test_virtual_work(kind: str, write_model: Write, shared_dir: Path) -> None:
    def solve(e: float, f: float, size: float) -> tuple[dict[tuple[str, str], float], float]:
        name = f"graded_work_{kind}_{round(1000 * e)}_{round(1000 * f)}_{round(100 * size)}"
        text = _model(name, VARYING[kind], f"{size} mm", 2, "2d", _shell(e, f), "inner", "outer")
        return _solve(write_model(name, text), shared_dir / name)

    step = 0.2  # mm; fourth-order central difference
    slopes = []
    for ex, ey in ((1, 0), (0, 1)):
        w = {k: solve(1.0 + k * step * ex, 0.5 + k * step * ey, 0.1)[1] for k in (-2, -1, 1, 2)}
        slopes.append((8 * (w[1] - w[-1]) - (w[2] - w[-2])) / (12 * step * 1e-3))
    size = math.hypot(*slopes)
    errors = []
    for h in (0.4, 0.2, 0.1):
        forces, _ = solve(1.0, 0.5, h)  # at given potentials F = + dW/dx
        errors.append(
            math.hypot(forces["x", "inner"] - slopes[0], forces["y", "inner"] - slopes[1]) / size
        )
    print(f"virtual work, {kind}: dW {slopes}, relative errors {errors}")
    assert errors[-1] < 3e-3
    assert errors[-1] < errors[0] / 8


STATE = """\
state_variables:
  ageing:
    physics: es
    unit: dimensionless
    initial: 1
    rate: "0[1/s]"
studies:
"""

REFUSED = {
    "own_field": (_expression("2 + abs(electric_potential)/1[V]"), "responds nonlinearly"),
    "own_gradient": (
        _expression("2 + norm(grad(electric_potential))/1[V/m]"),
        "responds nonlinearly",
    ),
    "own_table": (
        "    properties:\n      relative_permittivity:\n"
        "        {table: {electric_potential: [0 V, 100 V], value: [1, 2]}}",
        "responds nonlinearly",
    ),
    "jump": (_expression("if(x < 5[mm], 1, 4)"), "may jump inside a region"),
    "state": (_expression("1 + ageing"), "state variable ageing"),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_a_permittivity_without_a_usable_gradient_is_refused(
    case: str, write_model: Write, shared_dir: Path
) -> None:
    material, reason = REFUSED[case]
    text = _model(f"refused_{case}", material, "2 mm")
    if case == "state":
        text = text.replace("studies:\n", STATE)
    report = run(write_model(f"refused_{case}", text), shared_dir / f"refused_{case}")
    assert not report.ok
    problems: Any = " ".join(str(p) for p in report.problems)
    assert reason in problems, problems


def test_the_gradient_of_another_field_is_refused(write_model: Write, shared_dir: Path) -> None:
    material = (
        "    properties:\n      thermal_conductivity: 1 W/(m*K)\n"
        '      relative_permittivity: {expression: "1 + norm(grad(temperature))/1[K/m]"}'
    )
    text = _model("refused_grad", material, "2 mm").replace("physics:\n", HEAT, 1)
    report = run(write_model("refused_grad", text), shared_dir / "refused_grad")
    assert not report.ok
    assert "gradient of a field" in " ".join(str(p) for p in report.problems)


def test_an_if_on_the_time_is_accepted(write_model: Write, shared_dir: Path) -> None:
    text = _model("graded_switch", _expression("if(t < 0.7[s], 2, 5)"), "2 mm").replace(
        "{type: stationary}", "{type: transient, span: {end: 1 s, step: 0.5 s}}"
    )
    forces, _ = _solve(write_model("graded_switch", text), shared_dir / "graded_switch")
    assert forces["x", "left"] == pytest.approx(5 * EPS0 * (U / 0.01) ** 2 / 2, rel=1e-9)

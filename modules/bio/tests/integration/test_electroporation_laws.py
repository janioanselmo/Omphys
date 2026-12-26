"""Conductivity under electroporation by its laws, solved with ``electric_currents`` (ADR 0068).

1. **MMS** on the unit square with the sigmoid of the field: L2 rates P1 -> 2, P2 -> 3.
2. **Coaxial electrodes**, radii ``a`` and ``b``, height ``h``: the current crosses every
   radius, so ``sigma(E) E = I/(2 pi h r)``. One scalar equation per radius, solved here by
   bisection, gives ``E(r)`` and its integral the voltage; the model is given that voltage
   and must give ``I`` and the potential back. Both laws, with the field on both sides of
   the transition.
3. **Memory**: a slab of thickness ``d`` with the voltage up and then down, the law reading
   the highest field: ``J = sigma(E_max) E`` at every instant, whatever the step. The same in
   a square whose field turns by 90 degrees, as with a second pair of electrodes.
4. **Energy**: between the coaxial electrodes at a falling voltage, the Joule heat is ``U I``,
   so the heating sees the conductivity that the potential was solved with, memory included.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import SolverSettings, Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_electric.infrastructure.fenicsx import ElectricFenicsxFormulation

pytestmark = pytest.mark.integration

INTACT, OPEN = 0.067, 0.241  # S/m
CENTER, WIDTH = 6e4, 5e3  # V/m
LOW, HIGH = 4.6e4, 7e4  # V/m

LAWS = {
    "sigmoid": "model: electroporation_sigmoid, center: 600 V/cm, width: 50 V/cm",
    "linear": "model: electroporation_linear, reversible: 460 V/cm, irreversible: 700 V/cm",
}


def sigma(law: str, field: float) -> float:
    """Conductivity in S/m at a field in V/m, written apart from the module."""
    if law == "sigmoid":
        part = 1 / (1 + math.exp((CENTER - field) / WIDTH))
    else:
        part = min(1.0, max(0.0, (field - LOW) / (HIGH - LOW)))
    return INTACT + (OPEN - INTACT) * part


def material(law: str, extra: str = "") -> str:
    return (
        "materials:\n  tissue:\n    regions: tissue\n    properties:\n"
        f"      electrical_conductivity: {{{LAWS[law]}, initial: 0.067 S/m, "
        f"permeabilized: 0.241 S/m{extra}}}\n"
    )


def _rows(path: Path) -> list[dict[str, str]]:
    """Rows of a CSV file, read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    rows = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
    shared: list[dict[str, str]] = comm.bcast(rows, root=0)
    return shared


SQUARE = """\
schema_version: 1
name: mms_electroporation
geometry:
  space: 2d
  regions: [tissue]
  boundaries: [fixed]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{fixed: [xmin, xmax, ymin, ymax]}}}}
mesh: {{max_size: {max_size} m}}
{material}physics:
  electric:
    type: electric_currents
    boundary_conditions: [{{type: ground, boundaries: fixed}}]
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _mms_error(path: Path, degree: int) -> tuple[float, int]:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import petsc_options
    from omphys.infrastructure.fenicsx.nonlinear import NewtonSolver, newton_options

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = ElectricFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)
    u = fem.Function(forms.space)
    terms = formulation.nonlinear(context, setup, u)
    assert terms is not None

    x = ufl.SpatialCoordinate(context.mesh)
    # |grad V| from about 4e4 to 8e4 V/m: across the transition
    exact = 6e4 * x[0] + 6e3 * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
    conductivity = context.material_expression(
        "electrical_conductivity", {"electric_potential": exact}
    )
    v = ufl.TestFunction(forms.space)
    source = -ufl.div(conductivity * ufl.grad(exact))
    residual = ufl.action(forms.a, u) - forms.L - source * v * context.dx() + terms.form
    boundary = fem.Function(forms.space)
    boundary.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("fixed")])
    u.interpolate(boundary)  # the rate is what is measured, not Newton's path
    settings = SolverSettings(relative_tolerance=1e-11, absolute_tolerance=1e-9)
    options = newton_options(settings, petsc_options(settings))
    NewtonSolver(
        residual, u, [fem.dirichletbc(boundary, dofs)], options, f"electroporation_{degree}_"
    ).solve()

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form((u - exact) ** 2 * dx))
    error = float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))
    return error, forms.space.dofmap.index_map.size_global


@pytest.mark.parametrize(("degree", "expected"), [(1, 2.0), (2, 3.0)])
def test_mms_with_the_sigmoid(
    degree: int, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    errors, unknowns = [], []
    for divisions in (12, 24, 48):
        text = SQUARE.format(max_size=1 / divisions, material=material("sigmoid"))
        error, dofs = _mms_error(write_model(f"ep_{degree}_{divisions}", text), degree)
        errors.append(error)
        unknowns.append(dofs)
    rate = -2 * np.polyfit(np.log(unknowns), np.log(errors), 1)[0]
    print(f"sigmoid P{degree}: errors {errors}, rate {rate:.3f}")
    assert rate == pytest.approx(expected, abs=0.25), (rate, errors, unknowns)


INNER, OUTER, HEIGHT = 1e-3, 6e-3, 1e-3  # m

COAXIAL = """\
schema_version: 1
name: coaxial_{law}
geometry:
  space: 2d_axisymmetric
  regions: [tissue]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [5 mm, 1 mm]
    sides: {{inner: xmin, outer: xmax}}
mesh: {{max_size: 0.1 mm}}
{material}physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: electric_potential, boundaries: inner, electric_potential: {voltage} V}}
      - {{type: ground, boundaries: outer}}
studies:
  main: {{steps: [{{type: stationary, solver: {{relative_tolerance: 1e-10}}}}]}}
probes:
  middle: {{point: [3 mm, 0.5 mm]}}
"""


def _field(law: str, product: float) -> float:
    """``E`` in V/m with ``sigma(E) E = product`` (A/m^2), which grows with ``E``."""
    low, high = 0.0, product / INTACT
    for _ in range(200):
        middle = 0.5 * (low + high)
        low, high = (middle, high) if sigma(law, middle) * middle < product else (low, middle)
    return 0.5 * (low + high)


def _voltage(law: str, per_radian: float, start: float, intervals: int = 4000) -> float:
    """Potential in V at the radius ``start`` over that of the outer one (Simpson's rule)."""
    h = (OUTER - start) / intervals
    values = [_field(law, per_radian / (start + i * h)) for i in range(intervals + 1)]
    return h / 3 * (values[0] + values[-1] + 4 * sum(values[1:-1:2]) + 2 * sum(values[2:-1:2]))


@pytest.mark.parametrize("law", ["sigmoid", "linear"])
def test_coaxial_electrodes(
    law: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    per_radian = 17.0  # I/(2 pi h), in A/m
    assert _field(law, per_radian / INNER) > HIGH > LOW > _field(law, per_radian / OUTER)
    voltage = _voltage(law, per_radian, INNER)
    text = COAXIAL.format(law=law, material=material(law), voltage=repr(voltage))
    out = shared_dir / f"coaxial_{law}"
    report = run(write_model(f"coaxial_{law}", text), out)
    assert report.ok, [str(p) for p in report.problems]
    assert "property_models" in report.manifest
    currents = {
        e["boundary"]: e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "current"
    }
    expected = 2 * math.pi * HEIGHT * per_radian
    [row] = _rows(out / "main_electric_probes.csv")
    middle = float(row["electric_potential [V]"])
    exact = _voltage(law, per_radian, 3e-3)
    print(f"coaxial {law}: I {currents['outer']!r}, exact {expected!r}; V {middle!r}, {exact!r}")
    assert currents["outer"] == pytest.approx(expected, rel=1e-3)
    assert currents["inner"] == pytest.approx(-expected, rel=1e-3)
    assert middle == pytest.approx(exact, rel=1e-3)


SLAB = """\
schema_version: 1
name: slab_memory
geometry:
  space: 1d
  regions: [tissue]
  boundaries: [low, high]
  source: {{primitive: interval, size: [1 cm], sides: {{low: xmin, high: xmax}}}}
mesh: {{max_size: 1 mm}}
{material}physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: ground, boundaries: low}}
      - type: electric_potential
        boundaries: high
        electric_potential: {{expression: "800[V]*sin(pi*t/1[s])"}}
state_variables:
  peak: {{physics: electric, unit: V/m, maximum: norm(grad(electric_potential))}}
studies:
  main: {{steps: [{{type: transient, span: {{end: {end} s, step: 0.25 s}}}}]}}
"""


@pytest.mark.parametrize("end", [0.25, 0.75])
def test_the_conductivity_stays_at_its_highest(
    end: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """At 0.25 s and at 0.75 s the voltage is the same; between them it was higher."""
    name = f"slab_{end:g}".replace(".", "p")
    text = SLAB.format(material=material("sigmoid", ", field: peak"), end=end)
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    field = 8e4 * math.sin(math.pi * end)
    highest = field if end < 0.5 else 8e4
    [current] = [
        e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "current" and e["boundary"] == "low"
    ]
    expected: Any = sigma("sigmoid", highest) * field
    print(f"slab at {end:g} s: J {current!r}, exact {expected!r}")
    assert abs(current) == pytest.approx(expected, rel=1e-6)


TURNED = """\
schema_version: 1
name: turned_field
geometry:
  space: 2d
  regions: [tissue]
  boundaries: [sides]
  source: {{primitive: rectangle, size: [1 cm, 1 cm], sides: {{sides: [xmin, xmax, ymin, ymax]}}}}
mesh: {{max_size: 2 mm}}
{material}physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - type: electric_potential
        boundaries: sides
        electric_potential: {{expression: "if(t < 1.5[s], {first}[V/m]*x, {second}[V/m]*y)"}}
state_variables:
  peak: {{physics: electric, unit: V/m, maximum: norm(grad(electric_potential))}}
studies:
  main: {{steps: [{{type: transient, span: {{start: 1 s, end: 2 s, step: 1 s}}}}]}}
"""


def test_a_field_turned_by_90_degrees_sees_what_the_first_one_opened(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    first, second = 8e4, 5e4  # V/m, along x and then along y
    text = TURNED.format(material=material("sigmoid", ", field: peak"), first=first, second=second)
    report = run(write_model("turned", text), shared_dir / "turned")
    assert report.ok, [str(p) for p in report.problems]
    # The components of the density: the boundary currents would share the corners.
    [density] = [e for e in report.manifest["fields"] if e["name"] == "current_density"]
    expected = sigma("sigmoid", first) * second  # A/m^2, against y
    print(f"turned field: J {density['min']!r} to {density['max']!r}, exact {-expected!r}")
    assert density["min"] == pytest.approx(-expected, rel=1e-6)
    assert abs(density["max"]) < 1e-6 * expected


HEATED = """\
schema_version: 1
name: heated_coaxial
geometry:
  space: 2d_axisymmetric
  regions: [tissue]
  boundaries: [inner, outer]
  source:
    primitive: rectangle
    origin: [1 mm, 0 m]
    size: [5 mm, 1 mm]
    sides: {{inner: xmin, outer: xmax}}
mesh: {{max_size: 0.25 mm}}
{material}physics:
  electric:
    type: electric_currents
    discretization: {{degree: 2}}
    boundary_conditions:
      - type: electric_potential
        boundaries: inner
        electric_potential: {{table: {{time: [0 s, 1 s, 2 s], value: [0 V, 200 V, 120 V]}}}}
      - {{type: ground, boundaries: outer}}
  heat:
    type: heat_transfer
    initial: {{temperature: 25 degC}}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
state_variables:
  peak: {{physics: electric, unit: V/m, maximum: norm(grad(electric_potential))}}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 2 s, step: 1 s}}
        solver: {{relative_tolerance: 1e-10}}
"""


def test_the_joule_heat_is_the_voltage_times_the_current(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    thermal = (
        "      thermal_conductivity: 0.5 W/(m*K)\n"
        "      density: 1000 kg/m^3\n"
        "      heat_capacity: 4000 J/(kg*K)\n"
    )
    text = HEATED.format(material=material("sigmoid", ", field: peak") + thermal)
    report = run(write_model("heated", text), shared_dir / "heated")
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    [current] = [
        e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "current" and e["boundary"] == "outer"
    ]
    [coupling] = report.result.info["coupling"]
    [power] = [
        q["value"]
        for q in coupling["quantities"]
        if q["name"] == "joule_power" and q["region"] is None
    ]
    print(f"Joule heat {power!r} W, U I {120 * current!r} W")
    assert power == pytest.approx(120 * current, rel=1e-6)

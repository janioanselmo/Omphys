"""Transient heat conduction: time convergence (MMS), a Fourier series and the steady limit.

The MMS test drives the time integration of the backend (``integrate``) with the
forms of the formulation and a manufactured source that depends on
``FenicsxContext.time``. The other tests run model files end to end.
Expected time rates: backward Euler -> 1, Crank-Nicolson -> 2 (also with rough
initial data, thanks to its backward Euler start-up).
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

C = 273.15

MMS = """\
schema_version: 1
name: mms_time
geometry:
  space: 1d
  regions: [bar]
  boundaries: [left, right]
  source: {{primitive: interval, size: [1 m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: 0.005 m}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [left, right], temperature: 300 K}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 1 s, step: {dt} s}}, scheme: {scheme}}}
"""


def _mms_error(path: Path) -> float:
    """L2 error at the final time of u = 300 + 50 sin(pi x) cos(t), with P2 elements."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Transient)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = HeatFenicsxFormulation(2)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)

    x, t = ufl.SpatialCoordinate(context.mesh), context.time
    exact = 300 + 50 * ufl.sin(ufl.pi * x[0]) * ufl.cos(t)
    source = 50 * ufl.sin(ufl.pi * x[0]) * (ufl.pi**2 * ufl.cos(t) - ufl.sin(t))  # rho c_p = k = 1
    forms.L = forms.L + source * ufl.TestFunction(forms.space) * context.dx()

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"mms_{path.stem}_")
    assert float(context.time.value) == pytest.approx(1.0)

    dx = ufl.dx(domain=context.mesh, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * dx))
    return float(np.sqrt(context.mesh.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(
    ("scheme", "steps", "expected"),
    [("backward_euler", (0.1, 0.05, 0.025), 1.0), ("crank_nicolson", (0.2, 0.1, 0.05), 2.0)],
)
def test_time_convergence_rate(
    scheme: str,
    steps: tuple[float, ...],
    expected: float,
    write_model: Callable[[str, str], Path],
) -> None:
    import numpy as np

    errors = [
        _mms_error(write_model(f"mms_{scheme}_{i}", MMS.format(dt=dt, scheme=scheme)))
        for i, dt in enumerate(steps)
    ]
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)


SLAB = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [left, right]
  source: {{primitive: interval, size: [{length}], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {max_size}}}
materials:
  m:
    regions: slab
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: {rho} kg/m^3
      heat_capacity: {c_p} J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
{initial}studies:
  main:
    steps:
{steps}
"""


def _slab(name: str, conditions: list[str], steps: list[str], **values: object) -> str:
    initial = values.pop("initial", "")
    return SLAB.format(
        name=name,
        conditions="\n".join(f"      - {c}" for c in conditions),
        steps="\n".join(f"      - {s}" for s in steps),
        initial=f"    initial: {{temperature: {initial}}}\n" if initial else "",
        **values,
    )


FOURIER_END = 10.0  # s


def _fourier_slab(name: str, transient: str) -> str:
    """Slab 1 cm thick at 400 K whose faces are held at 300 K (alpha = 1e-6 m^2/s)."""
    return _slab(
        name,
        ["{type: temperature, boundaries: [left, right], temperature: 300 K}"],
        [transient],
        length="1 cm",
        max_size="0.1 mm",
        k=1,
        rho=1000,
        c_p=1000,
        initial="400 K",
    )


def _fourier_centre() -> float:
    """Fourier series for the centre of the slab of ``_fourier_slab`` at FOURIER_END, in K."""
    length, alpha, t_i, t_s = 0.01, 1.0e-6, 400.0, 300.0  # m, m^2/s, K, K
    return t_s + (t_i - t_s) * sum(
        4
        / (n * math.pi)
        * math.sin(n * math.pi / 2)
        * math.exp(-alpha * (n * math.pi / length) ** 2 * FOURIER_END)
        for n in range(1, 200, 2)
    )


def test_slab_cooling_matches_fourier_series(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    t_end, t_s = FOURIER_END, 300.0  # s, K
    model = _fourier_slab(
        "fourier", "{type: transient, span: {end: 10 s, step: 0.02 s}, output_every: 100}"
    )
    out = shared_dir / "out"
    report = run(write_model("fourier", model), out)
    assert report.ok, [str(p) for p in report.problems]

    centre = _fourier_centre()
    [field] = report.result.fields if report.result else []
    assert field.time == pytest.approx(t_end)
    assert field.minimum == pytest.approx(t_s, abs=1e-9)
    # Backward Euler error, first order in dt: 0.046 K here, 0.012 K with dt = 0.005 s.
    assert field.maximum == pytest.approx(centre, abs=0.1)

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["fields"][0]["time"] == pytest.approx(t_end)
    assert manifest["engine"]["time_steps"] == 500
    assert {Path(f).name for f in manifest["files"]} == {"main_heat.xdmf", "main_heat.h5"}


def test_crank_nicolson_startup_handles_rough_initial_data(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The Rannacher start-up keeps Crank-Nicolson second order for the cooling slab.

    The initial 400 K does not meet the 300 K faces. Without the start-up the
    error at the centre was first order and as large as backward Euler's
    (dt = 0.1 s: 0.23 K for both). Measured with it: 2.0e-3 K at dt = 0.1 s and
    4.9e-2 K at dt = 0.5 s (ratio 24 for a factor 5 in dt), against 0.23 K for
    backward Euler at dt = 0.1 s.
    """
    centre = _fourier_centre()
    errors = {}
    for scheme, dt in [("backward_euler", 0.1), ("crank_nicolson", 0.1), ("crank_nicolson", 0.5)]:
        name = f"rough_{scheme}_{round(dt * 10)}"
        transient = (
            f"{{type: transient, span: {{end: 10 s, step: {dt} s}}, scheme: {scheme}, "
            "output_every: 10}"
        )
        out = shared_dir / name
        report = run(write_model(name, _fourier_slab(name, transient)), out)
        assert report.ok, [str(p) for p in report.problems]
        [field] = report.result.fields if report.result else []
        errors[scheme, dt] = abs(field.maximum - centre)
        if (scheme, dt) == ("crank_nicolson", 0.1):  # the half-steps do not add outputs
            xdmf = (out / "main_heat.xdmf").read_text(encoding="utf-8")
            times = [float(t) for t in re.findall(r'<Time Value="([^"]+)"', xdmf)]
            assert times == pytest.approx([float(t) for t in range(11)])

    euler, crank, coarse = errors.values()
    assert crank < 5e-3, errors
    assert crank < euler / 50, errors
    assert math.log(coarse / crank) / math.log(5) == pytest.approx(2.0, abs=0.25), errors


WALL = {
    "length": "10 cm",
    "max_size": "1 cm",
    "k": 14.9,
    "rho": 7900,
    "c_p": 477,
}
WALL_CONDITIONS = [
    "{type: temperature, boundaries: left, temperature: 200 degC}",
    "{type: convection, boundaries: right, heat_transfer_coefficient: 50 W/(m^2*K), "
    "external_temperature: 20 degC}",
]


def _steady_cooled_face() -> float:
    """Temperature of the convective face of the steady wall, in K."""
    k, length, h, t_hot, t_ext = 14.9, 0.1, 50.0, 200.0 + C, 20.0 + C
    return t_ext + (t_hot - t_ext) / (length / k + 1 / h) / h


def test_long_transient_reaches_the_steady_state(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    model = _slab(
        "long",
        WALL_CONDITIONS,
        ["{type: transient, span: {end: 50000 s, step: 500 s}, output_every: 50}"],
        initial="20 degC",
        **WALL,
    )
    report = run(write_model("long", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(_steady_cooled_face(), rel=1e-9)
    assert field.maximum == pytest.approx(200 + C, rel=1e-12)


def test_transient_after_stationary_stays_steady(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    model = _slab(
        "restart",
        WALL_CONDITIONS,
        [
            "{type: stationary}",
            "{type: transient, span: {end: 1000 s, step: 100 s}, scheme: crank_nicolson}",
        ],
        **WALL,
    )
    out = shared_dir / "out"
    report = run(write_model("restart", model), out)
    assert report.ok, [str(p) for p in report.problems]
    steady, transient = report.result.fields if report.result else ()
    assert steady.time is None
    assert transient.time == pytest.approx(1000.0)
    assert transient.minimum == pytest.approx(steady.minimum, rel=1e-10)
    assert transient.maximum == pytest.approx(steady.maximum, rel=1e-10)
    assert steady.minimum == pytest.approx(_steady_cooled_face(), rel=1e-9)
    names = {Path(f).name for f in report.manifest["files"]}
    assert names == {f"main_step{n}_heat.{ext}" for n in (1, 2) for ext in ("xdmf", "h5")}
    assert "time" not in report.manifest["fields"][0]


def test_transient_without_density_is_reported(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    model = _slab(
        "no_density",
        WALL_CONDITIONS,
        ["{type: transient, span: {end: 10 s, step: 1 s}}"],
        initial="20 degC",
        **WALL,
    ).replace("      density: 7900 kg/m^3\n", "")
    report = run(write_model("no_density", model), shared_dir / "out")
    assert not report.ok
    [problem] = report.problems
    assert "density" in str(problem)
    assert "transient" in str(problem)

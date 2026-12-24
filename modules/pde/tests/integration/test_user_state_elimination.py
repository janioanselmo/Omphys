"""State variables solved inside their carrier's forms (ADR 0042, decision of 23/12/2026).

With ``coupling: implicit`` on a physics with a time derivative the variable takes the
step's theta rule and is eliminated at every point. What a field gives, the variable must
gain, whatever the rate, the stiffness and the way the step is marched:

1. **The step itself**: a uniform box, against the theta rule solved apart (scalar
   arithmetic), for affine and nonlinear rates and rates that read each other.
2. **Conservation in space**: a bar with a gradient, ``int u + int y`` constant. With rates
   linear in the field it is the solver's tolerance; with others, the interpolation's error,
   which falls with the mesh.
3. **Marching**: adaptive steps, events, the start-up halves of Crank-Nicolson.
4. **Groups**, both strategies, a rate that reads two fields; periodic sides; a variable on
   part of the regions; a capacity that reads the variable; a rate that reads a gradient.
5. **Order in time** of a nonlinear stiff exchange against a fine solution.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import math
import re
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [left, right]
  boundaries: [start, end]
  source:
    primitive: interval
    layers: {{left: 0.5 m, right: 0.5 m}}
    sides: {{start: xmin, end: xmax}}
mesh: {{max_size: {size} m}}
materials: {{}}
global_variables:  # not a parameter: its value is not compiled into the forms
  k: {{unit: 1/s, initial: {k} 1/s}}
{more}physics:
  u:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/s
      coefficients:
        damping: 1
        diffusion: 0.01 m^2/s
        source: {{expression: "{source}"}}
    initial: {{u: {{expression: "{initial}"}}}}
{others}state_variables:
{before}{states}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: {end} s, step: {step} s}}, scheme: {scheme}{adaptive}}}
probes:
  at: {{point: [0.3 m]}}
output:
  formats: []
  region_integrals:
    total: {{expression: "{total}", physics: u}}
    stored: {{expression: "y1", physics: u}}
"""
STATE = '  {name}: {{physics: u, rate: "{rate}", initial: 0, coupling: implicit{extra}}}'
UNIFORM = "1 + 0*x/1[m]"
WAVE = "1 + 0.8*cos(3*x/1[m])"


def _shared(read: Callable[[], float]) -> float:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    found: float = comm.bcast(read() if comm.rank == 0 else None, root=0)
    return found


def _last(path: Path, name: str) -> float:
    def read() -> float:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        return float(rows[-1][next(key for key in rows[0] if key.startswith(name))])

    return _shared(read)


class Case:
    """A run of :data:`MODEL`, with what the tests read of it."""

    def __init__(self, folder: Path, notes: list[str], series: dict[str, list[float]]) -> None:
        self.folder = folder
        self.notes = notes
        self.totals = series["total"]
        self.stored = series["stored"]

    def field(self, name: str = "u") -> float:
        return _last(self.folder / f"main_{name}_probes.csv", f"{name} [")

    def state(self, name: str = "y1") -> float:
        return _last(self.folder / f"main_u_{name}_probes.csv", f"{name} [")

    @property
    def drift(self) -> float:
        """Largest relative change of the total."""
        return max(abs(t / self.totals[0] - 1) for t in self.totals)


Solve = Callable[..., Case]


@pytest.fixture
def solve(write_model: Callable[[str, str], Path], shared_dir: Path) -> Solve:
    count = [0]

    def solved(rates: dict[str, str], **given: object) -> Case:
        count[0] += 1
        extra = given.pop("extra", {})
        warned = given.pop("warned", False)
        assert isinstance(extra, dict)
        states = "\n".join(
            STATE.format(name=n, rate=r, extra=extra.get(n, "")) for n, r in rates.items()
        )
        values: dict[str, object] = {
            "size": 0.1, "k": 1.0, "degree": 1,  "initial": UNIFORM,
            "end": 4, "step": 1, "scheme": "backward_euler", "adaptive": "", "more": "",
            "before": "", "others": "", "total": " + ".join(["u", *rates]), **given,
        }  # fmt: skip
        name = f"case{count[0]}"
        text = MODEL.format(name=name, states=states, **values)
        out = shared_dir / name
        report = run(write_model(name, text), out)
        assert report.ok, [str(p) for p in report.problems]
        notes = list(report.result.info.get("notes", ()))
        assert bool([n for n in notes if "not conserved" in n]) is warned
        path = out / "main_u_regions.csv"

        def integrals() -> dict[str, list[float]]:
            """Over both regions, at the output instants."""
            found: dict[str, dict[float, float]] = {"total": {}, "stored": {}}
            with path.open(encoding="utf-8", newline="") as stream:
                for row in csv.DictReader(stream):
                    if row["quantity"] in found:
                        at, sums = float(row["time [s]"]), found[row["quantity"]]
                        sums[at] = sums.get(at, 0.0) + float(row["value"])
            return {name: [sums[t] for t in sorted(sums)] for name, sums in found.items()}

        from mpi4py import MPI

        comm = MPI.COMM_WORLD
        series = comm.bcast(integrals() if comm.rank == 0 else None, root=0)
        return Case(out, notes, series)

    return solved


def _root(function: Callable[[float], float], low: float, high: float) -> float:
    for _ in range(200):
        middle = 0.5 * (low + high)
        low, high = (middle, high) if function(middle) * function(low) > 0 else (low, middle)
    return 0.5 * (low + high)


RATES: dict[str, tuple[str, Callable[[float, float], float]]] = {
    "affine": ("k*u - k*y1", lambda u, y: u - y),
    "langmuir": ("k*u*(1 - y1) - 0.5*k*y1", lambda u, y: u * (1 - y) - 0.5 * y),
    "squares": ("k*u^2 - k*y1^2", lambda u, y: u * u - y * y),
}


@pytest.mark.parametrize("k", [0.3, 46.0, 1e4])
@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
@pytest.mark.parametrize("name", list(RATES))
def test_the_step_is_the_theta_rule_of_both(
    solve: Solve, name: str, scheme: str, k: float
) -> None:
    """The total is 1, so the step is one scalar equation: solved here by bisection."""
    rate, f = RATES[name]
    case = solve({"y1": rate}, source=f"-({rate})", k=k, scheme=scheme, end=4)
    y = 0.0
    steps = [(1.0, 1.0)] * 4 if scheme == "backward_euler" else [(0.5, 1.0)] * 4 + [(1.0, 0.5)] * 2
    for dt, theta in steps:
        known = y + dt * (1 - theta) * k * f(1 - y, y)
        y = _root(lambda new: new - known - dt * theta * k * f(1 - new, new), -1.0, 2.0)  # noqa: B023
    print(f"{name} {scheme} k {k:g}: y {case.state():.12f} against {y:.12f}; {case.drift:.1e}")
    assert case.state() == pytest.approx(y, abs=1e-8)
    assert case.field() == pytest.approx(1 - y, abs=1e-8)
    assert case.drift < (1e-9 if name == "affine" else 1e-8)  # Newton's tolerance


def test_a_chain_of_variables_that_read_each_other(solve: Solve) -> None:
    """``u <-> y1 <-> y2``, stiff: a third each, and nothing lost on the way."""
    first, second = "k*u - k*y1", "k*y1*(2 - y2) - k*y2*(2 - y1)"
    case = solve({"y1": f"{first} - ({second})", "y2": second}, source=f"-({first})", k=200.0,
                 end=60)  # fmt: skip
    print(f"chain: {case.field()} {case.state('y1')} {case.state('y2')} {case.drift:.1e}")
    assert case.drift < 1e-9
    for value in (case.field(), case.state("y1"), case.state("y2")):
        assert value == pytest.approx(1 / 3, abs=1e-6)


@pytest.mark.parametrize(("degree", "scheme"), [(1, "crank_nicolson"), (2, "backward_euler")])
def test_a_linear_exchange_is_conserved_with_gradients(
    solve: Solve, degree: int, scheme: str
) -> None:
    rate = RATES["affine"][0]
    case = solve({"y1": rate}, source=f"-({rate})", k=46.0, scheme=scheme, initial=WAVE,
                 degree=degree)  # fmt: skip
    assert case.drift < 1e-9


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("name", ["langmuir", "squares"])
def test_a_nonlinear_exchange_is_conserved_with_gradients(
    solve: Solve, name: str, degree: int
) -> None:
    """The field's equation reads the variable at the nodes that keep it (ADR 0061, item 6)."""
    rate = RATES[name][0]
    case = solve({"y1": rate}, source=f"-({rate})", k=46.0, initial=WAVE, degree=degree)
    print(f"nonlinear exchange {name}, P{degree}: drift {case.drift:.1e}")
    assert case.drift < 1e-8


def test_a_variable_poorer_than_the_field_conserves_to_the_interpolation(solve: Solve) -> None:
    """Its nodes are too few for the field's equation, which reads it between them."""
    rate = RATES["langmuir"][0]
    drifts = [
        solve({"y1": rate}, source=f"-({rate})", k=46.0, initial=WAVE, size=size, degree=2,
              extra={"y1": ", degree: 1"}).drift
        for size in (0.1, 0.05, 0.025)
    ]  # fmt: skip
    print(f"poorer variable in space: {drifts}")
    assert 1e-7 < drifts[0] < 4e-3
    assert all(math.log2(a / b) > 1.8 for a, b in pairwise(drifts))


def test_a_loss_by_interpolation_is_warned(solve: Solve) -> None:
    """One value per cell for a variable that follows a steep field, on two cells.

    The rate grows with the field: ``u^2`` would feed a negative ``u``, which then blows up.
    """
    rate = "0.01*k*u^3 - k*y1"
    case = solve({"y1": rate}, source=f"-({rate})", k=5.0, initial="1 + 20*(x/1[m])^3", size=0.5,
                 degree=2, extra={"y1": ", degree: 0"}, warned=True,
                 adaptive=", adaptive: {tolerance: 1e-3}")  # fmt: skip
    [note] = [n for n in case.notes if "not conserved" in n]
    found = re.search(r"up to ([0-9.e+-]+) % of the variable's integral", note)
    assert found is not None
    stored = max(case.stored)
    lost = max(abs(t - case.totals[0]) for t in case.totals)
    print(f"interpolation: warned {found.group(1)} %, lost {100 * lost / stored:.3g} %")
    assert float(found.group(1)) / 100 == pytest.approx(lost / stored, rel=0.1)


@pytest.mark.parametrize(
    ("name", "scheme"), [("affine", "crank_nicolson"), ("langmuir", "backward_euler")]
)
def test_adaptive_steps_conserve(solve: Solve, name: str, scheme: str) -> None:
    rate = RATES[name][0]
    case = solve({"y1": rate}, source=f"-({rate})", k=5.0, scheme=scheme,
                 adaptive=", adaptive: {tolerance: 1e-4}")  # fmt: skip
    print(f"adaptive {name} {scheme}: y {case.state()} drift {case.drift:.1e}")
    assert case.drift < 1e-9
    if name == "affine":
        assert case.state() == pytest.approx(0.5, abs=1e-4)


EVENTS = """\
  gate: {unit: "1", initial: 0}
events:
  switch: {physics: u, at: {times: [1.5 s]}, set: gate, value: "1", probe: at}
"""


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_an_event_that_switches_the_exchange_on(solve: Solve, scheme: str) -> None:
    rate = "gate*(k*u - k*y1)"
    case = solve({"y1": rate}, k=2.0, scheme=scheme, end=8, source=f"-({rate})",
                 more=EVENTS)  # fmt: skip
    print(f"event {scheme}: y {case.state()} drift {case.drift:.1e}")
    assert case.drift < 1e-9
    assert case.state() == pytest.approx(0.5, abs=2e-3)


def test_a_variable_on_part_of_the_regions(solve: Solve) -> None:
    """The rate is zero outside its region, for the field's equation as for the variable."""
    rate = RATES["affine"][0]
    case = solve({"y1": rate}, source=f"if(x < 0.5[m], -({rate}), 0[1/s])", k=46.0,
                 initial=WAVE, extra={"y1": ", regions: [left]"})  # fmt: skip
    print(f"one region: drift {case.drift:.1e}")
    assert case.drift < 1e-9


def test_periodic_sides(solve: Solve) -> None:
    """Affine and not: the estimates at the points need the dependent values of the field."""
    more = "constraints:\n  ring: {type: periodic, source: [start], target: [end], "
    more += "translation: [1 m]}\n"
    for name in ("affine", "langmuir"):
        rate = RATES[name][0]
        given = {"source": f"-({rate})", "k": 46.0, "end": 4}
        ring = solve({"y1": rate}, more=more, **given)
        plain = solve({"y1": rate}, **given)
        assert ring.drift < 1e-9
        assert ring.state() == pytest.approx(plain.state(), abs=1e-9)
        wave = solve({"y1": rate}, more=more, initial="1 + 0.5*cos(2*pi*x/1[m])", **given)
        print(f"periodic {name}: drift {wave.drift:.1e}")
        assert wave.drift < (1e-9 if name == "affine" else 5e-3)


SECOND = """\
  w:
    type: pde
    equation:
      form: coefficient
      field: w
      unit: "1"
      source_unit: 1/s
      coefficients:
        damping: 1
        diffusion: 0.02 m^2/s
        source: {expression: "-(RATE)"}
    initial: {w: {expression: "2 - 0.5*x/1[m]"}}
"""


@pytest.mark.parametrize(
    ("name", "scheme"), [("affine", "backward_euler"), ("reaction", "crank_nicolson")]
)
def test_a_group_exchanges_through_one_variable(solve: Solve, name: str, scheme: str) -> None:
    """``u`` and ``w`` both feed ``y1``: both strategies agree and nothing is lost.

    ``reaction`` is ``k (u w - y1^2)``, nonlinear in the variable and in both fields.
    """
    rate = {"affine": "k*(u + w - y1)", "reaction": "k*(u*w - y1^2)"}[name]
    found = []
    for strategy in ("segregated", "monolithic"):
        study = f", coupling_strategy: {strategy}"
        if strategy == "segregated":
            study += ", coupling: {tolerance: 1e-10, max_iterations: 200}"
        case = solve({"y1": rate}, source=f"-({rate})", k=2.0, scheme=scheme, initial=WAVE,
                     others=SECOND.replace("RATE", rate), adaptive=study,
                     total="u + w + 2*y1")  # fmt: skip
        found.append((case.field("u"), case.field("w"), case.state()))
        print(f"group {name} {scheme} {strategy}: {found[-1]} drift {case.drift:.1e}")
        assert case.drift < (1e-8 if name == "affine" else 5e-3)
    assert found[0] == pytest.approx(found[1], rel=1e-6)


QUASI_STATIC = """\
  V:
    type: pde
    equation:
      form: coefficient
      field: V
      unit: "1"
      source_unit: 1/m^2
      coefficients:
        diffusion: 1
        absorption: 1 1/m^2
        source: {expression: "(u + s)*1[1/m^2]"}
"""


def test_a_quasi_static_carrier_in_the_same_group(solve: Solve) -> None:
    """``y1`` is eliminated on ``u``; ``s``, on the quasi-static ``V``, is still iterated.

    The exchange's rate reads ``V``, ``V`` reads ``u`` and ``s``, and ``s`` reads ``V``.
    """
    rate = "(1 + V)*(k*u - k*y1)"
    found = []
    for strategy in ("segregated", "monolithic"):
        study = f", coupling_strategy: {strategy}"
        if strategy == "segregated":
            study += ", coupling: {tolerance: 1e-10, max_iterations: 200}"
        states = '  s: {physics: V, rate: "k*(V - 2*s)", initial: 0, coupling: implicit}\n'
        case = solve({"y1": rate}, source=f"-({rate})", k=3.0, initial=WAVE, adaptive=study,
                     others=QUASI_STATIC, before=states)  # fmt: skip
        found.append(
            (case.field("u"), case.state(), _last(case.folder / "main_V_s_probes.csv", "s"))
        )
        print(f"with a quasi-static carrier, {strategy}: {found[-1]} drift {case.drift:.1e}")
        assert len([n for n in case.notes if "implicit coupling" in n]) == 2
        assert case.drift < 1e-3  # the rate is not linear in the fields
    assert found[0] == pytest.approx(found[1], rel=1e-6)


CAPACITOR = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [bar]
  boundaries: [start, end]
  source: {{primitive: interval, layers: {{bar: 1 m}}, sides: {{start: xmin, end: xmax}}}}
mesh: {{max_size: 0.5 m}}
materials:
  m:
    regions: bar
    properties:
      electrical_conductivity: 0.5 S/m
      relative_permittivity: {{expression: "{relative!r}*(1 + y1)"}}
physics:
  electric:
    type: electric_currents
    options: {{formulation: electroquasistatic}}
    boundary_conditions:
      - {{type: ground, boundaries: start}}
      - {{type: normal_current_density, boundaries: end, current_density: 2 A/m^2}}
    initial: {{electric_potential: 0 V}}
state_variables:
  y1: {{physics: electric, rate: "{rate}", initial: 0, coupling: implicit}}
studies:
  main:
    steps: [{{type: transient, span: {{end: 4 s, step: 1 s}}, scheme: backward_euler}}]
probes: {{at: {{point: [1 m]}}}}
output: {{formats: []}}
"""


@pytest.mark.parametrize("name", ["time", "field"])
def test_a_capacity_that_reads_the_variable(
    write_model: Callable[[str, str], Path], shared_dir: Path, name: str
) -> None:
    """``(1 + y) V' + V/2 = 2`` (1 m, 1 F/m at the start): the new ``y`` weighs the change.

    ``y' = 1``, and ``y' = 2 V/(1 V) - y``, which Newton's method must see in the capacity.
    Nothing but the time derivative reads the variable.
    """
    out = shared_dir / f"capacity_{name}"
    # at the probe, x = 1 m; the potential is linear in x and so is the variable it feeds
    rate = {"time": "1[1/s]", "field": "2[1/(s*V)]*diff(electric_potential, x)*1[m] - 1[1/s]*y1"}
    text = CAPACITOR.format(name=out.name, rate=rate[name], relative=1 / 8.8541878128e-12)
    report = run(write_model(out.name, text), out)
    assert report.ok, [str(p) for p in report.problems]

    v = y = 0.0
    for _ in range(4):

        def after(new: float, before: float = y) -> float:
            return before + 1 if name == "time" else (before + 2 * new) / 2

        def balance(new: float, old: float = v) -> float:
            return (1 + after(new)) * (new - old) + new / 2 - 2

        v = _root(balance, 0.0, 10.0)
        y = after(v)
    found = _last(out / "main_electric_probes.csv", "electric_potential [")
    print(f"capacity {name}: V {found} against {v}")
    assert found == pytest.approx(v, rel=1e-8)
    assert _last(out / "main_electric_y1_probes.csv", "y1 [") == pytest.approx(y, rel=1e-8)


def test_a_rate_that_reads_the_gradient(solve: Solve) -> None:
    """The heat a flow gives off, ``c |grad u|^2``, taken back as a source: Newton's tangent."""
    rate = "k*inner(grad(u), grad(u))*0.01[m^2] - k*y1"
    case = solve({"y1": rate}, source=f"-({rate})", k=3.0, initial=WAVE, degree=1)
    print(f"gradient: drift {case.drift:.1e}")
    assert case.drift < 1e-9


def test_order_in_time_of_a_nonlinear_exchange(solve: Solve) -> None:
    """Against ``y' = f(1 - y, y)`` integrated finely (the total is 1)."""
    rate, f = RATES["langmuir"]
    k, end, n = 1.5, 1.0, 20000
    y, h = 0.0, end / n
    for _ in range(n):  # the classical fourth-order method
        a = k * f(1 - y, y)
        b = k * f(1 - y - h / 2 * a, y + h / 2 * a)
        c = k * f(1 - y - h / 2 * b, y + h / 2 * b)
        d = k * f(1 - y - h * c, y + h * c)
        y += h / 6 * (a + 2 * b + 2 * c + d)
    for scheme, order in (("backward_euler", 1), ("crank_nicolson", 2)):
        errors = [
            abs(solve({"y1": rate}, source=f"-({rate})", k=k, scheme=scheme, end=1, step=step)
                .state() - y)
            for step in (0.1, 0.05, 0.025)
        ]  # fmt: skip
        orders = [math.log2(a / b) for a, b in pairwise(errors)]
        print(f"order {scheme}: errors {errors} orders {orders}")
        assert orders == pytest.approx([order] * 2, abs=0.12)


def test_a_scheme_that_is_not_used_is_noted(solve: Solve) -> None:
    rate = RATES["affine"][0]
    case = solve({"y1": rate}, source=f"-({rate})", extra={"y1": ", scheme: exponential"})
    assert len([n for n in case.notes if "scheme: exponential is not used" in n]) == 1
    case = solve({"y1": rate}, source=f"-({rate})")
    assert not [n for n in case.notes if "is not used" in n]

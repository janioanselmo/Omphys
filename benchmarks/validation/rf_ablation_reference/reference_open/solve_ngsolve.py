r"""Solve the radiofrequency ablation of liver with NGSolve (open reference, ADR 0054).

The problem of ``../model.yaml`` written again from its equations, with NGSolve's own geometry,
mesh, elements and solver, and a time scheme of its own: nothing is read from the Omphys side.
In the half-section (r, z) around the needle:

- electric: ``div(sigma(T) grad V) = 0``, 22 V on the bare tip, 0 V on the far faces;
- heat: ``rho c dT/dt = div(k grad T) + sigma |grad V|^2 + Q_met
  + w_b rho_b c_b exp(-D) (T_a - T)``, 37 degC on the far faces, no heat into the needle;
- damage: ``dD/dt = A exp(-E_a / (R T))`` at every integration point.

Potential and temperature are continuous elements of high order, solved together by Newton's
method; the two ends of the bare tip, where the field is singular, are resolved by geometric
refinement. In time, the two-stage, stiffly accurate SDIRK method of order 2 (Alexander 1977),
with the damage of each stage implicit in the temperature of that stage. The lesion is found by
following the line D = 1 (bisection on ln D along slices), not by counting cells.

``exact_ngsolve.py`` uses this solver on parts of the problem that have an exact answer, and
``published_ngsolve.py`` on a published ablation::

    uv run --only-group reference-ngsolve python \
        benchmarks/validation/rf_ablation_reference/reference_open/solve_ngsolve.py [RUN ...]
"""

from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import open_reference_tools as tools

HERE = Path(__file__).resolve().parent
MM = 1e-3
GAS = 8.314462618  # J/(mol K)
BODY = 310.15  # K, where sigma(T) has its first value


@dataclass(frozen=True, slots=True)
class Case:
    """Geometry (mm) and data (SI) of an ablation; by default those of ``../model.yaml``.

    The sources are there and in ``data/materials/bio/liver.yaml``. With x = T - 37 degC the
    electrical conductivity is ``sigma (1 + slope x + curvature x^2)``, constant outside 37 degC
    to 37 + ``hottest`` unless ``hottest`` is infinite.
    """

    radius: float = 20.0
    height: float = 40.0
    needle: float = 0.75  # radius
    tip: float = 15.0  # height of the needle's end
    bare_end: float = 25.0  # height where the insulation starts
    voltage: float = 22.0
    start: float = BODY  # K, also of the far faces and of the arterial blood
    sigma: float = 0.134
    slope: float = 0.02
    curvature: float = 0.0
    hottest: float = 63.0
    conductivity: float = 0.469
    density: float = 1079.0
    heat_capacity: float = 3540.0
    perfusion: float = 1.54657e-2
    metabolic: float = 10714.47
    blood: float = 1060.0 * 3617.0  # rho_b c_b
    frequency_factor: float = 7.39e39
    activation: float = 2.577e5
    end: float = 120.0  # s


EXAMPLE = Case()
OUTPUTS = 6  # equal intervals between outputs
POINTS = {  # mm; the same names as the probes of ../model.yaml
    "tip_end": (0.0, 15.0),
    "below_tip": (0.0, 13.0),
    "beside_1mm": (1.75, 20.0),
    "beside_tip": (2.0, 20.0),
    "beside_4mm": (4.0, 20.0),
    "beside_shaft": (2.0, 27.0),
}
# name -> (order, levels of geometric refinement, mesh size in mm, time steps)
RUNS = {
    "p3_l2_h4_n48": (3, 2, 4.0, 48),
    "p3_l2_h4_n120": (3, 2, 4.0, 120),
    "p4_l4_h2_n30": (4, 4, 2.0, 30),
    "p4_l4_h2_n60": (4, 4, 2.0, 60),
    "p4_l4_h2_n120": (4, 4, 2.0, 120),
    "p5_l5_h2_n120": (5, 5, 2.0, 120),
    "p6_l6_h1.5_n240": (6, 6, 1.5, 240),
}
YARDSTICK = "p6_l6_h1.5_n240"
GAMMA = 1.0 - 1.0 / math.sqrt(2.0)


def needle_mesh(levels: int, max_size: float, case: Case = EXAMPLE, near: float = 0.0) -> Any:
    """Return the mesh of the liver around the needle (mm), refined at the ends of the bare tip.

    ``near`` is the largest size on the bare tip (0: no limit).
    """
    from netgen.occ import MoveTo, OCCGeometry
    from ngsolve import Mesh

    tip = MoveTo(0, case.tip).Rectangle(case.needle, case.bare_end - case.tip).Face()
    shaft = MoveTo(0, case.bare_end).Rectangle(case.needle, case.height - case.bare_end).Face()
    liver = MoveTo(0, 0).Rectangle(case.radius, case.height).Face() - tip - shaft
    for edge in liver.edges:
        r, z = edge.center.x, edge.center.y
        if min(r, z) < 1e-9 or r > case.radius - 1e-9 or z > case.height - 1e-9:
            edge.name = "axis" if r < 1e-9 else "far"
        else:
            edge.name = "tip" if z < case.bare_end else "shaft"
        if near and edge.name == "tip":
            edge.maxh = near
    marked = 0
    for vertex in liver.vertices:
        if abs(vertex.p.x - case.needle) < 1e-9 and vertex.p.y < case.bare_end + 1e-9:
            vertex.hpref = 1
            marked += 1
    if marked < 2 or {e.name for e in liver.edges} != {"axis", "far", "tip", "shaft"}:
        raise RuntimeError("the needle was not found in the geometry")
    mesh = Mesh(OCCGeometry(liver, dim=2).GenerateMesh(maxh=max_size))
    mesh.RefineHP(levels=levels, factor=0.125)
    return mesh


class Ablation:
    """The coupled problem on one mesh, whose boundaries ``tip`` and ``far`` are the electrodes.

    The temperature is held at that of the start on the boundaries ``fixed``.
    """

    def __init__(self, mesh: Any, order: int, case: Case = EXAMPLE, fixed: str = "far") -> None:
        import ngsolve as ng

        self.mesh, self.order, self.case = mesh, order, case
        potential = ng.H1(mesh, order=order, dirichlet="tip|far")
        temperature = ng.H1(mesh, order=order, dirichlet=fixed)
        self.space = potential * temperature
        self.points = ng.comp.IntegrationRuleSpace(mesh, order=2 * order + 2)
        self.measure = ng.dx(intrules=self.points.GetIntegrationRules())
        self.state = ng.GridFunction(self.space)
        self.voltage, self.rise = self.state.components  # V, and K above the start
        self.voltage.Set(
            mesh.BoundaryCF({"tip": case.voltage}, default=0.0),
            definedon=mesh.Boundaries("tip|far"),
        )
        self.damage = ng.GridFunction(self.points)  # at the start of the stage
        self.old = ng.GridFunction(self.space)  # rise at the start of the stage
        self.step = ng.Parameter(1.0)  # GAMMA dt
        self.storage = ng.Parameter(1.0)  # 0 in a stationary solution
        (v, t), (dv, dt) = self.space.TnT()
        self.weight = 2 * math.pi * ng.x * MM  # with grad.grad in 1/mm^2 one 1e-3 is left
        volume = 2 * math.pi * ng.x * MM**3
        dead = self.damage + self.step * self.storage * self.rate(t)
        exchange = case.perfusion * case.blood * ng.exp(-dead) * t
        power = self.sigma(t) * ng.grad(v) * ng.grad(v) / MM**2
        stored = case.density * case.heat_capacity * (t - self.old.components[1]) / self.step
        conduct = self.weight * self.sigma(t) * ng.grad(v) * ng.grad(dv)
        diffuse = self.weight * case.conductivity * ng.grad(t) * ng.grad(dt)
        heat = volume * (self.storage * stored + exchange - power - case.metabolic) * dt
        form = ng.BilinearForm(self.space)
        form += (conduct + diffuse + heat) * self.measure
        self.form = form
        self.inverse: Any = None
        electric = ng.BitArray(self.space.FreeDofs())
        electric[self.space.Range(1)] = False
        self.newton(electric)  # the potential at the first temperature

    def sigma(self, rise: Any) -> Any:
        """Electrical conductivity (S/m) at a rise above the start."""
        import ngsolve as ng

        case = self.case
        x = rise + case.start - BODY
        if math.isfinite(case.hottest):
            x = ng.IfPos(x - case.hottest, case.hottest, ng.IfPos(x, x, 0.0))
        return case.sigma * (1.0 + case.slope * x + case.curvature * x * x)

    def rate(self, rise: Any) -> Any:
        """Rate of the damage (1/s)."""
        import ngsolve as ng

        case = self.case
        return ng.exp(
            math.log(case.frequency_factor) - case.activation / GAS / (case.start + rise)
        )

    def newton(self, free: Any = None, tolerance: float = 1e-10) -> None:
        """Solve the stage in place for the unknowns ``free`` (all by default).

        The factorised Jacobian is kept from one iteration, stage and step to the next while
        each correction is at most a tenth of the one before.
        """
        residual = self.state.vec.CreateVector()
        change = self.state.vec.CreateVector()
        fresh = free is not None or self.inverse is None
        size = math.inf
        for _ in range(60):
            if fresh:
                self.form.AssembleLinearization(self.state.vec)
                self.inverse = self.form.mat.Inverse(
                    self.space.FreeDofs() if free is None else free, inverse="umfpack"
                )
            self.form.Apply(self.state.vec, residual)
            change.data = self.inverse * residual
            self.state.vec.data -= change
            before, size = size, float(np.abs(change.FV().NumPy()).max())
            if not math.isfinite(size):
                break
            if size < tolerance * 20.0:
                if free is not None:
                    self.inverse = None
                return
            fresh = size > 0.1 * before
        raise RuntimeError("Newton's method did not converge")

    def march(self, dt: float) -> None:
        """Advance one time step (SDIRK of order 2: stages at GAMMA dt and dt)."""
        start = self.state.vec.CreateVector(copy=True)
        damage = self.damage.vec.CreateVector(copy=True)
        rate = self.damage.vec.CreateVector()
        self.step.Set(GAMMA * dt)
        self.old.vec.data = start
        self.newton()
        slope = ((1.0 / (GAMMA * dt)) * (self.state.vec - start)).Evaluate()
        rate.data = self._rates()
        self.old.vec.data = start + (1.0 - GAMMA) * dt * slope
        self.damage.vec.data = damage + (1.0 - GAMMA) * dt * rate
        self.newton()
        self.damage.vec.data += GAMMA * dt * self._rates()

    def _rates(self) -> Any:
        """Rate of the damage at the integration points."""
        import ngsolve as ng

        rates = ng.GridFunction(self.points)
        rates.Interpolate(self.rate(self.rise))
        return rates.vec

    def current(self) -> float:
        """Current out of the tip (A): the electric form with an extension of 1 on the tip."""
        import ngsolve as ng

        one = ng.GridFunction(self.space)
        one.components[0].Set(
            self.mesh.BoundaryCF({"tip": 1.0}, default=0.0),
            definedon=self.mesh.Boundaries("tip|far"),
        )
        residual = self.state.vec.CreateVector()
        self.form.Apply(self.state.vec, residual)
        return float(ng.InnerProduct(residual, one.vec))

    def joule(self) -> float:
        """Power that heats the tissue (W), integrated over the volume."""
        import ngsolve as ng

        gradient = ng.grad(self.voltage)
        density = self.weight * self.sigma(self.rise) * gradient * gradient
        return float(ng.Integrate(density * self.measure, self.mesh))

    def log_damage(self) -> Any:
        """Return ln D as a function of the point: its projection, cell by cell."""
        import ngsolve as ng

        space = ng.L2(self.mesh, order=self.order)
        u, v = space.TnT()
        mass = ng.BilinearForm(space)
        mass += u * v * self.measure
        rhs = ng.LinearForm(space)
        rhs += ng.log(self.damage + 1e-300) * v * self.measure
        mass.Assemble()
        rhs.Assemble()
        field = ng.GridFunction(space)
        field.vec.data = mass.mat.Inverse() * rhs.vec
        return field

    def sample(self, field: Any, r: Any, z: Any) -> Any:
        """Values of a field at arrays of points (mm)."""
        r, z = np.broadcast_arrays(np.asarray(r, dtype=float), np.asarray(z, dtype=float))
        return np.asarray(field(self.mesh(r.ravel(), z.ravel()))).reshape(r.shape)


def crossing(values: Any, low: Any, high: Any) -> Any:
    """Where ``values`` crosses 0 between ``low`` (positive) and ``high`` (negative), by point.

    Bisection down to a few micrometres, then the straight line between the two ends.
    """
    for _ in range(12):
        middle = 0.5 * (low + high)
        positive = values(middle) >= 0.0
        low, high = np.where(positive, middle, low), np.where(positive, high, middle)
    first, last = values(low), values(high)
    return low + (high - low) * np.clip(first / np.where(first > last, first - last, 1.0), 0, 1)


def lesion(problem: Ablation) -> dict[str, float]:
    """Volume (m^3) and size (m) of the region where the damage reached 1.

    ``radius`` is that of the slice through the middle of the bare tip and ``widest`` the
    largest; ``bottom`` and ``top`` are heights, on the axis and on the needle.
    """
    case = problem.case
    field = problem.log_damage()

    def log_damage(r: Any, z: Any) -> Any:
        return problem.sample(field, r, z)

    nodes, weights = np.polynomial.legendre.leggauss(4)
    reach = min(20.0, 0.75 * case.radius)
    lowest, highest = case.tip - 2 * reach / 3, case.bare_end + 2 * reach / 3
    volume, widest, top = 0.0, 0.0, case.tip
    for low, high, inner in ((lowest, case.tip, 0.0), (case.tip, highest, case.needle)):
        edges = np.linspace(low, high, 101)
        half = 0.5 * (edges[1] - edges[0])
        z = (0.5 * (edges[1:] + edges[:-1])[:, None] + half * nodes).ravel()
        start = np.full_like(z, inner)
        dead = log_damage(start, z) >= 0.0
        if not dead.any():
            continue
        edge = crossing(lambda r, z=z: log_damage(r, z), start, np.full_like(z, reach))
        area = math.pi * np.where(dead, edge**2 - inner**2, 0.0)
        volume += float(np.sum(area * np.tile(weights, len(edges) - 1)) * half)
        widest = max(widest, float(edge[dead].max()))
        top = float(z[dead].max())
    if volume == 0.0:
        return {"volume": 0.0, "radius": 0.0, "widest": 0.0, "bottom": MM * top, "top": MM * top}
    one = np.ones(1)
    middle = 0.5 * (case.tip + case.bare_end) * one
    side = case.needle * one
    radius = crossing(lambda r: log_damage(r, middle), side, reach * one)
    bottom = crossing(lambda z: log_damage(0 * one, z), case.tip * one, lowest * one)
    if top > case.tip:
        top = float(crossing(lambda z: log_damage(side, z), top * one, highest * one)[0])
    return {
        "volume": volume * MM**3,
        "radius": MM * float(radius[0]) if log_damage(side, middle)[0] >= 0.0 else 0.0,
        "widest": MM * widest,
        "bottom": MM * float(bottom[0]),
        "top": MM * top,
    }


def hottest(problem: Ablation) -> float:
    """Highest temperature (K) over a fine sample of the tip's surface and the axis below it."""
    case = problem.case
    along = 0.5 - 0.5 * np.cos(np.linspace(0, math.pi, 2001))
    middle = 0.5 * (case.tip + case.bare_end)
    lines = (
        (np.full_like(along, case.needle), case.tip + along * (case.bare_end - case.tip)),
        (along * case.needle, np.full_like(along, case.tip)),
        (np.zeros_like(along), case.tip * along),
        (case.needle + along * 2.0, np.full_like(along, middle)),
    )
    return case.start + max(float(problem.sample(problem.rise, r, z).max()) for r, z in lines)


def solve(order: int, levels: int, max_size: float, steps: int) -> dict[str, Any]:
    """Solve the ablation; every value in SI units."""
    timer = tools.Timer()
    problem = Ablation(needle_mesh(levels, max_size), order)
    series: dict[str, dict[str, float]] = {}
    for index in range(1, steps + 1):
        problem.march(EXAMPLE.end / steps)
        if index % (steps // OUTPUTS):
            continue
        logs = problem.log_damage()
        current = problem.current()
        moment = {
            "current": current,
            "power": problem.joule(),
            "impedance": EXAMPLE.voltage / current,
            "T_max": hottest(problem),
        }
        for name, (r, z) in POINTS.items():
            moment[f"T_{name}"] = BODY + float(problem.sample(problem.rise, [r], [z])[0])
            moment[f"lnD_{name}"] = float(problem.sample(logs, [r], [z])[0])
        moment.update({f"lesion_{k}": v for k, v in lesion(problem).items()})
        series[f"{index * EXAMPLE.end / steps:g}"] = moment
    return {
        "order": order,
        "levels": levels,
        "max_size_mm": max_size,
        "steps": steps,
        "elements": problem.mesh.ne,
        "unknowns": int(problem.space.ndof),
        "elapsed_s": timer.elapsed(),
        "series": series,
    }


def main(names: list[str]) -> None:
    """Run the configurations named (all by default) and write ``results_ngsolve.json``."""
    path = HERE / "results_ngsolve.json"
    runs = tools.read_json(path)["runs"] if names and path.exists() else {}
    for name in names or RUNS:
        runs[name] = solve(*RUNS[name])
        last = runs[name]["series"]["120"]
        print(name, runs[name]["unknowns"], runs[name]["elapsed_s"], last, flush=True)
        data = {
            "code": "NGSolve",
            "versions": tools.versions(tools.NGSOLVE_STACK),
            "yardstick": YARDSTICK,
            "runs": {key: runs[key] for key in RUNS if key in runs},
        }
        tools.write_json(path, data)


if __name__ == "__main__":
    main(sys.argv[1:])

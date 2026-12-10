"""Energy balance of every time step across a contact resistance (ADR 0020, class 2).

A 2D copper square in the corner of a steel plate (the steel is L-shaped, with a
re-entrant corner where the contact faces meet), heated in the copper, a contact
resistance on the two faces they share, the copper's outer faces cooled by
convection, the steel's top face by convection and its far face held at 300 K.
Starting from 300 K, the model is solved to ``k Δt`` for k = 1 ... N; run k and
run k - 1 give the field at both ends of the k-th step (the time grid of run
k - 1 is the start of run k's, the Crank-Nicolson start-up included), and run k
the flows of its last step. For each continuity group (copper, steel), the heat
stored over the step must equal what entered it, exactly as the θ scheme
balances it:

    ∫_g rho c_p (T^k - T^(k-1)) dA / Δt = ∫_g Q dA - Σ (flows leaving g),

the flows being the consistent ones of the manifest (outer faces) and the
contact flow ``∫ (T_copper - T_steel) / R_c`` (both sides), mean over the last
step (``t_(k-1) + θ Δt``). Backward Euler at every step; Crank-Nicolson from the
third step (the first two are the backward Euler half-steps of the start-up).
Also: the two sides of the contact report opposite flows, and the outer
balance (source = stored + flows through ``cooled``, ``top`` and ``cold``).

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration

RHO_CP = {"copper": 8960.0 * 385.0, "steel": 7850.0 * 475.0}  # J/(m^3*K)
SOURCE = 5.0e6  # W/m^3, in the copper
SIDE = 0.01  # m, copper square [-SIDE, 0]^2 inside the plate [-SIDE, SIDE]^2
T0 = 300.0  # K, initial, ambient and fixed temperature
STEPS = 4
DT = 2.0  # s

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [copper, steel]
  boundaries: [cooled, top, cold]
  interfaces:
    joint: {{between: [copper, steel]}}
  source: {{mesh: {mesh}}}
materials:
  copper:
    regions: copper
    properties:
      thermal_conductivity: 400 W/(m*K)
      density: 8960 kg/m^3
      heat_capacity: 385 J/(kg*K)
  steel:
    regions: steel
    properties:
      thermal_conductivity: 44.5 W/(m*K)
      density: 7850 kg/m^3
      heat_capacity: 475 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 500 W/(m^2*K)
        external_temperature: 300 K
      - type: convection
        boundaries: top
        heat_transfer_coefficient: 50 W/(m^2*K)
        external_temperature: 300 K
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 2e-4 m^2*K/W}}
    sources:
      - {{type: heat_source, regions: copper, power_density: 5e6 W/m^3}}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: {end} s, step: {dt} s}}, scheme: {scheme}}}
"""


def _corner_mesh(path: Path, size: float) -> None:
    """The plate [-SIDE, SIDE]^2 m with the copper square [-SIDE, 0]^2 m, meshed at ``size``.

    Groups: ``copper``, ``steel`` (L-shaped), ``cooled`` (the copper's outer
    faces x = -SIDE and y = -SIDE), ``top`` (y = SIDE), ``cold`` (x = SIDE).
    """
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("corner")
        plate = gmsh.model.occ.addRectangle(-SIDE, -SIDE, 0, 2 * SIDE, 2 * SIDE)
        copper = gmsh.model.occ.addRectangle(-SIDE, -SIDE, 0, SIDE, SIDE)
        gmsh.model.occ.fragment([(2, plate)], [(2, copper)])
        gmsh.model.occ.synchronize()
        surfaces = {t: gmsh.model.occ.getCenterOfMass(2, t) for _, t in gmsh.model.getEntities(2)}
        copper_tags = [t for t, c in surfaces.items() if c[0] < 0 and c[1] < 0]
        steel_tags = [t for t in surfaces if t not in copper_tags]
        gmsh.model.addPhysicalGroup(2, copper_tags, name="copper")
        gmsh.model.addPhysicalGroup(2, steel_tags, name="steel")
        centres = {t: gmsh.model.occ.getCenterOfMass(1, t) for _, t in gmsh.model.getEntities(1)}
        groups = {
            "cooled": lambda c: (
                (abs(c[0] + SIDE) < 1e-12 and c[1] < 0) or (abs(c[1] + SIDE) < 1e-12 and c[0] < 0)
            ),
            "top": lambda c: abs(c[1] - SIDE) < 1e-12,
            "cold": lambda c: abs(c[0] - SIDE) < 1e-12,
        }
        for name, where in groups.items():
            gmsh.model.addPhysicalGroup(1, [t for t, c in centres.items() if where(c)], name=name)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _solve(path: Path) -> tuple[Any, list[Any]]:
    """Run the backend on the model's step; return the field (whole mesh) and the flows."""
    import yaml

    from omphys.domain.study import StepStatistics
    from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
    from omphys.infrastructure.gmsh.mesher import GmshMesher
    from omphys.interfaces.api import validate

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    states: dict[str, Any] = {}
    result = FenicsxSolverBackend()._solve_one(
        model,
        meshed,
        model.physics[0],
        model.studies[0].steps[0],
        path.parent / f"{path.stem}_out",
        "main_heat",
        states,
        stepping=StepStatistics(),
    )
    return states["heat"], result[4]


def _stored(field: Any) -> dict[str, float]:
    """``∫ rho c_p T dA`` over the copper and the steel, in J/m (per metre of depth)."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = field.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    in_copper = ufl.conditional(ufl.And(ufl.lt(x[0], 0.0), ufl.lt(x[1], 0.0)), 1.0, 0.0)
    out: dict[str, float] = {}
    for name, weight in (("copper", in_copper), ("steel", 1.0 - in_copper)):
        local = fem.assemble_scalar(fem.form(RHO_CP[name] * weight * field * ufl.dx))
        out[name] = float(mesh.comm.allreduce(local, op=MPI.SUM))
    return out


@pytest.mark.parametrize(
    ("scheme", "degree", "first"),
    [("backward_euler", 1, 1), ("backward_euler", 2, 1), ("crank_nicolson", 2, 3)],
)
def test_every_step_balances_the_energy_of_each_group(
    scheme: str,
    degree: int,
    first: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    from mpi4py import MPI

    mesh = shared_dir / "contact_balance.msh"
    if MPI.COMM_WORLD.rank == 0 and not mesh.exists():
        _corner_mesh(mesh, SIDE / 8)
    MPI.COMM_WORLD.barrier()

    area = SIDE * SIDE
    stored = [{"copper": RHO_CP["copper"] * T0 * area, "steel": RHO_CP["steel"] * T0 * 3 * area}]
    flows: list[dict[Any, float]] = [{}]
    times: list[float] = [0.0]  # s, the instant each run gives its flows at
    for k in range(1, STEPS + 1):
        name = f"contact_balance_{scheme}_p{degree}_{k}"
        text = MODEL.format(
            name=name, mesh=mesh.name, degree=degree, end=k * DT, dt=DT, scheme=scheme
        )
        field, quantities = _solve(write_model(name, text))
        stored.append(_stored(field))
        step_flows: dict[Any, float] = {}
        for _, boundary, _, value, _, sides in quantities:
            step_flows[sides if sides is not None else boundary] = value
        flows.append(step_flows)
        times.append(quantities[0][4])

    source = SOURCE * area  # W/m
    worst = 0.0
    for k in range(first, STEPS + 1):
        f = flows[k]
        theta = 1.0 if scheme == "backward_euler" else 0.5
        assert times[k] == pytest.approx((k - 1 + theta) * DT)
        contact = f[("copper", "steel")]
        assert f[("steel", "copper")] == pytest.approx(-contact, rel=1e-12, abs=1e-9)
        assert 0.0 < contact < source
        copper = (stored[k]["copper"] - stored[k - 1]["copper"]) / DT
        steel = (stored[k]["steel"] - stored[k - 1]["steel"]) / DT
        copper_balance = copper - (source - f["cooled"] - contact)
        steel_balance = steel - (contact - f["top"] - f["cold"])
        worst = max(worst, abs(copper_balance), abs(steel_balance))
        assert copper_balance == pytest.approx(0.0, abs=1e-8 * source), (k, copper, f)
        assert steel_balance == pytest.approx(0.0, abs=1e-8 * source), (k, steel, f)
        # The outer balance of the whole plate follows (the contact cancels).
        outer = copper + steel - (source - f["cooled"] - f["top"] - f["cold"])
        assert outer == pytest.approx(0.0, abs=2e-8 * source)
    print(f"{scheme} P{degree}: largest step imbalance {worst:.3e} W/m of {source:.0f} W/m")

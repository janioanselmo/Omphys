"""Graded meshes at the re-entrant corner of a contact interface (ADR 0020, class 2).

A copper square [-1, 0]^2 m in the corner of a steel plate [-1, 1]^2 m: the
steel is L-shaped, with a re-entrant corner of 270 degrees at the origin where
the two contact faces meet. Copper heated (100 W/m^3, k = 10 W/(m K)), its outer
faces cooled by convection (2 W/(m^2 K) to 300 K); steel k = 1 W/(m K), its face
x = 1 m at 300 K; contact ``R_c = 0.2 m^2 K/W``; other faces insulated.

Next to the corner the contact acts on the steel as a flux condition (Robin, a
lower-order term), so the steel's temperature has the singular part
``r^(2/3) cos(2 φ / 3)`` of an L-shaped domain with insulated edges: it is only
in ``H^(1 + 2/3)``. On uniform meshes a smooth functional then converges at
order ``2 min(p, 2/3) = 4/3`` in h, whatever the degree p. A mesh graded towards
the corner, local size ``h(r) = H r^(1 - μ)`` (floor ``H^(1/μ)``) with
``μ < (2/3) / p``, keeps the number of cells of order ``H^-2`` and restores the
order of smooth solutions.

Measured quantity: the heat flow through the contact (copper into steel), a
global functional. Reference ``Q_REF``: P3 on graded meshes (μ = 0.2), H = 0.1,
0.05, 0.025 m: 27.291212099670, 27.291212168583, 27.291212174533 W/m (steps
6.9e-8, 6.0e-9; the limit is the last value + 5e-10, uncertain to about 2e-10).

Measured on 2026-12-09 (Q error, W/m; rate in H between the last two meshes):

| Mesh | H = 0.1 | 0.05 | 0.025 | 0.0125 | rate |
| --- | --- | --- | --- | --- | --- |
| P1 uniform | 1.63e-2 | 4.66e-3 | 1.30e-3 | 3.80e-4 | 1.77 (tends to 4/3) |
| P1 graded, μ = 0.5 | 5.37e-3 | 1.38e-3 | 3.47e-4 | 8.71e-5 | 1.99 |
| P2 uniform | 6.34e-4 | 1.97e-4 | 6.12e-5 | 2.35e-5 | 1.38 (4/3) |
| P2 graded, μ = 0.25 | 5.40e-7 | 8.82e-8 | 1.07e-8 | 1.2e-9 | 3.2 |

The test runs H = 0.1, 0.05, 0.025 m. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration

Q_REF = 27.29121217505  # W/m, heat flow from the copper into the steel (P3, graded)

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [copper, steel]
  boundaries: [cooled, cold]
  interfaces:
    joint: {{between: [copper, steel]}}
  source: {{mesh: {mesh}}}
materials:
  copper: {{regions: copper, properties: {{thermal_conductivity: 10 W/(m*K)}}}}
  steel: {{regions: steel, properties: {{thermal_conductivity: 1 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: temperature, boundaries: cold, temperature: 300 K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: 2 W/(m^2*K)
        external_temperature: 300 K
      - {{type: thermal_contact, boundaries: joint, contact_resistance: 0.2 m^2*K/W}}
    sources:
      - {{type: heat_source, regions: copper, power_density: 100 W/m^3}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _corner_mesh(path: Path, size: float, mu: float | None) -> None:
    """The plate [-1, 1]^2 m with the copper square [-1, 0]^2 m.

    ``mu`` None: uniform, largest size ``size``. Otherwise graded towards the
    origin: local size ``size * r^(1 - mu)``, at least ``size^(1/mu)`` (r in m).
    Groups: ``copper``, ``steel``, ``cooled`` (the copper's faces x = -1 m and
    y = -1 m), ``cold`` (x = 1 m).
    """
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("corner")
        plate = gmsh.model.occ.addRectangle(-1, -1, 0, 2, 2)
        copper = gmsh.model.occ.addRectangle(-1, -1, 0, 1, 1)
        gmsh.model.occ.fragment([(2, plate)], [(2, copper)])
        gmsh.model.occ.synchronize()
        surfaces = {t: gmsh.model.occ.getCenterOfMass(2, t) for _, t in gmsh.model.getEntities(2)}
        copper_tags = [t for t, c in surfaces.items() if c[0] < 0 and c[1] < 0]
        gmsh.model.addPhysicalGroup(2, copper_tags, name="copper")
        gmsh.model.addPhysicalGroup(2, [t for t in surfaces if t not in copper_tags], name="steel")
        centres = {t: gmsh.model.occ.getCenterOfMass(1, t) for _, t in gmsh.model.getEntities(1)}
        groups = {
            "cooled": lambda c: (
                (abs(c[0] + 1) < 1e-12 and c[1] < 0) or (abs(c[1] + 1) < 1e-12 and c[0] < 0)
            ),
            "cold": lambda c: abs(c[0] - 1) < 1e-12,
        }
        for name, where in groups.items():
            gmsh.model.addPhysicalGroup(1, [t for t, c in centres.items() if where(c)], name=name)
        if mu is None:
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", size)
        else:
            field = gmsh.model.mesh.field.add("MathEval")
            floor = size ** (1.0 / mu)
            gmsh.model.mesh.field.setString(
                field, "F", f"Max({size}*Sqrt(x*x + y*y)^{1.0 - mu}, {floor})"
            )
            gmsh.model.mesh.field.setAsBackgroundMesh(field)
            gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
            gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
            gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 0)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def _contact_flow(path: Path) -> tuple[float, int]:
    """Solve the model; return the flow from the copper into the steel (W/m) and the unknowns."""
    import yaml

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
    )
    sides = {s: v for _, _, _, v, _, s in result[4] if s is not None}
    assert sides[("steel", "copper")] == pytest.approx(-sides[("copper", "steel")], rel=1e-12)
    return sides[("copper", "steel")], int(result[2])


def _errors(
    degree: int,
    mu: float | None,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> tuple[list[float], list[int]]:
    """Errors of the contact flow (W/m) and unknowns for H = 0.1, 0.05, 0.025 m."""
    from mpi4py import MPI

    errors, unknowns = [], []
    for size in (0.1, 0.05, 0.025):
        label = "uniform" if mu is None else f"graded{int(mu * 100)}"
        name = f"contact_corner_p{degree}_{label}_{int(size * 1000)}"
        mesh = shared_dir / f"{name}.msh"
        if MPI.COMM_WORLD.rank == 0:
            _corner_mesh(mesh, size, mu)
        MPI.COMM_WORLD.barrier()
        text = MODEL.format(name=name, mesh=mesh.name, degree=degree)
        flow, dofs = _contact_flow(write_model(name, text))
        errors.append(abs(flow - Q_REF))
        unknowns.append(dofs)
    return errors, unknowns


def _rates(errors: list[float]) -> list[float]:
    """Orders in H between successive meshes (H halves)."""
    return [math.log(errors[i] / errors[i + 1], 2) for i in range(len(errors) - 1)]


@pytest.mark.parametrize(
    ("degree", "mu", "graded_rate", "uniform_rate"),
    [(1, 0.5, 2.0, 1.85), (2, 0.25, 3.05, 1.69)],
)
def test_grading_restores_the_order_at_the_reentrant_corner(
    degree: int,
    mu: float,
    graded_rate: float,
    uniform_rate: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    uniform, uniform_dofs = _errors(degree, None, write_model, shared_dir)
    graded, graded_dofs = _errors(degree, mu, write_model, shared_dir)
    print(f"P{degree} uniform {uniform} {uniform_dofs} rates {_rates(uniform)}")
    print(f"P{degree} graded mu={mu} {graded} {graded_dofs} rates {_rates(graded)}")
    # Pre-asymptotic on these meshes: the uniform order falls towards 4/3 with h (table
    # above), the graded one stays at the smooth order (P1 2) or climbs towards it (P2).
    assert _rates(uniform)[-1] == pytest.approx(uniform_rate, abs=0.15), uniform
    assert _rates(graded)[-1] == pytest.approx(graded_rate, abs=0.15), graded
    assert _rates(graded)[-1] > _rates(uniform)[-1] + 0.1
    # The graded mesh costs 1.8x (P1) to 3.5x (P2) the unknowns for a much smaller error.
    assert graded_dofs[-1] < 4 * uniform_dofs[-1]
    gain = {1: 3.0, 2: 1000.0}[degree]
    assert graded[-1] * gain < uniform[-1], (graded, uniform)

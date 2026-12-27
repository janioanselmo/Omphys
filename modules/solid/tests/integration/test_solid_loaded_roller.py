"""A traction on a boundary that also has a prescribed displacement component (a loaded roller).

The load acts on the free components only (the test functions vanish along the
fixed ones); its part along the fixed components is taken up by the support and
shows in the reaction force, not in the displacement.

- Block in simple shear (plane strain): base fixed, top on a roller
  (``u_y = 0``) carrying a shear traction ``t_x = tau`` and a normal traction
  that the roller takes up, sides loaded by ``sigma_xy``. Exact: ``u_x = tau y / mu``,
  ``u_y = 0``; P1 is exact.
- Block in compression with the Poisson expansion free (plane strain): rollers
  on the base and on the left side, the top compressed by ``t_y = -p`` with its
  tangential displacement prescribed to the exact lateral expansion
  ``u_x = nu (1 + nu) p x / E`` and a tangential traction that the prescribed
  component takes up. Exact and linear; P1 is exact.
- The same two in 3D (a block sheared along two axes under its roller) and in
  axisymmetry (a cylinder compressed by an end that prescribes ``u_r = nu p r / E``).
- MMS (plane strain, 3D and axisymmetric, P1 and P2): one boundary carries the exact
  value of one component (``u_y``, ``u_z``, ``u_r``) and the exact tractions of the
  others, as expressions, plus a traction along the prescribed one that must not change
  the solution. L2 rates p + 1.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import BoundaryQuantity
from omphys.domain.shared import Identifier
from omphys.domain.study import Stationary
from omphys.infrastructure.fenicsx.context import FenicsxContext
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import run, validate
from omphys_solid.infrastructure.fenicsx import SolidFenicsxFormulation

pytestmark = pytest.mark.integration

E, NU = 200e9, 0.3  # Pa, dimensionless
MU = E / (2 * (1 + NU))
LOAD = 50e6  # Pa

BLOCK = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [block]
  boundaries: [base, top, left, right]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    sides: {{base: ymin, top: ymax, left: xmin, right: xmax}}
mesh: {{max_size: 0.125 m}}
materials:
  steel: {{regions: block, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  corner: {{point: [1 m, 1 m]}}
  middle: {{point: [0.5 m, 0.5 m]}}
"""


def _block(name: str, conditions: list[str]) -> str:
    return BLOCK.format(
        name=name, e=E, nu=NU, conditions="\n".join(f"      - {c}" for c in conditions)
    )


def _run(path: Path, out: Path) -> dict[tuple[str, str], BoundaryQuantity]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return {(q.name, q.boundary): q for q in report.result.boundary_quantities}


def _probes(rows: list[dict[str, str]]) -> dict[str, tuple[float, float]]:
    """Displacement (u_x, u_y) in m at each probe."""
    return {
        r["probe"]: (float(r["displacement[0] [m]"]), float(r["displacement[1] [m]"]))
        for r in rows
    }


def test_roller_with_shear_traction_is_exact(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    tau = LOAD
    conditions = [
        "{type: fixed, boundaries: base}",
        "{type: prescribed_displacement, boundaries: top, displacement_y: 0 m}",
        f"{{type: traction, boundaries: top, traction_x: {tau} Pa, traction_y: {3 * tau} Pa}}",
        f"{{type: traction, boundaries: left, traction_y: {-tau} Pa}}",
        f"{{type: traction, boundaries: right, traction_y: {tau} Pa}}",
    ]
    name = "roller_shear"
    forces = _run(write_model(name, _block(name, conditions)), shared_dir / name)
    rows = probe_rows(shared_dir / name / "main_solid_probes.csv")
    values = {k: v.value for k, v in forces.items()}
    print(f"roller with shear: probes {rows}; forces {values}")
    slip = tau / MU  # u_x at y = 1 m
    u = _probes(rows)
    assert u["corner"][0] == pytest.approx(slip, rel=1e-9)
    assert u["middle"][0] == pytest.approx(slip / 2, rel=1e-9)
    # the normal traction 3 tau did not lift the roller nor strain the block
    assert max(abs(u["corner"][1]), abs(u["middle"][1])) < 1e-9 * slip
    assert values[("reaction_force_x", "top")] == pytest.approx(tau, rel=1e-9)
    assert values[("reaction_force_x", "base")] == pytest.approx(-tau, rel=1e-9)
    # sigma_yy = 0: no net normal force through the top; the roller takes up 3 tau
    assert values[("reaction_force_y", "top")] == pytest.approx(0, abs=1e-9 * tau)


def test_compressed_block_with_prescribed_tangential_expansion_is_exact(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    p = LOAD
    lateral = NU * (1 + NU) * p / E  # eps_xx in plane strain, sigma_xx = 0
    axial = -(1 + NU) * (1 - NU) * p / E  # eps_yy
    conditions = [
        "{type: prescribed_displacement, boundaries: base, displacement_y: 0 m}",
        "{type: prescribed_displacement, boundaries: left, displacement_x: 0 m}",
        "{type: prescribed_displacement, boundaries: top, "
        f'displacement_x: {{expression: "{lateral!r} * x"}}}}',
        f"{{type: traction, boundaries: top, traction_x: {5 * p} Pa, traction_y: {-p} Pa}}",
    ]
    name = "roller_compression"
    forces = _run(write_model(name, _block(name, conditions)), shared_dir / name)
    rows = probe_rows(shared_dir / name / "main_solid_probes.csv")
    values = {k: v.value for k, v in forces.items()}
    print(f"compressed block: probes {rows}; forces {values}")
    u = _probes(rows)
    assert u["corner"] == pytest.approx((lateral, axial), rel=1e-9)
    assert u["middle"] == pytest.approx((lateral / 2, axial / 2), rel=1e-9)
    assert values[("reaction_force_y", "top")] == pytest.approx(-p, rel=1e-9)
    assert values[("reaction_force_y", "base")] == pytest.approx(p, rel=1e-9)
    # sigma_xy = 0: the prescribed component takes up the tangential traction 5 p.
    # The corner (0, 1) is held along x by the top and the left side, which share
    # its reaction equally (the convention of omphys.infrastructure.fenicsx.reaction):
    # each is off by 5 p h / 4, their sum is exact.
    top, left = values[("reaction_force_x", "top")], values[("reaction_force_x", "left")]
    assert top + left == pytest.approx(0, abs=1e-9 * p)
    assert abs(top) == pytest.approx(5 * p * 0.125 / 4, rel=1e-9)


CUBE = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [block]
  boundaries: [{boundaries}]
  source: {{primitive: {primitive}, size: {size}, sides: {{{sides}}}}}
mesh: {{max_size: 0.25 m}}
materials:
  steel: {{regions: block, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  corner: {{point: {corner}}}
"""


def test_sheared_block_in_3d_is_exact(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    """``u = (s z, t z, 0) / mu`` under a roller ``u_z = 0`` loaded by ``(s, t, 3 s)``."""
    s, t = LOAD, 0.5 * LOAD
    conditions = [
        "{type: fixed, boundaries: base}",
        "{type: prescribed_displacement, boundaries: top, displacement_z: 0 m}",
        f"{{type: traction, boundaries: top, traction_x: {s} Pa, traction_y: {t} Pa, "
        f"traction_z: {3 * s} Pa}}",
        *(
            f"{{type: traction, boundaries: {side}, traction_z: {value} Pa}}"
            for side, value in (("x0", -s), ("x1", s), ("y0", -t), ("y1", t))
        ),
    ]
    name = "roller_shear_3d"
    text = CUBE.format(
        name=name,
        space="3d",
        boundaries="base, top, x0, x1, y0, y1",
        primitive="box",
        size="[1 m, 1 m, 1 m]",
        sides="base: zmin, top: zmax, x0: xmin, x1: xmax, y0: ymin, y1: ymax",
        e=E,
        nu=NU,
        conditions="\n".join(f"      - {c}" for c in conditions),
        corner="[1 m, 1 m, 1 m]",
    )
    forces = _run(write_model(name, text), shared_dir / name)
    [row] = probe_rows(shared_dir / name / "main_solid_probes.csv")
    u = [float(row[f"displacement[{i}] [m]"]) for i in range(3)]
    values = {k: v.value for k, v in forces.items()}
    print(f"3D roller with shear: u {u}, exact {(s / MU, t / MU, 0)}; forces {values}")
    assert u == pytest.approx((s / MU, t / MU, 0), rel=1e-9, abs=1e-9 * s / MU)
    assert values[("reaction_force_x", "top")] == pytest.approx(s, rel=1e-9)
    assert values[("reaction_force_y", "top")] == pytest.approx(t, rel=1e-9)
    # sigma_zz = 0: the roller takes up the normal traction 3 s
    assert values[("reaction_force_z", "top")] == pytest.approx(0, abs=1e-9 * s)


def test_compressed_cylinder_with_prescribed_radial_expansion_is_exact(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    p = LOAD
    conditions = [
        "{type: prescribed_displacement, boundaries: axis, displacement_r: 0 m}",
        "{type: prescribed_displacement, boundaries: base, displacement_z: 0 m}",
        "{type: prescribed_displacement, boundaries: top, "
        f'displacement_r: {{expression: "{NU * p / E!r} * r"}}}}',
        f"{{type: traction, boundaries: top, traction_r: {5 * p} Pa, traction_z: {-p} Pa}}",
    ]
    name = "roller_cylinder"
    text = CUBE.format(
        name=name,
        space="2d_axisymmetric",
        boundaries="axis, base, top",
        primitive="rectangle",
        size="[0.5 m, 1 m]",
        sides="axis: xmin, base: ymin, top: ymax",
        e=E,
        nu=NU,
        conditions="\n".join(f"      - {c}" for c in conditions),
        corner="[0.5 m, 1 m]",
    )
    forces = _run(write_model(name, text), shared_dir / name)
    [row] = probe_rows(shared_dir / name / "main_solid_probes.csv")
    u = [float(row[f"displacement[{i}] [m]"]) for i in range(2)]
    values = {k: v.value for k, v in forces.items()}
    exact = (NU * p * 0.5 / E, -p / E)
    print(f"compressed cylinder: u {u}, exact {exact}; forces {values}")
    assert u == pytest.approx(exact, rel=1e-9)
    area = math.pi * 0.5**2
    assert values[("reaction_force_z", "top")] == pytest.approx(-p * area, rel=1e-9)
    assert values[("reaction_force_z", "base")] == pytest.approx(p * area, rel=1e-9)


# --------------------------------------------------------------------------------- MMS

E_MMS, NU_MMS = 10.0, 0.3  # Pa, dimensionless
MU_MMS = E_MMS / (2 * (1 + NU_MMS))

LAM_MMS = E_MMS * NU_MMS / ((1 + NU_MMS) * (1 - 2 * NU_MMS))

MMS_MODEL = """\
schema_version: 1
name: mms_roller
geometry:
  space: {space}
  regions: [body]
  boundaries: [held, fed, roller{axis}]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{{sides}}}
mesh: {{max_size: {max_size} m}}
materials:
  m: {{regions: body, properties: {{youngs_modulus: {e} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {{type: fixed, boundaries: held}}  # the test puts the exact displacement there
      - type: prescribed_displacement
        boundaries: roller
{prescribed}
      - type: traction
        boundaries: roller
{traction}
{more}studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@dataclass(frozen=True)
class Manufactured:
    """A case of the MMS: its geometry and what the roller carries, by component."""

    space: str
    sides: str
    fixed: int
    prescribed: str
    tractions: dict[str, str]
    divisions: tuple[int, ...]

    def text(self, divisions: int) -> str:
        axes = "rz" if self.space == "2d_axisymmetric" else "xyz"
        revolved = axes == "rz"
        return MMS_MODEL.format(
            space=self.space,
            axis=", axis" if revolved else "",
            primitive="box" if self.space == "3d" else "rectangle",
            size="[1 m, 1 m, 1 m]" if self.space == "3d" else "[1 m, 1 m]",
            sides=self.sides,
            max_size=1 / divisions,
            e=E_MMS,
            nu=NU_MMS,
            prescribed=f"        displacement_{axes[self.fixed]}: "
            f'{{expression: "({self.prescribed}) * 1[m]"}}',
            traction="\n".join(
                f'        traction_{name}: {{expression: "({value}) * 1[Pa]"}}'
                for name, value in {**self.tractions, axes[self.fixed]: "7"}.items()
            ),
            more="      - {type: prescribed_displacement, boundaries: axis, displacement_r: 0 m}\n"
            if revolved
            else "",
        )


X, Y, R = "x / 1[m]", "y / 1[m]", "r / 1[m]"
CASES = {
    "plane": Manufactured(
        "2d",
        "held: [xmin, ymin], fed: xmax, roller: ymax",
        1,
        f"cos(pi * {X}) * sin(2) + {X}",
        {"x": f"{MU_MMS!r} * (1 - pi * sin(pi * {X}) * (1 + sin(2)))"},
        (8, 16, 32),
    ),
    "3d": Manufactured(
        "3d",
        "held: [xmin, ymin, zmin], fed: [xmax, ymax], roller: zmax",
        2,
        f"cos(pi * {X}) * sin(2) + {Y}",
        {
            "x": f"{-MU_MMS!r} * sin(pi * {X}) * (sin(1) + pi * sin(2))",
            "y": f"{MU_MMS!r} * (2 * sin(pi * {Y}) + 1)",
        },
        (4, 8, 16),
    ),
    "axisymmetric": Manufactured(  # u_r held, sigma_zz given: an end that slides along z
        "2d_axisymmetric",
        "axis: xmin, held: ymin, fed: xmax, roller: ymax",
        0,
        f"{R} * cos({R}) * sin(2)",
        {
            "z": f"{LAM_MMS!r} * sin(2) * (2 * cos({R}) - {R} * sin({R}))"
            f" + {4 * (LAM_MMS + 2 * MU_MMS)!r} * cos(pi * {R})"
        },
        (8, 16, 32),
    ),
}


def _exact(case: str, x: Any) -> Any:
    """Manufactured displacement, in m (in the plane, that of ``test_solid_mms``)."""
    import ufl

    if case == "3d":
        return ufl.as_vector(
            [
                ufl.sin(ufl.pi * x[0]) * ufl.cos(x[2]) + x[1] ** 2,
                ufl.sin(ufl.pi * x[1]) * x[2] ** 2 + x[0] * x[1],
                ufl.cos(ufl.pi * x[0]) * ufl.sin(2 * x[2]) + x[1] * x[2],
            ]
        )
    if case == "axisymmetric":
        r, z = x[0], x[1]
        return ufl.as_vector([r * ufl.cos(r) * ufl.sin(2 * z), ufl.cos(ufl.pi * r) * (z + z**3)])
    return ufl.as_vector(
        [
            ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1]) + x[0] ** 2,
            ufl.cos(ufl.pi * x[0]) * ufl.sin(2 * x[1]) + x[0] * x[1],
        ]
    )


def _anywhere(context: FenicsxContext, found: Any) -> bool:
    """Whether any process found something."""
    from mpi4py import MPI

    return bool(context.mesh.comm.allreduce(bool(found.any()), op=MPI.LOR))


def _l2_error(path: Path, case: str, degree: int) -> float:
    import numpy as np
    import ufl
    from dolfinx import fem
    from dolfinx.fem.petsc import LinearProblem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Stationary)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = SolidFenicsxFormulation(degree)
    forms = formulation.stationary(context, setup)  # the roller's component and tractions
    size = forms.space.dofmap.index_map_bs
    # the test replaces the condition of ``held``, the only one that holds every component
    kept = [
        bc
        for bc in forms.bcs
        if not all(_anywhere(context, bc.dof_indices()[0] % size == i) for i in range(size))
    ]
    assert len(kept) == len(forms.bcs) - 1 == (2 if context.axisymmetric else 1)

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = _exact(case, x)
    sigma = formulation.stress(context, exact, LAM_MMS, MU_MMS)
    n = ufl.FacetNormal(domain)
    if context.axisymmetric:
        divergence = ufl.as_vector(
            [
                sigma[0, 0].dx(0) + sigma[0, 1].dx(1) + (sigma[0, 0] - sigma[2, 2]) / x[0],
                sigma[1, 0].dx(0) + sigma[1, 1].dx(1) + sigma[1, 0] / x[0],
            ]
        )
        sigma = ufl.as_matrix([[sigma[i, j] for j in range(2)] for i in range(2)])
    else:
        divergence = ufl.div(sigma)
    v = ufl.TestFunction(forms.space)
    rhs = (
        forms.L
        - ufl.dot(divergence, v) * context.dx()
        + ufl.dot(sigma * n, v) * context.ds([Identifier("fed")])
    )
    held = fem.Function(forms.space)
    held.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    dofs = context.boundary_dofs(forms.space, [Identifier("held")])
    problem = LinearProblem(
        forms.a,
        rhs,
        bcs=[*kept, fem.dirichletbc(held, dofs)],
        petsc_options={
            "ksp_type": "preonly",
            "pc_type": "lu",
            "pc_factor_mat_solver_type": "mumps",
        },
        petsc_options_prefix=f"mms_roller_{case}_p{degree}_",
    )
    solution = problem.solve()
    uh = solution[0] if isinstance(solution, tuple) else solution
    weight = x[0] if context.axisymmetric else 1
    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
    local = fem.assemble_scalar(fem.form(ufl.inner(uh - exact, uh - exact) * weight * dx))
    return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize("degree", [1, 2])
@pytest.mark.parametrize("case", CASES)
def test_mms_with_a_loaded_roller(
    case: str, degree: int, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    divisions = CASES[case].divisions
    errors = []
    for n in divisions:
        path = write_model(f"mms_roller_{case}_{degree}_{n}", CASES[case].text(n))
        errors.append(_l2_error(path, case, degree))
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"MMS loaded roller {case} P{degree}: L2 rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(degree + 1, abs=0.2), (rate, errors)

"""Two materials in one solid (material per region); serial and ``mpirun -n 2``.

The elastic properties are cell-wise (DG0) fields over the physics' regions, so
each region takes its own material. Two pieces from a Gmsh mesh file:

- In series, a bar of two materials under a uniform tension ``s`` (plane stress,
  3D and 2d_axisymmetric; displacement P1 and the mixed form, ADR 0037): the
  stress is uniaxial in both, so the strain jumps at the interface and the end
  moves ``s (L1 / E1 + L2 / E2)``. With ``nu1 / E1 = nu2 / E2`` the lateral
  contraction is the same in both and the field is piecewise linear, exact with
  P1: the end and interface displacements, the contraction, the reaction ``-s A``,
  the von Mises stress ``s`` and, in the mixed form, the pressure ``-s / 3``.
- In parallel, two layers stretched together (plane strain): with the same
  ``nu`` the deformation is homogeneous and each layer carries its own stress,
  so the reaction is the sum ``-(P1 H1 + P2 H2)``: linear elasticity, and the
  neo-Hookean and Saint Venant-Kirchhoff models at a 30 % stretch.

The mixed form's pressure is continuous (Taylor-Hood): where the exact pressure
jumps at an interface (layers in parallel) it is not exact, so it is checked in
series only, where the pressure is the same on both sides.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import BoundaryQuantity, FieldSummary
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

S = 100e6  # Pa, tension of the bar in series
E1, NU1 = 200e9, 0.3  # Pa, -: steel-like
E2 = 70e9  # Pa: aluminium-like
NU2 = NU1 * E2 / E1  # the same lateral compliance nu / E: compatible contraction
L1, L2 = 0.6, 0.4  # m, lengths in series
H, D, R = 0.2, 0.1, 0.2  # m: height, depth (3D), radius (axisymmetric)


def _mesh(
    path: Path, dim: int, along: int, lengths: tuple[float, float], cross: list[float]
) -> None:
    """Write two pieces (``first``, ``second``) stacked along axis ``along``, and their faces.

    The faces on the planes ``xmin``, ``xmax``, ``ymin``, ``ymax``, ``zmin`` of the
    whole block are physical groups of those names (OpenCASCADE pads the bounding
    boxes by about 1e-7 m, hence the tolerance).
    """
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        pieces = []
        start = 0.0
        for length in lengths:
            size = list(cross)
            size.insert(along, length)
            origin = [0.0] * 3
            origin[along] = start
            if dim == 2:
                pieces.append(occ.addRectangle(origin[0], origin[1], 0, size[0], size[1]))
            else:
                pieces.append(occ.addBox(*origin, *size))
            start += length
        occ.fragment([(dim, pieces[0])], [(dim, pieces[1])])
        occ.synchronize()
        gmsh.model.addPhysicalGroup(dim, [pieces[0]], name="first")
        gmsh.model.addPhysicalGroup(dim, [pieces[1]], name="second")
        extent = list(cross)
        extent.insert(along, sum(lengths))
        planes = {"xmin": (0, 0.0), "xmax": (0, extent[0]), "ymin": (1, 0.0)}
        planes["ymax"] = (1, extent[1])
        if dim == 3:
            planes["zmin"] = (2, 0.0)
        for name, (axis, value) in planes.items():
            tags = []
            for _, tag in gmsh.model.getEntities(dim - 1):
                box = gmsh.model.getBoundingBox(dim - 1, tag)
                if abs(box[axis] - value) < 1e-5 and abs(box[axis + 3] - value) < 1e-5:
                    tags.append(tag)
            gmsh.model.addPhysicalGroup(dim - 1, tags, name=name)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.1)
        gmsh.model.mesh.generate(dim)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [first, second]
  boundaries: {boundaries}
  source: {{mesh: {mesh}}}
materials:
  one: {{regions: first, properties: {{youngs_modulus: {e1!r} Pa, poissons_ratio: {nu1!r}}}}}
  two: {{regions: second, properties: {{youngs_modulus: {e2!r} Pa, poissons_ratio: {nu2!r}}}}}
physics:
  solid:
    type: {physics}
{options}    boundary_conditions:
{conditions}
studies:
  main: {{steps: [{step}]}}
probes:
  interface: {{point: {probe}}}
"""

SOLVER = "solver: {relative_tolerance: 1e-12, absolute_tolerance: 1e-12, max_iterations: 50}"


def _model(
    name: str,
    space: str,
    physics: str,
    boundaries: list[str],
    conditions: list[str],
    probe: str,
    materials: tuple[float, float, float, float],
    options: str = "",
    step: str = "{type: stationary}",
) -> str:
    e1, nu1, e2, nu2 = materials
    return MODEL.format(
        name=name,
        space=space,
        boundaries="[" + ", ".join(boundaries) + "]",
        mesh=f"{name}.msh",
        e1=e1,
        nu1=nu1,
        e2=e2,
        nu2=nu2,
        physics=physics,
        options=options,
        conditions="\n".join(f"      - {c}" for c in conditions),
        step=step,
        probe=probe,
    )


def _run(
    path: Path, out: Path
) -> tuple[dict[tuple[str, str], BoundaryQuantity], dict[str, FieldSummary]]:
    """Run a model; return its boundary quantities by (name, boundary) and fields by name."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {(q.name, q.boundary): q for q in report.result.boundary_quantities}
    fields = {f.name: f for f in report.result.fields}
    return forces, fields


def _write_mesh(
    path: Path, dim: int, along: int, lengths: tuple[float, float], cross: list[float]
) -> None:
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        _mesh(path, dim, along, lengths, cross)
    MPI.COMM_WORLD.barrier()


# --------------------------------------------------------------------------- in series

SERIES = {  # dim, along, cross, physics, boundaries, rollers, load, probe, axis, area, side
    "plane_stress": (
        2, 0, [H], "solid_mechanics_plane_stress", ["xmin", "xmax", "ymin"],
        ["xmin: displacement_x", "ymin: displacement_y"], "xmax: traction_x",
        f"[{L1} m, {H} m]", ("x", 0), H, H,
    ),
    "3d": (
        3, 0, [H, D], "solid_mechanics", ["xmin", "xmax", "ymin", "zmin"],
        ["xmin: displacement_x", "ymin: displacement_y", "zmin: displacement_z"],
        "xmax: traction_x", f"[{L1} m, {H} m, {D} m]", ("x", 0), H * D, H,
    ),
    "2d_axisymmetric": (
        2, 1, [R], "solid_mechanics", ["xmin", "ymin", "ymax"],
        ["ymin: displacement_z", "xmin: displacement_r"], "ymax: traction_z",
        f"[{R} m, {L1} m]", ("z", 1), math.pi * R**2, R,
    ),
}  # fmt: skip


def _pair(text: str) -> tuple[str, str]:
    boundary, name = text.split(": ")
    return boundary, name


@pytest.mark.parametrize("formulation", ["displacement", "mixed"])
@pytest.mark.parametrize("case", ["plane_stress", "3d", "2d_axisymmetric"])
def test_bar_of_two_materials_in_series_is_exact(
    case: str,
    formulation: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    dim, along, cross, physics, boundaries, rollers, load, probe, axis, area, side = SERIES[case]
    mixed = formulation == "mixed"
    if mixed and physics == "solid_mechanics_plane_stress":
        pytest.skip("plane stress has no mixed formulation")
    name = f"series_{case}_{formulation}"
    _write_mesh(shared_dir / f"{name}.msh", dim, along, (L1, L2), cross)
    conditions = [
        f"{{type: prescribed_displacement, boundaries: {b}, {c}: 0 m}}"
        for b, c in map(_pair, rollers)
    ]
    end, component = _pair(load)
    conditions.append(f"{{type: traction, boundaries: {end}, {component}: {S!r} Pa}}")
    options = (
        "    options: {formulation: mixed}\n    discretization: {degree: 2}\n" if mixed else ""
    )
    text = _model(
        name, "2d_axisymmetric" if case == "2d_axisymmetric" else f"{dim}d", physics,
        boundaries, conditions, probe, (E1, NU1, E2, NU2), options,
    )  # fmt: skip
    forces, fields = _run(write_model(name, text), shared_dir / name)
    start = boundaries[0] if case != "2d_axisymmetric" else "ymin"
    axis_name, index = axis
    stretch = S * (L1 / E1 + L2 / E2)
    contraction = -NU1 * S * side / E1
    u = fields["displacement"]
    reaction = forces[(f"reaction_force_{axis_name}", start)].value
    print(
        f"series {case} {formulation}: u {u.minimum!r} {u.maximum!r} vs {contraction!r} "
        f"{stretch!r}, reaction {reaction!r} vs {-S * area!r}"
    )
    assert u.maximum == pytest.approx(stretch, rel=1e-9)
    assert u.minimum == pytest.approx(contraction, rel=1e-9)
    assert reaction == pytest.approx(-S * area, rel=1e-9)
    vm = fields["von_mises_stress"]
    assert (vm.minimum, vm.maximum) == pytest.approx((S, S), rel=1e-8)
    if mixed:
        p = fields["pressure"]
        assert (p.minimum, p.maximum) == pytest.approx((-S / 3, -S / 3), rel=1e-8)
    [row] = probe_rows(shared_dir / name / "main_solid_probes.csv")
    assert float(row[f"displacement[{index}] [m]"]) == pytest.approx(S * L1 / E1, rel=1e-9)


# --------------------------------------------------------------------------- in parallel

H1, H2, LENGTH = 0.2, 0.3, 1.0  # m: layer heights and length
E_SOFT, E_STIFF, NU = 1.0e6, 3.0e6, 0.3  # Pa, Pa, -


def _lame(young: float, nu: float) -> tuple[float, float]:
    return young * nu / ((1 + nu) * (1 - 2 * nu)), young / (2 * (1 + nu))


def _plane_strain(model: str, young: float, stretch: float) -> tuple[float, float]:
    """Nominal stress P11 (Pa) and lateral stretch of uniaxial stress in plane strain.

    The lateral stretch depends on nu only (lambda / mu), so two layers of the
    same nu deform alike.
    """
    lam, mu = _lame(young, NU)
    e = stretch - 1
    if model == "linear_elastic":
        return young / (1 - NU**2) * e, 1 - NU / (1 - NU) * e
    if model == "saint_venant_kirchhoff":
        e11 = (stretch**2 - 1) / 2
        e22 = -lam * e11 / (lam + 2 * mu)
        return stretch * (lam * (e11 + e22) + 2 * mu * e11), math.sqrt(1 + 2 * e22)
    lateral = 1.0  # neo-Hookean: mu (l2^2 - 1) + lam ln(l1 l2) = 0, by Newton's method
    for _ in range(100):
        change = (mu * (lateral**2 - 1) + lam * math.log(stretch * lateral)) / (
            2 * mu * lateral + lam / lateral
        )
        lateral -= change
        if abs(change) < 1e-16:
            break
    return mu * (stretch - 1 / stretch) + lam * math.log(stretch * lateral) / stretch, lateral


@pytest.mark.parametrize(
    ("model", "stretch"),
    [("linear_elastic", 1.001), ("neo_hookean", 1.3), ("saint_venant_kirchhoff", 1.3)],
)
def test_layers_of_two_materials_in_parallel(
    model: str,
    stretch: float,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = f"parallel_{model}"
    _write_mesh(shared_dir / f"{name}.msh", 2, 1, (H1, H2), [LENGTH])
    end = (stretch - 1) * LENGTH
    conditions = [
        "{type: prescribed_displacement, boundaries: xmin, displacement_x: 0 m}",
        "{type: prescribed_displacement, boundaries: ymin, displacement_y: 0 m}",
        f"{{type: prescribed_displacement, boundaries: xmax, displacement_x: {end!r} m}}",
    ]
    text = _model(
        name, "2d", "solid_mechanics", ["xmin", "xmax", "ymin"], conditions,
        f"[{LENGTH} m, {H1} m]", (E_SOFT, NU, E_STIFF, NU),
        f"    options: {{material_model: {model}}}\n",
        f"{{type: stationary, {SOLVER}}}",
    )  # fmt: skip
    forces, fields = _run(write_model(name, text), shared_dir / name)
    soft, lateral = _plane_strain(model, E_SOFT, stretch)
    stiff, _ = _plane_strain(model, E_STIFF, stretch)
    total = soft * H1 + stiff * H2
    u = fields["displacement"]
    reaction = forces[("reaction_force_x", "xmin")].value
    print(
        f"parallel {model} {stretch}: reaction {reaction!r} vs {-total!r}, "
        f"u {u.minimum!r} {u.maximum!r} vs lateral {lateral!r}"
    )
    assert reaction == pytest.approx(-total, rel=1e-9)
    assert forces[("reaction_force_x", "xmax")].value == pytest.approx(total, rel=1e-9)
    assert u.maximum == pytest.approx(end, rel=1e-10)
    assert u.minimum == pytest.approx((lateral - 1) * (H1 + H2), rel=1e-9)
    [row] = probe_rows(shared_dir / name / "main_solid_probes.csv")
    assert float(row["displacement[1] [m]"]) == pytest.approx((lateral - 1) * H1, rel=1e-9)


# --------------------------------------------------------------------------- stress jump


def _cauchy(model: str, young: float, stretch: float) -> tuple[float, float]:
    """Cauchy sigma_11 and the out-of-plane sigma_33 (Pa) of uniaxial plane strain."""
    lam, _ = _lame(young, NU)
    nominal, lateral = _plane_strain(model, young, stretch)
    if model == "linear_elastic":
        return nominal, NU * nominal
    volume = stretch * lateral
    if model == "neo_hookean":
        return nominal / lateral, lam * math.log(volume) / volume
    e11, e22 = (stretch**2 - 1) / 2, (lateral**2 - 1) / 2
    return nominal / lateral, lam * (e11 + e22) / volume


def _von_mises(s11: float, s33: float) -> float:
    return math.sqrt(s11**2 + s33**2 - s11 * s33)


@pytest.mark.parametrize(
    ("model", "stretch", "degree"),
    [
        ("linear_elastic", 1.001, 1),
        ("linear_elastic", 1.001, 2),
        ("neo_hookean", 1.3, 1),
        ("saint_venant_kirchhoff", 1.3, 1),
    ],
)
def test_discontinuous_stress_keeps_the_jump_between_layers(
    model: str,
    stretch: float,
    degree: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    """Layers in parallel: each carries its own stress, which jumps at the interface.

    With ``stress_field: discontinuous`` the stresses are cell by cell (DG0 for
    P1, DG1 for P2): their range is exactly the two layers' values. The
    continuous projection (the default) smears the jump and overshoots both.
    """
    name = f"jump_{model}_p{degree}"
    end = (stretch - 1) * LENGTH
    conditions = [
        "{type: prescribed_displacement, boundaries: xmin, displacement_x: 0 m}",
        "{type: prescribed_displacement, boundaries: ymin, displacement_y: 0 m}",
        f"{{type: prescribed_displacement, boundaries: xmax, displacement_x: {end!r} m}}",
    ]
    soft = _cauchy(model, E_SOFT, stretch)
    stiff = _cauchy(model, E_STIFF, stretch)
    ranges = {}
    for field in ("continuous", "discontinuous"):
        label = f"{name}_{field}"
        _write_mesh(shared_dir / f"{label}.msh", 2, 1, (H1, H2), [LENGTH])
        options = (
            f"    options: {{material_model: {model}, stress_field: {field}}}\n"
            f"    discretization: {{degree: {degree}}}\n"
        )
        text = _model(
            label, "2d", "solid_mechanics", ["xmin", "xmax", "ymin"], conditions,
            f"[{LENGTH} m, {H1} m]", (E_SOFT, NU, E_STIFF, NU), options,
            f"{{type: stationary, {SOLVER}}}",
        )  # fmt: skip
        _, fields = _run(write_model(label, text), shared_dir / label)
        ranges[field] = fields
    vm_soft, vm_stiff = _von_mises(*soft), _von_mises(*stiff)
    jumped = ranges["discontinuous"]["von_mises_stress"]
    smeared = ranges["continuous"]["von_mises_stress"]
    print(
        f"stress jump {model} P{degree}: von Mises exact {vm_soft!r} | {vm_stiff!r}; "
        f"discontinuous {jumped.minimum!r} .. {jumped.maximum!r}; "
        f"continuous {smeared.minimum!r} .. {smeared.maximum!r}"
    )
    assert (jumped.minimum, jumped.maximum) == pytest.approx((vm_soft, vm_stiff), rel=1e-9)
    assert smeared.minimum < vm_soft * (1 - 1e-3)  # the continuous projection overshoots
    assert smeared.maximum > vm_stiff * (1 + 1e-3)
    if model != "linear_elastic":
        xx = ranges["discontinuous"]["cauchy_stress_xx"]
        zz = ranges["discontinuous"]["cauchy_stress_zz"]
        assert (xx.minimum, xx.maximum) == pytest.approx((soft[0], stiff[0]), rel=1e-9)
        assert (zz.minimum, zz.maximum) == pytest.approx((soft[1], stiff[1]), rel=1e-9)

"""Ready-made Gmsh meshes (.msh) with physical groups, end to end.

The files are written here with the Gmsh API (rank 0), as a user would from
Gmsh's GUI. The plane wall (fixed temperature and convection) has a linear
solution, which P1 reproduces exactly; the axisymmetric pipe wall checks the
logarithmic profile.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K, H, T0, T_INF, L = 14.9, 50.0, 473.15, 293.15, 0.1  # W/(m*K), W/(m^2*K), K, K, m
T_COOLED = T_INF + (T0 - T_INF) / (L / K + 1 / H) / H  # 427.924 K

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [hot, cooled]
  source:
{source}
materials:
  steel: {{regions: [{regions}], properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: {t0} K}}
      - type: convection
        boundaries: cooled
        heat_transfer_coefficient: {h} W/(m^2*K)
        external_temperature: {t_inf} K
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _model(name: str, source: str, space: str = "2d", regions: str = "wall", **data: Any) -> str:
    values = {"k": K, "h": H, "t0": T0, "t_inf": T_INF, **data}
    indented = "\n".join(f"    {line}" for line in source.strip().splitlines())
    return MODEL.format(name=name, space=space, regions=regions, source=indented, **values)


Builder = Callable[[Any], None]


@pytest.fixture
def msh_file(shared_dir: Path) -> Callable[[str, Builder], Path]:
    """Write a .msh file once (rank 0) from a function that builds the Gmsh model."""
    from mpi4py import MPI

    def write(name: str, build: Builder) -> Path:
        path = shared_dir / f"{name}.msh"
        if MPI.COMM_WORLD.rank == 0:
            import gmsh

            gmsh.initialize()
            try:
                gmsh.option.setNumber("General.Terminal", 0)
                build(gmsh)
                gmsh.write(str(path))
            finally:
                gmsh.finalize()
        MPI.COMM_WORLD.barrier()
        return path

    return write


def _rectangles(
    widths: list[float], height: float, size: float, x0: float = 0.0
) -> Callable[[Any], tuple[list[int], list[int], int, int]]:
    """Side-by-side rectangles along x; return a builder giving surfaces and edge lines."""

    def build(gmsh: Any) -> tuple[list[int], list[int], int, int]:
        geo = gmsh.model.geo
        xs = [x0]
        for width in widths:
            xs.append(xs[-1] + width)
        bottom = [geo.addPoint(x, 0, 0, size) for x in xs]
        top = [geo.addPoint(x, height, 0, size) for x in xs]
        verticals = [geo.addLine(b, t) for b, t in zip(bottom, top, strict=True)]
        surfaces = []
        for i in range(len(widths)):
            low = geo.addLine(bottom[i], bottom[i + 1])
            high = geo.addLine(top[i + 1], top[i])
            loop = geo.addCurveLoop([low, verticals[i + 1], high, -verticals[i]])
            surfaces.append(geo.addPlaneSurface([loop]))
        geo.synchronize()
        return surfaces, verticals, verticals[0], verticals[-1]

    return build


def _wall(unit_scale: float, groups: dict[str, str], size: float = 0.01) -> Builder:
    """A 10 cm x 20 cm wall (in the file's unit), meshed, with named physical groups."""

    def build(gmsh: Any) -> None:
        s = unit_scale
        surfaces, _, left, right = _rectangles([L * s], 0.2 * s, size * s)(gmsh)
        gmsh.model.addPhysicalGroup(2, surfaces, name=groups["wall"])
        gmsh.model.addPhysicalGroup(1, [left], name=groups["hot"])
        gmsh.model.addPhysicalGroup(1, [right], name=groups["cooled"])
        gmsh.model.mesh.generate(2)

    return build


def test_plane_wall_from_a_mesh_file_in_millimetres(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    msh_file("wall_mm", _wall(1000, {"wall": "Steel", "hot": "Inner", "cooled": "Outer"}))
    source = """\
mesh: wall_mm.msh
unit: mm
regions: {wall: Steel}
boundaries: {hot: Inner, cooled: [Outer]}
"""
    report = run(write_model("wall_mm", _model("wall_mm", source)), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(T0, rel=1e-12)
    assert field.minimum == pytest.approx(T_COOLED, rel=1e-9)  # mm became m: L = 0.1 m
    geometry = report.manifest["geometry"]
    assert geometry["source"] == "mesh"
    assert geometry["unit"] == "mm"
    assert len(geometry["sha256"]) == 64
    assert geometry["regions"]["wall"]["groups"] == ["Steel"]
    assert geometry["regions"]["wall"]["cells"] == report.manifest["mesh"]["cells"]
    assert geometry["boundaries"]["cooled"]["facets"] == 20  # 20 cm edge, 1 cm elements


def test_groups_named_like_the_model_need_no_mapping(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    msh_file("wall", _wall(1, {"wall": "wall", "hot": "hot", "cooled": "cooled"}))
    report = run(write_model("wall", _model("wall", "mesh: wall.msh")), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(T_COOLED, rel=1e-9)


def test_two_groups_make_one_region(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    def build(gmsh: Any) -> None:
        surfaces, _, left, right = _rectangles([0.04, 0.06], 0.2, 0.01)(gmsh)
        gmsh.model.addPhysicalGroup(2, [surfaces[0]], name="Plate")
        gmsh.model.addPhysicalGroup(2, [surfaces[1]], name="Weld")
        gmsh.model.addPhysicalGroup(1, [left], name="hot")
        gmsh.model.addPhysicalGroup(1, [right], name="cooled")
        gmsh.model.mesh.generate(2)

    msh_file("two", build)
    source = "mesh: two.msh\nregions: {wall: [Plate, Weld]}"
    report = run(write_model("two", _model("two", source)), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.minimum == pytest.approx(T_COOLED, rel=1e-9)


def _two_part_problem(gmsh: Any, *, orphan: bool = False, inner: bool = False) -> None:
    surfaces, verticals, left, right = _rectangles([0.04, 0.06], 0.2, 0.01)(gmsh)
    gmsh.model.addPhysicalGroup(2, surfaces[:1] if orphan else surfaces, name="wall")
    gmsh.model.addPhysicalGroup(1, [verticals[1]] if inner else [left], name="hot")
    gmsh.model.addPhysicalGroup(1, [right], name="cooled")
    gmsh.option.setNumber("Mesh.SaveAll", 1 if orphan else 0)
    gmsh.model.mesh.generate(2)


@pytest.mark.parametrize(
    ("build", "source", "message"),
    [
        (_two_part_problem, "mesh: bad.msh\nregions: {wall: Steel}", "no physical group Steel"),
        (
            lambda gmsh: _two_part_problem(gmsh, orphan=True),
            "mesh: bad.msh",
            "belong to no region",
        ),
        (
            lambda gmsh: _two_part_problem(gmsh, inner=True),
            "mesh: bad.msh",
            "boundary hot has 20 facet(s) between two cells",
        ),
    ],
    ids=["missing group", "cells without region", "interior boundary"],
)
def test_mesh_file_problems_are_reported(
    build: Builder,
    source: str,
    message: str,
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    msh_file("bad", build)
    report = run(write_model("bad", _model("bad", source)), shared_dir / "out")
    assert not report.ok
    [problem] = report.problems
    assert message in str(problem), str(problem)


def test_plane_wall_from_second_order_elements(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    def build(gmsh: Any) -> None:
        _wall(1, {"wall": "wall", "hot": "hot", "cooled": "cooled"})(gmsh)
        gmsh.model.mesh.setOrder(2)

    msh_file("curved", build)
    report = run(write_model("curved", _model("curved", "mesh: curved.msh")), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest["geometry"]["geometric_order"] == 2
    [field] = report.result.fields
    assert field.minimum == pytest.approx(T_COOLED, rel=1e-9)
    assert field.maximum == pytest.approx(T0, rel=1e-9)


def test_axisymmetric_pipe_wall_from_a_mesh_file(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    r1, r2, k, h, t1, t_inf = 0.05, 0.08, 0.5, 20.0, 450.0, 290.0

    def build(gmsh: Any) -> None:
        surfaces, _, inner, outer = _rectangles([r2 - r1], 0.01, 0.001, x0=r1)(gmsh)
        gmsh.model.addPhysicalGroup(2, surfaces, name="wall")
        gmsh.model.addPhysicalGroup(1, [inner], name="hot")
        gmsh.model.addPhysicalGroup(1, [outer], name="cooled")
        gmsh.model.mesh.generate(2)

    msh_file("pipe", build)
    model = _model("pipe", "mesh: pipe.msh", space="2d_axisymmetric", k=k, h=h, t0=t1, t_inf=t_inf)
    report = run(write_model("pipe", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    outer_t = t1 - (t1 - t_inf) * math.log(r2 / r1) / (math.log(r2 / r1) + k / (h * r2))
    assert field.minimum == pytest.approx(outer_t, rel=1e-5)


def test_axisymmetric_mesh_must_not_cross_the_axis(
    msh_file: Callable[[str, Builder], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    def build(gmsh: Any) -> None:
        surfaces, _, inner, outer = _rectangles([0.02], 0.01, 0.005, x0=-0.01)(gmsh)
        gmsh.model.addPhysicalGroup(2, surfaces, name="wall")
        gmsh.model.addPhysicalGroup(1, [inner], name="hot")
        gmsh.model.addPhysicalGroup(1, [outer], name="cooled")
        gmsh.model.mesh.generate(2)

    msh_file("cross", build)
    model = _model("cross", "mesh: cross.msh", space="2d_axisymmetric")
    report = run(write_model("cross", model), shared_dir / "out")
    [problem] = report.problems
    assert "must lie at r >= 0" in str(problem)


def test_mesh_groups_lists_the_physical_groups(
    msh_file: Callable[[str, Builder], Path],
) -> None:
    from omphys.interfaces.api import mesh_groups

    path = msh_file("listed", _wall(1, {"wall": "Steel", "hot": "Inner", "cooled": "Outer"}))
    groups = mesh_groups(path)
    assert [(g.dim, g.name) for g in groups] == [(2, "Steel"), (1, "Inner"), (1, "Outer")]
    assert groups[1].elements == 20  # 20 cm edge, 1 cm elements

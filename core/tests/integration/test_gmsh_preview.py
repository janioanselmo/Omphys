"""The geometry preview carries the solver's names and tags (ADR 0036 §6, M0 PR 3).

For every example, and for a mesh file and STL files written here, the
preview (Gmsh only) and the solver's mesh (Gmsh then dolfinx) are built from
the same model: the region, boundary and interface tags must be equal, and
each named facet set must have as many facets in the preview as in the
solver's facet tags (in 1D and 2D also the region cells). Runs serially and
under ``mpirun -n 2`` (the solver's counts are summed over processes; the
preview is built on every process).
"""

from __future__ import annotations

import re
import tomllib
from collections import Counter
from collections.abc import Iterable
from importlib.metadata import distributions
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.preview import NO_TAG, GeometryPreview
from omphys.application.ports.simulation import MeshedGeometry
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import preview, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

ROOT = Path(__file__).parents[3]
EXAMPLES = sorted((ROOT / "examples").rglob("*.yaml"))

MESH_MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [left, right]
  boundaries: [hot, cold]
  interfaces:
    joint: {{between: [left, right]}}
  source:
{source}
materials:
  steel: {{regions: [left, right], properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: hot, temperature: 100 degC}}
      - {{type: temperature, boundaries: cold, temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _solver_counts(meshed: MeshedGeometry) -> tuple[Counter[int], Counter[int]]:
    """Owned cells per region tag and owned facets per facet tag, summed over processes."""
    from mpi4py import MPI

    data: Any = meshed.handle
    topology = data.mesh.topology
    tdim = topology.dim

    def owned(tags: Any, dim: int) -> Counter[int]:
        size = topology.index_map(dim).size_local
        local = Counter(int(v) for i, v in zip(tags.indices, tags.values, strict=True) if i < size)
        total: Counter[int] = Counter()
        for part in MPI.COMM_WORLD.allgather(local):
            total.update(part)
        return total

    return owned(data.cell_tags, tdim), owned(data.facet_tags, tdim - 1)


def _preview_counts(shown: GeometryPreview) -> tuple[Counter[int], Counter[int]]:
    """Region cells (1D, 2D) and facets per boundary or interface tag of the preview."""
    tdim = shown.dimension
    cells: Counter[int] = Counter(
        r for r, d in zip(shown.region, shown.cell_dimension, strict=True) if d == tdim
    )
    facets: Counter[int] = Counter()
    for d, b, i in zip(shown.cell_dimension, shown.boundary, shown.interface, strict=True):
        if d == tdim - 1:
            facets.update(t for t in (b, i) if t != NO_TAG)
    return cells, facets


def _types_of_absent_modules() -> set[str]:
    """Types of physics, couplings and co-simulation of the repository's modules not installed.

    The engine image has only the released ones (``NOT_IN_IMAGE`` in ``image.yml``).
    """
    installed = {d.name for d in distributions()}
    found: set[str] = set()
    for file in (ROOT / "modules").glob("*/pyproject.toml"):
        project = tomllib.loads(file.read_text(encoding="utf-8"))["project"]
        if project["name"] in installed:
            continue
        groups = project["entry-points"]
        for group in ("omphys.physics", "omphys.couplings", "omphys.cosimulation"):
            found.update(groups.get(group, {}))
    return found


def _lacks_a_module(problems: Iterable[object]) -> bool:
    """Whether the example needs a module that is not installed; a wrong type is no excuse."""
    asked = re.compile(r"unknown (?:physics|coupling|co-simulation) type '([^']+)'")
    unknown = {name for problem in problems for name in asked.findall(str(problem))}
    return bool(unknown & _types_of_absent_modules())


def _compare(path: Path, tmp_path: Path) -> GeometryPreview:
    report = validate(path)
    if not report.ok and _lacks_a_module(report.problems):
        pytest.skip(f"a module of {path.name} is not installed")
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None and report.document is not None
    out = tmp_path / "preview.vtu"
    shown = preview(path, out)
    assert shown.ok, [str(p) for p in shown.problems]
    assert shown.preview is not None and out.is_file()
    result = shown.preview
    meshed = GmshMesher().mesh(report.model, report.document.geometry.source, path.parent)

    assert dict(result.region_tags) == dict(meshed.region_tags)
    assert dict(result.boundary_tags) == dict(meshed.boundary_tags)
    assert dict(result.interface_tags) == dict(meshed.interface_tags)
    solver_cells, solver_facets = _solver_counts(meshed)
    preview_cells, preview_facets = _preview_counts(result)
    named = {**result.boundary_tags, **result.interface_tags}
    for name, tag in named.items():
        assert preview_facets[tag] == solver_facets[tag] > 0, name
    if result.dimension < 3:
        assert preview_cells == solver_cells
    else:  # 3D: no volume cells; every region bounds some faces
        assert all(result.names("region").values())
    return result


@pytest.mark.parametrize(
    "path",
    EXAMPLES,
    ids=lambda p: f"{p.parent.name}/{p.stem}" if p.stem != "model" else p.parent.name,
)
def test_example_preview_has_the_solver_names(path: Path, tmp_path: Path) -> None:
    _compare(path, tmp_path)


def test_cad_faces_are_the_entity_of_their_cells() -> None:
    """busbar_joint: each end face is one CAD face; the joint is the face between the bars."""
    path = next(p for p in EXAMPLES if p.parent.name == "busbar_joint")
    report = preview(path)
    assert report.preview is not None
    shown = report.preview
    for tag in (*shown.boundary_tags.values(), *shown.interface_tags.values()):
        entities = {
            e
            for e, b, i in zip(shown.entity, shown.boundary, shown.interface, strict=True)
            if tag in (b, i)
        }
        assert len(entities) == 1
    assert shown.report["source"] == "cad"


def _write_mesh(path: Path) -> None:
    """Two unit squares side by side, physical groups by name; the joint is not a group."""
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        occ.addRectangle(0, 0, 0, 1, 1, 1)
        occ.addRectangle(1, 0, 0, 1, 1, 2)
        occ.fragment([(2, 1)], [(2, 2)])
        occ.synchronize()
        gmsh.model.addPhysicalGroup(2, [1], name="A")
        gmsh.model.addPhysicalGroup(2, [2], name="B")
        edges = {round(occ.getCenterOfMass(1, t)[0], 6): t for _, t in gmsh.model.getEntities(1)}
        gmsh.model.addPhysicalGroup(1, [edges[0.0]], name="west")
        gmsh.model.addPhysicalGroup(1, [edges[2.0]], name="east")
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.25)
        gmsh.model.mesh.generate(2)
        gmsh.write(str(path))
    finally:
        gmsh.finalize()


def test_mesh_file_preview_has_the_solver_names(tmp_path: Path) -> None:
    _write_mesh(tmp_path / "squares.msh")
    source = """\
mesh: squares.msh
unit: m
regions: {left: A, right: B}
boundaries: {hot: west, cold: east}"""
    indented = "\n".join(f"    {line}" for line in source.splitlines())
    path = tmp_path / "model.yaml"
    path.write_text(MESH_MODEL.format(name="squares", space="2d", source=indented), "utf-8")
    shown = _compare(path, tmp_path)
    assert shown.names("interface")["joint"] > 0  # the segments at x = 1, found from the cells


def _box(low: tuple[float, ...], high: tuple[float, ...]) -> list[tuple[tuple[float, ...], ...]]:
    """The 12 facets of a box, outward."""
    x0, y0, z0 = low
    x1, y1, z1 = high
    p = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    quads = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    return [tri for a, b, c, d in quads for tri in ((p[a], p[b], p[c]), (p[a], p[c], p[d]))]


def test_stl_preview_has_the_solver_names(tmp_path: Path) -> None:
    lines = []
    for name, low, high in (("A", (0, 0, 0), (1, 1, 1)), ("B", (1, 0, 0), (2, 1, 1))):
        lines.append(f"solid {name}")
        for tri in _box(low, high):
            lines += ["facet normal 0 0 0", "outer loop"]
            lines += [f"vertex {x} {y} {z}" for x, y, z in tri]
            lines += ["endloop", "endfacet"]
        lines.append(f"endsolid {name}")
    (tmp_path / "blocks.stl").write_text("\n".join(lines) + "\n", "utf-8")
    source = """\
cad: blocks.stl
unit: m
regions: {left: A, right: B}
boundaries: {hot: {plane: {x: 0 m}}, cold: {plane: {x: 2 m}}}"""
    indented = "\n".join(f"    {line}" for line in source.splitlines())
    path = tmp_path / "model.yaml"
    path.write_text(MESH_MODEL.format(name="blocks", space="3d", source=indented), "utf-8")
    text = path.read_text("utf-8").replace("geometry:\n", "mesh: {max_size: 0.5 m}\ngeometry:\n")
    path.write_text(text, "utf-8")
    _compare(path, tmp_path)


GEOMETRY_KEYS = ("schema_version", "name", "parameters", "geometry", "mesh")


@pytest.mark.parametrize(
    "path",
    EXAMPLES,
    ids=lambda p: f"{p.parent.name}/{p.stem}" if p.stem != "model" else p.parent.name,
)
def test_geometry_only_preview_is_the_full_preview(path: Path, tmp_path: Path) -> None:
    """ADR 0036, addendum of 2026-12-13: without materials, physics and studies, same names.

    The example's folder is copied (its CAD, STL or mesh files are relative to the model)
    and the model rewritten with only its geometry blocks, so it no longer validates.
    """
    import shutil

    import yaml

    full = preview(path)
    if not full.ok and _lacks_a_module(full.problems):
        pytest.skip(f"a module of {path.name} is not installed")
    assert full.ok and full.preview is not None, [str(p) for p in full.problems]
    folder = tmp_path / "example"
    shutil.copytree(path.parent, folder, ignore=shutil.ignore_patterns("results*", "*.vtu"))
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    draft = folder / "draft.yaml"
    kept = {k: v for k, v in data.items() if k in GEOMETRY_KEYS}
    # Not sorted: a parameter may use only those declared before it.
    draft.write_text(yaml.safe_dump(kept, sort_keys=False), encoding="utf-8")
    assert not validate(draft).ok
    shown = preview(draft, geometry_only=True)
    assert shown.ok and shown.preview is not None, [str(p) for p in shown.problems]
    assert shown.validation.model is not None and shown.validation.model.physics == ()
    result, expected = shown.preview, full.preview
    assert dict(result.region_tags) == dict(expected.region_tags)
    assert dict(result.boundary_tags) == dict(expected.boundary_tags)
    assert dict(result.interface_tags) == dict(expected.interface_tags)
    assert _preview_counts(result) == _preview_counts(expected)
    assert len(result.cells) == len(expected.cells)

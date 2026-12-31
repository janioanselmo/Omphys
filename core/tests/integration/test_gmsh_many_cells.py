"""The warning of sizes that ask for very many cells comes before the mesh, which goes on."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.infrastructure.gmsh import mesher
from omphys.infrastructure.gmsh.common import build_mesh
from omphys.infrastructure.gmsh.estimate import cells_told_to
from omphys.infrastructure.gmsh.mesher import GmshMesher, builder_for
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
gmsh = pytest.importorskip("gmsh")

MODEL = """\
schema_version: 1
name: plate
geometry:
  space: 2d
  regions: [body]
  boundaries: [left, right]
  source: {primitive: rectangle, size: [10 cm, 10 cm], sides: {left: xmin, right: xmax}}
mesh: {max_size: 1 cm}
materials:
  copper: {regions: body, properties: {thermal_conductivity: 400 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {type: temperature, boundaries: left, temperature: 300 K}
      - {type: temperature, boundaries: right, temperature: 310 K}
studies:
  main: {steps: [{type: stationary}]}
"""


class _Events:
    def __init__(self) -> None:
        self.seen: list[tuple[str, dict[str, Any]]] = []

    def emit(self, event: str, data: Mapping[str, Any]) -> None:
        self.seen.append((event, dict(data)))


def _model(tmp_path: Path, mesh: str = "") -> Path:
    path = tmp_path / "model.yaml"
    path.write_text(MODEL.replace("{max_size: 1 cm}", mesh or "{max_size: 1 cm}"), "utf-8")
    return path


def _estimates(path: Path) -> tuple[list[int], int]:
    """The estimates told while the model is meshed, and the cells of the mesh."""
    report = validate(path)
    assert report.model is not None, report.problems
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    told: list[int] = []

    def tell(cells: int) -> None:
        assert not gmsh.model.mesh.getElements(2)[1], "the mesh was made already"
        told.append(cells)

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        with cells_told_to(tell):
            build_mesh(
                gmsh, builder_for(source).plan(report.model, source, path.parent), report.model
            )
        return told, sum(len(tags) for tags in gmsh.model.mesh.getElements(2)[1])
    finally:
        gmsh.finalize()


def test_the_estimate_comes_before_the_mesh(tmp_path: Path) -> None:
    told, cells = _estimates(_model(tmp_path))
    assert len(told) == 1
    assert told[0] == pytest.approx(cells, rel=0.3)


def test_a_level_alone_needs_no_estimate(tmp_path: Path) -> None:
    assert _estimates(_model(tmp_path, "{level: coarse}"))[0] == []


def test_a_run_warns_before_the_mesh_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under MPI too, where only the process that meshes says it."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    folder = Path(comm.bcast(str(tmp_path), root=0))
    if comm.rank == 0:
        _model(folder)
    comm.barrier()

    def told(cells: int, *, level: bool) -> str:
        return f"{cells} cells, {level}"

    monkeypatch.setattr(mesher, "many_cells_warning", told)
    events, at_once = _Events(), list[str]()
    report = run(folder / "model.yaml", folder / "out", progress=events, on_warning=at_once.append)
    assert report.ok, report.problems
    if comm.rank != 0:
        assert at_once == []
        return
    names = [name for name, _ in events.seen]
    assert names[names.index("mesh_start") + 1 :][:2] == ["warning", "mesh_end"]
    assert [data["message"] for name, data in events.seen if name == "warning"] == at_once
    assert len(at_once) == 1


def test_an_estimate_that_fails_does_not_stop_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any) -> int:
        raise RuntimeError

    monkeypatch.setattr("omphys.infrastructure.gmsh.estimate.estimate_cells", broken)
    path = _model(tmp_path)
    report = validate(path)
    assert report.model is not None
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    assert GmshMesher(_Events()).mesh(report.model, source, tmp_path).cells > 0

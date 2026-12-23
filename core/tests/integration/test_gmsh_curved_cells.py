"""Second-order (curved) cells, ``mesh.geometric_order: 2``: what the mesher hands to dolfinx.

- The area and the volume of a disc and a ball, and their outer measure, converge at
  order 4 (straight cells: 2), for primitives, shapes and a CAD file; interfaces
  between regions follow the curve too, also with local refinement.
- Boundary selectors by plane and box pick the same facets; the preview is the same.
- Cells folded by a curved side close to another are repaired, or refused with
  the key and the place; the quality report counts what is left.
- A mesh file brings the order of its cells; STL, constraints and files of straight or mixed
  cells are refused.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.application.ports.simulation import MeshedGeometry, SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.mesher import GmshMesher, GmshQualityInspector
from omphys.infrastructure.gmsh.preview import GmshPreviewer
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")  # first: the unit runners have gmsh without its libraries
gmsh = pytest.importorskip("gmsh")

DISC = {
    "space": "2d",
    "regions": ["a"],
    "boundaries": ["skin"],
    "source": {"primitive": "disk", "radius": "1 m", "sides": {"skin": "outer"}},
}
BALL = {**DISC, "space": "3d"}
BALL["source"] = {"primitive": "sphere", "radius": "1 m", "sides": {"skin": "outer"}}
NESTED = {
    "space": "2d",
    "regions": ["a", "b"],
    "boundaries": ["skin"],
    "interfaces": {"joint": {"between": ["a", "b"]}},
    "source": {
        "shapes": {
            "large": {"primitive": "disk", "radius": "1 m"},
            "small": {"primitive": "disk", "radius": "0.5 m"},
        },
        "regions": {"a": "small", "b": {"difference": ["large", "small"]}},
        "boundaries": {"skin": "large.outer"},
    },
}
NESTED_BALLS = {
    **NESTED,
    "space": "3d",
    "source": {
        **NESTED["source"],  # type: ignore[dict-item]
        "shapes": {
            "large": {"primitive": "sphere", "radius": "1 m"},
            "small": {"primitive": "sphere", "radius": "0.5 m"},
        },
    },
}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _on_root(act: Callable[[], None]) -> None:
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        act()
    MPI.COMM_WORLD.barrier()


def _model(folder: Path, geometry: dict[str, Any], mesh: dict[str, Any], **more: Any) -> Any:
    """Write a heat model on the geometry; return it with its source."""
    data = {
        "schema_version": 1,
        "name": "part",
        "geometry": geometry,
        "mesh": mesh,
        "materials": {
            "m": {
                "regions": geometry["regions"],
                "properties": {"thermal_conductivity": "1 W/(m*K)"},
            }
        },
        "physics": {"heat": {"type": "heat_transfer"}},
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
        **more,
    }
    path = folder / "model.yaml"
    _on_root(lambda: path.write_text(yaml.safe_dump(data), encoding="utf-8") and None)
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model: SimulationModel = report.model
    return model, geometry["source"]


def _mesh(folder: Path, geometry: dict[str, Any], mesh: dict[str, Any]) -> MeshedGeometry:
    model, source = _model(folder, geometry, mesh)
    return GmshMesher().mesh(model, source, folder)


def _measures(meshed: MeshedGeometry) -> tuple[float, float]:
    """Volume of the regions and area of the boundary ``skin`` (area and length in 2D)."""
    import ufl
    from dolfinx import default_scalar_type, fem
    from mpi4py import MPI

    data = meshed.handle
    one = fem.Constant(data.mesh, default_scalar_type(1.0))
    ds = ufl.Measure("ds", domain=data.mesh, subdomain_data=data.facet_tags)

    def total(form: Any) -> float:
        value = fem.assemble_scalar(fem.form(form))
        return float(data.mesh.comm.allreduce(value, op=MPI.SUM))

    skin = ds(meshed.boundary_tags["skin"], metadata={"quadrature_degree": 8})
    return total(one * ufl.dx(domain=data.mesh)), total(one * skin)


def _step(folder: Path) -> dict[str, Any]:
    """A STEP file (metres) of the disc, and the geometry that reads it."""

    def write() -> None:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "M")
            gmsh.model.occ.addDisk(0, 0, 0, 1, 1)
            gmsh.model.occ.synchronize()
            gmsh.write(str(folder / "disc.brep"))
        finally:
            gmsh.finalize()

    _on_root(write)
    return {
        **DISC,
        "source": {
            "cad": "disc.brep",
            "unit": "m",
            "boundaries": {"skin": {"box": [["-2 m", "-2 m"], ["2 m", "2 m"]]}},
        },
    }


@pytest.mark.parametrize(
    ("case", "sizes", "exact"),
    [
        ("disc", (0.2, 0.1), (math.pi, 2 * math.pi)),
        ("ball", (0.4, 0.2), (4 / 3 * math.pi, 4 * math.pi)),
        ("cad", (0.2, 0.1), (math.pi, 2 * math.pi)),
    ],
)
def test_area_and_volume_converge_at_order_four(
    case: str, sizes: tuple[float, float], exact: tuple[float, float], folder: Path
) -> None:
    geometry = {"disc": DISC, "ball": BALL}.get(case) or _step(folder)
    dim = int(geometry["space"][0])
    rates = {}
    for order in (1, 2):
        found = []
        for size in sizes:
            meshed = _mesh(folder, geometry, {"max_size": f"{size} m", "geometric_order": order})
            assert meshed.handle.mesh.geometry.cmaps[0].degree == order
            errors = [abs(m / e - 1) for m, e in zip(_measures(meshed), exact, strict=True)]
            found.append((*errors, meshed.cells ** (-1 / dim)))
        coarse, fine = found
        span = math.log(coarse[2] / fine[2])
        rates[order] = [math.log(coarse[i] / fine[i]) / span for i in (0, 1)]
    assert all(1.7 < rate < 2.4 for rate in rates[1]), rates
    assert all(rate > 3.6 for rate in rates[2]), rates


@pytest.mark.parametrize(("geometry", "exact"), [(NESTED, math.pi), (NESTED_BALLS, math.pi)])
def test_interfaces_are_curved(geometry: dict[str, Any], exact: float, folder: Path) -> None:
    """The circle (length pi) and the sphere (area pi) of radius 0.5 m, with refinement there."""
    refinement = {"rim": {"boundaries": ["joint"], "size": "0.08 m"}}
    key = "length_m" if geometry["space"] == "2d" else "area_m2"
    errors = {}
    for order in (1, 2):
        meshed = _mesh(
            folder,
            geometry,
            {"max_size": "0.3 m", "geometric_order": order, "refinements": refinement},
        )
        entry = meshed.report["interfaces"]["joint"]
        errors[order] = abs(entry[key] / exact - 1), entry["facets"]
        assert ("geometric_order" in meshed.report) == (order == 2)
    assert errors[1][1] == errors[2][1]  # the same cells
    assert errors[2][0] < 1e-5 < 5e-4 < errors[1][0]


def test_an_interval_takes_order_two(folder: Path) -> None:
    geometry = {
        "space": "1d",
        "regions": ["a", "b"],
        "boundaries": ["skin"],
        "interfaces": {"joint": {"between": ["a", "b"]}},
        "source": {
            "primitive": "interval",
            "layers": {"a": "1 m", "b": "2 m"},
            "sides": {"skin": "xmax"},
        },
    }
    meshed = _mesh(folder, geometry, {"max_size": "0.5 m", "geometric_order": 2})
    assert meshed.report["interfaces"]["joint"]["facets"] == 1
    assert _measures(meshed) == pytest.approx((3.0, 1.0))


def _ring(inner: float) -> dict[str, Any]:
    return {
        **DISC,
        "source": {
            "primitive": "annulus",
            "inner_radius": f"{inner} m",
            "outer_radius": "1 m",
            "sides": {"skin": ["inner", "outer"]},
        },
    }


def test_folded_cells_of_a_thin_ring_are_repaired(folder: Path) -> None:
    """2 cm thick, meshed at 0.5 m: the chords of the outside cut the inside by far."""
    settings = {"max_size": "0.5 m", "geometric_order": 2}
    meshed = _mesh(folder, _ring(0.98), settings)
    assert meshed.report["repaired_cells"] > 0
    assert meshed.quality["inverted"] == 0
    area, length = _measures(meshed)
    assert area == pytest.approx(math.pi * (1 - 0.98**2), rel=0.05)
    assert length == pytest.approx(2 * math.pi * 1.98, rel=1e-3)
    model, source = _model(folder, _ring(0.98), settings)
    quality = GmshQualityInspector().quality(model, source, folder)  # omphys mesh --quality
    assert quality["sicn"]["min"] == pytest.approx(meshed.quality["sicn"]["min"], rel=1e-3)


def test_cells_that_stay_folded_are_refused(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gmsh.model.mesh, "optimize", lambda *_: None)
    with pytest.raises(SimulationError, match=r"second-order cell\(s\) are folded over") as error:
        _mesh(folder, _ring(0.98), {"max_size": "0.5 m", "geometric_order": 2})
    assert error.value.location == ("mesh", "geometric_order")
    assert "near (" in str(error.value) and "mesh.refinements" in str(error.value)


@pytest.mark.parametrize("geometry", [NESTED, BALL], ids=["2d", "3d"])
def test_the_preview_does_not_depend_on_the_order(geometry: dict[str, Any], folder: Path) -> None:
    previews = []
    for order in (1, 2):
        model, source = _model(folder, geometry, {"max_size": "0.3 m", "geometric_order": order})
        previews.append(GmshPreviewer().preview(model, source, folder))
    assert previews[0] == previews[1]


def test_constraints_need_straight_cells(folder: Path) -> None:
    square = {
        **DISC,
        "boundaries": ["left", "right", "top"],
        "source": {
            "primitive": "rectangle",
            "size": ["1 m", "1 m"],
            "sides": {"left": "xmin", "right": "xmax", "top": "ymax"},
        },
    }
    held = {"type": "temperature", "boundaries": "top", "temperature": "300 K"}
    pair = {"type": "periodic", "source": "left", "target": "right"}
    model, source = _model(
        folder,
        square,
        {"max_size": "0.5 m", "geometric_order": 2},
        physics={"heat": {"type": "heat_transfer", "boundary_conditions": [held]}},
        constraints={"cell": {**pair, "translation": ["1 m", "0 m"]}},
    )
    with pytest.raises(SimulationError, match="constraints need straight cells") as error:
        GmshMesher().mesh(model, source, folder)
    assert error.value.location == ("mesh", "geometric_order")


# --------------------------------------------------------------------------- mesh files


def _msh(folder: Path, order: int, edit: Callable[[], None] | None = None) -> dict[str, Any]:
    """A mesh file, in mm, of the disc of 1 m, and the geometry that reads it."""

    def write() -> None:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            disc = gmsh.model.occ.addDisk(0, 0, 0, 1000, 1000)
            gmsh.model.occ.synchronize()
            gmsh.model.addPhysicalGroup(2, [disc], name="a")
            [(_, rim)] = gmsh.model.getBoundary([(2, disc)], oriented=False)
            gmsh.model.addPhysicalGroup(1, [rim], name="skin")
            gmsh.option.setNumber("Mesh.MeshSizeMax", 200)
            gmsh.model.mesh.generate(2)
            gmsh.model.mesh.setOrder(order)
            if edit is not None:
                edit()
            gmsh.write(str(folder / "disc.msh"))
        finally:
            gmsh.finalize()

    _on_root(write)
    return {**DISC, "source": {"mesh": "disc.msh", "unit": "mm"}}


@pytest.mark.parametrize("settings", [{}, {"geometric_order": 2}])
def test_a_mesh_file_brings_its_second_order_cells(settings: dict[str, Any], folder: Path) -> None:
    geometry = _msh(folder, 2)
    meshed = _mesh(folder, geometry, settings)
    assert meshed.report["geometric_order"] == 2
    assert _measures(meshed) == pytest.approx((math.pi, 2 * math.pi), rel=1e-5)
    assert max(abs(c) for w in meshed.quality["worst"] for c in w["centroid"]) < 1.0
    model, source = _model(folder, geometry, settings)
    shown = GmshPreviewer().preview(model, source, folder)
    inside = [c for c, d in zip(shown.cells, shown.cell_dimension, strict=True) if d == 2]
    assert len(inside) == meshed.cells
    assert all(len(c) == 3 for c in inside)
    assert shown.boundary.count(shown.boundary_tags["skin"]) > 0


def _move_a_middle_node() -> None:
    """Push the middle node of one edge far across its cell."""
    _, _, nodes = gmsh.model.mesh.getElements(2)
    middle = int(nodes[0][3])
    x, y, z = gmsh.model.mesh.getNode(middle)[0]
    gmsh.model.mesh.setNode(middle, [x + 400, y + 400, z], [])


@pytest.mark.parametrize(
    ("order", "settings", "edit", "message", "location"),
    [
        (1, {"geometric_order": 2}, None, "has first-order", ("mesh", "geometric_order")),
        (3, {}, None, "only first- and second-order", ("geometry", "source", "mesh")),
        (2, {}, _move_a_middle_node, "folded over", ("geometry", "source", "mesh")),
    ],
)
def test_mesh_files_that_are_refused(
    order: int,
    settings: dict[str, Any],
    edit: Callable[[], None] | None,
    message: str,
    location: tuple[str, ...],
    folder: Path,
) -> None:
    geometry = _msh(folder, order, edit)
    with pytest.raises(SimulationError, match=message) as error:
        _mesh(folder, geometry, settings)
    assert error.value.location == location

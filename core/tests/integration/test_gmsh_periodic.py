"""Periodic sides get matching meshes (ADR 0052, decision 7).

The target side of each constraint is meshed as a copy of the source side moved
by the constraint's map, so every node of the target has one node of the source
at the mapped position: checked in Gmsh (``getPeriodicNodes``) and in the
distributed dolfinx mesh (serial and ``mpirun -n 2``). Then the same for combined shapes, round
primitives, a CAD file and a FreeCAD document, and what is not the image of the other side.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.gmsh.common import build_mesh
from omphys.infrastructure.gmsh.mesher import GmshMesher, builder_for
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")
pytest.importorskip("gmsh")

MODEL = """\
schema_version: 1
name: cell
geometry:
  space: 3d
  regions: [body]
  boundaries: [left, right, front, back, bottom, top]
  source:
    primitive: box
    size: [{lx} m, {ly} m, 0.3 m]
    origin: [0.1 m, -0.2 m, 0 m]
    sides: {{left: xmin, right: xmax, front: ymin, back: ymax, bottom: zmin, top: zmax}}
mesh: {{max_size: 0.11 m}}
constraints:
  cell_x: {{type: periodic, source: left, target: right, translation: [{lx} m, 0 m, 0 m]}}
  cell_y: {{type: periodic, source: front, target: back, translation: [0 m, {ly} m, 0 m]}}
materials:
  steel: {{regions: body, properties: {{thermal_conductivity: 16 W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: [bottom], temperature: 100 degC}}
      - {{type: temperature, boundaries: [top], temperature: 0 degC}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

LX, LY = 0.7, 0.45


def _model(
    tmp_path: Path, mesh: str = "max_size: 0.11 m"
) -> tuple[SimulationModel, dict[str, Any]]:
    path = tmp_path / "model.yaml"
    text = MODEL.format(lx=LX, ly=LY).replace("max_size: 0.11 m", mesh)
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    import yaml

    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    return report.model, source


def test_gmsh_pairs_the_nodes_of_periodic_faces(tmp_path: Path) -> None:
    import gmsh
    from mpi4py import MPI

    if MPI.COMM_WORLD.size > 1:
        pytest.skip("Gmsh is driven on one process here; the dolfinx test covers MPI")
    model, source = _model(tmp_path)
    plan = GmshPrimitiveMesher().plan(model, source, tmp_path)
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        plan.build(gmsh, 2)
        found = 0
        for dim, tag in gmsh.model.getEntities(2):
            master, slaves, masters, affine = gmsh.model.mesh.getPeriodicNodes(dim, tag)
            if master == tag or not len(slaves):
                continue
            found += 1
            assert len(slaves) == len(masters)
            for slave, node in zip(slaves, masters, strict=True):
                at, _, _, _ = gmsh.model.mesh.getNode(int(slave))
                of, _, _, _ = gmsh.model.mesh.getNode(int(node))
                gap = [a - o for a, o in zip(at, of, strict=True)]
                assert gap == pytest.approx([LX, 0, 0], abs=1e-12) or gap == pytest.approx(
                    [0, LY, 0], abs=1e-12
                )
            assert affine[3] in (pytest.approx(LX), pytest.approx(0.0))
        assert found == 2  # right follows left, back follows front
    finally:
        gmsh.finalize()


def _side_points(mesh: Any, axis: int, value: float) -> Any:
    """Coordinates of the mesh nodes on the plane ``x[axis] = value``, from every process."""
    import numpy as np
    from mpi4py import MPI

    points = mesh.geometry.x[np.isclose(mesh.geometry.x[:, axis], value, atol=1e-10)]
    gathered = MPI.COMM_WORLD.allgather(points)
    every = np.vstack(gathered)
    return np.unique(np.round(every, 10), axis=0)


@pytest.mark.parametrize("mesh", ["max_size: 0.11 m", "max_size: 0.11 m, optimize: true"])
def test_the_dolfinx_mesh_matches_on_periodic_sides(tmp_path: Path, mesh: str) -> None:
    """The distributed mesh keeps the pairing (the Gmsh test is the one that needs setPeriodic:
    opposite faces of a box may happen to get congruent meshes without it)."""
    import numpy as np

    model, source = _model(tmp_path, mesh)
    meshed = GmshPrimitiveMesher().mesh(model, source, tmp_path)
    assert meshed.quality["optimized"] is ("optimize" in mesh)
    mesh = meshed.handle.mesh
    x0, y0 = 0.1, -0.2
    left = _side_points(mesh, 0, x0)
    right = _side_points(mesh, 0, x0 + LX)
    assert len(left) > 4
    shifted = np.unique(np.round(left + np.array([LX, 0.0, 0.0]), 10), axis=0)
    np.testing.assert_allclose(shifted, right, atol=1e-9)
    front = _side_points(mesh, 1, y0)
    back = _side_points(mesh, 1, y0 + LY)
    np.testing.assert_allclose(
        np.unique(np.round(front + np.array([0.0, LY, 0.0]), 10), axis=0), back, atol=1e-9
    )


# -- combined shapes, round primitives and files -------------------------------------------------

FREECAD = Path(__file__).parents[1] / "data" / "freecad" / "part.FCStd"
CUBE_SIDES = {
    "left": "cell.xmin",
    "right": "cell.xmax",
    "bottom": "cell.ymin",
    "top": "cell.ymax",
    "back": "cell.zmin",
    "front": "cell.zmax",
}


def _move(source: str, target: str, *translation: float) -> dict[str, Any]:
    vector = [f"{x!r} m" for x in translation]
    return {"type": "periodic", "source": source, "target": target, "translation": vector}


def _cube(side: float) -> dict[str, Any]:
    return {
        "x": _move("left", "right", side, 0.0, 0.0),
        "y": _move("bottom", "top", 0.0, side, 0.0),
        "z": _move("back", "front", 0.0, 0.0, side),
    }


def _with(inclusion: dict[str, Any], side: float = 1.0) -> dict[str, Any]:
    """A cube with an inclusion, cut at its sides."""
    return {
        "shapes": {
            "cell": {"primitive": "box", "size": [f"{side!r} m"] * 3},
            "part": inclusion,
        },
        "regions": {
            "matrix": {"difference": ["cell", "part"]},
            "inclusion": {"intersection": ["cell", "part"]},
        },
        "boundaries": CUBE_SIDES,
    }


def _spheres(side: float) -> dict[str, Any]:
    """An eighth of a sphere in each corner of the cube."""
    steps = [[f"{side * (a == b)!r} m" for a in range(3)] for b in range(3)]
    return {
        "primitive": "sphere",
        "radius": f"{0.37 * side!r} m",
        "repeat": [{"count": 2, "step": step} for step in steps],
    }


def _sector(inner: float, outer: float) -> dict[str, Any]:
    """A sector of 60 degrees of a cylinder or of a tube."""
    corners = [(inner, 0.0), (outer, 0.0), (outer, 0.5), (inner, 0.5)]
    points = [[f"{r} m", f"{z} m"] for r, z in corners]
    return {"primitive": "revolve", "angle": "60 deg", "points": points}


TURN = {"angle": "60 deg", "center": ["0 m"] * 3, "axis": [0, 0, 1]}
CHANNEL = {  # it runs round the axis, from one cut to the other
    "primitive": "revolve",
    "angle": "60 deg",
    "start": ["0.8 m", "0.25 m"],
    "segments": [
        {"to": ["0.6 m", "0.25 m"], "through": ["0.7 m", "0.35 m"]},
        {"to": ["0.8 m", "0.25 m"], "through": ["0.7 m", "0.15 m"]},
    ],
}
HEXAGON = [(math.cos(n * math.pi / 3), math.sin(n * math.pi / 3)) for n in range(6)]


def _hexagonal(*sources: int) -> dict[str, Any]:
    pairs = {}
    for n in sources:
        (x0, y0), (x1, y1) = HEXAGON[n], HEXAGON[(n + 1) % 6]
        pairs[f"pair{n}"] = _move(f"s{n}", f"s{(n + 3) % 6}", -x0 - x1, -y0 - y1, 0.0)
    return pairs


PRISM = {
    "shapes": {
        "prism": {
            "primitive": "extrude",
            "points": [[f"{x!r} m", f"{y!r} m"] for x, y in HEXAGON],
            "height": "0.4 m",
        }
    },
    "regions": {"body": "prism"},
    "boundaries": {f"s{n}": f"prism.side{n + 1}" for n in range(6)},
}
WAVY = {  # curved sides, and the length of 1 m between them
    "shapes": {
        "sheet": {
            "primitive": "extrude",
            "height": "0.5 m",
            "start": ["0 m", "0 m"],
            "segments": [
                {"to": ["1 m", "0 m"]},
                {"to": ["1 m", "1 m"], "through": ["1.2 m", "0.5 m"], "name": "right"},
                {"to": ["0 m", "1 m"]},
                {"to": ["0 m", "0 m"], "through": ["0.2 m", "0.5 m"], "name": "left"},
            ],
        }
    },
    "regions": {"body": "sheet"},
    "boundaries": {"left": "sheet.left", "right": "sheet.right"},
}
CELLS: dict[str, tuple[dict[str, Any], dict[str, Any], float, list[int]]] = {
    # source, constraints, size of the cells, faces of each target
    "spheres in the corners": (_with(_spheres(1.0)), _cube(1.0), 0.2, [5, 5, 5]),
    "a cell of 10 um": (_with(_spheres(1e-5), 1e-5), _cube(1e-5), 2e-6, [5, 5, 5]),
    "faces with one centre": (
        _with(
            {
                "primitive": "cylinder",
                "axis": "x",
                "radius": "0.3 m",
                "height": "1 m",
                "origin": ["0 m", "0.5 m", "0.5 m"],
            }
        ),
        _cube(1.0),
        0.2,
        [2, 1, 1],
    ),
    "sector": (
        {
            "shapes": {"core": _sector(0, 0.4), "tube": _sector(0.4, 1), "channel": CHANNEL},
            "regions": {"core": "core", "tube": {"difference": ["tube", "channel"]}},
            "boundaries": {
                "first": ["core.start", "tube.start"],
                "second": ["core.end", "tube.end"],
                "low": ["core.side1", "tube.side1"],
                "high": ["core.side3", "tube.side3"],
            },
        },
        {
            "turn": {"type": "periodic", "source": "first", "target": "second", "rotation": TURN},
            "axial": _move("low", "high", 0.0, 0.0, 0.5),
        },
        0.12,
        [2, 2],
    ),
    "tube": (
        {
            "primitive": "cylinder",
            "axis": "x",
            "radius": "0.3 m",
            "inner_radius": "0.1 m",
            "height": "1 m",
            "sides": {"low": "bottom", "high": "top"},
        },
        {"axial": _move("low", "high", 1.0, 0.0, 0.0)},
        0.1,
        [1],
    ),
    "hexagon": (PRISM, _hexagonal(0, 1, 2), 0.2, [1, 1, 1]),
    "hexagon, closed chains": (PRISM, _hexagonal(0, 4, 2), 0.2, [1, 1, 1]),
    "curved sides": (WAVY, {"x": _move("left", "right", 1.0, 0.0, 0.0)}, 0.12, [1]),
    "freecad": (
        {
            "freecad": str(FREECAD),
            "regions": {"plate": "Plate", "foam": "Foam"},
            "boundaries": {
                "left": {"plane": {"x": "0 mm"}},
                "right": {"plane": {"x": "40 mm"}},
                "bottom": {"plane": {"y": "0 mm"}},
                "top": {"plane": {"y": "20 mm"}},
            },
        },
        {
            "x": _move("left", "right", 0.04, 0.0, 0.0),
            "y": _move("bottom", "top", 0.0, 0.02, 0.0),
        },
        0.004,
        [2, 2],
    ),
}


def _read(
    folder: Path,
    source: dict[str, Any],
    constraints: dict[str, Any],
    size: float,
    **mesh: Any,
) -> SimulationModel:
    """Validate a model with that geometry; the physics is there only to be complete."""
    given = source.get("regions")
    data = {
        "schema_version": 1,
        "name": "cell",
        "geometry": {
            "space": "3d",
            "regions": list(given) if given else ["body"],
            "boundaries": list(source.get("boundaries") or source["sides"]),
            "source": source,
        },
        "mesh": {"max_size": f"{size!r} m", **mesh},
        "constraints": constraints,
        "materials": {
            "m": {
                "regions": list(given) if given else ["body"],
                "properties": {
                    "thermal_conductivity": "1 W/(m*K)",
                    "density": "1 kg/m^3",
                    "heat_capacity": "1 J/(kg*K)",
                },
            }
        },
        "physics": {"heat": {"type": "heat_transfer", "initial": {"temperature": "300 K"}}},
        "studies": {
            "main": {"steps": [{"type": "transient", "span": {"end": "1 s", "step": "1 s"}}]}
        },
    }
    path = folder / "model.yaml"
    path.write_text(json.dumps(data), encoding="utf-8")
    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    return report.model


def _facet_nodes(meshed: Any, names: tuple[Any, ...]) -> Any:
    """Coordinates of the nodes on some boundaries, from every process."""
    import numpy as np
    from dolfinx.mesh import entities_to_geometry

    data = meshed.handle
    facets = [data.facet_tags.find(meshed.boundary_tags[str(name)]) for name in names]
    data.mesh.topology.create_connectivity(2, 3)
    nodes = entities_to_geometry(data.mesh, 2, np.concatenate(facets)).reshape(-1)
    return np.concatenate(data.mesh.comm.allgather(data.mesh.geometry.x[np.unique(nodes)]))


def _apart(meshed: Any, constraint: Any) -> float:
    """Largest distance from a node of a side to the nearest of the other one, once mapped."""
    import numpy as np

    affine = np.array(constraint.transform.affine()).reshape(4, 4)
    source = _facet_nodes(meshed, constraint.source) @ affine[:3, :3].T + affine[:3, 3]
    target = _facet_nodes(meshed, constraint.target)
    gaps = np.linalg.norm(source[:, None, :] - target[None, :, :], axis=2)
    return float(max(gaps.min(axis=0).max(), gaps.min(axis=1).max()))


CURVED = ("spheres in the corners", "sector", "curved sides")
"""Cells also meshed with curved cells; some of the first one are folded, and repaired."""


@pytest.mark.parametrize(("case", "order"), [*((c, 1) for c in CELLS), *((c, 2) for c in CURVED)])
def test_the_sides_of_a_cell_have_the_same_nodes(case: str, order: int, tmp_path: Path) -> None:
    source, constraints, size, faces = CELLS[case]
    model = _read(tmp_path, source, constraints, size, geometric_order=order)
    meshed = GmshMesher().mesh(model, source, tmp_path)
    found = {name: {"faces": n, "matching": n} for name, n in zip(constraints, faces, strict=True)}
    assert meshed.report["periodic"] == found
    apart = [_apart(meshed, constraint) for constraint in model.constraints]
    print(f"{case}, order {order}: nodes {max(apart) / size:.1e} of a cell apart")
    assert max(apart) < 1e-7 * size


@pytest.mark.parametrize("kind", ["brep", "step", "msh"])
def test_the_sides_of_a_file_have_the_same_nodes(kind: str, tmp_path: Path) -> None:
    """CAD files, and a mesh file that brings curved cells with matching sides."""
    import gmsh
    from mpi4py import MPI

    folder = Path(MPI.COMM_WORLD.bcast(str(tmp_path), root=0))
    cell = _with(_spheres(0.01), 0.01)
    model = _read(tmp_path, cell, _cube(0.01), 0.002, geometric_order=2)
    if MPI.COMM_WORLD.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "M")  # of the numbers written to STEP
            plan = builder_for(cell).plan(model, cell, tmp_path)
            if kind == "msh":
                build_mesh(gmsh, plan, model)
            else:
                plan.build(gmsh, 0)
            gmsh.write(str(folder / f"cell.{kind}"))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()
    planes = {n: {"xyz"[i // 2]: f"{10 * (i % 2)} mm"} for i, n in enumerate(CUBE_SIDES)}
    source = {
        "cad": str(folder / f"cell.{kind}"),
        **({"unit": "m"} if kind == "brep" else {}),
        "regions": {"body": {"box": [["0 mm"] * 3, ["10 mm"] * 3]}},
        "boundaries": {name: {"plane": plane} for name, plane in planes.items()},
    }
    if kind == "msh":
        source = {"mesh": str(folder / "cell.msh"), "regions": {n: n for n in cell["regions"]}}
        source["boundaries"] = {name: name for name in CUBE_SIDES}
    model = _read(tmp_path, source, _cube(0.01), 0.002)
    meshed = GmshMesher().mesh(model, source, tmp_path)
    if kind == "msh":
        assert meshed.report["geometric_order"] == 2
    else:
        assert meshed.report["periodic"]["x"] == {"faces": 5, "matching": 5}
    assert max(_apart(meshed, constraint) for constraint in model.constraints) < 1e-9


def test_a_refinement_and_a_thin_layer_keep_the_match(tmp_path: Path) -> None:
    pipe = {
        "primitive": "cylinder",
        "axis": "x",
        "height": "1 m",
        "origin": ["0 m", "0.5 m", "0.5 m"],
    }
    source = _with({**pipe, "radius": "0.31 m"})
    source["shapes"]["core"] = {**pipe, "radius": "0.3 m"}
    source["regions"] = {
        "matrix": {"difference": ["cell", "part"]},
        "layer": {"difference": ["part", "core"]},
        "core": "core",
    }
    refined = {"near": {"regions": ["core"], "size": "0.1 m"}}
    model = _read(tmp_path, source, _cube(1.0), 0.25, refinements=refined)
    meshed = GmshMesher().mesh(model, source, tmp_path)
    assert meshed.report["periodic"]["x"] == {"faces": 3, "matching": 3}
    assert max(_apart(meshed, constraint) for constraint in model.constraints) < 1e-9
    one = {"near": {"boundaries": ["left"], "size": "0.1 m"}}
    with pytest.raises(SimulationError, match="refine both sides alike"):
        GmshMesher().mesh(
            _read(tmp_path, source, _cube(1.0), 0.25, refinements=one), source, tmp_path
        )


def test_each_physics_may_have_its_own_direction(tmp_path: Path) -> None:
    """Gmsh left both sides without a mesh when each was the copy of the other."""
    source, _, size, _ = CELLS["tube"]
    pairs = {
        "there": {**_move("low", "high", 1.0, 0.0, 0.0), "physics": ["heat"]},
        "back": _move("high", "low", -1.0, 0.0, 0.0),
    }
    model = _read(tmp_path, source, pairs, size)
    meshed = GmshMesher().mesh(model, source, tmp_path)
    assert meshed.report["periodic"] == {name: {"faces": 1, "matching": 1} for name in pairs}
    assert _apart(meshed, model.constraints[0]) < 1e-9


def test_a_side_divided_otherwise_is_meshed_on_its_own(tmp_path: Path) -> None:
    """The inclusion touches the left side only: both sides are the same square."""
    source = _with({"primitive": "box", "size": ["0.3 m"] * 3, "origin": ["0 m"] + ["0.3 m"] * 2})
    model = _read(tmp_path, source, _cube(1.0), 0.2)
    report = GmshMesher().mesh(model, source, tmp_path).report["periodic"]
    assert report["x"] == {"faces": 1, "matching": 0}
    assert report["y"] == report["z"] == {"faces": 1, "matching": 1}


@pytest.mark.parametrize(
    ("radius", "y", "message"),
    [
        # a bore in one side only
        ("0.3 m", "0.5 m", r"face #\d+ of right, centred at \(1, 0.5, 0.5\) m, has no"),
        # too small for the points of the check, not for the area
        ("0.03 m", "0.45 m", r"measure 0\.997\d* m\^2 and 1 m\^2"),
    ],
)
def test_a_face_without_a_counterpart_is_named(
    radius: str, y: str, message: str, tmp_path: Path
) -> None:
    bore = {
        "primitive": "cylinder",
        "axis": "x",
        "radius": radius,
        "height": "0.5 m",
        "origin": ["0 m", y, y],
    }
    source = _with(bore)
    source["regions"] = {"matrix": {"difference": ["cell", "part"]}}
    model = _read(tmp_path, source, _cube(1.0), 0.2)
    with pytest.raises(SimulationError, match=message) as error:
        GmshMesher().mesh(model, source, tmp_path)
    assert "constraint x: the translation does not map left onto right" in str(error.value)
    assert error.value.location == ("constraints", "x")

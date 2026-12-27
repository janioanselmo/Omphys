"""Unit cells made of combined shapes, periodic on every side (ADR 0052).

The temperature is a mean gradient of 1 K/m plus a periodic part ``w``; the mean flux gives the
effective conductivity ``k*`` of the cell. Its sides are cut by the interfaces between the two
regions, so each has several faces. Against:

1. laminates in 2D and 3D: the arithmetic mean along the layers and the harmonic one across;
2. the square array of circular cylinders of Y. A. Godin, "The effective conductivity of a
   periodic lattice of circular inclusions", eq. 76, https://arxiv.org/abs/1201.1419 (with
   the terms of Rayleigh, 1892), with the cylinder in the middle of the cell and in its
   corners, which is the same array: order 2 with straight cells, 4 with curved ones;
3. manufactured solutions with a flux through the sides, on the cell with cylinders in its
   corners and, with curved cells, between two curved sides and two curved cuts of a sector;
4. a hexagon whose sources are not next to each other: its corners form closed chains;
5. a physics on a region that reaches one side only in part: the same medium, cut elsewhere.

And the sides that do not face each other whole, or, with curved cells, node to node, which are
refused. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.gmsh.mesher import GmshMesher
from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

K_MATRIX, K_INCLUSION = 1.0, 0.2
SIDES = {
    "left": "cell.xmin",
    "right": "cell.xmax",
    "bottom": "cell.ymin",
    "top": "cell.ymax",
    "back": "cell.zmin",
    "front": "cell.zmax",
}


def _periodic(source: str, target: str, *translation: float) -> dict[str, Any]:
    vector = [f"{x!r} m" for x in translation]
    return {"type": "periodic", "source": source, "target": target, "translation": vector}


def _unit_cell(dimension: int) -> dict[str, Any]:
    """Constraints of a cell of 1 m, one for each direction."""
    names = list(SIDES)
    return {
        f"cell_{'xyz'[a]}": _periodic(
            names[2 * a], names[2 * a + 1], *(float(b == a) for b in range(dimension))
        )
        for a in range(dimension)
    }


def _two_phases(dimension: int, inclusion: dict[str, Any]) -> dict[str, Any]:
    """Cell of 1 m with the regions ``matrix`` and ``inclusion`` (the shape inside the cell)."""
    primitive = {2: "rectangle", 3: "box"}[dimension]
    return {
        "shapes": {
            "cell": {"primitive": primitive, "size": ["1 m"] * dimension},
            "part": inclusion,
        },
        "regions": {
            "matrix": {"difference": ["cell", "part"]},
            "inclusion": {"intersection": ["cell", "part"]},
        },
        "boundaries": dict(list(SIDES.items())[: 2 * dimension]),
    }


def _model(
    dimension: int,
    source: dict[str, Any],
    size: float,
    *,
    along: int = 0,
    degree: int = 2,
    order: int = 1,
    constraints: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Model of the periodic part ``w`` under a mean gradient along an axis."""

    def coefficients(k: float) -> dict[str, Any]:
        flux = [f"{-k * (a == along)!r} W/m^2" for a in range(dimension)]
        return {"diffusion": f"{k!r} W/(m*K)", "conservative_source": flux}

    equation: dict[str, Any] = {
        "form": "coefficient",
        "field": "w",
        "unit": "K",
        "source_unit": "W/m^3",
        "coefficients": {**coefficients(K_MATRIX), "absorption": "1e-9 W/(m^3*K)"},
    }
    regions = list(source.get("regions", ["matrix"]))
    if len(regions) > 1:
        equation["by_region"] = [
            {"regions": ["inclusion"], "coefficients": coefficients(K_INCLUSION)}
        ]
    axis = "xyz"[along]
    return {
        "schema_version": 1,
        "name": "cell",
        "geometry": {
            "space": f"{dimension}d",
            "regions": regions,
            "boundaries": list(source["boundaries"]),
            "source": source,
        },
        "mesh": {"max_size": f"{size!r} m", "geometric_order": order},
        "constraints": constraints or _unit_cell(dimension),
        "physics": {
            "cell": {
                "type": "pde",
                "equation": equation,
                "discretization": {"degree": degree},
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
        "output": {"region_integrals": {"gradient": {"expression": f"1[K/m] + diff(w, {axis})"}}},
    }


def _write(folder: Path, model: dict[str, Any]) -> Path:
    from mpi4py import MPI

    path = folder / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(json.dumps(model), encoding="utf-8")  # JSON is YAML too
    MPI.COMM_WORLD.barrier()
    return path


def _solve(folder: Path, model: dict[str, Any]) -> tuple[float, dict[str, Any]]:
    """Mean flux over the cell (W/m^2, the effective conductivity for 1 K/m) and the manifest."""
    from mpi4py import MPI

    report = run(_write(folder, model), output_dir=folder / "out")
    assert report.ok, [str(p) for p in report.problems]
    comm = MPI.COMM_WORLD
    manifest = None
    if comm.rank == 0:
        [file] = (folder / "out").rglob("manifest.json")
        manifest = json.loads(file.read_text(encoding="utf-8"))
    manifest = comm.bcast(manifest, root=0)
    k = {"matrix": K_MATRIX, "inclusion": K_INCLUSION}
    flux = sum(k[e["region"]] * e["value"] for e in manifest["region_quantities"] if e["region"])
    return flux, manifest


@pytest.mark.parametrize("dimension", [2, 3])
def test_laminates_are_exact(dimension: int, shared_dir: Path) -> None:
    """A layer of 0.3 m in the middle of the cell, and in two halves at its ends."""
    last = dimension - 1
    size = ["1 m"] * last + ["0.3 m"]

    def at(level: float) -> list[str]:
        return ["0 m"] * last + [f"{level!r} m"]

    primitive = {2: "rectangle", 3: "box"}[dimension]
    middle = {"primitive": primitive, "size": size, "origin": at(0.35)}
    ends = {
        "primitive": primitive,
        "size": size,
        "origin": at(-0.15),
        "repeat": {"count": 2, "step": at(1.0)},
    }
    mean = 0.7 * K_MATRIX + 0.3 * K_INCLUSION
    harmonic = 1 / (0.7 / K_MATRIX + 0.3 / K_INCLUSION)
    for layer, sides in ((middle, 3), (ends, 3)):
        for along, exact in ((0, mean), (last, harmonic)):
            source = _two_phases(dimension, layer)
            model = _model(dimension, source, 0.25, along=along, degree=1)
            found, manifest = _solve(shared_dir, model)
            print(f"laminate {dimension}d, gradient along {'xyz'[along]}: {found} ({exact})")
            assert found == pytest.approx(exact, rel=1e-8)
            [entry] = manifest["engine"]["constraints"]
            assert entry["masters"] == "matching"
            faces = manifest["geometry"]["periodic"]["cell_x"]
            assert faces == {f"{'edge' if dimension == 2 else 'face'}s": sides, "matching": sides}


def _godin(fraction: float) -> float:
    """Eq. 76 up to f^8, for the conductivities of this file."""
    a = (K_INCLUSION - K_MATRIX) / (K_INCLUSION + K_MATRIX)
    f, s = fraction, 3.15121**2 / math.pi**4
    series = 1 + 2 * sum((a * f) ** n for n in range(1, 9))
    series += 2 * (3 * a**3 * f**5 + 6 * a**4 * f**6 + 9 * a**5 * f**7 + 12 * a**6 * f**8) * s
    return K_MATRIX * series


CORNERS = {
    "primitive": "disk",
    "radius": "0.25 m",
    "repeat": [{"count": 2, "step": ["1 m", "0 m"]}, {"count": 2, "step": ["0 m", "1 m"]}],
}
CENTRE = {"primitive": "disk", "radius": "0.25 m", "center": ["0.5 m", "0.5 m"]}


@pytest.mark.parametrize("order", [1, 2])
@pytest.mark.parametrize("place", ["centre", "corners"])
def test_an_array_of_cylinders(place: str, order: int, shared_dir: Path) -> None:
    """Straight cells along the circle leave an error of order 2; P2 on curved ones has order 4."""
    exact = _godin(math.pi * 0.25**2)
    source = _two_phases(2, {"centre": CENTRE, "corners": CORNERS}[place])
    errors = []
    for size in (0.1, 0.05, 0.025):
        found, manifest = _solve(shared_dir, _model(2, source, size, order=order))
        assert manifest["engine"]["constraints"][0]["masters"] == "matching"
        errors.append(abs(found / exact - 1))
    rate = math.log2(errors[0] / errors[-1]) / 2
    print(f"cylinders, {place}, order {order}: relative errors {errors}, rate {rate:.2f}")
    assert errors[-1] < {1: 5e-4, 2: 1e-6}[order]
    assert rate == pytest.approx(2.0 * order, abs=0.3)


def _mms_rates(
    folder: Path, models: list[dict[str, Any]], load: str, exact: Any, degree: int
) -> list[float]:
    """Rates in L2 and H1 of ``-Lap(w) + w = load``, with the exact ``w`` as UFL of ``x``."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    results = []
    for model in models:
        model["physics"]["cell"]["equation"] = {
            "form": "coefficient",
            "field": "w",
            "unit": "K",
            "source_unit": "W/m^3",
            "coefficients": {
                "diffusion": "1 W/(m*K)",
                "absorption": "1 W/(m^3*K)",
                "source": {"expression": load},
            },
        }
        path = _write(folder, model)
        report = validate(path)
        assert report.model is not None, [str(p) for p in report.problems]
        mesh = GmshMesher().mesh(report.model, model["geometry"]["source"], folder)
        states: dict[str, Any] = {}
        FenicsxSolverBackend()._solve_one(
            report.model,
            mesh,
            report.model.physics[0],
            report.model.studies[0].steps[0],
            folder / "out",
            "mms",
            states,
        )
        uh = states["cell"]
        domain = uh.function_space.mesh
        error = uh - exact(ufl.SpatialCoordinate(domain))
        dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 2 * degree + 4})
        squares = [
            domain.comm.allreduce(fem.assemble_scalar(fem.form(form * dx)), op=MPI.SUM)
            for form in (error**2, ufl.inner(ufl.grad(error), ufl.grad(error)))
        ]
        nodes = uh.function_space.dofmap.index_map.size_global
        results.append([math.log(nodes) / 2, *(math.log(s) / 2 for s in squares)])
    size, l2, h1 = np.array(results).T
    return [-float(np.polyfit(size, e, 1)[0]) for e in (l2, h1)]


@pytest.mark.parametrize("degree", [1, 2])
def test_mms_with_a_flux_through_divided_sides(degree: int, shared_dir: Path) -> None:
    """``w = sin 2 pi x + cos 2 pi x sin 2 pi y``, with the same conductivity in both regions."""
    import ufl

    a, b = "2*pi*x/1[m]", "2*pi*y/1[m]"
    load = f"1[W/m^3]*((4*pi^2 + 1)*sin({a}) + (8*pi^2 + 1)*cos({a})*sin({b}))"

    def exact(x: Any) -> Any:
        p, q = 2 * ufl.pi * x[0], 2 * ufl.pi * x[1]
        return ufl.sin(p) + ufl.cos(p) * ufl.sin(q)

    source = _two_phases(2, CORNERS)
    models = [_model(2, source, size, degree=degree) for size in (0.1, 0.05, 0.025)]
    rates = _mms_rates(shared_dir, models, load, exact, degree)
    print(f"MMS on a divided cell, P{degree}: L2 {rates[0]:.2f}, H1 {rates[1]:.2f}")
    assert rates[0] == pytest.approx(degree + 1, abs=0.2)
    assert rates[1] == pytest.approx(degree, abs=0.2)


def _wavy() -> tuple[dict[str, Any], dict[str, Any]]:
    """A cell of 1 m between two arcs, and the constraint from the one that bulges out."""
    source = {
        "shapes": {
            "cell": {
                "primitive": "profile",
                "start": ["0 m", "0 m"],
                "segments": [
                    {"to": ["1 m", "0 m"]},
                    {"to": ["1 m", "1 m"], "through": ["1.2 m", "0.5 m"], "name": "right"},
                    {"to": ["0 m", "1 m"]},
                    {"to": ["0 m", "0 m"], "through": ["0.2 m", "0.5 m"], "name": "left"},
                ],
            }
        },
        "regions": {"matrix": "cell"},
        "boundaries": {"left": "cell.left", "right": "cell.right"},
    }
    return source, {"cell_x": _periodic("right", "left", -1.0, 0.0)}


def test_mms_between_curved_sides(shared_dir: Path) -> None:
    """``w = (sin 2 pi x + cos 2 pi x) cos pi y``, P2 on curved cells."""
    import ufl

    a = "2*pi*x/1[m]"
    load = f"1[W/m^3]*(5*pi^2 + 1)*(sin({a}) + cos({a}))*cos(pi*y/1[m])"

    def exact(x: Any) -> Any:
        p = 2 * ufl.pi * x[0]
        return (ufl.sin(p) + ufl.cos(p)) * ufl.cos(ufl.pi * x[1])

    source, pair = _wavy()
    models = [_model(2, source, h, order=2, constraints=pair) for h in (0.05, 0.025, 0.0125)]
    rates = _mms_rates(shared_dir, models, load, exact, 2)
    print(f"MMS between curved sides, P2: L2 {rates[0]:.2f}, H1 {rates[1]:.2f}")
    assert rates == pytest.approx([3, 2], abs=0.2)


def test_mms_between_the_curved_cuts_of_a_sector(shared_dir: Path) -> None:
    """``w = Re z^3``, which a turn of 120 degrees leaves as it is, P2 on curved cells.

    The cuts are arcs from the axis to the rim, where ``w`` is prescribed.
    """

    def at(radius: float, angle: float) -> list[str]:
        a = math.radians(angle)
        return [f"{radius * math.cos(a)!r} m", f"{radius * math.sin(a)!r} m"]

    source = {
        "shapes": {
            "blade": {
                "primitive": "profile",
                "start": ["0 m", "0 m"],
                "segments": [
                    {"to": at(1, 10), "through": at(0.5, 25), "name": "first"},
                    {"to": at(1, 130), "through": at(1, 70), "name": "rim"},
                    {"to": ["0 m", "0 m"], "through": at(0.5, 145), "name": "second"},
                ],
            }
        },
        "regions": {"matrix": "blade"},
        "boundaries": {name: f"blade.{name}" for name in ("first", "rim", "second")},
    }
    turn = {"angle": "120 deg", "center": ["0 m", "0 m"]}
    pair = {"turn": {"type": "periodic", "source": "first", "target": "second", "rotation": turn}}
    models = []
    for size in (0.1, 0.05, 0.025):
        model = _model(2, source, size, order=2, constraints=pair)
        held = {"expression": "1[K/m^3]*(x^3 - 3*x*y^2)"}
        model["physics"]["cell"]["boundary_conditions"] = [
            {"type": "dirichlet", "boundaries": "rim", "w": held}
        ]
        models.append(model)
    load = "1[W/m^6]*(x^3 - 3*x*y^2)"
    rates = _mms_rates(
        shared_dir, models, load, lambda x: x[0] ** 3 - 3 * x[0] * x[1] ** 2, degree=2
    )
    print(f"MMS on a sector with curved cuts, P2: L2 {rates[0]:.2f}, H1 {rates[1]:.2f}")
    assert rates == pytest.approx([3, 2], abs=0.2)


def test_curved_cells_need_the_same_nodes_on_both_sides(shared_dir: Path) -> None:
    """The inclusion touches one side only; and P3 has nodes that the search does not find."""
    size = ["0.3 m", "0.4 m"]
    part = {"primitive": "rectangle", "size": size, "origin": ["0 m", "0.33 m"]}
    pair = {"cell_x": _periodic("left", "right", 1.0, 0.0)}
    apart = _model(2, _two_phases(2, part), 0.2, order=2, constraints=pair)
    source, pair = _wavy()
    cubic = _model(2, source, 0.2, degree=3, order=2, constraints=pair)
    for model, more in ((apart, ""), (cubic, ", and a side with an edge that bulges out")):
        report = run(_write(shared_dir, model), output_dir=shared_dir / "out")
        [problem] = [str(p) for p in report.problems]
        assert "the two sides need the same mesh" + more in problem


def test_the_corners_of_a_closed_chain_are_tied(shared_dir: Path) -> None:
    """Alternate sources send each corner of the hexagon to a third one and back.

    The corners were then left out of the constraint, without a word: 0.4 % of k* here.
    """
    corner = [(0.5 * math.cos(n * math.pi / 3), 0.5 * math.sin(n * math.pi / 3)) for n in range(6)]
    source = {
        "shapes": {
            "hexagon": {
                "primitive": "polygon",
                "points": [[f"{v!r} m" for v in p] for p in corner],
            },
            "disk": {"primitive": "disk", "radius": "0.25 m"},
        },
        "regions": {"matrix": {"difference": ["hexagon", "disk"]}, "inclusion": "disk"},
        "boundaries": {f"side{n}": f"hexagon.side{n + 1}" for n in range(6)},
    }

    def constraints(sources: tuple[int, ...]) -> dict[str, Any]:
        found = {}
        for n in sources:
            (x0, y0), (x1, y1) = corner[n], corner[(n + 1) % 6]
            found[f"pair{n}"] = _periodic(f"side{n}", f"side{(n + 3) % 6}", -x0 - x1, -y0 - y1)
        return found

    values, slaves = [], []
    for sources in ((0, 1, 2), (0, 4, 2)):
        model = _model(2, source, 0.1, constraints=constraints(sources))
        value, manifest = _solve(shared_dir, model)
        values.append(value)
        slaves.append(manifest["engine"]["constraints"][0]["slave_dofs"])
    print(f"hexagon: {values}, {slaves} target nodes")
    assert values[1] == pytest.approx(values[0], rel=1e-10)
    assert slaves[1] == slaves[0]


def test_a_source_beyond_the_target_is_refused(shared_dir: Path) -> None:
    """An L: the target is half as high as the source. The rest was insulated, without a word."""
    import gmsh
    from mpi4py import MPI

    file = shared_dir / "ell.msh"
    if MPI.COMM_WORLD.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            low, high = occ.addRectangle(0, 0, 0, 1, 0.5), occ.addRectangle(0, 0.5, 0, 0.5, 0.5)
            occ.fragment([(2, low)], [(2, high)])
            occ.synchronize()
            faces = [t for _, t in gmsh.model.getEntities(2)]
            gmsh.model.addPhysicalGroup(2, faces, 1, name="matrix")
            for tag, (name, x) in enumerate({"left": 0.0, "right": 1.0}.items(), start=1):
                box = (x - 1e-3, -1e-3, -1e-3, x + 1e-3, 1.001, 1e-3)
                edges = [t for _, t in gmsh.model.getEntitiesInBoundingBox(*box, 1)]
                gmsh.model.addPhysicalGroup(1, edges, tag, name=name)
            gmsh.option.setNumber("Mesh.MeshSizeMax", 0.2)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(file))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()
    source = {"mesh": "ell.msh", "boundaries": {"left": "left", "right": "right"}}
    pair = {"cell_x": _periodic("left", "right", 1.0, 0.0)}
    model = _model(2, source, 0.2, constraints=pair)
    del model["mesh"]
    report = run(_write(shared_dir, model), output_dir=shared_dir / "out")
    [problem] = [str(p) for p in report.problems]
    assert "constraint cell_x: the translation does not map left onto right" in problem
    assert "part of left has no counterpart on right" in problem


def test_a_physics_on_a_region_that_reaches_the_target_in_part(shared_dir: Path) -> None:
    """Strips joined by blocks: cut at the end of a block, the source is longer than the target.

    The rest of the source faces the other region, where the physics is not solved, and is
    insulated. Cut through the middle of the gap between blocks, both sides are alike.
    """

    def flux(*origins: float) -> float:
        cell = _two_phases(
            2,
            {
                "primitive": "rectangle",
                "size": ["0.5 m", "0.5 m"],
                "origin": [f"{origins[0]!r} m", "0.5 m"],
                "repeat": {"count": 2, "step": ["1 m", "0 m"]},
            },
        )
        pair = {"cell_x": _periodic("left", "right", 1.0, 0.0)}
        model = _model(2, cell, 0.025, constraints=pair)
        physics = model["physics"]["cell"]
        physics["regions"] = ["matrix"]
        del physics["equation"]["by_region"]
        return _solve(shared_dir, model)[0]

    whole, cut = flux(-0.25), flux(-0.5)
    print(f"strips joined by blocks: {whole} and {cut}")
    assert cut == pytest.approx(whole, rel=1e-3)


def test_an_interval_away_from_the_origin(shared_dir: Path) -> None:
    """0.1 m + 0.3 m is not 0.4 m to the last digit, and a point has no size to compare with."""
    source = {
        "primitive": "interval",
        "size": ["0.3 m"],
        "origin": ["0.1 m"],
        "sides": {"left": "xmin", "right": "xmax"},
    }
    model = _model(1, {**source, "boundaries": ["left", "right"]}, 0.05)
    model["geometry"]["source"] = source
    model["constraints"] = {"cell_x": _periodic("left", "right", 0.3)}
    found, _ = _solve(shared_dir, model)
    assert found == pytest.approx(0.3 * K_MATRIX, rel=1e-8)

"""Young's modulus and Poisson's ratio that depend on the temperature (heat -> solid).

The stiffness is that of the current temperature, a coefficient of the linear problem:

- Bar between supports, or pulled, plane stress, ``nu = 0``, ends at 300 K and 500 K: with
  ``E`` linear in ``T``, and ``T`` in x, ``sigma = -int(alpha theta) / int(dx / E)`` with
  ``int(dx / E) = L ln(E_a / E_b) / (E_a - E_b)``. ``E`` as a table and as an expression, ``T``
  solved in the same step (both strategies) or in the one before.
- Bar heated evenly in time under a load: ``delta(t) = P L / E(T(t))`` at every instant.
- Slab held in its plane, free in z, heated through its thickness (3D and plane strain, ``E`` and
  ``nu`` of T): ``sigma = -E alpha theta / (1 - nu)`` at each height, against quadrature.
- Thick cylinder in plane strain (axisymmetric, ``E`` and ``nu`` of T): against the ordinary
  differential equation of the radius, integrated by Runge-Kutta.
- MMS, plane strain and plane stress, ``E(T)``, ``nu(T)`` and the thermal strain: L2 rates p + 1.
- A table with equal values is the constant; ``E(T(x))`` is the same ``E`` given in x, also for
  what else the solid solves (nearly incompressible, hyperelastic, natural modes, buckling).
- The run says when the temperature leaves the table of ``E``, or the range of a constant.

They hold under ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, validate

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
Rows = Callable[[Path], list[dict[str, str]]]

E_A, E_B = 200.0e9, 80.0e9  # Pa, at T_A and T_B
ALPHA = 12.0e-6  # 1/K
T_A, T_B = 300.0, 500.0  # K
L = 1.0  # m
PULL = 1.0e8  # Pa
TABLE = {"table": {"temperature": ["300 K", "500 K"], "value": [f"{E_A} Pa", f"{E_B} Pa"]}}
OF_T = {"expression": f"{E_A}[Pa] + ({E_B - E_A}[Pa])*(temperature - 300[K])/200[K]"}
OF_X = {"expression": f"{E_A}[Pa] + ({E_B - E_A}[Pa])*x/1[m]"}
STATIONARY = {"type": "stationary"}
TWO = [{"type": "stationary", "physics": "heat"}, {"type": "stationary", "physics": "solid"}]
SIDES = {"x0": "xmin", "x1": "xmax", "y0": "ymin", "y1": "ymax"}


def _held(axis: str, *faces: str) -> dict[str, Any]:
    name = f"displacement_{axis}"
    return {"type": "prescribed_displacement", "boundaries": list(faces), name: "0 m"}


def _at(face: str, value: Any) -> dict[str, Any]:
    return {"type": "temperature", "boundaries": face, "temperature": value}


def _model(
    name: str,
    young: Any,
    conditions: list[dict[str, Any]],
    *,
    nu: Any = 0.0,
    expansion: bool = True,
    steps: list[dict[str, Any]] | None = None,
    space: str = "2d",
    size: tuple[float, ...] = (L, 0.25),
    sides: dict[str, str] = SIDES,
    mesh: float = 0.05,
    physics: str = "solid_mechanics_plane_stress",
    degree: int = 2,
    heat: dict[str, Any] | None = None,
    probes: dict[str, tuple[float, ...]] | None = None,
    solid: dict[str, Any] | None = None,
    output: dict[str, Any] | None = None,
) -> str:
    primitive = "box" if space == "3d" else "rectangle"
    ends = {"boundary_conditions": [_at("x0", f"{T_A} K"), _at("x1", f"{T_B} K")]}
    model: dict[str, Any] = {
        "schema_version": 1,
        "name": name,
        "geometry": {
            "space": space,
            "regions": ["body"],
            "boundaries": list(sides),
            "source": {
                "primitive": primitive,
                "size": [f"{length} m" for length in size],
                "sides": dict(sides),
            },
        },
        "mesh": {"max_size": f"{mesh} m"},
        "materials": {
            "m": {
                "regions": "body",
                "properties": {
                    "youngs_modulus": young,
                    "poissons_ratio": nu,
                    "thermal_expansion_coefficient": f"{ALPHA} 1/K",
                    "thermal_conductivity": "1 W/(m*K)",
                    "density": "1000 kg/m^3",
                    "heat_capacity": "1 J/(kg*K)",
                },
            }
        },
        "physics": {
            "heat": {
                "type": "heat_transfer",
                "discretization": {"degree": degree},
                **(heat or ends),
            },
            "solid": {
                "type": physics,
                "discretization": {"degree": degree},
                "boundary_conditions": conditions,
                **(solid or {}),
            },
        },
        "studies": {"main": {"steps": steps or [STATIONARY]}},
        "output": output or {"region_aggregates": ["von_mises_stress"]},
        "probes": {
            key: {"point": [f"{x} m" for x in at]}
            for key, at in (probes or {"end": (L, 0.125, 0.125)[: len(size)]}).items()
        },
    }
    if expansion:
        model["couplings"] = {
            "expansion": {
                "type": "thermal_expansion",
                "physics": {"heat": "heat", "solid": "solid"},
                "reference_temperature": "300 K",
            }
        }
    return json.dumps(model, indent=1)


def _run(path: Path, out: Path) -> dict[str, Any]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest is not None
    return report.manifest


def _force(manifest: dict[str, Any], boundary: str, axis: str = "x") -> float:
    return next(
        q["value"]
        for q in manifest["boundary_quantities"]
        if q["name"] == f"reaction_force_{axis}" and q["boundary"] == boundary
    )


def _moved(rows: list[dict[str, str]], probe: str, component: int = 0) -> float:
    return float(next(r for r in rows if r["probe"] == probe)[f"displacement[{component}] [m]"])


INVERSE = L * math.log(E_A / E_B) / (E_A - E_B)
"""``int(dx / E)`` along the bar, in m/Pa."""

STEPS = {
    "same_step": [STATIONARY],
    "monolithic": [{**STATIONARY, "coupling_strategy": "monolithic"}],
    "earlier_step": TWO,
}


@pytest.mark.parametrize("when", STEPS)
@pytest.mark.parametrize("young", [TABLE, OF_T], ids=["table", "expression"])
def test_a_bar_between_supports(
    young: Any, when: str, write_model: Write, shared_dir: Path
) -> None:
    held = [_held("x", "x0", "x1"), _held("y", "y0", "y1")]
    text = _model("held", young, held, steps=STEPS[when])
    manifest = _run(write_model("held", text), shared_dir / "held_out")
    stress = -ALPHA * (T_B - T_A) / 2 * L / INVERSE
    print("held bar", when, _force(manifest, "x1") / (stress * 0.25) - 1)
    assert _force(manifest, "x1") == pytest.approx(stress * 0.25, rel=1e-7)
    assert _force(manifest, "x0") == pytest.approx(-stress * 0.25, rel=1e-7)


@pytest.mark.parametrize("when", STEPS)
def test_a_pulled_bar_without_expansion(
    when: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The temperature acts only through the stiffness: no coupling in the model."""
    pulled = [
        _held("x", "x0"),
        _held("y", "y0"),
        {"type": "traction", "boundaries": "x1", "traction_x": f"{PULL} Pa"},
    ]
    text = _model("pulled", TABLE, pulled, expansion=False, steps=STEPS[when])
    manifest = _run(write_model("pulled", text), shared_dir / "pulled_out")
    step = "_step2" if when == "earlier_step" else ""
    rows = probe_rows(shared_dir / "pulled_out" / f"main{step}_solid_probes.csv")
    assert _moved(rows, "end") == pytest.approx(PULL * INVERSE, rel=5e-6)
    [stress] = [f for f in manifest["fields"] if f["name"] == "von_mises_stress"]
    assert (stress["min"], stress["max"]) == pytest.approx((PULL, PULL), rel=1e-2)
    assert "warnings" not in manifest


@pytest.mark.parametrize("adaptive", [False, True], ids=["fixed", "adaptive"])
@pytest.mark.parametrize("expansion", [False, True], ids=["alone", "expansion"])
def test_a_bar_that_softens_in_time(
    expansion: bool, adaptive: bool, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """Insulated and heated evenly: ``theta = q t / (rho c)``, the same everywhere."""
    pulled = [
        _held("x", "x0"),
        _held("y", "y0"),
        {"type": "traction", "boundaries": "x1", "traction_x": f"{PULL} Pa"},
    ]
    rate = 50.0  # K/s
    heat = {
        "initial": {"temperature": "300 K"},
        "sources": [{"type": "heat_source", "power_density": f"{rate * 1000 * 1} W/m^3"}],
    }
    step: dict[str, Any] = {"type": "transient", "span": {"end": "4 s", "step": "1 s"}}
    if adaptive:
        step["adaptive"] = {"tolerance": 1e-3}
    text = _model(
        "softens", TABLE, pulled, expansion=expansion, heat=heat, steps=[step], mesh=0.25
    )
    _run(write_model("softens", text), shared_dir / "softens_out")
    rows = probe_rows(shared_dir / "softens_out" / "main_solid_probes.csv")
    assert [float(r["time [s]"]) for r in rows] == pytest.approx([0, 1, 2, 3, 4])
    for row in rows:
        theta = rate * float(row["time [s]"])
        young = E_A + (E_B - E_A) * theta / 200
        exact = PULL * L / young + (ALPHA * theta * L if expansion else 0.0)
        assert float(row["displacement[0] [m]"]) == pytest.approx(exact, rel=1e-9), theta


NU_TABLE = {"table": {"temperature": ["300 K", "500 K"], "value": [0.2, 0.4]}}


def _constants(theta: float) -> tuple[float, float]:
    """E and nu at a heating theta, in K, above 300 K."""
    return E_A + (E_B - E_A) * theta / 200, 0.2 + 0.2 * theta / 200


@pytest.mark.parametrize("space", ["3d", "2d"])
def test_a_slab_held_in_its_plane(
    space: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The heat goes through the thickness (z in 3D, y in plane strain), 0.5 m."""
    thick = 0.5
    if space == "3d":
        size: tuple[float, ...] = (0.25, 0.25, thick)
        sides = {**SIDES, "z0": "zmin", "z1": "zmax"}
        held = [_held("x", "x0", "x1"), _held("y", "y0", "y1"), _held("z", "z0")]
        low, high, top = "z0", "z1", (0.1, 0.1, thick)
    else:
        size, sides = (0.25, thick), SIDES
        held = [_held("x", "x0", "x1"), _held("y", "y0")]
        low, high, top = "y0", "y1", (0.1, thick)
    heat = {"boundary_conditions": [_at(low, "300 K"), _at(high, "500 K")]}
    text = _model(
        "slab",
        TABLE,
        held,
        nu=NU_TABLE,
        space=space,
        size=size,
        sides=sides,
        mesh=0.125,
        physics="solid_mechanics",
        heat=heat,
        probes={"top": top},
    )
    manifest = _run(write_model("slab", text), shared_dir / "slab_out")
    many = 4000
    stress = grown = 0.0
    for i in range(many):
        theta = 200 * (i + 0.5) / many
        young, nu = _constants(theta)
        stress -= young * ALPHA * theta / (1 - nu) * thick / many
        grown += (1 + nu) / (1 - nu) * ALPHA * theta * thick / many
    width = 0.25 if space == "3d" else 1.0
    rows = probe_rows(shared_dir / "slab_out" / "main_solid_probes.csv")
    moved = _moved(rows, "top", len(size) - 1)
    print("slab", space, _force(manifest, "x1") / (stress * width) - 1, moved / grown - 1)
    assert _force(manifest, "x1") == pytest.approx(stress * width, rel=1e-5)
    assert moved == pytest.approx(grown, rel=5e-5)


def _cylinder(inner: float, outer: float) -> tuple[float, float, float]:
    """Radial displacements at the bore and outside, and the axial force, by Runge-Kutta.

    ``u' = (sigma_r - lam u / r + (3 lam + 2 mu) alpha theta) / (lam + 2 mu)`` and
    ``sigma_r' = (sigma_t - sigma_r) / r``, with ``sigma_r = 0`` at both radii.
    """
    many = 4000
    h = (outer - inner) / many

    def at(r: float, u: float, s: float, on: float) -> tuple[float, float, float]:
        theta = 200 * math.log(outer / r) / math.log(outer / inner)
        young, nu = _constants(theta)
        lam, mu = young * nu / ((1 + nu) * (1 - 2 * nu)), young / (2 * (1 + nu))
        eigen = on * (3 * lam + 2 * mu) * ALPHA * theta
        slope = (s - lam * u / r + eigen) / (lam + 2 * mu)
        hoop = lam * (slope + u / r) + 2 * mu * u / r - eigen
        axial = lam * (slope + u / r) - eigen
        return slope, (hoop - s) / r, 2 * math.pi * r * axial

    def shoot(u: float, on: float) -> tuple[float, float, float]:
        y = (u, 0.0, 0.0)
        for i in range(many):
            r = inner + i * h
            k1 = at(r, y[0], y[1], on)
            k2 = at(r + h / 2, y[0] + h / 2 * k1[0], y[1] + h / 2 * k1[1], on)
            k3 = at(r + h / 2, y[0] + h / 2 * k2[0], y[1] + h / 2 * k2[1], on)
            k4 = at(r + h, y[0] + h * k3[0], y[1] + h * k3[1], on)
            y = tuple(  # type: ignore[assignment]
                v + h / 6 * (a + 2 * b + 2 * c + d)
                for v, a, b, c, d in zip(y, k1, k2, k3, k4, strict=True)
            )
        return y

    heated, unit = shoot(0.0, 1.0), shoot(1.0, 0.0)
    bore = -heated[1] / unit[1]
    return bore, heated[0] + bore * unit[0], heated[2] + bore * unit[2]


def test_a_thick_cylinder(write_model: Write, shared_dir: Path, probe_rows: Rows) -> None:
    inner, outer = 0.5, 1.0
    source = {"primitive": "rectangle", "origin": ["0.5 m", "0 m"], "size": ["0.5 m", "0.1 m"]}
    text = _model(
        "cylinder",
        TABLE,
        [_held("z", "y0", "y1")],
        nu=NU_TABLE,
        space="2d_axisymmetric",
        mesh=0.025,
        physics="solid_mechanics",
        heat={"boundary_conditions": [_at("x0", "500 K"), _at("x1", "300 K")]},
        probes={"bore": (inner, 0.05), "outside": (outer, 0.05)},
    )
    model = json.loads(text)
    model["geometry"]["source"] = {**source, "sides": SIDES}
    manifest = _run(write_model("cylinder", json.dumps(model)), shared_dir / "cylinder_out")
    rows = probe_rows(shared_dir / "cylinder_out" / "main_solid_probes.csv")
    bore, outside, axial = _cylinder(inner, outer)
    found = _moved(rows, "bore"), _moved(rows, "outside"), _force(manifest, "y1", "z")
    print("cylinder", [a / b - 1 for a, b in zip(found, (bore, outside, axial), strict=True)])
    assert found[0] == pytest.approx(bore, rel=1e-4)  # 5e-5; 1e-5 with half the mesh size
    assert found[1:] == pytest.approx((outside, axial), rel=1e-6)


# --------------------------------------------------------------- the same E given in x


def _numbers(manifest: dict[str, Any]) -> dict[str, list[float]]:
    """What the run reports of the solid, by name: fields, forces, stresses by region, modes."""
    found: dict[str, list[float]] = {}
    for f in manifest["fields"]:
        if f["physics"] == "solid":
            found.setdefault(f["name"], []).extend((f["min"], f["max"]))
    for q in (*manifest.get("boundary_quantities", []), *manifest.get("region_quantities", [])):
        if q["physics"] == "solid":
            found.setdefault(q["name"], []).append(q["value"])
    if "modes" in manifest:
        found["modes"] = [m["eigenvalue"] for m in manifest["modes"]]
    return found


CLAMPED = [{"type": "fixed", "boundaries": "x0"}]
SQUASHED = [*CLAMPED, {"type": "traction", "boundaries": "x1", "traction_x": "-1 MPa"}]
BENT = [*CLAMPED, {"type": "traction", "boundaries": "x1", "traction_y": "20 MPa"}]
HEAT_FIRST = {"type": "stationary", "physics": "heat"}
STRAIN = "solid_mechanics"
KINDS: dict[str, dict[str, Any]] = {
    "constant": {"conditions": BENT, "nu": 0.3, "physics": STRAIN},
    "nearly_incompressible": {
        "conditions": BENT,
        "nu": 0.499,
        "physics": STRAIN,
        "solid": {"options": {"formulation": "mixed"}},
        "expansion": False,
        "steps": TWO,
    },
    "neo_hookean": {
        "conditions": BENT,
        "nu": 0.3,
        "physics": STRAIN,
        "solid": {"options": {"material_model": "neo_hookean"}},
    },
    "saint_venant_kirchhoff": {
        "conditions": BENT,
        "nu": 0.3,
        "solid": {"options": {"material_model": "saint_venant_kirchhoff"}},
    },
    "modes": {
        "conditions": CLAMPED,
        "nu": 0.3,
        "expansion": False,
        "steps": [HEAT_FIRST, {"type": "eigenfrequency", "physics": "solid", "modes": 3}],
    },
    "buckling": {
        "conditions": SQUASHED,
        "nu": 0.3,
        "expansion": False,
        "steps": [
            HEAT_FIRST,
            {"type": "stationary", "physics": "solid"},
            {"type": "buckling", "physics": "solid", "modes": 1},
        ],
    },
}


@pytest.mark.parametrize("kind", KINDS)
def test_the_same_stiffness_given_in_space(
    kind: str, write_model: Write, shared_dir: Path
) -> None:
    """``E(T(x))`` with ``T`` linear in x is ``E(x)``; a flat table is the constant."""
    given = dict(KINDS[kind])
    conditions = given.pop("conditions")
    flat = {"table": {"temperature": ["300 K", "500 K"], "value": [f"{E_A} Pa"] * 2}}
    pairs = [(flat, f"{E_A} Pa")] if kind == "constant" else [(TABLE, OF_X)]
    for number, (followed, plain) in enumerate(pairs):
        found = []
        for name, young in (("followed", followed), ("plain", plain)):
            stem = f"{name}_{number}"
            text = _model(stem, young, conditions, **given)
            found.append(_numbers(_run(write_model(stem, text), shared_dir / f"{stem}_out")))
        a, b = found
        assert a.keys() == b.keys()
        assert ("modes" in a) == (kind in ("modes", "buckling"))
        for name, values in a.items():
            # A force component may be zero, and the least stress is near a neutral axis.
            kin = next((k for k in ("reaction_force", "von_mises_stress") if k in name), name)
            among = [v for k, v in b.items() if kin in k]
            scale = max(abs(x) for listed in among for x in listed)
            worst = max(abs(x - y) for x, y in zip(values, b[name], strict=True)) / (scale or 1)
            print(kind, name, worst)
            # The projection of the stresses, not polynomials, has another quadrature.
            loose = "stress" in name or name == "out_of_plane_stretch"
            assert worst < (1e-2 if loose else 1e-5), (name, values, b[name])


# --------------------------------------------------------------------- tables and meshes


@pytest.mark.parametrize("where", ["whole", "part"])
@pytest.mark.parametrize("when", STEPS)
def test_the_temperature_leaves_the_table(
    when: str, where: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The end value is held and the run says so, also of a solid on part of the regions."""
    short = {"table": {"temperature": ["300 K", "400 K"], "value": [f"{E_A} Pa", f"{E_B} Pa"]}}
    pulled = [
        _held("x", "x0"),
        _held("y", "y0"),
        {"type": "traction", "boundaries": "x1", "traction_x": f"{PULL} Pa"},
    ]
    text = _model("leaves", short, pulled, expansion=False, steps=STEPS[when])
    model = json.loads(text)
    if where == "part":  # the solid ends where a second region, only heated, starts
        model["geometry"] = {
            "space": "2d",
            "regions": ["body", "beyond"],
            "boundaries": ["x0", "y0", "far"],
            "interfaces": {"x1": {"between": ["body", "beyond"]}},
            "source": {"mesh": "two.msh"},
        }
        _two_parts(shared_dir / "two.msh")
        model["materials"]["m"]["regions"] = ["body", "beyond"]
        model["physics"]["heat"]["boundary_conditions"][1]["boundaries"] = "far"
        model["physics"]["heat"]["boundary_conditions"][1]["temperature"] = "700 K"
        model["physics"]["solid"]["regions"] = ["body"]
    manifest = _run(write_model("leaves", json.dumps(model)), shared_dir / "leaves_out")
    [warning] = manifest["warnings"]
    said = {k: warning[k] for k in ("physics", "property", "field", "unit", "kind", "regions")}
    assert said == {
        "physics": "solid",
        "property": "youngs_modulus",
        "field": "temperature",
        "unit": "K",
        "kind": "extrapolated",
        "regions": ["body"],
    }
    assert warning["range_of_table"] == [300.0, 400.0]
    assert warning["range_of_field"] == pytest.approx([300.0, 500.0])
    step = "_step2" if when == "earlier_step" else ""
    rows = probe_rows(shared_dir / "leaves_out" / f"main{step}_solid_probes.csv")
    exact = PULL * (INVERSE / 2 + L / 2 / E_B)
    assert _moved(rows, "end") == pytest.approx(exact, rel=1e-4)


@pytest.mark.parametrize("when", STEPS)
@pytest.mark.parametrize("last", [500.0, 300.0], ids=["inside", "outside"])
def test_the_temperature_leaves_the_range_of_the_constants(
    last: float, when: str, write_model: Write, shared_dir: Path
) -> None:
    """One warning for each constant of the solid and the coupling, and the same result."""
    valid = {"temperature": ["300 K", f"{last} K"]}
    held = [_held("x", "x0", "x1"), _held("y", "y0", "y1")]
    model = json.loads(_model("range", f"{E_A} Pa", held, steps=STEPS[when]))
    given = model["materials"]["m"]["properties"]
    for name in ("youngs_modulus", "poissons_ratio", "thermal_expansion_coefficient"):
        given[name] = {"value": given[name], "valid_for": valid}
    manifest = _run(write_model("range", json.dumps(model)), shared_dir / "range_out")
    force = -E_A * ALPHA * (T_B - T_A) / 2 * 0.25  # the value of E everywhere
    assert _force(manifest, "x1") == pytest.approx(force, rel=1e-7)
    found = manifest.get("warnings", [])
    if last == T_B:
        assert found == []
        return
    assert sorted((w["property"], w.get("material"), w.get("coupling")) for w in found) == [
        ("poissons_ratio", "range/m", None),
        ("thermal_expansion_coefficient", None, "expansion"),
        ("youngs_modulus", "range/m", None),
    ]
    for warning in found:
        assert (warning["kind"], warning["field"]) == ("outside_valid_for", "temperature")
        assert warning["valid_for"] == [300.0, 300.0]
        assert warning["range_of_field"] == pytest.approx([300.0, 500.0])


def _two_parts(path: Path) -> None:
    """``body`` from x = 0 to 1 m and ``beyond`` to 2 m, 0.25 m high."""
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            tags = [occ.addRectangle(x, 0, 0, L, 0.25) for x in (0.0, L)]
            occ.fragment([(2, tags[0])], [(2, tags[1])])
            occ.synchronize()
            for tag, name in zip(tags, ("body", "beyond"), strict=True):
                gmsh.model.addPhysicalGroup(2, [tag], name=name)
            for _, tag in gmsh.model.getEntities(1):
                x, y, _ = occ.getCenterOfMass(1, tag)
                for name, here in (
                    ("x0", x < 1e-9),
                    ("x1", abs(x - L) < 1e-9),
                    ("far", x > 2 * L - 1e-9),
                    ("y0", y < 1e-9 and x < L),
                ):
                    if here:
                        gmsh.model.addPhysicalGroup(1, [tag], name=name)
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", 0.05)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    comm.barrier()


# --------------------------------------------------------------------------------- MMS

PI = math.pi
RISE, SOFTENS, WIDENS, MOVE = 50.0, 0.4, 0.1, 1.0e-3  # K, -, -, m


def _mms_text(name: str, plane_stress: bool, degree: int, size: float) -> str:
    """``T = 300 + 50 s K``, ``u = 1 mm (s, s)``, ``s = sin(pi x) sin(pi y)`` on a unit square.

    ``E = E_A (1 - 0.4 s)`` and ``nu = 0.25 + 0.1 s``, given in T. With ``g = grad s``,
    ``lam`` and ``mu`` (``lam`` reduced in plane stress), ``tr`` the trace of the strain and
    ``beta`` the modulus of the thermal stress,
    ``f_i = -(lam' g_i tr + lam d_i tr + 2 mu' g_j eps_ij + mu (lap u_i + d_i tr))
    + (beta' 50 s + 50 beta) alpha g_i``, a prime being the derivative in s.
    """
    x, y = "pi*x/1[m]", "pi*y/1[m]"
    s, gx, gy = (
        f"(sin({x})*sin({y}))",
        f"({PI!r}*cos({x})*sin({y}))",
        f"({PI!r}*sin({x})*cos({y}))",
    )
    mixed = f"({PI**2!r}*cos({x})*cos({y}))"
    young, dyoung = f"(1 - {SOFTENS}*{s})", f"(-{SOFTENS})"  # over E_A
    nu, dnu = f"(0.25 + {WIDENS}*{s})", f"{WIDENS}"
    mu = f"({young}/(2*(1 + {nu})))"
    dmu = f"({dyoung}/(2*(1 + {nu})) - {young}*{dnu}/(2*(1 + {nu})^2))"
    if plane_stress:
        lam = f"({young}*{nu}/(1 - {nu}^2))"
        dlam = f"({dyoung}*{nu}/(1 - {nu}^2) + {young}*{dnu}*(1 + {nu}^2)/(1 - {nu}^2)^2)"
        beta, dbeta = f"(2*{lam} + 2*{mu})", f"(2*{dlam} + 2*{dmu})"
    else:
        under = f"((1 + {nu})*(1 - 2*{nu}))"
        lam = f"({young}*{nu}/{under})"
        dlam = f"({dyoung}*{nu}/{under} + {young}*{dnu}*(1 + 2*{nu}^2)/{under}^2)"
        beta, dbeta = f"(3*{lam} + 2*{mu})", f"(3*{dlam} + 2*{dmu})"
    trace, laplacian = f"({gx} + {gy})", f"(-{2 * PI**2!r}*{s})"
    dtrace = f"(-{PI**2!r}*{s} + {mixed})"  # the same along x and y
    shear = f"(0.5*({gx} + {gy}))"
    loads = {}
    for axis, g, strained in (
        ("x", gx, f"({gx}*{gx} + {gy}*{shear})"),
        ("y", gy, f"({gx}*{shear} + {gy}*{gy})"),
    ):
        elastic = (
            f"{dlam}*{g}*{trace} + {lam}*{dtrace} + 2*{dmu}*{strained}"
            f" + {mu}*({laplacian} + {dtrace})"
        )
        thermal = f"{RISE * ALPHA!r}*{g}*({dbeta}*{s} + {beta})"
        loads[f"force_density_{axis}"] = {
            "expression": f"{E_A}[N/m^3]*({thermal} - {MOVE}*({elastic}))"
        }
    of_t = f"(temperature - 300[K])/{RISE}[K]"
    text = _model(
        name,
        {"expression": f"{E_A}[Pa]*(1 - {SOFTENS}*{of_t})"},
        [{"type": "fixed", "boundaries": list(SIDES)}],
        nu={"expression": f"0.25 + {WIDENS}*{of_t}"},
        size=(1.0, 1.0),
        mesh=size,
        physics="solid_mechanics_plane_stress" if plane_stress else "solid_mechanics",
        degree=degree,
        heat={
            "boundary_conditions": [_at(face, "300 K") for face in SIDES],
            "sources": [
                {
                    "type": "heat_source",
                    "power_density": {"expression": f"{2 * PI**2 * RISE!r}[W/m^3]*{s}"},
                }
            ],
        },
        solid={"sources": [{"type": "body_force", **loads}]},
        probes={"p": (0.5, 0.5)},
    )
    return text


def _l2_error(path: Path) -> float:
    """L2 error of the displacement, solving with the backend."""
    import ufl
    import yaml
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import known_fields
    from omphys.infrastructure.fenicsx.coupled import solve_cluster
    from omphys.infrastructure.gmsh.mesher import GmshMesher

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    step = model.studies[0].steps[0]
    out = path.parent / f"{path.stem}_out"
    out.mkdir(exist_ok=True)
    names, states = ["heat", "solid"], {}
    solve_cluster(
        model,
        dict.fromkeys(names, meshed),
        step,
        [("heat",), ("solid",)],
        step.coupling,
        "segregated",
        out,
        {name: name for name in names},
        states,
        known_fields(model, states, names),
        0.0,
        dict.fromkeys(names),
        [],
    )
    u: Any = states["solid"]
    mesh = u.function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    exact = MOVE * ufl.sin(ufl.pi * x[0]) * ufl.sin(ufl.pi * x[1])
    error = u - ufl.as_vector([exact, exact])
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form(ufl.inner(error, error) * dx))
    return math.sqrt(mesh.comm.allreduce(local, op=MPI.SUM))


@pytest.mark.parametrize("plane_stress", [False, True], ids=["plane_strain", "plane_stress"])
@pytest.mark.parametrize("degree", [1, 2])
def test_mms(degree: int, plane_stress: bool, write_model: Write, shared_dir: Path) -> None:
    errors = []
    for cells in (8, 16, 32):
        name = f"mms_{cells}"
        text = _mms_text(name, plane_stress, degree, 1 / cells)
        errors.append(_l2_error(write_model(name, text)))
    rates = [math.log2(a / b) for a, b in pairwise(errors)]
    print(f"MMS E(T), nu(T), P{degree}, plane stress {plane_stress}: {errors}, rates {rates}")
    assert rates[-1] == pytest.approx(degree + 1, abs=0.2), (errors, rates)

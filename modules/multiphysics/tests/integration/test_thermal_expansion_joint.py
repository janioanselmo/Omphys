"""Thermal stress in parts joined by an elastic interface (ADR 0018, ADR 0020).

The displacement jumps across an ``elastic_interface`` and the temperature across a
``thermal_contact``, on the same face; each side expands with its own temperature.

- Two bars of different alpha and E between fixed supports, heated evenly: with ``theta_i``
  the heating, ``s = -(sum alpha_i theta_i L_i) / (sum L_i / E_i + 1 / k_n)`` is the stress in
  both and ``s / k_n`` the jump. Plane stress, plane strain and 3D, P1 and P2, for both orders
  of ``between``.
- Free expansion: no stress, and no jump where both parts expand alike.
- Heat flowing through the joint, with a temperature jump: the same with the mean heating of
  each side, solved in the same step, or before it in a stationary or a transient step, with
  either strategy; the stress across the bars tells each side's own temperature at the joint.
- One field only jumps: the temperature (the solid is continuous) or the displacement.
- The solid on part of the regions of the heat; alpha(T); a free part named by the check of the
  supports.
- MMS 2D with both jumps (E, nu, alpha and k different on each side): L2 rates p + 1.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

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

L_1, L_2, L_3 = 1.0, 0.5, 0.5  # m
E_1, E_2 = 200.0e9, 70.0e9  # Pa
A_1, A_2 = 12.0e-6, 23.0e-6  # 1/K
C_1, C_2 = 50.0, 200.0  # W/(m K)
K_N, K_T = 1.0e12, 4.0e11  # N/m^3
R_C = 5.0e-3  # m^2 K/W
T_REF, T_HOT, T_COLD = 300.0, 400.0, 320.0  # K


def _mesh(
    path: Path,
    size: float,
    lengths: tuple[float, ...] = (L_1, L_2),
    dimension: int = 2,
    axis: int = 0,
    whole: bool = False,
) -> None:
    """Blocks in a row along x, 1 m high: ``left``, ``right`` and maybe ``beyond``.

    Outer faces: ``start`` and ``end`` across x, ``low`` (y = 0), ``high``, ``sides`` (z);
    ``around_left`` and ``around_right`` instead for ``size`` < 0 (all of each block's).
    ``axis`` 1 swaps x and y (2D); with ``whole``, ``low`` and ``high`` go on along ``beyond``.
    """
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            tags, joints, start = [], [], 0.0
            for length in lengths:
                if dimension == 3:
                    tags.append(occ.addBox(start, 0, 0, length, 1, 1))
                elif axis == 1:
                    tags.append(occ.addRectangle(0, start, 0, 1, length))
                else:
                    tags.append(occ.addRectangle(start, 0, 0, length, 1))
                start += length
                joints.append(start)
            joints.pop()
            occ.fragment([(dimension, tags[0])], [(dimension, t) for t in tags[1:]])
            occ.synchronize()
            for tag, name in zip(tags, ("left", "right", "beyond"), strict=False):
                gmsh.model.addPhysicalGroup(dimension, [tag], name=name)
            groups: dict[str, list[int]] = {}
            for _, tag in gmsh.model.getEntities(dimension - 1):
                x, y, z = occ.getCenterOfMass(dimension - 1, tag)
                x, y = (y, x) if axis == 1 else (x, y)
                if any(abs(x - joint) < 1e-9 for joint in joints):
                    continue
                if not whole and len(joints) == 2 and joints[1] < x < start - 1e-9:
                    continue  # beside the third block: insulated, and not of the solid
                if size < 0:
                    name = "around_left" if x < joints[0] else "around_right"
                elif min(x, start - x) < 1e-9:
                    name = "start" if x < 1e-9 else "end"
                elif dimension == 3 and min(z, 1 - z) < 1e-9:
                    name = "sides"
                else:
                    name = "low" if y < 1e-9 else "high"
                groups.setdefault(name, []).append(tag)
            for name, faces in groups.items():
                gmsh.model.addPhysicalGroup(dimension - 1, faces, name=name)
            gmsh.option.setNumber("Mesh.CharacteristicLengthMax", abs(size))
            gmsh.model.mesh.generate(dimension)
            gmsh.write(str(path))
        finally:
            gmsh.finalize()
    comm.barrier()


MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [{regions}]
  boundaries: [{boundaries}]
  interfaces:
    joint: {{between: [{between}]}}
  source: {{mesh: {mesh}}}
materials:
  a:
    regions: left
    properties:
      youngs_modulus: {e1!r} Pa
      poissons_ratio: {nu}
      thermal_expansion_coefficient: {a1!r} 1/K
      thermal_conductivity: {c1!r} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 500 J/(kg*K)
  b:
    regions: [{second}]
    properties:
      youngs_modulus: {e2!r} Pa
      poissons_ratio: {nu}
      thermal_expansion_coefficient: {a2!r} 1/K
      thermal_conductivity: {c2!r} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: 500 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    initial: {{temperature: 300 K}}
    boundary_conditions:
      - {{type: temperature, boundaries: start, temperature: {hot!r} K}}
      - {{type: temperature, boundaries: end, temperature: {cold!r} K}}
{thermal}
  solid:
    type: {physics}
    regions: [left, right]
    discretization: {{degree: {degree}}}
    options: {{stress_field: {stress}}}
    boundary_conditions:
{conditions}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: {ref!r} K
studies:
  main: {{steps: [{steps}]}}
output: {{region_aggregates: [von_mises_stress, temperature]{output}}}
probes:
{probes}
"""

CONTACT = f"{{type: thermal_contact, boundaries: joint, contact_resistance: {R_C} m^2*K/W}}"
STEPS = {
    "same_step": "{type: stationary}",
    "monolithic": "{type: stationary, coupling_strategy: monolithic}",
    "earlier_step": "{type: stationary, physics: heat}, {type: stationary, physics: solid}",
    "after_transient": (
        "{type: transient, physics: heat, span: {end: 1e15 s, step: 5e14 s}}, "
        "{type: stationary, physics: solid}"
    ),
}


def _joint(k_n: float = K_N, k_t: float = K_T) -> str:
    return (
        f"{{type: elastic_interface, boundaries: joint, normal_stiffness: {k_n!r} N/m^3, "
        f"tangential_stiffness: {k_t!r} N/m^3}}"
    )


def _held(axis: str, *boundaries: str) -> str:
    faces = ", ".join(boundaries)
    return f"{{type: prescribed_displacement, boundaries: [{faces}], displacement_{axis}: 0 m}}"


def _text(
    name: str,
    mesh: str,
    conditions: list[str],
    probes: dict[str, tuple[float, ...]] | None = None,
    **given: Any,
) -> str:
    values = {
        "space": "2d",
        "regions": "left, right",
        "second": "right",
        "boundaries": "start, end, low, high",
        "between": "left, right",
        "physics": "solid_mechanics_plane_stress",
        "stress": "continuous",
        "steps": STEPS["same_step"],
        "degree": 2,
        "nu": 0.0,
        "e1": E_1,
        "e2": E_2,
        "a1": A_1,
        "a2": A_2,
        "c1": C_1,
        "c2": C_2,
        "hot": T_HOT,
        "cold": T_COLD,
        "ref": T_REF,
        "thermal": "",
        "output": "",
        **given,
    }
    if values["thermal"]:
        values["thermal"] = f"      - {values['thermal']}"
    points = probes or {"end": (L_1 + L_2 - 1e-6, 0.4, 0.4)[: 3 if "3d" in given.values() else 2]}
    return MODEL.format(
        name=name,
        mesh=mesh,
        conditions="\n".join(f"      - {c}" for c in conditions),
        probes="\n".join(
            f"  {p}: {{point: [{', '.join(f'{x!r} m' for x in at)}]}}" for p, at in points.items()
        ),
        **values,
    )


def _run(path: Path, out: Path) -> dict[str, Any]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    return report.manifest


def _displacements(rows: list[dict[str, str]], axis: int = 0) -> dict[str, float]:
    return {r["probe"]: float(r[f"displacement[{axis}] [m]"]) for r in rows}


def _forces(manifest: dict[str, Any], axis: str = "x") -> dict[Any, float]:
    """Reaction forces by outer boundary, or by (from, to) at the joint."""
    return {
        (e["from"], e["to"]) if "from" in e else e["boundary"]: e["value"]
        for e in manifest["boundary_quantities"]
        if e["name"] == f"reaction_force_{axis}"
    }


def _aggregates(manifest: dict[str, Any], name: str) -> dict[tuple[str, str], float]:
    return {
        (q["region"], q["name"].rsplit("_", 1)[1]): q["value"]
        for q in manifest["region_quantities"]
        if q["name"].startswith(name) and q["region"] is not None
    }


def _stress(theta_1: float, theta_2: float, compliance: float = 1 / K_N) -> float:
    """Stress of the bars between fixed supports, from the mean heating of each."""
    strain = A_1 * theta_1 * L_1 + A_2 * theta_2 * L_2
    return -strain / (L_1 / E_1 + L_2 / E_2 + compliance)


HEATED = {
    "plane_stress": {"physics": "solid_mechanics_plane_stress"},
    "plane_strain": {"physics": "solid_mechanics"},
    "3d": {
        "space": "3d",
        "physics": "solid_mechanics",
        "boundaries": "start, end, low, high, sides",
    },
}


@pytest.mark.parametrize(
    ("case", "degree", "between"),
    [
        ("plane_stress", 1, "left, right"),
        ("plane_stress", 2, "right, left"),
        ("plane_strain", 1, "left, right"),
        ("3d", 1, "left, right"),
    ],
)
def test_heated_bars_between_fixed_supports(
    case: str, degree: int, between: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """nu = 0 and the sides free to slide: uniaxial, exact in P1, whatever else expands."""
    _mesh(shared_dir / "bars.msh", 0.3, dimension=3 if case == "3d" else 2)
    theta = 100.0
    at = {"before": L_1 - 1e-6, "after": L_1 + 1e-6}
    points = {p: (x, 0.4, 0.4)[: 3 if case == "3d" else 2] for p, x in at.items()}
    conditions = [_held("x", "start", "end"), _held("y", "low"), _joint(k_t=0.0)]
    if case == "3d":  # both faces across z: each bar is held there
        conditions.append(_held("z", "sides"))
    out = shared_dir / "bars_out"
    text = _text(
        "bars",
        "bars.msh",
        conditions,
        points,
        hot=T_REF + theta,
        cold=T_REF + theta,
        degree=degree,
        between=between,
        **HEATED[case],
    )
    manifest = _run(write_model("bars", text), out)
    stress = _stress(theta, theta)
    forces = _forces(manifest)
    assert forces["start"] == pytest.approx(-stress, rel=1e-9)  # pushed inwards
    assert forces["end"] == pytest.approx(stress, rel=1e-9)
    assert forces[("left", "right")] == pytest.approx(stress, rel=1e-9)
    assert forces[("right", "left")] == pytest.approx(-stress, rel=1e-9)
    moved = _displacements(probe_rows(out / "main_solid_probes.csv"))
    slopes = [stress / E_1 + A_1 * theta, stress / E_2 + A_2 * theta]
    assert moved["before"] == pytest.approx(slopes[0] * (L_1 - 1e-6), rel=1e-8)
    assert moved["after"] == pytest.approx(-slopes[1] * (L_2 - 1e-6), rel=1e-8)
    jump = moved["after"] - moved["before"] - 1e-6 * sum(slopes)
    assert jump == pytest.approx(stress / K_N, rel=1e-7)
    found = _aggregates(manifest, "von_mises_stress")
    for region, young, alpha in (("left", E_1, A_1), ("right", E_2, A_2)):
        across = 0.0 if case == "plane_stress" else -young * alpha * theta  # held along z
        expected = math.sqrt(stress**2 - stress * across + across**2)
        for what in ("min", "max", "mean"):
            assert found[(region, what)] == pytest.approx(expected, rel=1e-8), (region, what)


@pytest.mark.parametrize("alike", [True, False])
def test_free_expansion(
    alike: bool, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """No stress: parts that expand alike do not load the joint, others slide on it."""
    _mesh(shared_dir / "free.msh", 0.3)
    theta, a2 = 100.0, A_1 if alike else A_2
    out = shared_dir / "free_out"
    x, y = L_1 + L_2 - 1e-6, 0.4
    text = _text(
        "free",
        "free.msh",
        [_held("x", "start"), _held("y", "low"), _joint(k_t=K_T if alike else 0.0)],
        {"end": (x, y)},
        hot=T_REF + theta,
        cold=T_REF + theta,
        a2=a2,
        nu=0.3,
    )
    manifest = _run(write_model("free", text), out)
    rows = probe_rows(out / "main_solid_probes.csv")
    expected = theta * (A_1 * L_1 + a2 * (x - L_1))
    assert _displacements(rows, 0)["end"] == pytest.approx(expected, rel=1e-9)
    assert _displacements(rows, 1)["end"] == pytest.approx(theta * a2 * y, rel=1e-9)
    restrained = E_1 * A_1 * theta
    assert all(abs(f) < 1e-9 * restrained for f in _forces(manifest).values())
    assert max(_aggregates(manifest, "von_mises_stress").values()) < 1e-8 * restrained


def _side_temperatures(resistance: float = R_C) -> tuple[float, float]:
    """Heating of the left and of the right side of the joint, in K."""
    flux = (T_HOT - T_COLD) / (L_1 / C_1 + resistance + L_2 / C_2)
    return T_HOT - T_REF - flux * L_1 / C_1, T_COLD - T_REF + flux * L_2 / C_2


def _check_heat_flows(
    manifest: dict[str, Any],
    moved: dict[str, float],
    sides: tuple[float, float],
    compliance: float,
    cold: float,
) -> None:
    """Displacements at the joint, force and stresses, with a heating linear in each bar."""
    hot = T_HOT - T_REF
    means = ((hot + sides[0]) / 2, (cold + sides[1]) / 2)
    stress = _stress(*means, compliance)
    assert _forces(manifest)["start"] == pytest.approx(-stress, rel=1e-8)
    at_left = L_1 * (stress / E_1 + A_1 * means[0])
    at_right = -L_2 * (stress / E_2 + A_2 * means[1])
    assert at_right - at_left == pytest.approx(stress * compliance, abs=1e-15)
    slopes = [
        stress / young + alpha * side
        for young, alpha, side in ((E_1, A_1, sides[0]), (E_2, A_2, sides[1]))
    ]
    assert moved["before"] == pytest.approx(at_left - 1e-6 * slopes[0], rel=1e-7)
    assert moved["after"] == pytest.approx(at_right + 1e-6 * slopes[1], rel=1e-7)
    # Held across the bars too (nu = 0): s_x = stress, s_y = -E alpha theta, of its own side.
    # The projection of its square root is not exact; a mean of the two sides would be 7 % off.
    found = _aggregates(manifest, "von_mises_stress")
    for region, young, alpha, ends in (
        ("left", E_1, A_1, (hot, sides[0])),
        ("right", E_2, A_2, (sides[1], cold)),
    ):
        across = [-young * alpha * theta for theta in ends]
        values = [math.sqrt(stress**2 - stress * s + s**2) for s in across]
        print(region, values, found[(region, "min")], found[(region, "max")])
        assert found[(region, "max")] == pytest.approx(max(values), rel=6e-3)
        if min(across) < stress / 2 < max(across):  # the least is inside the bar
            values.append(math.sqrt(0.75) * abs(stress))
        assert found[(region, "min")] == pytest.approx(min(values), rel=6e-3)


SLIDING = [_held("x", "start", "end"), _held("y", "low", "high")]
NEAR = {"before": (L_1 - 1e-6, 0.4), "after": (L_1 + 1e-6, 0.4)}


@pytest.mark.parametrize("stress", ["continuous", "discontinuous"])
@pytest.mark.parametrize(
    ("when", "between"),
    [(when, "left, right") for when in STEPS] + [("same_step", "right, left")],
)
def test_heat_through_the_joint(
    when: str,
    between: str,
    stress: str,
    write_model: Write,
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    """The temperature jumps by about 13 K at the joint: each side strains with its own."""
    if stress == "discontinuous" and when != "same_step":
        pytest.skip("the option only changes how the stresses are written")
    _mesh(shared_dir / "flow.msh", 0.1)
    out = shared_dir / "flow_out"
    text = _text(
        "flow",
        "flow.msh",
        [*SLIDING, _joint()],
        NEAR,
        thermal=CONTACT,
        steps=STEPS[when],
        between=between,
        stress=stress,
    )
    manifest = _run(write_model("flow", text), out)
    step = "_step2" if when in ("earlier_step", "after_transient") else ""
    moved = _displacements(probe_rows(out / f"main{step}_solid_probes.csv"))
    sides = _side_temperatures()
    assert sides[0] - sides[1] > 10
    _check_heat_flows(manifest, moved, sides, 1 / K_N, T_COLD - T_REF)


@pytest.mark.parametrize("which", ["temperature", "displacement"])
def test_only_one_field_jumps(
    which: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """A solid continuous over a thermal contact, and one jointed where the temperature is not.

    The stresses are written cell by cell: the continuous projection would smear the jump of
    the stress across a face where the displacement is continuous.
    """
    _mesh(shared_dir / "one.msh", 0.1)
    out = shared_dir / "one_out"
    thermal = which == "temperature"
    text = _text(
        "one",
        "one.msh",
        [*SLIDING, *([] if thermal else [_joint()])],
        NEAR,
        thermal=CONTACT if thermal else "",
        stress="discontinuous",
    )
    manifest = _run(write_model("one", text), out)
    moved = _displacements(probe_rows(out / "main_solid_probes.csv"))
    sides = _side_temperatures(R_C if thermal else 0.0)
    _check_heat_flows(manifest, moved, sides, 0.0 if thermal else 1 / K_N, T_COLD - T_REF)


def test_a_quasi_static_solid_over_a_thermal_contact(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """In a transient step too, where only the temperature jumps: the end is the steady state."""
    _mesh(shared_dir / "slow.msh", 0.1)
    out = shared_dir / "slow_out"
    text = _text(
        "slow",
        "slow.msh",
        SLIDING,
        NEAR,
        thermal=CONTACT,
        stress="discontinuous",
        steps="{type: transient, span: {end: 1e15 s, step: 5e14 s}}",
    )
    manifest = _run(write_model("slow", text), out)
    moved = _displacements(probe_rows(out / "main_solid_probes.csv")[-2:])
    _check_heat_flows(manifest, moved, _side_temperatures(), 0.0, T_COLD - T_REF)


def test_the_solid_on_part_of_the_regions_of_the_heat(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """A third block conducts but is not in the solid (ADR 0025), whose right end is free."""
    _mesh(shared_dir / "part.msh", 0.1, (L_1, L_2, L_3))
    out = shared_dir / "part_out"
    text = _text(
        "part",
        "part.msh",
        [_held("x", "start"), _held("y", "low", "high"), _joint()],
        NEAR,
        thermal=CONTACT,
        regions="left, right, beyond",
        second="right, beyond",
    )
    manifest = _run(write_model("part", text), out)
    flux = (T_HOT - T_COLD) / (L_1 / C_1 + R_C + (L_2 + L_3) / C_2)
    left = T_HOT - T_REF - flux * L_1 / C_1
    right = left - flux * R_C
    moved = _displacements(probe_rows(out / "main_solid_probes.csv"))
    free = A_1 * L_1 * (T_HOT - T_REF + left) / 2  # no force: the end is free
    assert moved["before"] == pytest.approx(free - 1e-6 * A_1 * left, rel=1e-7)
    assert moved["after"] == pytest.approx(free + 1e-6 * A_2 * right, rel=1e-7)
    assert abs(_forces(manifest)["start"]) < 1e-8 * E_1 * A_1 * 100
    found = _aggregates(manifest, "von_mises_stress")
    assert found[("left", "min")] == pytest.approx(E_1 * A_1 * left, rel=1e-4)
    assert found[("right", "max")] == pytest.approx(E_2 * A_2 * right, rel=1e-4)


@pytest.mark.parametrize("kind", ["table", "expression"])
def test_an_expansion_coefficient_that_reads_the_temperature(
    kind: str, write_model: Write, shared_dir: Path
) -> None:
    """alpha(T) of the left bar, ``A_1 (1 + b theta)``, evaluated on its side of the jump."""
    _mesh(shared_dir / "table.msh", 0.1)
    b = 5.0e-3  # 1/K
    at = ", ".join(f"{T_REF + x} K" for x in (0.0, 200.0))
    values = ", ".join(f"{A_1 * (1 + b * x)!r} 1/K" for x in (0.0, 200.0))
    text = _text("table", "table.msh", [*SLIDING, _joint()], thermal=CONTACT)
    constant = f"thermal_expansion_coefficient: {A_1!r} 1/K"
    assert text.count(constant) == 1
    table = f"{{table: {{temperature: [{at}], value: [{values}]}}}}"
    law = f"{A_1!r}[1/K]*(1 + {b!r}[1/K]*(temperature - {T_REF}[K]))"
    given = table if kind == "table" else f'{{expression: "{law}"}}'
    text = text.replace(constant, f"thermal_expansion_coefficient: {given}")
    manifest = _run(write_model("table", text), shared_dir / "table_out")
    left, right = _side_temperatures()
    hot = T_HOT - T_REF
    extra = b * (hot**2 + hot * left + left**2) / 3  # mean of b theta^2
    stress = _stress((hot + left) / 2 + extra, (right + T_COLD - T_REF) / 2)
    assert _forces(manifest)["end"] == pytest.approx(stress, rel=1e-8)


@pytest.mark.parametrize("steps", ["same_step", "monolithic", "earlier_step", "transient"])
@pytest.mark.parametrize("last", [450.0, 380.0], ids=["inside", "outside"])
def test_the_temperature_leaves_the_table_of_the_expansion(
    last: float, steps: str, write_model: Write, shared_dir: Path
) -> None:
    """Each material has its own table: only the left bar, at up to 400 K, leaves one."""
    _mesh(shared_dir / "leaves.msh", 0.3)
    text = _text(
        "leaves",
        "leaves.msh",
        [*SLIDING, _joint()],
        steps=STEPS.get(steps, "{type: transient, span: {end: 1e15 s, step: 5e14 s}}"),
    )
    for alpha, end in ((A_1, last), (A_2, 398.0)):  # the right bar is cooler than 398 K
        constant = f"thermal_expansion_coefficient: {alpha!r} 1/K"
        assert text.count(constant) == 1
        table = f"{{temperature: [290 K, {end} K], value: [{alpha!r} 1/K, {2 * alpha!r} 1/K]}}"
        text = text.replace(constant, f"thermal_expansion_coefficient: {{table: {table}}}")
    manifest = _run(write_model("leaves", text), shared_dir / "leaves_out")
    if last > T_HOT:
        assert "warnings" not in manifest
        return
    [warning] = manifest["warnings"]
    said = {k: warning[k] for k in ("physics", "coupling", "property", "field", "regions", "kind")}
    assert said == {
        "physics": "heat",
        "coupling": "expansion",
        "property": "thermal_expansion_coefficient",
        "field": "temperature",
        "regions": ["left"],
        "kind": "extrapolated",
    }
    assert warning["range_of_table"] == [290.0, last]
    assert warning["range_of_field"][1] == pytest.approx(T_HOT)


def test_a_joint_that_fades_in_a_coupled_step(write_model: Write, shared_dir: Path) -> None:
    """The supports are checked at every instant on the coupled path too."""
    _mesh(shared_dir / "fades.msh", 0.3)
    fading = 'tangential_stiffness: {expression: "1e11[N/m^3]*max(0, 1 - t/1[s])"}'
    joint = _joint().replace(f"tangential_stiffness: {K_T!r} N/m^3", fading)
    assert fading in joint
    for name, end in (("until", 0.75), ("fades", 1.5)):
        text = _text(
            name,
            "fades.msh",
            ["{type: fixed, boundaries: start}", joint],
            steps=f"{{type: transient, span: {{end: {end} s, step: 0.25 s}}}}",
        )
        report = run(write_model(name, text), shared_dir / name)
        problems = [str(p) for p in report.problems]
        assert report.ok == (end < 1), problems
    [problem] = problems
    assert "at t = 1 s: " in problem and "region right can move without deforming" in problem


@pytest.mark.parametrize("contact", [False, True], ids=["one_temperature", "both_jump"])
@pytest.mark.parametrize("steps", ["same_step", "monolithic", "earlier_step", "transient"])
def test_bars_that_soften_with_the_temperature(
    steps: str, contact: bool, write_model: Write, shared_dir: Path
) -> None:
    """``E`` tabulated in the temperature, linear along each bar: the closed ``int(dx / E)``."""
    _mesh(shared_dir / "soft.msh", 0.1)
    text = _text(
        "soft",
        "soft.msh",
        [_held("x", "start", "end"), _held("y", "low"), _joint(k_t=0.0)],
        thermal=CONTACT if contact else "",
        steps=STEPS.get(steps, "{type: transient, span: {end: 1e15 s, step: 5e14 s}}"),
    )
    t_low, t_high = T_COLD - 10.0, T_HOT + 10.0

    def young(top: float, theta: float) -> float:
        return top * (1 - 0.6 * (theta - t_low) / (t_high - t_low))

    for top in (E_1, E_2):
        table = (
            f"{{table: {{temperature: [{t_low!r} K, {t_high!r} K], "
            f"value: [{top!r} Pa, {young(top, t_high)!r} Pa]}}}}"
        )
        text = text.replace(f"youngs_modulus: {top!r} Pa", f"youngs_modulus: {table}")
    manifest = _run(write_model("soft", text), shared_dir / "soft_out")
    first, second = (T_REF + side for side in _side_temperatures(R_C if contact else 0.0))
    grown = compliance = 0.0
    for top, alpha, length, a, b in (
        (E_1, A_1, L_1, T_HOT, first),
        (E_2, A_2, L_2, second, T_COLD),
    ):
        grown += alpha * ((a + b) / 2 - T_REF) * length
        e_a, e_b = young(top, a), young(top, b)
        compliance += length * math.log(e_a / e_b) / (e_a - e_b)
    stress = -grown / (compliance + 1 / K_N)
    forces = _forces(manifest)
    print("soft bars", steps, contact, forces["end"] / stress - 1)
    assert forces["end"] == pytest.approx(stress, rel=1e-6)
    assert forces["start"] == pytest.approx(-stress, rel=1e-6)
    assert forces[("left", "right")] == pytest.approx(stress, rel=1e-6)


def test_axisymmetric_bars(write_model: Write, shared_dir: Path, probe_rows: Rows) -> None:
    """Cylinders one on the other, held along z: a uniaxial stress whatever nu, free radially."""
    _mesh(shared_dir / "column.msh", 0.3, axis=1)
    theta, r = 100.0, 0.4
    out = shared_dir / "column_out"
    text = _text(
        "column",
        "column.msh",
        [_held("z", "start", "end"), _held("r", "low"), _joint(k_t=0.0)],
        {"before": (r, L_1 - 1e-6), "after": (r, L_1 + 1e-6)},
        space="2d_axisymmetric",
        physics="solid_mechanics",
        hot=T_REF + theta,
        cold=T_REF + theta,
        nu=0.3,
    )
    manifest = _run(write_model("column", text), out)
    stress = _stress(theta, theta)
    forces = _forces(manifest, "z")
    assert forces["end"] == pytest.approx(math.pi * stress, rel=1e-8)
    assert forces[("left", "right")] == pytest.approx(math.pi * stress, rel=1e-8)
    rows = probe_rows(out / "main_solid_probes.csv")
    along, radial = _displacements(rows, 1), _displacements(rows, 0)
    slopes = [stress / E_1 + A_1 * theta, stress / E_2 + A_2 * theta]
    assert along["before"] == pytest.approx(slopes[0] * (L_1 - 1e-6), rel=1e-8)
    assert along["after"] == pytest.approx(-slopes[1] * (L_2 - 1e-6), rel=1e-8)
    assert radial["before"] == pytest.approx(r * (A_1 * theta - 0.3 * stress / E_1), rel=1e-8)
    assert radial["after"] == pytest.approx(r * (A_2 * theta - 0.3 * stress / E_2), rel=1e-8)
    found = _aggregates(manifest, "von_mises_stress")
    assert found[("left", "max")] == pytest.approx(abs(stress), rel=1e-8)
    assert found[("right", "min")] == pytest.approx(abs(stress), rel=1e-8)


def test_a_ring_glued_around_a_cylinder(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The normal of the joint is radial, plane strain, nu = 0 (Lame).

    Inside ``u = A r`` with ``E_1 (A - A_1 theta) = -p``; in the ring ``u = B r + C / r`` with
    ``B - A_2 theta = C / b^2`` (free outside) and ``p = E_2 C (1/a^2 - 1/b^2)``; at the joint
    ``p = k_n (u_a - u_b)``.
    """
    theta, a, b = 100.0, L_1, L_1 + L_2
    softer, k_n = (E_1 / 100, E_2 / 100), K_N / 1000  # as soft as each other
    _mesh(shared_dir / "ring.msh", 0.1)
    out = shared_dir / "ring_out"
    text = _text(
        "ring",
        "ring.msh",
        [_held("z", "low", "high"), _joint(k_n)],
        {"before": (a - 1e-9, 0.4), "after": (a + 1e-9, 0.4), "end": (b, 0.4)},
        space="2d_axisymmetric",
        physics="solid_mechanics",
        hot=T_REF + theta,
        cold=T_REF + theta,
        e1=softer[0],
        e2=softer[1],
    ).replace("{type: temperature, boundaries: start,", "{type: temperature, boundaries: low,")
    manifest = _run(write_model("ring", text), out)
    c = 1 / (softer[1] * (1 / a**2 - 1 / b**2))  # per unit of pressure
    give = a / softer[0] + c * (a / b**2 + 1 / a) + 1 / k_n
    pressure = (A_1 - A_2) * theta * a / give  # negative: the ring grows more and pulls
    moved = _displacements(probe_rows(out / "main_solid_probes.csv"))
    inside = a * (A_1 * theta - pressure / softer[0])
    assert moved["before"] == pytest.approx(inside, rel=1e-5)
    assert moved["before"] - moved["after"] == pytest.approx(pressure / k_n, rel=1e-4)
    assert moved["end"] == pytest.approx(b * A_2 * theta + 2 * c * pressure / b, rel=1e-5)
    through = _forces(manifest, "r")[("left", "right")]
    assert through == pytest.approx(-pressure * 2 * math.pi * a, rel=1e-4)


def test_two_joints(write_model: Write, shared_dir: Path, probe_rows: Rows) -> None:
    """Three bars, two joints of different k and R_c: both fields jump twice."""
    _mesh(shared_dir / "three.msh", 0.1, (L_1, L_2, L_3), whole=True)
    k_2, r_2 = K_N / 4, 2 * R_C
    out = shared_dir / "three_out"
    at = {"before": L_1 - 1e-6, "after": L_1 + 1e-6}
    at |= {"before2": L_1 + L_2 - 1e-6, "after2": L_1 + L_2 + 1e-6}
    second = _joint(k_2).replace("boundaries: joint", "boundaries: seam")
    contact = CONTACT.replace("joint", "seam").replace(str(R_C), str(r_2))
    text = _text(
        "three",
        "three.msh",
        [_held("x", "start", "end"), _held("y", "low", "high"), _joint(), second],
        {p: (x, 0.4) for p, x in at.items()},
        regions="left, right, beyond",
        second="right, beyond",
        thermal=f"{CONTACT}\n      - {contact}",
    )
    for old, new in (
        ("    regions: [left, right]\n", ""),
        ("[left, right]}\n", "[left, right]}\n    seam: {between: [right, beyond]}\n"),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    manifest = _run(write_model("three", text), out)
    flux = (T_HOT - T_COLD) / (L_1 / C_1 + R_C + L_2 / C_2 + r_2 + L_3 / C_2)
    drops = [flux * d for d in (L_1 / C_1, R_C, L_2 / C_2, r_2, L_3 / C_2)]
    theta = [T_HOT - T_REF]
    for drop in drops:
        theta.append(theta[-1] - drop)
    means = [(theta[i] + theta[i + 1]) / 2 for i in (0, 2, 4)]
    grown = [a * m * d for a, m, d in zip((A_1, A_2, A_2), means, (L_1, L_2, L_3), strict=True)]
    stress = -sum(grown) / (L_1 / E_1 + 1 / K_N + L_2 / E_2 + 1 / k_2 + L_3 / E_2)
    forces = _forces(manifest)
    for sides in (("left", "right"), ("right", "beyond")):
        assert forces[sides] == pytest.approx(stress, rel=1e-8), sides
    moved = _displacements(probe_rows(out / "main_solid_probes.csv"))
    slopes = [
        stress / young + alpha * theta[i]
        for young, alpha, i in ((E_1, A_1, 1), (E_2, A_2, 2), (E_2, A_2, 3), (E_2, A_2, 4))
    ]
    ends = [grown[0] + stress * L_1 / E_1, -grown[2] - stress * L_3 / E_2]
    assert moved["before"] == pytest.approx(ends[0] - 1e-6 * slopes[0], rel=1e-7)
    assert moved["after"] == pytest.approx(ends[0] + stress / K_N + 1e-6 * slopes[1], rel=1e-7)
    assert moved["before2"] == pytest.approx(ends[1] - stress / k_2 - 1e-6 * slopes[2], rel=1e-7)
    assert moved["after2"] == pytest.approx(ends[1] + 1e-6 * slopes[3], rel=1e-7)


# ------------------------------------------------------------------- transient steps

RHO_C = 1000.0 * 500.0  # J/(m^3 K)
SPAN = "span: {end: 400 s, step: 100 s}"
MARCHES = {
    "fixed": f"{{type: transient, {SPAN}}}",
    "crank_nicolson": f"{{type: transient, {SPAN}, scheme: crank_nicolson}}",
    "adaptive": f"{{type: transient, {SPAN}, adaptive: {{tolerance: 1e-3}}}}",
}


def _histories(
    out: Path, probe_rows: Rows, step: str = ""
) -> dict[float, tuple[float, dict[str, float]]]:
    """Force that the right bar makes on the left one and displacements, at every instant."""
    rows = probe_rows(out / f"main{step}_solid_probes.csv")
    forces = {
        float(r["time [s]"]): float(r["value"])
        for r in probe_rows(out / f"main{step}_solid_boundaries.csv")
        if (r["quantity"], r["from"]) == ("reaction_force_x", "left")
    }
    found = {}
    for time in sorted({float(r["time [s]"]) for r in rows}):
        found[time] = (
            forces[time],
            _displacements([r for r in rows if float(r["time [s]"]) == time]),
        )
    return found


@pytest.mark.parametrize("contact", [True, False], ids=["both_jump", "only_the_joint"])
@pytest.mark.parametrize("march", MARCHES)
def test_bars_heated_evenly_in_time(
    march: str, contact: bool, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """Insulated and heated by q: ``theta = q t / (rho c)`` at each instant, in any scheme."""
    _mesh(shared_dir / "even.msh", 0.3)
    power = 1.0e5  # W/m^3
    text = _text(
        "even",
        "even.msh",
        [*SLIDING, _joint()],
        NEAR,
        thermal=CONTACT if contact else "",
        steps=MARCHES[march],
        output=", boundary_series: true",
    )
    head, rest = text.split("      - {type: temperature, boundaries: start")
    rest = rest[rest.index("K}\n", rest.index("boundaries: end")) + 3 :]
    text = head + rest
    if not contact:
        text = text.replace("    boundary_conditions:\n\n", "")
    source = f"    sources: [{{type: heat_source, power_density: {power!r} W/m^3, "
    source += "regions: [left, right]}]\n"
    text = text.replace("  solid:\n", f"{source}  solid:\n", 1)
    out = shared_dir / "even_out"
    _run(write_model("even", text), out)
    found = _histories(out, probe_rows)
    assert list(found) == pytest.approx([0.0, 100.0, 200.0, 300.0, 400.0])
    for time, (force, moved) in found.items():
        theta = power * time / RHO_C
        stress = _stress(theta, theta)
        scale = abs(_stress(80.0, 80.0))
        assert force == pytest.approx(stress, abs=1e-8 * scale), time
        jump = stress / K_N + 1e-6 * (stress / E_1 + A_1 * theta + stress / E_2 + A_2 * theta)
        assert moved["after"] - moved["before"] == pytest.approx(jump, abs=1e-8 * scale / K_N)


@pytest.mark.parametrize("march", ["fixed", "adaptive"])
def test_heat_that_reaches_the_joint_in_time(
    march: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """One end is heated at t = 0: the force at each instant is that of the means of that instant.

    Whatever the error in time of the temperature, since the bars take its field exactly.
    """
    _mesh(shared_dir / "reach.msh", 0.1)
    out = shared_dir / "reach_out"
    steps = MARCHES[march].replace("400 s, step: 100 s", "8000 s, step: 2000 s")
    text = _text(
        "reach",
        "reach.msh",
        [*SLIDING, _joint()],
        NEAR,
        thermal=CONTACT,
        steps=steps,
        output=", boundary_series: true",
    )
    manifest = _run(write_model("reach", text), out)
    found = _histories(out, probe_rows)
    means = {
        (float(r["time [s]"]), r["region"]): float(r["value"])
        for r in probe_rows(out / "main_heat_regions.csv")
        if r["quantity"] == "temperature_mean"
    }
    forces = []
    for time, (force, _) in found.items():
        stress = _stress(means[(time, "left")] - T_REF, means[(time, "right")] - T_REF)
        assert force == pytest.approx(stress, rel=1e-8, abs=1e-6), time  # Pa; zero at the start
        forces.append(force)
    assert len(forces) == 5
    assert abs(forces[-1]) > 1.2 * abs(forces[1])  # still changing
    assert manifest["engine"]["coupling"][0]["solves"] >= 5


def test_the_end_of_a_transient_step_is_the_stationary_solution(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """Both in one study: the transient one starts from the other solution, colder."""
    _mesh(shared_dir / "ends.msh", 0.1)
    out = shared_dir / "ends_out"
    still = "{type: stationary}"
    steps = f"{still}, {{type: transient, span: {{end: 1e15 s, step: 2.5e14 s}}}}"
    text = _text(
        "ends",
        "ends.msh",
        [*SLIDING, _joint()],
        NEAR,
        thermal=CONTACT,
        steps=steps,
        output=", boundary_series: true",
    )
    hot = f"temperature: {T_HOT!r} K}}"
    assert text.count(hot) == 1
    ramp = f"{T_COLD!r}[K] + {T_HOT - T_COLD!r}[K]*min(t/5e14[s], 1)"
    ramped = text.replace(hot, f'temperature: {{expression: "{ramp}"}}}}')
    manifest = _run(write_model("ends", ramped), out)
    last = _histories(out, probe_rows, "_step2")[1e15]
    ends = {
        (q["region"], q["step"]): q["value"]
        for q in manifest["region_quantities"]
        if q["name"] == "von_mises_stress_max"
    }
    alone = shared_dir / "alone_out"
    reference = _run(write_model("alone", text.replace(steps, still)), alone)
    moved = _displacements(probe_rows(alone / "main_solid_probes.csv"))
    assert last[0] == pytest.approx(_forces(reference)[("left", "right")], rel=1e-8)
    for probe, value in moved.items():
        assert last[1][probe] == pytest.approx(value, rel=1e-8), probe
    stresses = _aggregates(reference, "von_mises_stress")
    for region in ("left", "right"):
        assert ends[(region, 2)] == pytest.approx(stresses[(region, "max")], rel=1e-8)
        assert ends[(region, 1)] < ends[(region, 2)]


def test_a_free_part_is_an_error(write_model: Write, shared_dir: Path) -> None:
    """Without shear stiffness nothing holds the right bar along y (``supports``)."""
    _mesh(shared_dir / "loose.msh", 0.3)
    conditions = ["{type: fixed, boundaries: start}", _held("x", "end")]
    text = _text("loose", "loose.msh", [*conditions, _joint(k_t=0.0)], thermal=CONTACT)
    report = run(write_model("loose", text), shared_dir / "loose_out")
    assert not report.ok
    [problem] = [str(p) for p in report.problems]
    assert "region right can move without deforming (translation along y)" in problem
    text = _text("held", "loose.msh", [*conditions, _joint()], thermal=CONTACT)
    _run(write_model("held", text), shared_dir / "held_out")


# ---------------------------------------------------------------------------- MMS

MU, NU, ALPHA, COND = (1.0, 3.0), (0.25, 0.35), (0.2, 0.05), (1.0, 4.0)
JUMP_N, JUMP_T, RESISTANCE = 5.0, 2.0, 0.5  # N/m^3, N/m^3, m^2 K/W


def _manufactured() -> tuple[list[dict[str, float]], float]:
    """Coefficients on each side of x = 1 m, and the traction S sin(pi y) at the joint.

    ``u = ((p0 + p1 s + p2 s^2) sin(pi y), (q0 + q1 s) cos(pi y))`` and the heating
    ``theta = (t0 + t1 s) sin(pi y)``, with ``s = x`` on the left and ``x - 1`` on the right.
    With ``beta = (3 lam + 2 mu) alpha``, the traction at the joint is
    ``(S sin, C cos)``, ``S = (lam + 2 mu) P' - pi lam Q - beta Theta`` and
    ``C = mu (Q' + pi P)``. The left side is given; the right one starts at
    ``u_a + (S sin / k_n, C cos / k_t)`` and ``theta_a - R q``, with the slopes that keep the
    traction and the heat flux ``q``.
    """
    lam = [2 * m * n / (1 - 2 * n) for m, n in zip(MU, NU, strict=True)]
    beta = [(3 * a + 2 * m) * e for a, m, e in zip(lam, MU, ALPHA, strict=True)]
    left = {"p0": 0.0, "p1": 0.0, "p2": 1.0, "q0": 0.0, "q1": 1.0, "t0": 1.0, "t1": 1.0}
    s = 2 * (lam[0] + 2 * MU[0]) - math.pi * lam[0] - beta[0] * 2.0
    c = MU[0] * (1 + math.pi)
    flux = -COND[0] * left["t1"]
    p0, q0, t0 = 1 + s / JUMP_N, 1 + c / JUMP_T, 2.0 - RESISTANCE * flux
    right = {
        "p0": p0,
        "p1": (s + math.pi * lam[1] * q0 + beta[1] * t0) / (lam[1] + 2 * MU[1]),
        "p2": 0.0,
        "q0": q0,
        "q1": c / MU[1] - math.pi * p0,
        "t0": t0,
        "t1": -flux / COND[1],
    }
    sides = []
    for side, a, m, b, k in zip((left, right), lam, MU, beta, COND, strict=True):
        sides.append({**side, "lam": a, "mu": m, "beta": b, "k": k})
    return sides, s


def _expressions(index: int) -> dict[str, str]:
    """Displacement, temperature, body force and heat source of a side, for the model file."""
    c = _manufactured()[0][index]
    pi, lam, mu = math.pi, c["lam"], c["mu"]
    s = "(x/1[m])" if index == 0 else "(x/1[m] - 1)"
    p = f"({c['p0']!r} + {c['p1']!r}*{s} + {c['p2']!r}*{s}^2)"
    q = f"({c['q0']!r} + {c['q1']!r}*{s})"
    t = f"({c['t0']!r} + {c['t1']!r}*{s})"
    dp = f"({c['p1']!r} + {2 * c['p2']!r}*{s})"
    stiff = lam + 2 * mu
    sine, cosine = "sin(pi*y/1[m])", "cos(pi*y/1[m])"
    fx = (
        f"({c['beta'] * c['t1']!r} - ({stiff * 2 * c['p2']!r} - {lam * pi * c['q1']!r}"
        f" - {mu * pi!r}*({pi!r}*{p} + {c['q1']!r})))*{sine}*1[N/m^3]"
    )
    fy = (
        f"({c['beta'] * pi!r}*{t} - ({mu * pi!r}*{dp}"
        f" + {pi!r}*({lam!r}*{dp} - {stiff * pi!r}*{q})))*{cosine}*1[N/m^3]"
    )
    return {
        "x": f"{p}*{sine}*1[m]",
        "y": f"{q}*{cosine}*1[m]",
        "t": f"300[K] + {t}*{sine}*1[K]",
        "fx": fx,
        "fy": fy,
        "heat": f"{c['k'] * pi**2!r}*{t}*{sine}*1[W/m^3]",
    }


STORED = 10.0  # rho c of the transient manufactured solution, in J/(m^3 K)

MMS = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [around_left, around_right]
  interfaces:
    joint: {{between: [{between}]}}
  source: {{mesh: {name}.msh}}
materials:
{materials}
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {{type: thermal_contact, boundaries: joint, contact_resistance: {r} m^2*K/W}}
{temperatures}
    sources:
{heats}
{start}  solid:
    type: solid_mechanics
    discretization: {{degree: {degree}}}
    boundary_conditions:
      - {joint}
{displacements}
    sources:
{loads}
couplings:
  expansion:
    type: thermal_expansion
    physics: {{heat: heat, solid: solid}}
    reference_temperature: 300 K
studies:
  main: {{steps: [{step}]}}
"""


def _mms_text(
    name: str,
    degree: int,
    between: str,
    step: str = "{type: stationary}",
    growth: tuple[str, str] | None = None,
) -> str:
    """Model file of the manufactured solution, all of it times ``growth`` ``(g, dg/dt)`` if given.

    ``g`` is zero at the start: without inertia the forces grow as ``g``, and the heat source
    takes the storage ``rho c dg/dt theta`` too.
    """
    lines: dict[str, list[str]] = {
        k: [] for k in ("materials", "temperatures", "heats", "displacements", "loads")
    }
    for index, region in enumerate(("left", "right")):
        e = _expressions(index)
        stored = ""
        if growth is not None:
            g, rate = growth
            heating = e["t"].removeprefix("300[K] + ")
            e = {k: f"({g})*{v}" for k, v in e.items()}
            e["t"] = f"300[K] + ({g})*{heating}"
            e["heat"] += f" + {STORED!r}[J/(m^3*K)]*({rate})*{heating}"
            stored = f", density: {STORED!r} kg/m^3, heat_capacity: 1 J/(kg*K)"
        mu, nu = MU[index], NU[index]
        lines["materials"].append(
            f"  m{index}: {{regions: {region}, properties: {{"
            f"youngs_modulus: {2 * mu * (1 + nu)!r} Pa, poissons_ratio: {nu}, "
            f"thermal_expansion_coefficient: {ALPHA[index]} 1/K, "
            f"thermal_conductivity: {COND[index]} W/(m*K){stored}}}}}"
        )
        lines["temperatures"].append(
            f"      - {{type: temperature, boundaries: around_{region}, "
            f'temperature: {{expression: "{e["t"]}"}}}}'
        )
        lines["heats"].append(
            f"      - {{type: heat_source, regions: {region}, "
            f'power_density: {{expression: "{e["heat"]}"}}}}'
        )
        lines["displacements"].append(
            f"      - {{type: prescribed_displacement, boundaries: around_{region}, "
            f'displacement_x: {{expression: "{e["x"]}"}}, '
            f'displacement_y: {{expression: "{e["y"]}"}}}}'
        )
        lines["loads"].append(
            f"      - {{type: body_force, regions: {region}, "
            f'force_density_x: {{expression: "{e["fx"]}"}}, '
            f'force_density_y: {{expression: "{e["fy"]}"}}}}'
        )
    return MMS.format(
        name=name,
        degree=degree,
        between=between,
        step=step,
        start="" if growth is None else "    initial: {temperature: 300 K}\n",
        r=RESISTANCE,
        joint=_joint(JUMP_N, JUMP_T),
        **{k: "\n".join(v) for k, v in lines.items()},
    )


def _solve(path: Path) -> tuple[dict[str, Any], list[Any]]:
    """Solve a model with the backend; return the fields by physics and the solid's quantities."""
    import yaml

    from omphys.infrastructure.fenicsx.backend import known_fields
    from omphys.infrastructure.fenicsx.coupled import solve_cluster
    from omphys.infrastructure.gmsh.mesher import GmshMesher

    report = validate(path)
    assert report.model is not None, [str(p) for p in report.problems]
    model = report.model
    source = yaml.safe_load(path.read_text(encoding="utf-8"))["geometry"]["source"]
    meshed = GmshMesher().mesh(model, source, path.parent)
    [study] = model.studies
    [step] = study.steps
    out = path.parent / f"{path.stem}_out"
    out.mkdir(exist_ok=True)
    states: dict[str, Any] = {}
    names = ["heat", "solid"]
    result = solve_cluster(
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
    return states, result.members[1].quantities


def _errors(states: dict[str, Any], degree: int, grown: float = 1.0) -> tuple[float, float]:
    """L2 errors of the displacement and of the temperature, the solution times ``grown``."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    mesh = states["solid"].function_space.mesh
    x = ufl.SpatialCoordinate(mesh)
    sine, cosine = ufl.sin(ufl.pi * x[1]), ufl.cos(ufl.pi * x[1])
    u, t = [], []
    for index, c in enumerate(_manufactured()[0]):
        s = x[0] - index
        p = (c["p0"] + c["p1"] * s + c["p2"] * s**2) * sine
        u.append((grown * p, grown * (c["q0"] + c["q1"] * s) * cosine))
        t.append(300 + grown * (c["t0"] + c["t1"] * s) * sine)
    left = ufl.lt(x[0], 1.0)
    exact = ufl.as_vector([ufl.conditional(left, a, b) for a, b in zip(*u, strict=True)])
    dx = ufl.dx(domain=mesh, metadata={"quadrature_degree": 2 * degree + 4})
    found = []
    for error in (states["solid"] - exact, states["heat"] - ufl.conditional(left, *t)):
        local = fem.assemble_scalar(fem.form(ufl.inner(error, error) * dx))
        found.append(math.sqrt(mesh.comm.allreduce(local, op=MPI.SUM)))
    return found[0], found[1]


@pytest.mark.parametrize("between", ["left, right", "right, left"])
@pytest.mark.parametrize("degree", [1, 2])
def test_mms_with_both_jumps_converges(
    degree: int, between: str, write_model: Write, shared_dir: Path
) -> None:
    pull = 2 * _manufactured()[1] / math.pi  # integral of S sin(pi y): the pull on the left
    errors, forces = [], []
    for cells in (4, 8, 16, 32):
        name = f"mms_{cells}"
        _mesh(shared_dir / f"{name}.msh", -1.0 / cells, (1.0, 1.0))
        states, quantities = _solve(write_model(name, _mms_text(name, degree, between)))
        errors.append(_errors(states, degree))
        [force] = [
            v
            for n, _, _, v, _, s in quantities
            if n == "reaction_force_x" and s == ("left", "right")
        ]
        forces.append(abs(force - pull))
    print(f"MMS thermal joint P{degree} {between}: L2 {errors}, force errors {forces} of {pull}")
    for field in zip(*errors, strict=True):
        rates = [math.log2(a / b) for a, b in pairwise(field)]
        print("rates", rates)
        assert rates[-1] == pytest.approx(degree + 1, abs=0.2), (field, rates)
    assert forces[-1] < 2e-3 * abs(pull), (forces, pull)
    # Superconvergent, but the error changes sign: over the three refinements together.
    assert math.log2(forces[0] / forces[-1]) > 3 * 1.5 * degree, forces


@pytest.mark.parametrize("degree", [1, 2])
def test_transient_mms_converges_in_space(
    degree: int, write_model: Write, shared_dir: Path
) -> None:
    """It grows as t, which backward Euler takes exactly: only the error in space is left."""
    errors = []
    step = "{type: transient, span: {end: 2 s, step: 1 s}}"
    for cells in (4, 8, 16):
        name = f"mms_space_{cells}"
        _mesh(shared_dir / f"{name}.msh", -1.0 / cells, (1.0, 1.0))
        text = _mms_text(name, degree, "left, right", step, ("t/1[s]", "1[1/s]"))
        errors.append(_errors(_solve(write_model(name, text))[0], degree, 2.0))
    print(f"transient MMS in space P{degree}: {errors}")
    for field in zip(*errors, strict=True):
        rates = [math.log2(a / b) for a, b in pairwise(field)]
        print("rates", rates)
        assert rates[-1] == pytest.approx(degree + 1, abs=0.2), (field, rates)


@pytest.mark.parametrize(("scheme", "order"), [("backward_euler", 1), ("crank_nicolson", 2)])
def test_transient_mms_converges_in_time(
    scheme: str, order: int, write_model: Write, shared_dir: Path
) -> None:
    """It grows as sin(6 t), fast enough for the error in time to exceed that in space.

    The displacement converges as the temperature that it follows.
    """
    errors = []
    _mesh(shared_dir / "mms_time.msh", -1.0 / 16, (1.0, 1.0))
    for number in (8, 16, 32):
        step = f"{{type: transient, span: {{end: 1 s, step: {1 / number} s}}, scheme: {scheme}}}"
        growth = "sin(6*t/1[s])", "6[1/s]*cos(6*t/1[s])"
        text = _mms_text("mms_time", 2, "left, right", step, growth)
        errors.append(_errors(_solve(write_model("mms_time", text))[0], 2, math.sin(6.0)))
    print(f"transient MMS in time, {scheme}: {errors}")
    for field in zip(*errors, strict=True):
        rates = [math.log2(a / b) for a, b in pairwise(field)]
        print("rates", rates)
        assert rates[-1] == pytest.approx(order, abs=0.25), (field, rates)

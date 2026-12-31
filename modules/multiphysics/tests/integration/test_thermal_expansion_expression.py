"""An expansion coefficient given as an expression, through ``omphys run`` (ADR 0018, ADR 0045).

An expression means what a table means: the secant coefficient from ``reference_temperature``,
so the thermal strain is ``alpha(T) (T - T_ref)`` and not the integral of ``alpha``. With
``alpha = A (1 + b theta)``, ``theta = T - T_ref``, the strain is ``A theta (1 + b theta)``; the
integral would be ``A theta (1 + b theta / 2)``, 14 % less here.

- Free bar, uniform temperature: the strain above, for the linear, mixed and hyperelastic forms.
- Bar between supports, ``nu = 0``, temperature linear in x: ``sigma = -E mean(alpha theta)``.
- The same bar with a curved law, as an expression and as a dense table.
- The coefficient as an expression of the position, and of the field of a third physics.
- Bar heated evenly in time, quasi-static and with inertia (balance of energy).
- MMS, plane strain: rates p + 1.
- The run says when the temperature leaves ``valid_for``; the adaptive mesh takes it.

They hold under ``mpirun -n 2``.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
Rows = Callable[[Path], list[dict[str, str]]]
Block = dict[str, Any]

E, A, B = 200.0e9, 12.0e-6, 2.0e-3  # Pa, 1/K, 1/K
T_REF, DT = 300.0, 200.0  # K
L, H = 1.0, 0.25  # m
LAW = {"expression": f"{A}[1/K]*(1 + {B}[1/K]*(temperature - {T_REF}[K]))"}
TABLE = {
    "table": {
        "temperature": [f"{T_REF} K", f"{T_REF + DT} K"],
        "value": [f"{A} 1/K", f"{A * (1 + B * DT)} 1/K"],
    }
}
SIDES = {"x0": "xmin", "x1": "xmax", "y0": "ymin", "y1": "ymax"}
STATIONARY = {"type": "stationary", "solver": {"relative_tolerance": 1e-12}}
STEPS: dict[str, list[Block]] = {
    "segregated": [STATIONARY],
    "monolithic": [{**STATIONARY, "coupling_strategy": "monolithic"}],
    "earlier_step": [{**STATIONARY, "physics": "heat"}, {**STATIONARY, "physics": "solid"}],
}


def _strain(theta: float) -> float:
    """``alpha(T) (T - T_ref)`` of the law, dimensionless."""
    return A * (1 + B * theta) * theta


def _held(axis: str, *faces: str) -> Block:
    name = f"displacement_{axis}"
    return {"type": "prescribed_displacement", "boundaries": list(faces), name: "0 m"}


def _at(value: Any, *faces: str) -> Block:
    return {"type": "temperature", "boundaries": list(faces), "temperature": value}


ROLLERS = [_held("x", "x0"), _held("y", "y0")]
BETWEEN = [_held("x", "x0", "x1"), _held("y", "y0")]
UNIFORM = {"boundary_conditions": [_at(f"{T_REF + DT} K", *SIDES)]}
ALONG = {"boundary_conditions": [_at(f"{T_REF} K", "x0"), _at(f"{T_REF + DT} K", "x1")]}


def _model(
    alpha: Any,
    heat: Block,
    conditions: list[Block],
    steps: list[Block],
    *,
    nu: float = 0.0,
    physics: str = "solid_mechanics_plane_stress",
    solid: Block | None = None,
    mesh: Block | None = None,
    more: Block | None = None,
    properties: Block | None = None,
) -> str:
    model = {
        "schema_version": 1,
        "name": "expansion",
        "geometry": {
            "space": "2d",
            "regions": ["body"],
            "boundaries": list(SIDES),
            "source": {"primitive": "rectangle", "size": [f"{L} m", f"{H} m"], "sides": SIDES},
        },
        "mesh": mesh or {"max_size": "0.05 m"},
        "materials": {
            "m": {
                "regions": "body",
                "properties": {
                    "youngs_modulus": f"{E} Pa",
                    "poissons_ratio": nu,
                    "thermal_expansion_coefficient": alpha,
                    "thermal_conductivity": "1 W/(m*K)",
                    "density": "1000 kg/m^3",
                    "heat_capacity": "1 J/(kg*K)",
                    **(properties or {}),
                },
            }
        },
        "physics": {
            "heat": {"type": "heat_transfer", "discretization": {"degree": 2}, **heat},
            "solid": {
                "type": physics,
                "discretization": {"degree": 2},
                "boundary_conditions": conditions,
                **(solid or {}),
            },
            **(more or {}),
        },
        "couplings": {
            "expansion": {
                "type": "thermal_expansion",
                "physics": {"heat": "heat", "solid": "solid"},
                "reference_temperature": f"{T_REF} K",
            }
        },
        "studies": {"main": {"steps": steps}},
        "probes": {"end": {"point": [f"{L} m", f"{H} m"]}},
    }
    return json.dumps(model, indent=1)


def _run(name: str, text: str, write_model: Write, shared_dir: Path) -> tuple[Block, Path]:
    report = run(write_model(name, text), shared_dir / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.manifest is not None
    return report.manifest, next(iter(sorted((shared_dir / name).glob("*solid_probes.csv"))))


def _force(manifest: Block) -> float:
    """Force of the support at the end x1 on the bar, along x, in N/m."""
    return next(
        float(q["value"])
        for q in manifest["boundary_quantities"]
        if q["name"] == "reaction_force_x" and q["boundary"] == "x1"
    )


@pytest.mark.parametrize("alpha", [LAW, TABLE], ids=["expression", "table"])
@pytest.mark.parametrize("steps", STEPS)
def test_a_free_bar_takes_the_secant_coefficient(
    steps: str, alpha: Block, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    text = _model(alpha, UNIFORM, ROLLERS, STEPS[steps], nu=0.3)
    _, probes = _run("free", text, write_model, shared_dir)
    [row] = probe_rows(probes)
    moved = float(row["displacement[0] [m]"]), float(row["displacement[1] [m]"])
    print("free bar", steps, moved[0] / (_strain(DT) * L) - 1)
    assert moved == pytest.approx((_strain(DT) * L, _strain(DT) * H), rel=1e-9)


@pytest.mark.parametrize("alpha", [LAW, TABLE], ids=["expression", "table"])
@pytest.mark.parametrize("steps", STEPS)
def test_a_bar_between_supports(
    steps: str, alpha: Block, write_model: Write, shared_dir: Path
) -> None:
    text = _model(alpha, ALONG, BETWEEN, STEPS[steps])
    manifest, _ = _run("held", text, write_model, shared_dir)
    exact = -E * A * (DT / 2 + B * DT**2 / 3) * H
    print("held bar", steps, _force(manifest) / exact - 1)
    assert _force(manifest) == pytest.approx(exact, rel=1e-9)


def test_a_dense_table_is_the_expression(write_model: Write, shared_dir: Path) -> None:
    """``A exp(theta / 150 K)``: the table converges to it as the square of its spacing."""
    curved = {"expression": f"{A}[1/K]*exp((temperature - {T_REF}[K])/150[K])"}
    found = [
        _force(_run("curved", _model(curved, ALONG, BETWEEN, [STATIONARY]), write_model,
                    shared_dir)[0])
    ]  # fmt: skip
    for count in (10, 20):
        at = [DT * i / count for i in range(count + 1)]
        table = {
            "temperature": [f"{T_REF + x!r} K" for x in at],
            "value": [f"{A * math.exp(x / 150)!r} 1/K" for x in at],
        }
        text = _model({"table": table}, ALONG, BETWEEN, [STATIONARY])
        found.append(_force(_run(f"dense{count}", text, write_model, shared_dir)[0]))
    s = DT / 150  # int_0^DT theta exp(theta / 150) dtheta = 150^2 ((s - 1) e^s + 1)
    exact = -E * A * 150**2 * ((s - 1) * math.exp(s) + 1) / DT * H
    off = [f / exact - 1 for f in found]
    print("curved law: expression, tables of 11 and 21 points", off)
    assert abs(off[0]) < 1e-7
    assert abs(off[2]) < 5e-4
    assert off[1] / off[2] == pytest.approx(4, rel=0.05)


def test_a_coefficient_that_varies_in_space(write_model: Write, shared_dir: Path) -> None:
    graded = {"expression": f"{A}[1/K]*(1 + x/1[m])"}
    manifest, _ = _run(
        "graded", _model(graded, UNIFORM, BETWEEN, [STATIONARY]), write_model, shared_dir
    )
    assert _force(manifest) == pytest.approx(-E * A * 1.5 * DT * H, rel=1e-9)


@pytest.mark.parametrize("steps", ["segregated", "monolithic"])
def test_a_coefficient_that_reads_a_third_physics(
    steps: str, write_model: Write, shared_dir: Path
) -> None:
    """The solid waits for the concentration too, which rises along the bar."""
    ends = [
        {"type": "concentration", "boundaries": "x0", "concentration": "0 mol/m^3"},
        {"type": "concentration", "boundaries": "x1", "concentration": "2 mol/m^3"},
    ]
    species = {"type": "species_transport", "boundary_conditions": ends}
    wet = {"expression": f"{A}[1/K]*(1 + concentration/1[mol/m^3])"}
    text = _model(
        wet, UNIFORM, BETWEEN, STEPS[steps],
        more={"moisture": species}, properties={"diffusivity": "1 m^2/s"},
    )  # fmt: skip
    manifest, _ = _run("wet", text, write_model, shared_dir)
    assert _force(manifest) == pytest.approx(-E * A * 2 * DT * H, rel=1e-9)


RATE = 50.0  # K/s
HEATING = {
    "initial": {"temperature": f"{T_REF} K"},
    "sources": [{"type": "heat_source", "power_density": f"{RATE * 1000} W/m^3"}],
}


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_a_bar_heated_in_time(
    strategy: str, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    step = {
        "type": "transient",
        "span": {"end": "4 s", "step": "1 s"},
        "coupling_strategy": strategy,
        "solver": {"relative_tolerance": 1e-12},
    }
    text = _model(LAW, HEATING, ROLLERS, [step])
    _, probes = _run("heated", text, write_model, shared_dir)
    rows = probe_rows(probes)
    assert [float(r["time [s]"]) for r in rows] == pytest.approx([0, 1, 2, 3, 4])
    for row in rows:
        exact = _strain(RATE * float(row["time [s]"])) * L
        assert float(row["displacement[0] [m]"]) == pytest.approx(exact, rel=1e-9, abs=1e-15)


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_the_energy_of_a_bar_with_inertia(
    strategy: str, write_model: Write, shared_dir: Path
) -> None:
    """Kinetic + stored - work keeps its start value (``rho_inf = 1``, ADR 0028)."""
    period = 4 * L * math.sqrt(1000.0 / E)
    heat = {
        "initial": {"temperature": f"{T_REF} K"},
        "sources": [{"type": "heat_source", "power_density": f"{1000 * DT / period} W/m^3"}],
    }
    step = {
        "type": "transient",
        "span": {"end": f"{period} s", "step": f"{period / 50} s"},
        "spectral_radius": 1,
        "coupling_strategy": strategy,
        "solver": {"relative_tolerance": 1e-12},
    }
    held = [_held("x", "x0"), _held("y", "y0", "y1")]
    text = _model(LAW, heat, held, [step], solid={"dynamics": "dynamic"})
    manifest, _ = _run("rings", text, write_model, shared_dir)
    [entry] = manifest["engine"]["dynamics"]
    energies = entry["energies"]
    size = E * _strain(DT) ** 2 * L * H  # J/m
    totals = [e["kinetic_J"] + e["strain_J"] + e["dissipated_J"] - e["work_J"] for e in energies]
    drift = max(abs(t - totals[0]) for t in totals) / size
    print("bar with inertia", strategy, "drift", drift, "work", energies[-1]["work_J"] / size)
    assert drift < 1e-9
    assert energies[-1]["work_J"] > 0.4 * size  # the held y half alone stores 0.5


@pytest.mark.parametrize(
    ("options", "nu", "strain"),
    [
        ({"formulation": "mixed"}, 0.5, 1.5 * _strain(DT)),
        ({"formulation": "mixed"}, 0.3, 1.3 * _strain(DT)),
        ({"material_model": "neo_hookean"}, 0.0, _strain(DT)),
    ],
    ids=["incompressible", "mixed", "hyperelastic"],
)
@pytest.mark.parametrize("steps", ["segregated", "monolithic"])
def test_the_other_forms_of_the_solid(
    steps: str,
    options: Block,
    nu: float,
    strain: float,
    write_model: Write,
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    """Free in the plane, in plane strain: ``(1 + nu) alpha theta``."""
    text = _model(
        LAW, UNIFORM, ROLLERS, STEPS[steps],
        nu=nu, physics="solid_mechanics", solid={"options": options}, mesh={"max_size": "0.125 m"},
    )  # fmt: skip
    _, probes = _run("form", text, write_model, shared_dir)
    [row] = probe_rows(probes)
    moved = float(row["displacement[0] [m]"])
    print("form", options, nu, steps, moved / strain - 1)
    assert moved == pytest.approx(strain * L, rel=1e-8)


@pytest.mark.parametrize("last", [T_REF + DT + 1, 450.0], ids=["inside", "outside"])
def test_the_temperature_leaves_the_range_of_the_expression(
    last: float, write_model: Write, shared_dir: Path
) -> None:
    given = {**LAW, "valid_for": {"temperature": ["290 K", f"{last} K"]}}
    manifest, _ = _run(
        "range", _model(given, ALONG, BETWEEN, [STATIONARY]), write_model, shared_dir
    )
    if last > T_REF + DT:
        assert "warnings" not in manifest
        return
    [warning] = manifest["warnings"]
    assert (warning["property"], warning["coupling"], warning["kind"]) == (
        "thermal_expansion_coefficient",
        "expansion",
        "outside_valid_for",
    )
    assert warning["valid_for"] == [290.0, last]


def test_the_adaptive_mesh(write_model: Write, shared_dir: Path) -> None:
    """The estimator of the solid takes the divergence of the thermal stress."""
    mesh = {"max_size": "0.125 m", "adaptive": {"target_energy_error": 0.05}}
    ends = [{"type": "fixed", "boundaries": ["x0", "x1"]}]
    forces = []
    for name, alpha in (("fine_law", LAW), ("fine_table", TABLE)):
        text = _model(alpha, ALONG, ends, [STATIONARY], nu=0.3, mesh=mesh)
        manifest, _ = _run(name, text, write_model, shared_dir)
        assert len(manifest["engine"]["adaptive"]["rounds"]) > 1
        forces.append(_force(manifest))
    assert forces[0] == pytest.approx(forces[1], rel=1e-9)


# MMS on the unit square, plane strain, lambda = mu = 1 Pa, T_ref = 300 K: theta = P s and
# u = (C s, C s), with s = sin(pi x) sin(pi y) and q = cos(pi x) cos(pi y). The load has
# (3 lambda + 2 mu) grad(a theta (1 + b theta)) = 5 a (1 + 2 b theta) grad(theta).
P, C, A_MMS, B_MMS = 100.0, 0.1, 1.0e-3, 0.02


def _manufactured(degree: int, n: int, strategy: str) -> str:
    s, q = "(sin(pi*x/1[m])*sin(pi*y/1[m]))", "(cos(pi*x/1[m])*cos(pi*y/1[m]))"
    pi2 = math.pi**2
    common = f"{2 * C * pi2!r}*({s} - {q}) + {2 * C * pi2!r}*{s}"
    slope = f"{5 * A_MMS * P * math.pi!r}*(1 + {2 * B_MMS * P!r}*{s})"
    fx = f"({common} + {slope}*cos(pi*x/1[m])*sin(pi*y/1[m]))*1[N/m^3]"
    fy = f"({common} + {slope}*sin(pi*x/1[m])*cos(pi*y/1[m]))*1[N/m^3]"
    heat = {
        "discretization": {"degree": degree},
        "boundary_conditions": [_at("300 K", *SIDES)],
        "sources": [
            {
                "type": "heat_source",
                "power_density": {"expression": f"{2 * pi2 * P!r}*{s}*1[W/m^3]"},
            }
        ],
    }
    force = {
        "type": "body_force",
        "force_density_x": {"expression": fx},
        "force_density_y": {"expression": fy},
    }
    alpha = {"expression": f"{A_MMS}[1/K]*(1 + {B_MMS}[1/K]*(temperature - 300[K]))"}
    model = json.loads(
        _model(
            alpha, heat, [{"type": "fixed", "boundaries": list(SIDES)}], STEPS[strategy],
            nu=0.25, physics="solid_mechanics", mesh={"max_size": f"{1 / n} m"},
            solid={"discretization": {"degree": degree}, "sources": [force]},
        )
    )  # fmt: skip
    model["materials"]["m"]["properties"]["youngs_modulus"] = "2.5 Pa"
    model["geometry"]["source"]["size"] = ["1 m", "1 m"]
    model["probes"] = {
        f"p{i}{j}": {"point": [f"{0.13 + 0.25 * i} m", f"{0.17 + 0.25 * j} m"]}
        for i in range(4)
        for j in range(4)
    }
    return json.dumps(model)


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize(("degree", "divisions"), [(1, (8, 16, 32)), (2, (4, 8, 16))])
def test_manufactured_solution(
    degree: int,
    divisions: tuple[int, ...],
    strategy: str,
    write_model: Write,
    shared_dir: Path,
    probe_rows: Rows,
) -> None:
    import numpy as np

    errors = []
    for n in divisions:
        text = _manufactured(degree, n, strategy)
        _, probes = _run(f"mms{n}", text, write_model, shared_dir)
        worst = 0.0
        for row in probe_rows(probes):
            i, j = int(row["probe"][1]), int(row["probe"][2])
            x, y = 0.13 + 0.25 * i, 0.17 + 0.25 * j
            exact = C * math.sin(math.pi * x) * math.sin(math.pi * y)
            for k in (0, 1):
                worst = max(worst, abs(float(row[f"displacement[{k}] [m]"]) - exact))
        errors.append(worst)
    rate = np.polyfit(np.log(1 / np.array(divisions)), np.log(errors), 1)[0]
    print(f"MMS with alpha(T), {strategy}, P{degree}: rate {rate:.2f}, errors {errors}")
    assert rate == pytest.approx(degree + 1, abs=0.3), (rate, errors)

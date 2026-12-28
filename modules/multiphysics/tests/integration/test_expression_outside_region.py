"""A property given as an expression that has no value outside the region of its material.

Two layers of 1 m in series, the first with a property ``p0 T0 / T`` of the temperature, which
is solved in that layer only: elsewhere it is zero and the expression is ``1/0``. With ``T = T0 (1
+ x)`` the first layer resists as ``int(T / T0) / p0 = 1.5 / p0``; the second, with ``2 p0``, as
``0.5 / p0``. So whatever is carried from ``x = 0`` to ``x = 2 m`` through both has done, at ``x``,
the part ``f(x) = (x + x^2 / 2) / 2`` of its way, then ``3/4 + (x - 1) / 4``: exact with P2.

It is the same problem for the electric current, the electrostatic flux, a dissolved species, heat
(whose property reads the potential of a current in the first layer), a bar that is pulled and a
fluid sheared between two walls. Also an expression of the coordinates alone, ``sqrt(1.5 m - x)``.

They hold under ``mpirun -n 2``.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
Rows = Callable[[Path], list[dict[str, str]]]

QUADRATIC = {"degree": 2}
STATIONARY = [{"type": "stationary"}]
TWO_STEPS = [
    {"type": "stationary", "physics": ["driver"]},
    {"type": "stationary", "physics": ["carrier"]},
]


def _part(x: float) -> float:
    """Part of the way done at ``x`` (m)."""
    return (x + x * x / 2) / 2 if x <= 1 else 0.75 + (x - 1) / 4


def _ends(kind: str, name: str, first: str, last: str, boundary: str) -> list[dict[str, Any]]:
    return [
        {"type": kind, "boundaries": "start", name: first},
        {"type": kind, "boundaries": boundary, name: last},
    ]


HEAT = {
    "type": "heat_transfer",
    "regions": ["one"],
    "boundary_conditions": _ends("temperature", "temperature", "300 K", "600 K", "middle"),
}
CURRENT = {
    "type": "electric_currents",
    "regions": ["one"],
    "boundary_conditions": _ends(
        "electric_potential", "electric_potential", "1 V", "2 V", "middle"
    ),
}


def _model(
    space: str,
    first: dict[str, Any],
    second: dict[str, Any],
    carrier: dict[str, Any],
    driver: dict[str, Any] | None,
    steps: list[dict[str, Any]],
) -> str:
    """Return the two layers, with ``carrier`` in both and ``driver`` in the first."""
    if space == "1d":
        source: dict[str, Any] = {
            "primitive": "interval",
            "layers": {"one": "1 m", "two": "1 m"},
            "sides": {"start": "xmin", "end": "xmax"},
        }
        at: list[str] = []
    else:
        sheet = {"primitive": "rectangle", "size": ["1 m", "0.5 m"]}
        source = {
            "shapes": {"p": sheet, "q": {**sheet, "origin": ["1 m", "0 m"]}},
            "regions": {"one": "p", "two": "q"},
            "boundaries": {
                "start": "p.xmin",
                "end": "q.xmax",
                "sides": ["p.ymin", "p.ymax", "q.ymin", "q.ymax"],
            },
        }
        at = ["0.2 m"]
    model = {
        "schema_version": 1,
        "name": "layers",
        "geometry": {
            "space": space,
            "regions": ["one", "two"],
            "boundaries": ["start", "end"] + (["sides"] if at else []),
            "interfaces": {"middle": {"between": ["one", "two"]}},
            "source": source,
        },
        "mesh": {"max_size": "0.25 m"},
        "materials": {
            "m_one": {"regions": "one", "properties": first},
            "m_two": {"regions": "two", "properties": second},
        },
        "physics": {**({"driver": driver} if driver else {}), "carrier": carrier},
        "studies": {"main": {"steps": steps}},
        "probes": {"line": {"line": {"from": ["0 m", *at], "to": ["2 m", *at], "points": 9}}},
    }
    return json.dumps(model)


def _check(
    write_model: Write, shared_dir: Path, probe_rows: Rows, text: str, column: str, exact: Any
) -> None:
    report = run(write_model("layers", text), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [path] = (shared_dir / "out").glob("main*_carrier_probes.csv")
    rows = probe_rows(path)
    assert len(rows) == 9
    for row in rows:
        found = float(next(v for k, v in row.items() if k.startswith(f"{column} [")))
        assert found == pytest.approx(exact(float(row["x [m]"])), abs=1e-8)


SCALARS = {
    "current": ("electric_currents", "electric_potential", "V", "electrical_conductivity", "S/m"),
    "electrostatics": ("electrostatics", "electric_potential", "V", "relative_permittivity", ""),
    "species": ("species_transport", "concentration", "mol/m^3", "diffusivity", "m^2/s"),
    "heat": ("heat_transfer", "temperature", "K", "thermal_conductivity", "W/(m*K)"),
}


def _scalar(case: str, factor: str, driver: dict[str, Any] | None, steps: Any) -> str:
    kind, field, unit, name, of = SCALARS[case]
    one = f"1[{of}]" if of else "1"
    needs = {"electrical_conductivity": "1 S/m"} if case == "heat" else {}
    needs = {} if driver is None else needs or {"thermal_conductivity": "1 W/(m*K)"}
    carrier = {
        "type": kind,
        "discretization": QUADRATIC,
        "boundary_conditions": _ends(field, field, f"1 {unit}", f"2 {unit}", "end"),
    }
    first = {**needs, name: {"expression": f"{one}*{factor}"}}
    return _model("1d", first, {name: f"2 {of}" if of else 2}, carrier, driver, steps)


@pytest.mark.parametrize(
    ("case", "steps"),
    [*((case, STATIONARY) for case in SCALARS), ("current", TWO_STEPS)],
    ids=[*SCALARS, "current_two_steps"],
)
def test_a_scalar_through_the_two_layers(
    case: str, steps: Any, write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    factor, driver = ("300[K]/temperature", HEAT)
    if case == "heat":
        factor, driver = ("1[V]/electric_potential", CURRENT)
    text = _scalar(case, factor, driver, steps)
    column = SCALARS[case][1]
    _check(write_model, shared_dir, probe_rows, text, column, lambda x: 1 + _part(x))


def test_a_property_that_reads_the_solved_field_too(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """In Newton's residual: the derivative has no value outside either."""
    factor = "300[K]/temperature*1[V]/electric_potential"
    text = _scalar("current", factor, HEAT, STATIONARY)

    def exact(x: float) -> float:
        # ln V rises as J (x + x^2 / 2) and V then as J (x - 1) / 2: exp(1.5 J) + J / 2 = 2
        flow = 0.0
        for _ in range(50):
            top = 2.718281828459045 ** (1.5 * flow)
            flow -= (top + flow / 2 - 2) / (1.5 * top + 0.5)
        up = min(x, 1.0)
        value: float = 2.718281828459045 ** (flow * (up + up * up / 2))
        return value + flow * max(x - 1, 0) / 2

    text = text.replace('"0.25 m"', '"0.02 m"')
    _check(write_model, shared_dir, probe_rows, text, "electric_potential", exact)


def test_an_expression_of_the_coordinates_alone(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """``sqrt(1.5 m - x)`` has no value in the last half metre, where the material is another."""
    factor = "1/(2.5 - sqrt((1.5[m] - x)/1[m])^2)"  # 1 / (1 + x)
    text = _scalar("current", factor, None, STATIONARY)
    _check(write_model, shared_dir, probe_rows, text, "electric_potential", lambda x: 1 + _part(x))


def test_a_bar_that_is_pulled(write_model: Write, shared_dir: Path, probe_rows: Rows) -> None:
    pulled = {"type": "prescribed_displacement", "boundaries": "end", "displacement_x": "1 m"}
    carrier = {
        "type": "solid_mechanics_plane_stress",
        "discretization": QUADRATIC,
        "boundary_conditions": [{"type": "fixed", "boundaries": "start"}, pulled],
    }
    first = {
        "thermal_conductivity": "1 W/(m*K)",
        "youngs_modulus": {"expression": "1[Pa]*300[K]/temperature"},
        "poissons_ratio": 0,
    }
    second = {"youngs_modulus": "2 Pa", "poissons_ratio": 0}
    text = _model("2d", first, second, carrier, HEAT, STATIONARY)
    _check(write_model, shared_dir, probe_rows, text, "displacement[0]", _part)


def test_a_fluid_sheared_between_two_walls(
    write_model: Write, shared_dir: Path, probe_rows: Rows
) -> None:
    """The velocity along y, given on every boundary; the pressure is zero."""
    way = "if(x < 1[m], (x/1[m] + (x/1[m])^2/2)/2, 0.75 + (x/1[m] - 1)/4)"
    carrier = {
        "type": "laminar_flow",
        "options": {"inertia": False},
        "discretization": QUADRATIC,
        "boundary_conditions": [
            {"type": "wall", "boundaries": "start"},
            {"type": "wall", "boundaries": "end", "wall_velocity_y": "1 m/s"},
            {
                "type": "inlet_velocity",
                "boundaries": "sides",
                "velocity_y": {"expression": f"1[m/s]*{way}"},
            },
        ],
    }
    first = {
        "thermal_conductivity": "1 W/(m*K)",
        "dynamic_viscosity": {"expression": "1[Pa*s]*300[K]/temperature"},
    }
    text = _model("2d", first, {"dynamic_viscosity": "2 Pa*s"}, carrier, HEAT, STATIONARY)
    _check(write_model, shared_dir, probe_rows, text, "velocity[1]", _part)

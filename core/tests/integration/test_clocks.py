"""Long tables of the time alone are worked out once per instant (ADR 0015, note of 2026-12-31).

The forms are the same whether a table is compiled or its value is a constant, so each run is made
in both ways and gives the same numbers: a flux, an exterior temperature, a coefficient and a
prescribed value, with one time level and with two, linear and nonlinear, adaptive, in a coupled
group and in the rate of a state variable. Only what depends on one clock alone leaves the form.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("dolfinx")

from omphys.infrastructure.fenicsx import clocks
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

POINTS = 60


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _tree(x: Any, count: int = POINTS) -> Any:
    """Return a table of ``count`` conditions on ``x``, a tree as in ``interpolate_table``."""
    import ufl

    def between(first: int, last: int) -> Any:
        if first == last:
            return math.sin(first) + 0.3 * (x - first)
        middle = (first + last) // 2
        return ufl.conditional(
            ufl.lt(x, middle + 1), between(first, middle), between(middle + 1, last)
        )

    return between(0, count)


def _conditions(form: Any) -> int:
    from ufl.classes import Conditional
    from ufl.corealg.traversal import unique_post_traversal

    return sum(
        isinstance(e, Conditional)
        for integral in form.integrals()
        for e in unique_post_traversal(integral.integrand())
    )


@pytest.fixture
def mesh() -> Any:
    from dolfinx.mesh import create_unit_square
    from mpi4py import MPI

    return create_unit_square(MPI.COMM_WORLD, 3, 3)


def test_a_form_reads_the_table_at_the_time_of_its_clock(mesh: Any) -> None:
    import ufl
    from dolfinx import fem

    now, old = clocks.clock(mesh, 3.0), clocks.clock(mesh)
    table, before = _tree(now), ufl.replace(_tree(now), {now: old})
    x = ufl.SpatialCoordinate(mesh)[0]
    form = (table + 2 * before) * x * ufl.dx + table * ufl.ds
    settled = clocks.settled(form)
    assert _conditions(form) > POINTS
    assert _conditions(settled) == 0
    compiled, plain = fem.form(settled), fem.form(form)
    seen = set()
    for t in (0.0, 0.5, 7.0, 7.25, 33.0, 60.5, 1e3):
        now.value, old.value = t, t / 2
        value = fem.assemble_scalar(compiled)
        assert value == pytest.approx(fem.assemble_scalar(plain), rel=1e-13)
        seen.add(round(value, 9))
    assert len(seen) == 7


def test_what_reads_more_than_one_clock_stays(mesh: Any) -> None:
    import ufl
    from dolfinx import fem

    now, old = clocks.clock(mesh, 3.0), clocks.clock(mesh, 1.0)
    x = ufl.SpatialCoordinate(mesh)[0]
    plain = fem.Constant(mesh, 3.0)
    for left in (_tree(plain), _tree(now + old), _tree(now * x), _tree(now + plain)):
        form = left * ufl.dx
        assert clocks.settled(form) is form
    short = _tree(now, 5) * ufl.dx
    assert clocks.settled(short) is short
    mixed = clocks.settled(ufl.conditional(ufl.lt(x, 0.5), _tree(now), _tree(x)) * ufl.dx)
    assert _conditions(mixed) == POINTS + 1


def test_a_table_read_twice_is_one_constant(mesh: Any) -> None:
    import ufl

    now = clocks.clock(mesh)
    first = clocks.settled([[_tree(now) * ufl.dx, None], [_tree(now) * ufl.ds, 1.0]])
    assert len(now.followers) == 1
    assert first[0][1] is None and first[1][1] == 1.0
    assert first[0][0].constants() == first[1][0].constants()


def _table(unit: str, scale: float, shift: float = 0.0) -> dict[str, Any]:
    times = [10.0 * i / (POINTS - 1) for i in range(POINTS)]
    values = [shift + scale * math.sin(1.3 * t) for t in times]
    return {
        "table": {
            "time": [f"{t!r} s" for t in times],
            "value": [f"{v!r} {unit}" for v in values],
        }
    }


FLUX = {"type": "heat_flux", "boundaries": "q", "heat_flux": _table("W/m^2", 1e4)}
AIR = {
    "type": "convection",
    "boundaries": "f",
    "heat_transfer_coefficient": _table("W/(m^2*K)", 10.0, 50.0),
    "external_temperature": _table("K", 10.0, 300.0),
}
GLOWING = {
    "type": "radiation",
    "boundaries": "f",
    "emissivity": 0.9,
    "ambient_temperature": _table("K", 10.0, 300.0),
}
HELD = {"type": "temperature", "boundaries": "f", "temperature": _table("K", 10.0, 300.0)}
CURRENT = {
    "type": "electric_currents",
    "boundary_conditions": [
        {"type": "electric_potential", "boundaries": "q", "electric_potential": _table("V", 5.0)},
        {"type": "ground", "boundaries": "f"},
    ],
}
JOULE = {
    "physics": {"v": CURRENT},
    "couplings": {"j": {"type": "joule_heating", "physics": {"electric": "v", "heat": "u"}}},
}


def _pulses(first: int, last: int) -> str:
    """Return an expression that changes at each quarter of a second, as a tree of ``if``."""
    if first == last:
        return f"{first % 3}*1[1/s] + t/20[s^2]"
    middle = (first + last) // 2
    before, after = _pulses(first, middle), _pulses(middle + 1, last)
    return f"if(t < {(middle + 1) / 4}[s], {before}, {after})"


DOSE = {"state_variables": {"a": {"physics": "u", "rate": _pulses(0, 39), "initial": 0}}}
CASES: dict[str, tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]] = {
    "flux": ([FLUX], {}, {}),
    "two_levels": ([FLUX, AIR], {"scheme": "crank_nicolson"}, {}),
    "nonlinear": ([FLUX, GLOWING], {"scheme": "crank_nicolson"}, {}),
    "held": ([HELD], {"scheme": "crank_nicolson"}, {}),
    "adaptive": ([AIR], {"adaptive": {"tolerance": 1e-3}}, {}),
    "one_system": ([FLUX, AIR], {"scheme": "crank_nicolson"}, {**JOULE, "strategy": "monolithic"}),
    "in_turn": ([HELD], {}, {**JOULE, "strategy": "segregated"}),
    "state": ([FLUX], {"scheme": "crank_nicolson"}, DOSE),
}


def _model(case: str) -> dict[str, Any]:
    conditions, step, more = CASES[case]
    more = dict(more)
    study: dict[str, Any] = {
        "steps": [{"type": "transient", "span": {"end": "10 s", "step": "1 s"}, **step}]
    }
    if "strategy" in more:
        study["coupling_strategy"] = more.pop("strategy")
    heat = {
        "type": "heat_transfer",
        "boundary_conditions": conditions,
        "initial": {"temperature": "300 K"},
    }
    properties = {
        "thermal_conductivity": "2 W/(m*K)",
        "density": "1000 kg/m^3",
        "heat_capacity": "100 J/(kg*K)",
        "electrical_conductivity": "1 S/m",
    }
    return {
        "schema_version": 1,
        "name": "plate",
        "geometry": {
            "space": "2d",
            "regions": ["a"],
            "boundaries": ["q", "f"],
            "source": {
                "primitive": "rectangle",
                "size": ["10 mm", "10 mm"],
                "sides": {"q": "xmin", "f": "xmax"},
            },
        },
        "mesh": {"max_size": "3 mm"},
        "materials": {"m": {"regions": "a", "properties": properties}},
        "probes": {"p": {"point": ["3 mm", "4 mm"]}},
        "studies": {"s": study},
        "output": {
            "formats": [],
            "boundary_series": True,
            **(
                {
                    "region_integrals": {
                        "a": {"expression": "a", "operation": "mean", "physics": "u"}
                    }
                }
                if case == "state"
                else {}
            ),
        },
        **more,
        "physics": {"u": heat, **more.get("physics", {})},
    }


def _numbers(folder: Path, case: str, name: str) -> list[float]:
    from mpi4py import MPI

    path = folder / f"{name}.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(json.dumps(_model(case)), encoding="utf-8")
    MPI.COMM_WORLD.Barrier()
    report = run(path, folder / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    numbers = [value for f in report.result.fields for value in (f.minimum, f.maximum)]
    for written in sorted((folder / name).glob("*.csv")):
        with written.open(encoding="utf-8", newline="") as file:
            for cell in (cell for row in csv.reader(file) for cell in row):
                try:
                    numbers.append(float(cell))
                except ValueError:
                    continue
    return numbers


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_run_gives_the_same_numbers(
    folder: Path, case: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    made: list[Any] = []
    follow = clocks._follower

    def follower(*given: Any) -> Any:
        made.append(given)
        return follow(*given)

    monkeypatch.setattr(clocks, "_follower", follower)
    ours = _numbers(folder, case, "constants")
    assert made
    made.clear()
    monkeypatch.setattr(clocks, "MANY", 10**9)
    compiled = _numbers(folder, case, "compiled")
    assert not made
    assert len(ours) == len(compiled) > 20
    largest = max(map(abs, compiled))
    assert ours == pytest.approx(compiled, rel=1e-9, abs=1e-11 * largest)

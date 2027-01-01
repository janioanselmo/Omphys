"""``linear_solver: iterative`` with the coupling ``reactions``: the fields of the direct solver.

Three reactions among E, P and Q (``data/liquid_reactions.yml``) with their heat, in a strip that E
enters by one side. Each rate is read by the equations of every species that takes part and by the
heat, and what one of them makes another loses: solved together (``monolithic``) the matrix is far
from symmetric, with rows of a diffusivity of 1e-8 m^2/s among others of a conductivity of
0.01 W/(m*K), and GMRES takes it. One at a time (``segregated``) each physics has a symmetric
matrix and keeps conjugate gradients. Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys_chemistry.domain import Variables, read_reactions

pytestmark = pytest.mark.integration

FILE = Path(__file__).parents[1] / "data" / "liquid_reactions.yml"
LIQUID = read_reactions(yaml.safe_load(FILE.read_text(encoding="utf-8"))).mechanism
FIELDS = Variables((("E", "c_e"), ("P", "c_p"), ("Q", "c_q")))
ENTERS = {"c_e": "40 mol/m^3", "c_p": "5 mol/m^3", "c_q": "0 mol/m^3"}
IN_TIME = {"type": "transient", "span": {"end": "20 s", "step": "5 s"}}


def _model(name: str, coupled: Any, step: dict[str, Any], solver: str) -> dict[str, Any]:
    physics = coupled.physics
    for label, block in physics.items():
        block["discretization"] = {"degree": 1}
        field = block.get("field", "temperature")
        value = ENTERS.get(label, "345 K")
        kind = "temperature" if label == "heat" else "concentration"
        block["boundary_conditions"] = [{"type": kind, "boundaries": "entry", kind: value}]
        block["initial"] = {field: value}
    return {
        "schema_version": 1,
        "name": name,
        "geometry": {
            "space": "2d",
            "regions": ["strip"],
            "boundaries": ["entry"],
            "source": {
                "primitive": "rectangle",
                "size": ["1 mm", "0.5 mm"],
                "sides": {"entry": "xmin"},
            },
        },
        "mesh": {"max_size": "0.04 mm"},
        "materials": {
            "medium": {
                "regions": "strip",
                "properties": {
                    "diffusivity": "1e-8 m^2/s",
                    "thermal_conductivity": "0.01 W/(m*K)",
                    "density": "1000 kg/m^3",
                    "heat_capacity": "20 J/(kg*K)",
                },
            }
        },
        "physics": physics,
        "couplings": coupled.couplings,
        "studies": {"main": {"steps": [{**step, "solver": {"linear_solver": solver}}]}},
        "probes": {
            "p": {"line": {"from": ["0.05 mm", "0.1 mm"], "to": ["1 mm", "0.4 mm"], "points": 9}}
        },
        "output": {"formats": []},
    }


@pytest.fixture
def systems(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[float]]:
    """What the iterative solver did: the iterations of each system that conjugate gradients
    solved, and how far from symmetric each matrix was that GMRES started on."""
    from omphys.infrastructure.fenicsx import krylov, nonlinear

    seen: dict[str, list[float]] = {"cg": [], "gmres": []}
    prepare = nonlinear.prepare_linear_solver
    after = krylov.KrylovChoice.after

    def watched(self: Any, solver: Any, b: Any, x: Any) -> None:
        after(self, solver, b, x)
        if solver.getType() == "cg":
            seen["cg"].append(solver.getIterationNumber())

    def measured(solver: Any, iteration: int, _: float) -> None:
        if iteration == 1:
            seen["gmres"].append(krylov.asymmetry(solver.getOperators()[0]))

    def prepared(solver: Any, *rest: Any) -> None:
        prepare(solver, *rest)
        if solver.getType() == "gmres":
            solver.setMonitor(measured)

    monkeypatch.setattr(krylov.KrylovChoice, "after", watched)
    monkeypatch.setattr(nonlinear, "prepare_linear_solver", prepared)
    return seen


@pytest.mark.parametrize("strategy", ["monolithic", "segregated"])
@pytest.mark.parametrize("step", [{"type": "stationary"}, IN_TIME], ids=lambda s: s["type"])
def test_the_fields_are_those_of_the_direct_solver(
    strategy: str,
    step: dict[str, Any],
    solve: Callable[..., Any],
    coupling_of: Callable[..., Any],
    systems: dict[str, list[float]],
) -> None:
    probes, flows, entries = {}, {}, {}
    for solver in ("direct", "iterative"):
        coupled = coupling_of(LIQUID, FIELDS, heat=True)
        name = f"{step['type']}_{strategy}_{solver}"
        found = solve(
            _model(name, coupled, {**step, "coupling_strategy": strategy}, solver), coupled.file
        )
        [entries[solver]] = found.result.info["coupling"]
        probes[solver] = found.probes
        flows[solver] = [q.value for q in found.result.boundary_quantities]

    if strategy == "monolithic":
        assert entries["direct"]["linear_solver"]["type"] == "direct"
        linear = entries["iterative"]["linear_solver"]
        assert (linear["type"], linear["krylov"]) == ("iterative", "gmres")
        assert linear["linear_iterations"] > 5 * linear["newton_iterations"]
        assert systems["cg"] == []
        assert min(systems["gmres"]) > 0.01  # 0.10 to 0.13; that of a symmetric one is below 1e-10
    else:
        assert systems["gmres"] == []
        assert min(systems["cg"]) > 1
    # Newton's method and the loop check the residual of every physics, whatever the linear
    # solver: 3e-11 of the largest value was measured, and 1e-11 of each flow.
    for field, direct in probes["direct"].items():
        size = max(map(abs, direct))
        assert probes["iterative"][field] == pytest.approx(direct, abs=1e-8 * size), field
    assert flows["iterative"] == pytest.approx(flows["direct"], rel=1e-8, abs=0.0)
    assert probes["direct"]["c_p"][-1] > 10.0  # mol/m^3, twice what enters: the reactions go on

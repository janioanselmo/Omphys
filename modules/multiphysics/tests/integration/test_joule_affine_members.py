"""An affine member keeps its matrix and load while nothing in them changes (ADR 0018).

A 1D bar heated by its own current, fixed steps of 0.1 s (not a binary fraction:
the differences of the instants are rounded). Each case runs twice, as the
solver is and with ``keep_affine`` switched off (the residual and the Jacobian
assembled whenever Newton's method asks), and the probes must agree at every instant.

The counts say what was detected:

- constant coefficients, a heat source and a temperature that change in time
  (in the load, not in the matrix): one matrix with backward Euler, two with
  Crank-Nicolson (the half-steps of its start, then the steps), one for the
  potential, and one residual assembly per step;
- the near misses, each of which would give a wrong field: k(T), sigma(T) in the
  Joule source and radiation are not affine and the heat equation keeps nothing;
  sigma(T) changes the potential's matrix at every instant; a k(t) and a heat
  transfer coefficient h(t) change the heat matrix at every step;
- adaptive steps assemble again whenever the step changes.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

STEPS = 10

BAR = """\
schema_version: 1
name: bar
geometry:
  space: 1d
  regions: [bar]
  boundaries: [low, high]
  source: {{primitive: interval, size: [10 cm], sides: {{low: xmin, high: xmax}}}}
mesh: {{max_size: 5 mm}}
materials:
  m:
    regions: bar
    properties:
      thermal_conductivity: {k}
      density: 1 kg/m^3
      heat_capacity: 100 J/(kg*K)
      electrical_conductivity: {sigma}
physics:
  electric:
    type: electric_currents
    boundary_conditions:
      - {{type: electric_potential, boundaries: high, electric_potential: 2 V}}
      - {{type: ground, boundaries: low}}
  heat:
    type: heat_transfer
    initial: {{temperature: 300 K}}
    sources:
      - {{type: heat_source, power_density: {source}}}
    boundary_conditions:
      - {{type: temperature, boundaries: low, temperature: {low}}}
      - {end}
couplings:
  joule: {{type: joule_heating, physics: {{electric: electric, heat: heat}}}}
studies:
  main:
    steps:
      - type: transient
        scheme: {scheme}
        span: {{end: 1 s, step: 0.1 s}}
        coupling: {{tolerance: 1e-10, max_iterations: 60}}
        solver: {{relative_tolerance: 1e-10}}
{adaptive}
probes:
  middle: {{point: [5 cm]}}
  end: {{point: [10 cm]}}
"""

CONVECTION = (
    "{type: convection, boundaries: high, heat_transfer_coefficient: 50 W/(m^2*K), "
    "external_temperature: 290 K}"
)
BASE = {
    "k": "1 W/(m*K)",
    "sigma": "2 S/m",
    "source": "0 W/m^3",
    "low": "300 K",
    "end": CONVECTION,
    "scheme": "backward_euler",
    "adaptive": "",
}


def _run(
    name: str,
    changes: dict[str, str],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> tuple[list[float], dict[str, Any], Any]:
    """Temperatures at the probes, the counts of the affine members and the coupling entry."""
    out = shared_dir / name
    report = run(write_model(name, BAR.format(**{**BASE, **changes})), out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    values = [float(r["temperature [K]"]) for r in probe_rows(out / "main_heat_probes.csv")]
    [entry] = report.result.info["coupling"]
    return values, entry.get("affine", {}), entry


CASES = [
    pytest.param({}, {"heat": 1, "electric": 1}, id="constant"),
    pytest.param({"scheme": "crank_nicolson"}, {"heat": 2, "electric": 1}, id="crank-nicolson"),
    pytest.param(
        {"source": '{expression: "1e4[W/m^3]*t/1[s]"}'}, {"heat": 1, "electric": 1}, id="source-t"
    ),
    pytest.param(
        {"low": '{expression: "300[K] + 20[K]*t/1[s]"}'}, {"heat": 1, "electric": 1}, id="wall-t"
    ),
    pytest.param(
        {"k": "{table: {temperature: [300 K, 400 K], value: [1 W/(m*K), 5 W/(m*K)]}}"},
        {"heat": None, "electric": 1},
        id="k-of-T",
    ),
    pytest.param(
        {"sigma": "{table: {temperature: [300 K, 400 K], value: [2 S/m, 4 S/m]}}"},
        {"heat": None, "electric": STEPS},
        id="sigma-of-T",
    ),
    pytest.param(
        {
            "end": "{type: radiation, boundaries: high, emissivity: 0.9, "
            "ambient_temperature: 900 K}"
        },
        {"heat": None, "electric": 1},
        id="radiation",
    ),
    pytest.param(
        {"k": '{expression: "1[W/(m*K)]*(1 + 4*t/1[s])"}'},
        {"heat": STEPS, "electric": 1},
        id="k-of-t",
    ),
    pytest.param(
        {"end": CONVECTION.replace("50 W/(m^2*K)", '{expression: "50[W/(m^2*K)]*(1 + t/1[s])"}')},
        {"heat": STEPS, "electric": 1},
        id="h-of-t",
    ),
]


@pytest.mark.parametrize(("changes", "matrices"), CASES)
def test_same_fields_and_as_many_matrices_as_needed(
    changes: dict[str, str],
    matrices: dict[str, int | None],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    files = (write_model, shared_dir, probe_rows)
    kept, reuse, entry = _run("kept", changes, *files)
    monkeypatch.setattr("omphys.infrastructure.fenicsx.coupled.keep_affine", lambda *_: None)
    fresh, none, plain = _run("fresh", changes, *files)
    print(f"matrices {reuse}")
    assert none == {}
    assert len(kept) == 2 * (STEPS + 1)
    assert max(kept) - min(kept) > 1.0  # something happens
    assert kept == pytest.approx(fresh, rel=1e-11)
    assert entry["iterations"] == plain["iterations"]
    for label, expected in matrices.items():
        if expected is None:
            assert label not in reuse
        elif expected == 1 or changes.get("scheme") == "crank_nicolson":
            assert reuse[label]["jacobian_assemblies"] == expected
            assert reuse[label]["jacobian_evaluations"] >= STEPS
            # One load per step (half-steps included), and the first solve of each matrix
            # assembles its residuals in full (start, zero and first iterate).
            loads = STEPS + 3 + 3 * expected
            assert reuse[label]["residual_assemblies"] <= loads
        else:
            assert reuse[label]["jacobian_assemblies"] >= expected


def test_adaptive_steps_assemble_when_the_step_changes(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every attempt takes a step h and two of h/2: at most two matrices per attempt."""
    files = (write_model, shared_dir, probe_rows)
    changes = {"adaptive": "        adaptive: {tolerance: 1e-3}"}
    kept, reuse, entry = _run("kept", changes, *files)
    monkeypatch.setattr("omphys.infrastructure.fenicsx.coupled.keep_affine", lambda *_: None)
    fresh, _, plain = _run("fresh", changes, *files)
    counts = entry["adaptive"]
    attempts = counts["accepted"] + counts["rejected"]
    print(f"matrices {reuse}, attempts {attempts}")
    assert counts["steps_s"] == pytest.approx(plain["adaptive"]["steps_s"], rel=1e-9)
    assert kept == pytest.approx(fresh, rel=1e-11)
    assert attempts < reuse["heat"]["jacobian_assemblies"] <= 2 * attempts
    assert reuse["heat"]["jacobian_evaluations"] >= 3 * attempts

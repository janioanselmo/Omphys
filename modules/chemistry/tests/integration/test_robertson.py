"""Robertson's stiff kinetics against its published reference (ADR 0064, verification 5).

``A => B`` (k = 0.04), ``2 B => B + C`` (3e7) and ``B + C => A + C`` (1e4), from A = 1 to
t = 1e11 s. The reference is that of the Test Set for IVP Solvers, problem ROBER: table
II.10.3 of <https://archimede.uniba.it/~testset/report/rober.pdf> and the subroutine ``solut``
of <https://archimede.uniba.it/~testset/src/problems/rober.f> (RADAU, relative and absolute
tolerances of 1.1e-18; both read on 2026-12-25, with the same digits).

The box is uniform, so the elements add no error. The adaptive backward Euler scheme controls
the error per step: the error at the end falls as the square root of the tolerance (ADR 0023).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

import pytest

from omphys_chemistry.domain import Arrhenius, Mechanism, Reaction, Species, Variables

pytestmark = pytest.mark.integration

REFERENCE = {
    "c_a": 0.2083340149701255e-07,
    "c_b": 0.8333360770334713e-13,
    "c_c": 0.9999999791665050,
}
END = 1e11  # s

ROBERTSON = Mechanism(
    tuple(Species(name, (("X", 1.0),)) for name in "ABC"),
    (
        Reaction("A => B", (("A", 1.0),), (("B", 1.0),), Arrhenius(0.04, 0.0, 0.0)),
        Reaction(
            "2 B => B + C", (("B", 2.0),), (("B", 1.0), ("C", 1.0)), Arrhenius(3e7, 0.0, 0.0)
        ),
        Reaction(
            "B + C => A + C",
            (("B", 1.0), ("C", 1.0)),
            (("A", 1.0), ("C", 1.0)),
            Arrhenius(1e4, 0.0, 0.0),
        ),
    ),
)


def _model(tolerance: float, physics: dict[str, Any]) -> dict[str, Any]:
    for label, block in physics.items():
        block["initial"] = {label: f"{1.0 if label == 'c_a' else 0.0} mol/m^3"}
    return {
        "schema_version": 1,
        "name": f"robertson_{tolerance:g}",
        "geometry": {
            "space": "1d",
            "regions": ["box"],
            "boundaries": ["ends"],
            "source": {
                "primitive": "interval",
                "size": ["1 m"],
                "sides": {"ends": ["xmin", "xmax"]},
            },
        },
        "mesh": {"max_size": "0.5 m"},
        "materials": {"medium": {"regions": "box", "properties": {"diffusivity": "1 m^2/s"}}},
        "physics": physics,
        "studies": {
            "main": {
                "coupling_strategy": "monolithic",
                "steps": [
                    {
                        "type": "transient",
                        "scheme": "backward_euler",
                        "span": {"end": f"{END} s", "step": f"{END} s"},
                        "adaptive": {
                            "tolerance": tolerance,
                            # C starts from zero as t^3: no step is small relative to it.
                            "absolute_tolerance": "1e-14 mol/m^3",
                            "initial_step": "1e-7 s",
                            "min_step": "1e-10 s",
                        },
                        "solver": {"relative_tolerance": 1e-10},
                    }
                ],
            }
        },
        "probes": {"p0": {"point": ["0.5 m"]}},
        "output": {"formats": []},
    }


def test_robertson_reaches_the_published_reference(
    solve: Callable[[dict[str, Any]], Any], physics_of: Callable[..., dict[str, Any]]
) -> None:
    from mpi4py import MPI

    variables = Variables((("A", "c_a"), ("B", "c_b"), ("C", "c_c")))
    # Each process adds nothing to a box of two cells but time: the tightest run is serial only.
    tolerances = (1e-2, 1e-3, 1e-4) if MPI.COMM_WORLD.size == 1 else (1e-2, 1e-3)
    errors, steps = [], []
    for tolerance in tolerances:
        found = solve(_model(tolerance, physics_of(ROBERTSON, variables)))
        last = {f: values[0] for f, values in found.probes.items()}
        errors.append({f: abs(last[f] - e) / e for f, e in REFERENCE.items()})
        steps.append(found.result.info["time_steps"])
        print(f"Robertson {tolerance:g}: {steps[-1]} steps, {last}, errors {errors[-1]}")
        assert sum(last.values()) == pytest.approx(1.0, abs=1e-9)
    ratio = math.log(tolerances[0] / tolerances[-1])
    rate = math.log(errors[0]["c_a"] / errors[-1]["c_a"]) / ratio
    print(f"Robertson: error of A as the tolerance to the power {rate:.2f}")
    assert rate == pytest.approx(0.5, abs=0.1)
    for tolerance, error in zip(tolerances, errors, strict=True):
        assert error["c_a"] < 0.7 * math.sqrt(tolerance)
        assert error["c_b"] < 0.7 * math.sqrt(tolerance)
        assert error["c_c"] < 1e-8

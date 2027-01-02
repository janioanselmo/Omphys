"""Random models give the solution they were made for (test B6 of the validation before 2.0.0).

The same models every time. ``scripts/random_solutions.py`` alone takes new seeds, for as long as
it is asked.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


made = _load("random_solutions")
Poly = made.Poly

QUICK = (
    ("scalar", 15),  # a species in one dimension, in time
    ("scalar", 30),  # a species in three, iterative
    ("group", 16),  # segregated, Crank-Nicolson
    ("joule", 35),  # monolithic and iterative, two layers
    ("solid", 23),  # axisymmetric, three layers, iterative
    ("flight", 34),  # inertia
    ("thermal_stress", 24),
    ("flow", 4),  # axisymmetric, in time
    ("finite", 24),  # hyperelastic, axisymmetric
)
"""Models that take a few seconds each, chosen to cover the spaces, the solvers and the steps."""


def test_polynomials_derive_and_integrate() -> None:
    x, y, t = Poly.variable(0), Poly.variable(1), Poly.variable(3)
    of = (x * 2 - 1) ** 2 * y + t * 3
    assert of((2.0, 5.0), 0.5) == pytest.approx(9 * 5 + 1.5)
    assert of.diff(0)((2.0, 5.0)) == pytest.approx(4 * 3 * 5)
    assert of.diff(3).constant == 3.0
    assert of.integral(0).diff(0)((0.3, 0.7), 0.1) == pytest.approx(of((0.3, 0.7), 0.1))
    assert of.over(0)((2.0, 5.0)) == pytest.approx(45 / 2)
    assert of.at({0: y + 1})((9.0, 1.0)) == pytest.approx(of((2.0, 1.0)))


def test_a_case_is_the_same_every_time_and_a_choice_left_out_moves_no_other() -> None:
    case = made.Case("group", 3)
    assert case.text() == made.Case("group", 3).text()
    taken = case.model().draw.taken
    name = next(n for n in taken if n.startswith("unit"))
    left = made.Case("group", 3, (name,)).model().draw.taken
    assert left == {k: v for k, v in taken.items() if k != name}


@pytest.mark.parametrize("family", list(made.FAMILIES))
def test_the_models_are_valid(family: str, tmp_path: Path) -> None:
    from omphys.interfaces.api import validate

    for seed in range(4):
        file = tmp_path / f"{seed}.yaml"
        file.write_text(made.Case(family, seed).text(), encoding="utf-8")
        report = validate(file)
        assert report.ok, f"{family} {seed}: {report.problems[0]}"


@pytest.mark.integration
def test_random_models_give_their_solutions() -> None:
    pytest.importorskip("dolfinx")
    from mpi4py import MPI

    if MPI.COMM_WORLD.size > 1:
        pytest.skip("the cases run in a process of their own, without MPI")
    outcome = made.run([made.Case(*case) for case in QUICK], reduce=False)
    assert not outcome.findings, "\n\n".join(outcome.findings)
    assert outcome.count == len(QUICK)
    assert not outcome.stopped, outcome.stopped

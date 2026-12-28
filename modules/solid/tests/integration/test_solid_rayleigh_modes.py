"""Natural modes of a solid with Rayleigh damping, ``damped: true`` (ADR 0051).

``C = a_M M + b_K K`` keeps the undamped modes, and each ``omega^2`` gives ``lambda`` in closed
form. It is checked against SLEPc's quadratic solver on the same matrices, which knows
nothing of that, on small plane and 3D bodies; and the ratios asked for at two natural
frequencies come back at them. Up to 1.3.1 the damping was left out without a word.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run
from omphys_solid.infrastructure.fenicsx.formulation import SolidFenicsxFormulation

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [left, right]
  source: {{{source}, sides: {{left: [xmin], right: [xmax]}}}}
mesh: {{max_size: {h} m}}
materials:
  steel:
    regions: [body]
    properties: {{youngs_modulus: 200 GPa, poissons_ratio: 0.3, density: 7800 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
{physics}studies:
  modes: {{steps: [{{type: eigenfrequency, {step}}}]}}
{more}"""
SPACES = {
    "2d": {"space": "2d", "source": "primitive: rectangle, size: [1 m, 0.2 m]", "h": 0.1},
    "3d": {"space": "3d", "source": "primitive: box, size: [1 m, 0.2 m, 0.3 m]", "h": 0.3},
}
FIXED = "    boundary_conditions: [{type: fixed, boundaries: left}]\n"
TIED = """\
constraints:
  tie: {type: periodic, source: left, target: right, translation: [1 m, 0 m]}
"""


@pytest.fixture
def solve(write_model: Callable[[str, str], Path], shared_dir: Path) -> Callable[..., Any]:
    def _solve(
        name: str, space: str = "2d", damping: str = "", step: str = "modes: 3", **more: Any
    ) -> Any:
        rayleigh = f"    damping: {{rayleigh: {damping}}}\n" if damping else ""
        physics = rayleigh + more.get("conditions", FIXED) + more.get("options", "")
        text = MODEL.format(
            name=name, physics=physics, step=step, more=more.get("more", ""), **SPACES[space]
        )
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        return report.manifest

    return _solve


def _roots(manifest: Any) -> list[complex]:
    return [complex(m["eigenvalue_real"], m["eigenvalue_imaginary"]) for m in manifest["modes"]]


@pytest.mark.parametrize("space", SPACES)
def test_the_roots_are_those_of_the_quadratic_problem(
    solve: Callable[..., Any], monkeypatch: pytest.MonkeyPatch, space: str
) -> None:
    a_m, b_k = 150.0, 2e-5
    damping = f"{{mass: {a_m} 1/s, stiffness: {b_k} s}}"
    closed = solve(f"closed_{space}", space, damping, "modes: 3, damped: true")

    stationary = SolidFenicsxFormulation.stationary
    kept: dict[str, Any] = {}

    def keep(self: Any, context: Any, setup: Any) -> Any:
        kept["forms"] = stationary(self, context, setup)
        return kept["forms"]

    def viscous(self: Any, context: Any, setup: Any, space: Any) -> Any:
        return a_m * self.mass(context, setup, space) + b_k * kept["forms"].a

    monkeypatch.setattr(SolidFenicsxFormulation, "stationary", keep)
    monkeypatch.setattr(SolidFenicsxFormulation, "viscous_damping", viscous, raising=False)
    quadratic = solve(f"quadratic_{space}", space)
    assert quadratic["engine"]["eigensolver"][0]["problem"] == "quadratic"
    print(f"{space}: {_roots(closed)}, quadratic {_roots(quadratic)}")
    assert _roots(closed) == pytest.approx(_roots(quadratic), rel=1e-7)
    for one, other in zip(closed["modes"], quadratic["modes"], strict=True):
        for key in ("frequency", "damped_frequency", "damping_ratio"):
            assert one[key] == pytest.approx(other[key], rel=1e-7)


@pytest.mark.parametrize("space", SPACES)
def test_the_ratios_asked_for_come_back(solve: Callable[..., Any], space: str) -> None:
    plain = solve(f"plain_{space}", space)
    first, _, third = (mode["frequency"] for mode in plain["modes"])
    ratios = (
        f"{{ratios: [{{frequency: {first!r} Hz, ratio: 0.02}}, "
        f"{{frequency: {third!r} Hz, ratio: 0.05}}]}}"
    )
    damped = solve(f"ratios_{space}", space, ratios, "modes: 3, damped: true")
    found = [mode["damping_ratio"] for mode in damped["modes"]]
    assert (found[0], found[2]) == pytest.approx((0.02, 0.05), rel=1e-8)
    same = ["frequency", "eigenvalue", *(k for k in plain["modes"][0] if "mass_" in k)]
    same.remove("mass_unit")
    for one, other in zip(plain["modes"], damped["modes"], strict=True):
        for key in same:  # the frequencies and the modal mass are those of the undamped modes
            assert other[key] == pytest.approx(one[key], rel=1e-8, abs=1e-9)
        assert set(other) - set(one) == {
            "eigenvalue_real", "eigenvalue_imaginary", "damped_frequency",
            "damped_frequency_unit", "damping_ratio",
        }  # fmt: skip


@pytest.mark.parametrize(("space", "rigid"), [("2d", 3), ("3d", 6)])
def test_a_free_body(solve: Callable[..., Any], space: str, rigid: int) -> None:
    damping = "{mass: 150 1/s, stiffness: 2e-5 s}"
    step = f"modes: {rigid + 2}, damped: true"
    modes = solve(f"free_{space}", space, damping, step, conditions="")["modes"]
    for mode in modes[:rigid]:
        assert mode["flag"] == "rigid" and mode["damping_ratio"] is None
        assert (mode["eigenvalue_real"], mode["eigenvalue_imaginary"]) == (0, 0)
    for mode in modes[rigid:]:
        omega = 2 * math.pi * mode["frequency"]
        assert omega > 100 and mode["flag"] == ""
        ratio = 75 / omega + 1e-5 * omega
        assert mode["damping_ratio"] == pytest.approx(ratio, rel=1e-9)
        root = complex(mode["eigenvalue_real"], mode["eigenvalue_imaginary"])
        assert abs(root) == pytest.approx(omega, rel=1e-9)


@pytest.mark.parametrize(
    ("name", "more"),
    [
        ("periodic", {"conditions": "", "more": TIED}),
        (
            "mixed",
            {"options": "    discretization: {degree: 2}\n    options: {formulation: mixed}\n"},
        ),
    ],
)
def test_periodic_and_mixed_bodies(solve: Callable[..., Any], name: str, more: Any) -> None:
    if name == "periodic":
        pytest.importorskip("dolfinx_mpc")
    found = solve(name, "2d", "{mass: 150 1/s}", "modes: 4, damped: true", **more)["modes"]
    elastic = [mode for mode in found if mode["flag"] != "rigid"]
    assert elastic
    for mode in elastic:
        omega = 2 * math.pi * mode["frequency"]
        assert mode["damping_ratio"] == pytest.approx(75 / omega, rel=1e-9)
        assert mode["eigenvalue_real"] == pytest.approx(-75, rel=1e-9)


def test_an_overdamped_mode_keeps_its_place(solve: Callable[..., Any]) -> None:
    modes = solve("strong", damping="{stiffness: 1e-3 s}", step="modes: 3, damped: true")["modes"]
    assert [mode["flag"] for mode in modes] == ["", "overdamped", "overdamped"]
    for mode in modes[1:]:
        slow, square = mode["eigenvalue_real"], mode["eigenvalue"]
        assert slow + square / slow == pytest.approx(-1e-3 * square, rel=1e-9)
        assert mode["damping_ratio"] == pytest.approx(5e-4 * math.sqrt(square), rel=1e-9)
        assert mode["damped_frequency"] == 0 and mode["frequency"] > 0


def test_without_the_key_the_run_says_that_the_damping_is_not_used(
    solve: Callable[..., Any],
) -> None:
    one, other = solve("undamped"), solve("not_asked", damping="{mass: 1000 1/s}")
    said = [
        [n for n in manifest["engine"]["notes"] if "Rayleigh damping is not" in n]
        for manifest in (one, other)
    ]
    assert not said[0] and len(said[1]) == 1 and "damped: true" in said[1][0]
    for a, b in zip(one["modes"], other["modes"], strict=True):
        assert list(a) == list(b) and a["frequency"] == b["frequency"]

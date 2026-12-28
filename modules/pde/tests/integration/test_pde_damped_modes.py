"""Damped modes of a ``pde`` with ``mass`` and ``damping`` (ADR 0051, note on damped modes).

``e_a u_tt + d_a u_t - c u_xx + a u = 0``, ``u ~ exp(lambda t)``, on a bar of 1 m:

- An oscillator: no condition and an ``absorption``; the slowest mode is uniform, on any mesh,
  with ``e_a lambda^2 + d_a lambda + a = 0``.
- The bar held at both ends, damped in proportion to its mass: ``lambda = -s +- i sqrt(w^2 -
  s^2)``, ``s = d_a / (2 e_a)`` and ``w = n pi sqrt(c / e_a)``, with real roots for ``w < s``.
- Damped, or with mass, on one half only: ``k1 coth(k1 / 2) + k2 coth(k2 / 2) = 0`` with
  ``k^2 = (e_a lambda^2 + d_a lambda) / c`` on each half, solved here by Newton's method.
- With no condition: a free bar, square and cube, the slowest modes and those around a
  frequency, with uniform damping and with one half damped.
- About a stationary solution (``prestress: previous``) of an equation that reads its field: a
  uniform state, with ``w^2 = (n pi)^2 + s'(u0)``, one that is unstable, and one that varies,
  with one half damped, against finite differences.
"""

from __future__ import annotations

import cmath
import csv
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.application.use_cases.run_model import EIGENVALUE_COLUMNS
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [left, right]
  boundaries: [edge]
  source:
    shapes:
      a: {{primitive: interval, size: [0.5 m]}}
      b: {{primitive: interval, size: [0.5 m], origin: [0.5 m]}}
    regions: {{left: a, right: b}}
    boundaries: {{edge: [a.xmin, b.xmax]}}
mesh: {{max_size: {h} m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: {degree}}}
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients: {{{coefficients}}}
{more}{conditions}studies:
  modes: {{steps: [{before}{{type: eigenfrequency, {step}}}]}}
"""
HELD = """\
    boundary_conditions:
      - {type: dirichlet, boundaries: edge, u: 0}
"""


@pytest.fixture
def solve(write_model: Callable[[str, str], Path], shared_dir: Path) -> Callable[..., Any]:
    def _solve(name: str, coefficients: str, step: str = "modes: 4", **more: Any) -> Any:
        options = {"h": 0.025, "degree": 2, "more": "", "conditions": HELD, "before": "", **more}
        text = MODEL.format(name=name, coefficients=coefficients, step=step, **options)
        report = run(write_model(name, text), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        return report

    return _solve


def _roots(report: Any) -> list[complex]:
    return [complex(m["eigenvalue_real"], m["eigenvalue_imaginary"])
            for m in report.manifest["modes"]]  # fmt: skip


def test_an_oscillator(solve: Callable[..., Any]) -> None:
    report = solve(
        "oscillator",
        "mass: 2 s^2/m^2, damping: 0.8 s/m^2, diffusion: 1, absorption: 8 1/m^2",
        "modes: 1",
        conditions="",
        h=0.25,
    )
    [mode] = report.manifest["modes"]
    assert _roots(report) == pytest.approx([complex(-0.2, math.sqrt(3.96))], rel=1e-9)
    assert mode["damping_ratio"] == pytest.approx(0.1, rel=1e-9)
    assert mode["frequency"] == pytest.approx(1 / math.pi, rel=1e-9)
    assert mode["damped_frequency"] == pytest.approx(math.sqrt(3.96) / (2 * math.pi), rel=1e-9)
    assert mode["eigenvalue"] == pytest.approx(4, rel=1e-9)
    assert (mode["flag"], mode["rigid"]) == ("", False)
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == "quadratic"


def _uniform(damping: float, modes: int) -> list[complex]:
    """Return the roots of smallest size with ``e_a = c = 1`` and a uniform damping."""
    half = damping / 2
    roots = []
    for n in range(1, modes + 1):
        inside = cmath.sqrt(half**2 - (n * math.pi) ** 2)
        roots += [-half + inside] if inside.imag else [-half + inside, -half - inside]
    return sorted(roots, key=abs)[:modes]


@pytest.mark.parametrize("damping", [0.5, 8.0, 14.0])
def test_a_bar_with_proportional_damping(solve: Callable[..., Any], damping: float) -> None:
    report = solve(f"bar_{damping:g}", f"mass: 1 s^2/m^2, damping: {damping} s/m^2, diffusion: 1")
    exact = _uniform(damping, 4)
    print(_roots(report), exact)
    assert _roots(report) == pytest.approx(exact, rel=1e-4)
    for mode, root in zip(report.manifest["modes"], exact, strict=True):
        assert mode["flag"] == ("" if root.imag else "overdamped")
        assert (mode["frequency"] is None) == (not root.imag)
        assert mode["damping_ratio"] == pytest.approx(-root.real / abs(root), rel=1e-4)


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 4.0)])
def test_the_damped_roots_converge(solve: Callable[..., Any], degree: int, rate: float) -> None:
    exact = _uniform(3.0, 2)
    errors = []
    for h in (0.125, 0.0625):
        report = solve(
            f"rate_{degree}_{h:g}".replace(".", "_"),
            "mass: 1 s^2/m^2, damping: 3 s/m^2, diffusion: 1",
            "modes: 2",
            h=h,
            degree=degree,
        )
        errors.append([abs(a - b) for a, b in zip(_roots(report), exact, strict=True)])
    rates = [math.log2(a / b) for a, b in zip(*errors, strict=True)]
    print(f"P{degree}: errors {errors}, rates {rates}")
    assert rates == pytest.approx([rate, rate], abs=0.2)


def _two_halves(root: complex, left: tuple[float, float], right: tuple[float, float]) -> complex:
    """Return the root near ``root`` for ``(e_a, d_a)`` on each half, with ``c = 1``."""

    def half(value: complex, mass: float, damping: float) -> complex:
        k = cmath.sqrt(mass * value**2 + damping * value)
        return 2 + 0j if k == 0 else k / cmath.tanh(k / 2)

    for _ in range(20):
        step = 1e-6 * abs(root)
        above, below = (half(root + d, *left) + half(root + d, *right) for d in (step, -step))
        here = half(root, *left) + half(root, *right)
        root -= here / ((above - below) / (2 * step))
    return root


@pytest.mark.parametrize(
    ("name", "mass", "right", "values"),
    [
        ("half_damped", "1 s^2/m^2", "damping: 4 s/m^2", ((1, 0), (1, 4))),
        ("half_mass", "0 s^2/m^2", "mass: 1 s^2/m^2, damping: 1 s/m^2", ((0, 0), (1, 1))),
    ],
)
def test_two_halves(
    solve: Callable[..., Any], name: str, mass: str, right: str, values: Any
) -> None:
    report = solve(
        name,
        f"mass: {mass}, damping: 0 s/m^2, diffusion: 1",
        more=f"      by_region:\n        - {{regions: [right], coefficients: {{{right}}}}}\n",
    )
    found = _roots(report)
    exact = [_two_halves(root, *values) for root in found]
    print(f"{name}: {found}, exact {exact}")
    assert found == pytest.approx(exact, rel=1e-4)
    assert len({round(abs(root), 3) for root in exact}) == 4
    imaginary = Path(report.manifest["modes"][0]["imaginary_file"])
    assert imaginary.name.endswith("_imaginary.xdmf") and imaginary.exists()


def test_no_damping_gives_the_undamped_modes(solve: Callable[..., Any]) -> None:
    plain = solve("plain", "mass: 1 s^2/m^2, diffusion: 1")
    zero = solve("zero", "mass: 1 s^2/m^2, damping: 0 s/m^2, diffusion: 1")
    for one, other in zip(plain.manifest["modes"], zero.manifest["modes"], strict=True):
        assert other["frequency"] == pytest.approx(one["frequency"], rel=1e-9)
        assert abs(other["damping_ratio"]) < 1e-9 and other["flag"] == ""


def test_without_damping_nothing_changes(solve: Callable[..., Any]) -> None:
    """The keys, the table and the files are those of before the damped modes."""
    report = solve("as_before", "mass: 1 s^2/m^2, diffusion: 1")
    for mode in report.manifest["modes"]:
        assert list(mode) == [
            "study", "step", "physics", "field", "kind", "mode", "eigenvalue", "eigenvalue_unit",
            "frequency", "frequency_unit", "rigid", "residual", "flag", "file",
        ]  # fmt: skip
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == "symmetric_definite"
    folder = Path(report.manifest["modes"][0]["file"]).parent
    assert not list(folder.glob("*_imaginary*"))
    [table] = folder.glob("*_eigenvalues.csv")
    with table.open(newline="", encoding="utf-8") as file:
        assert tuple(next(csv.reader(file))) == EIGENVALUE_COLUMNS


def test_an_unstable_equilibrium(solve: Callable[..., Any]) -> None:
    report = solve(
        "unstable", "mass: 1 s^2/m^2, damping: 1 s/m^2, diffusion: 1, absorption: -20 1/m^2"
    )
    exact = []
    for n in (1, 2, 3, 4):
        inside = cmath.sqrt(0.25 - (n * math.pi) ** 2 + 20)
        exact += [-0.5 + inside] if inside.imag else [-0.5 + inside, -0.5 - inside]
    exact = sorted(exact, key=abs)[:4]
    assert _roots(report) == pytest.approx(exact, rel=1e-4)
    flags = [mode["flag"] for mode in report.manifest["modes"]]
    assert flags == ["unstable", "overdamped", "", ""]
    assert report.manifest["modes"][0]["damping_ratio"] == pytest.approx(-1)
    assert any("mode(s) 1 grow(s) in time" in n for n in report.manifest["engine"]["notes"])


def _near(target: float, roots: list[complex], modes: int) -> list[complex]:
    """Return the roots closest to ``i target``, by size."""
    return sorted(sorted(roots, key=lambda r: abs(r - 1j * target))[:modes], key=abs)


def test_around_a_frequency(solve: Callable[..., Any]) -> None:
    report = solve(
        "around", "mass: 1 s^2/m^2, damping: 3 s/m^2, diffusion: 1", "modes: 3, around: 2.4 Hz"
    )
    exact = _near(4.8 * math.pi, _uniform(3.0, 12), 3)
    assert _roots(report) == pytest.approx(exact, rel=2e-4)
    assert min(abs(root) for root in exact) > 9  # not the slowest ones
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["target"] == pytest.approx(4.8 * math.pi)


@pytest.mark.parametrize("damping", [0.0, 3.0, 8.0])
def test_a_field_that_nothing_holds(solve: Callable[..., Any], damping: float) -> None:
    """The uniform field moves freely: 0, and the decay ``-d_a / e_a`` of its speed."""
    report = solve(
        f"free_{damping:g}",
        f"mass: 1 s^2/m^2, damping: {damping} s/m^2, diffusion: 1",
        "modes: 4",
        conditions="",
    )
    exact = sorted([0j, *([complex(-damping)] if damping else []), *_uniform(damping, 8)], key=abs)
    assert _roots(report) == pytest.approx(exact[:4], rel=1e-4, abs=1e-6)
    first, *others = report.manifest["modes"]
    assert first["rigid"] and first["flag"] == "rigid" and first["frequency"] == 0
    assert not any(mode["rigid"] for mode in others)


SOLID = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [left, right]
  source:
    shapes:
      a: {{primitive: {shape}, size: [{size}]}}
      b: {{primitive: {shape}, size: [{size}], origin: [{origin}]}}
    regions: {{left: a, right: b}}
mesh: {{max_size: {h} m}}
materials: {{}}
physics:
  eq:
    type: pde
    discretization: {{degree: 2}}
    equation:
      form: coefficient
      field: u
      unit: 1
      source_unit: 1/m^2
      coefficients: {{mass: 1 s^2/m^2, damping: {left} s/m^2, diffusion: 1}}
      by_region:
        - {{regions: [right], coefficients: {{damping: {right} s/m^2}}}}
studies:
  modes: {{steps: [{{type: eigenfrequency, {step}}}]}}
"""
PLANE = {"space": "2d", "shape": "rectangle", "size": "0.5 m, 1 m", "origin": "0.5 m, 0 m"}
BLOCK = {
    "space": "3d", "shape": "box", "size": "0.5 m, 1 m, 1 m", "origin": "0.5 m, 0 m, 0 m"
}  # fmt: skip


@pytest.fixture
def solve_free(write_model: Callable[[str, str], Path], shared_dir: Path) -> Callable[..., Any]:
    def _solve(name: str, **options: Any) -> Any:
        report = run(write_model(name, SOLID.format(name=name, **options)), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        return report

    return _solve


@pytest.mark.parametrize("around", [0.0, 0.7])
@pytest.mark.parametrize(("name", "place", "h"), [("square", PLANE, 0.125), ("cube", BLOCK, 0.25)])
def test_a_free_square_and_cube(
    solve_free: Callable[..., Any], name: str, place: dict[str, str], h: float, around: float
) -> None:
    """``w^2 = pi^2 (n^2 + m^2 + ...)``, with two and three copies of the same mode."""
    axes = 2 if name == "square" else 3
    modes = {"square": 5, "cube": 8}[name] if not around else {"square": 3, "cube": 6}[name]
    report = solve_free(
        f"{name}_{round(10 * around)}", h=h, left=2, right=2, **place,
        step=f"modes: {modes}" + (f", around: {around} Hz" if around else ""),
    )  # fmt: skip
    exact = [0j, -2 + 0j]
    for numbers in itertools.product(range(4), repeat=axes):
        if any(numbers):
            exact.append(-1 + cmath.sqrt(1 - math.pi**2 * sum(n * n for n in numbers)))
    expected = _near(2 * math.pi * around, exact, modes)
    print(f"{name} around {around}: {_roots(report)}, exact {expected}")
    assert _roots(report) == pytest.approx(expected, rel=4e-3, abs=1e-6)
    assert not [
        n for n in report.manifest["engine"].get("notes", []) if "left out" in n or "sure" in n
    ]


def _free_halves(root: complex, across: float, left: float, right: float) -> complex:
    """Return the root near ``root`` of ``k1 tanh(k1/2) + k2 tanh(k2/2) = 0``."""

    def balance(value: complex) -> complex:
        k = [cmath.sqrt(value**2 + d * value + across) for d in (left, right)]
        return sum(x * cmath.tanh(x / 2) for x in k)

    for _ in range(30):
        step = 1e-6 * abs(root)
        root -= balance(root) * 2 * step / (balance(root + step) - balance(root - step))
    return root


@pytest.mark.parametrize("around", [0.0, 0.9])
@pytest.mark.parametrize(("name", "place", "h"), [("plate", PLANE, 0.125), ("block", BLOCK, 0.25)])
def test_a_free_body_damped_on_one_half(
    solve_free: Callable[..., Any], name: str, place: dict[str, str], h: float, around: float
) -> None:
    """The shapes are ``cos(m pi y)`` across, and ``k^2 = lambda^2 + d lambda + (m pi)^2``."""
    report = solve_free(
        f"{name}_{round(10 * around)}", h=h, left=0, right=4, **place,
        step="modes: 5" + (f", around: {around} Hz" if around else ""),
    )  # fmt: skip
    roots = _roots(report)
    assert (roots[0] == 0) == (not around)
    sums = (0, 1, 4, 9) if name == "plate" else (0, 1, 2, 4, 5)
    for root in roots[1:]:
        found = [_free_halves(root, math.pi**2 * n, 0, 4) for n in sums]
        off = min(abs(exact - root) for exact in found) / abs(root)
        print(f"{name} around {around}: {root}, off by {off:.1e}")
        assert off < 4e-3


def test_quantities_of_a_mode_are_asked_of_real_modes_only(
    solve: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hook of ADR 0051: once per mode, scaled, in order; never for a complex one."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.application.ports import ModeQuantity
    from omphys.infrastructure.fenicsx.backend import load_formulation

    asked: list[float] = []

    def mode_quantities(
        self: Any, context: Any, setup: Any, mode: Any, eigenvalue: float
    ) -> list[ModeQuantity]:
        asked.append(eigenvalue)
        context.notes.append("a note of the physics")
        square = fem.assemble_scalar(fem.form(ufl.inner(mode, mode) * ufl.dx))
        size = MPI.COMM_WORLD.allreduce(square, op=MPI.SUM)
        return [ModeQuantity("square", "m", size)] if eigenvalue else []

    before = solve("plain", "mass: 2 s^2/m^2, diffusion: 1", conditions="").manifest
    kind = type(load_formulation("pde"))
    monkeypatch.setattr(kind, "mode_quantities", mode_quantities, raising=False)
    report = solve("asked", "mass: 2 s^2/m^2, diffusion: 1", conditions="")
    modes = report.manifest["modes"]
    assert asked == [m["eigenvalue"] for m in modes]
    assert asked[0] == 0 and "quantities" not in modes[0]  # a uniform field
    assert modes[0]["flag"] == "rigid"
    assert [m["square"] for m in modes[1:]] == pytest.approx([0.5] * 3)  # the mass is 2
    assert report.manifest["engine"]["notes"].count("a note of the physics") == 1
    added = {"square", "square_unit", "quantities"}
    for old, new in zip(before["modes"], modes, strict=True):
        assert set(new) - set(old) <= added
        assert {k: v for k, v in new.items() if k not in {*added, "file"}} == pytest.approx(
            {k: v for k, v in old.items() if k != "file"}
        )

    asked.clear()
    solve("damped", "mass: 2 s^2/m^2, damping: 0.8 s/m^2, diffusion: 1")
    assert not asked


def test_a_note_of_the_physics_reaches_the_run(
    solve: Callable[..., Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Damped modes or not, once, without a hook for quantities (ADR 0051)."""
    from omphys.infrastructure.fenicsx.backend import load_formulation

    kind = type(load_formulation("pde"))
    build = kind.stationary

    def stationary(self: Any, context: Any, setup: Any) -> Any:
        context.notes += ["a note of the physics"] * 2
        return build(self, context, setup)

    monkeypatch.setattr(kind, "stationary", stationary)
    for name, more in (("damped_note", "damping: 0.8 s/m^2, "), ("undamped_note", "")):
        report = solve(name, f"mass: 2 s^2/m^2, {more}diffusion: 1")
        assert report.manifest["engine"]["notes"].count("a note of the physics") == 1


ABOUT = {"before": "{type: stationary}, ", "h": 0.05}


def _reading(source: str, damping: str = "0.8 s/m^2") -> str:
    return f'mass: 1 s^2/m^2, damping: {damping}, diffusion: 1, source: {{expression: "{source}"}}'


def test_damped_modes_about_a_uniform_state(solve: Callable[..., Any]) -> None:
    """``u + u^3 = 2`` holds at 1, where its slope is 4: ``w^2 = (n pi)^2 + 4``."""
    report = solve(
        "uniform",
        _reading("2[1/m^2] - 1[1/m^2]*u - 1[1/m^2]*u^3"),
        "modes: 3, prestress: previous",
        conditions="    initial: {u: 0.5}\n",
        **ABOUT,
    )
    exact = [-0.4 + 1j * math.sqrt((n * math.pi) ** 2 + 4 - 0.16) for n in range(3)]
    print(f"uniform state: {_roots(report)}, exact {exact}")
    assert _roots(report) == pytest.approx(exact, rel=2e-5)
    assert [m["damping_ratio"] for m in report.manifest["modes"]] == pytest.approx(
        [0.4 / abs(root) for root in exact], rel=2e-5
    )
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == "quadratic"


def test_damped_modes_about_an_unstable_state(solve: Callable[..., Any]) -> None:
    """``u - u^3 = 0`` holds at 0, where the slope is -1: one mode grows, however damped."""
    report = solve(
        "unstable",
        _reading("1[1/m^2]*u - 1[1/m^2]*u^3"),
        "modes: 2, prestress: previous",
        conditions="    initial: {u: 0}\n",
        **ABOUT,
    )
    exact = [-0.4 + math.sqrt(1.16), -0.4 - math.sqrt(1.16)]
    print(f"unstable state: {_roots(report)}, exact {exact}")
    assert _roots(report) == pytest.approx(exact, rel=1e-7)
    assert [m["flag"] for m in report.manifest["modes"]] == ["unstable", "overdamped"]


@pytest.mark.parametrize("damping", [0.0, 0.8])
def test_modes_at_the_instant_of_the_state(solve: Callable[..., Any], damping: float) -> None:
    """A stiffness that varies in time is taken at the end of the step before: ``a = 16``."""
    absorption = '{expression: "8[1/m^2]*(1 + t/1[s])"}'
    damped = f"damping: {damping} s/m^2, " if damping else ""
    report = solve(
        f"instant{len(damped)}",
        f"mass: 1 s^2/m^2, {damped}diffusion: 1, absorption: {absorption}",
        "modes: 2, prestress: previous",
        before="{type: transient, span: {end: 1 s, step: 0.5 s}}, ",
        h=0.05,
    )
    modes = report.manifest["modes"]
    exact = [(n * math.pi) ** 2 + 16 for n in (1, 2)]
    print(f"at 1 s, damping {damping}: {modes}, exact omega^2 {exact}")
    assert [m["eigenvalue"] for m in modes] == pytest.approx(exact, rel=2e-5)
    if damping:
        roots = [-damping / 2 + 1j * math.sqrt(w2 - damping**2 / 4) for w2 in exact]
        assert _roots(report) == pytest.approx(roots, rel=1e-5)


def _by_differences(cells: int, modes: int) -> Any:
    """``-u0'' + u0^3 = 40`` with 0 at the ends, then ``l^2 + d l + (-D^2 + 3 u0^2) = 0``.

    Central differences and numpy only; ``d`` is 4 on the right half, 2 at the node between.
    """
    x = np.linspace(0, 1, cells + 1)[1:-1]
    size = len(x)
    second = cells**2 * (2 * np.eye(size) - np.eye(size, k=1) - np.eye(size, k=-1))
    u = 5 * x * (1 - x)
    for _ in range(30):
        u -= np.linalg.solve(second + np.diag(3 * u**2), second @ u + u**3 - 40)
    assert abs(second @ u + u**3 - 40).max() < 1e-6
    damping = np.where(abs(x - 0.5) < 1e-9, 2.0, np.where(x > 0.5, 4.0, 0.0))
    zero, one = np.zeros((size, size)), np.eye(size)
    roots = np.linalg.eigvals(
        np.block([[zero, one], [-second - np.diag(3 * u**2), -np.diag(damping)]])
    )
    return np.array(sorted(roots[roots.imag > 0], key=abs)[:modes])


@pytest.mark.parametrize("around", ["", ", around: 1.1 Hz"])
def test_damped_modes_about_a_state_that_varies(solve: Callable[..., Any], around: str) -> None:
    report = solve(
        f"varied{len(around)}",
        _reading("40[1/m^2] - 1[1/m^2]*u^3", "0 s/m^2"),
        f"modes: 3, prestress: previous{around}",
        more="      by_region:\n        - {regions: [right], coefficients: {damping: 4 s/m^2}}\n",
        before=ABOUT["before"],
    )
    coarse, fine = _by_differences(100, 3), _by_differences(200, 3)
    exact = fine + (fine - coarse) / 3  # the error of the differences falls with h^2
    print(f"state that varies: {_roots(report)}, differences {exact}, {abs(fine - coarse)}")
    assert _roots(report) == pytest.approx(list(exact), rel=1e-5)
    unloaded = _two_halves(_roots(report)[0], (1, 0), (1, 4))  # the closest without the state
    assert abs(unloaded - exact[0]) > 0.3

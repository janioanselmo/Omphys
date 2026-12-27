r"""Buckling of ``incompressible_neo_hookean``, displacement and pressure (ADR 0051).

The step extrapolates the change of the tangent linearly in the load factor, so it is exact
when the reference load is the critical one: the factor is then 1, whatever the strain. The
exact critical states are bifurcations of a uniform finite compression, with the shear modulus
divided out; ``a`` is the axial stretch, ``k`` the wave number and lengths are undeformed.
Below the critical load the extrapolated problem of a uniform state still has constant
coefficients, and an exact solution by exponentials across the block (:func:`_extrapolated`).

- **Block in plane strain** (Biot 1965, *Mechanics of Incremental Deformations*), stretches
  ``a`` and ``1 / a``, free faces, ``r = a^2``, ``x = k H / 2``: the flexural mode has
  ``4 r tanh(x) = (1 + r^2)^2 tanh(x / r)``. Euler's load for a thin block, and the surface
  instability ``a = 0.5437`` for short waves.
- **Tube, axisymmetric**, stretches ``a`` and ``a^(-1/2)``: ``v_r = I_1(k r)``,
  ``I_1(k a^(3/2) r)`` and the same with ``K_1``, times ``cos(k z)``, with no traction on
  the two radii (a 4 x 4 determinant). The load of a thin shell for a thin wall.

Rate ``h^4`` of the factor (P2-P1). The same block in 3D. For small strains, the P2
displacement form of ``neo_hookean`` at nu = 0.49 and ``linear_elastic`` in the mixed form.
What is refused.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

HEIGHT, LENGTH = 0.4, 0.5  # m, the block: its height and a quarter of the wave
INNER, OUTER, TUBE = 0.9, 1.0, 0.5  # m, the tube: radii and half of the wave

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [{names}]
  source: {{primitive: {primitive}, size: {size}, origin: {origin}, sides: {sides}}}
mesh: {{max_size: {h} m}}
materials:
  rubber: {{regions: body, properties: {{youngs_modulus: {e!r} Pa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    options: {{{options}}}
    discretization: {{degree: 2}}
    boundary_conditions:
{conditions}
studies:
  load:
    steps:
      - {load}
      - {{type: buckling, modes: {modes}{more}}}
"""
RAMP = "{type: transient, span: {end: 1 s, step: 0.0625 s}}"  # Newton needs smaller steps
RUBBER = "material_model: incompressible_neo_hookean, formulation: mixed"


def _root(f: Callable[[float], float], low: float, high: float) -> float:
    """Bisection; the signs at the ends must differ."""
    start = f(low)
    assert start * f(high) < 0
    for _ in range(80):
        middle = (low + high) / 2
        low, high = (middle, high) if f(middle) * start > 0 else (low, middle)
    return (low + high) / 2


def _block(kh: float) -> float:
    """Critical stretch of the block, ``kh`` the undeformed wave number times the height."""

    def f(a: float) -> float:
        r = a * a
        return 4 * r * math.tanh(kh / 2) - (1 + r * r) ** 2 * math.tanh(kh / 2 / r)

    return _root(f, 0.5, 1 - 1e-9)


def _tangent(a: float) -> tuple[Any, Any]:
    """Return ``dP/dF`` (mu = 1) and ``cof F`` at the stretches ``a, 1 / a, 1``, no lateral stress.

    ``P = J^(-2/3) (F - I_1 F^-T / 3) - p J F^-T`` at ``J = 1``.
    """
    stretch, unit = np.diag([a, 1 / a, 1.0]), np.eye(3)
    first = float((stretch**2).sum())
    cofactor = np.linalg.inv(stretch)
    turned = np.einsum("iL,kJ->iJkL", cofactor, cofactor)
    dyad = np.einsum("iJ,kL->iJkL", cofactor, cofactor)
    crossed = np.einsum("iJ,kL->iJkL", stretch, cofactor)
    isochoric = np.einsum("ik,JL->iJkL", unit, unit) + first * (2 * dyad / 9 + turned / 3)
    isochoric -= 2 / 3 * (crossed + crossed.transpose(2, 3, 0, 1))
    pressure = a**-2 - first / 3
    return isochoric - pressure * (dyad - turned), cofactor


def _extrapolated(a: float, k: float, guess: float) -> float:
    """Factor nearest ``guess`` of the block about the uniform state of stretch ``a``.

    ``v = (U sin kx, V cos kx)`` and the pressure ``Q cos kx``, times ``exp(s y)``: the
    equations give two ``s^2``, and the free faces a 2 x 2 determinant for ``V`` even in y.
    """
    (c0, g0), (c1, g1) = _tangent(1.0), _tangent(a)

    def f(factor: float) -> float:
        c, g = c0 + factor * (c1 - c0), g0 + factor * (g1 - g0)

        def equations(s: complex) -> Any:
            cross = (c[0, 0, 1, 1] + c[0, 1, 1, 0]) * k * s
            return np.array(
                [
                    [c[0, 1, 0, 1] * s * s - c[0, 0, 0, 0] * k * k, -cross, g[0, 0] * k],
                    [cross, c[1, 1, 1, 1] * s * s - c[1, 0, 1, 0] * k * k, -g[1, 1] * s],
                    [g[0, 0] * k, g[1, 1] * s, 0],
                ]
            )

        points = np.array([0.0, 1.0, 4.0]) * k * k
        values = [np.linalg.det(equations(math.sqrt(x))) for x in points]
        squares = np.roots(np.polyfit(points, values, 2)).astype(complex)
        columns = []
        for s in np.sqrt(squares):
            u, v, q = np.linalg.svd(equations(s))[2][-1].conj()
            shear = (c[0, 1, 0, 1] * s * u - c[0, 1, 1, 0] * k * v) * np.cosh(s * HEIGHT / 2)
            normal = c[1, 1, 0, 0] * k * u + c[1, 1, 1, 1] * s * v - g[1, 1] * q
            columns.append(np.array([shear, normal * np.sinh(s * HEIGHT / 2)]) / v)
        # real: the two columns are real, or conjugate as the two s^2
        determinant = np.linalg.det(np.array(columns))
        return float((determinant / (squares[0] - squares[1])).real)

    return _root(f, 0.97 * guess, 1.03 * guess)


def _bessel(x: float) -> tuple[float, float, float, float]:
    """Return ``I_0, I_1, K_0, K_1`` at ``x > 0``, from their integrals (spectral trapezia)."""
    angle = 2 * math.pi * np.arange(400) / 400
    weight = np.exp(x * np.cos(angle))
    t = np.linspace(0, 12, 4001)
    decay = np.exp(-x * np.cosh(t))
    decay[0] /= 2
    step = float(t[1])
    return (
        float(weight.mean()),
        float((weight * np.cos(angle)).mean()),
        step * float(decay.sum()),
        step * float((decay * np.cosh(t)).sum()),
    )


def _tube(k: float, inner: float, outer: float) -> float:
    """Critical stretch of the tube, all lengths undeformed: the largest root below 1."""

    def f(a: float) -> float:
        q = a**1.5  # ratio of the axial and the radial stretch
        rows = []
        for radius in (inner, outer):
            x = k * radius / q  # deformed wave number times deformed radius
            i0, i1, k0, k1 = _bessel(x)
            j0, j1, l0, l1 = _bessel(q * x)
            normal = [
                (q * q + 1) * i0 - 2 * i1 / x,
                (q * q + 1) * k0 + 2 * k1 / x,
                2 * q * (j0 - j1 / (q * x)),
                -2 * q * (l0 + l1 / (q * x)),
            ]
            shear = [2 * i1, -2 * k1, (1 + q * q) * j1, (1 + q * q) * l1]
            rows += [normal, shear]
        matrix = np.array(rows)
        return float(np.linalg.det(matrix / np.abs(matrix).max(axis=0)))

    stretches = np.linspace(0.9999, 0.45, 600)
    values = [f(a) for a in stretches]
    first = next(i for i in range(599) if values[i] * values[i + 1] < 0)
    return _root(f, float(stretches[first + 1]), float(stretches[first]))


def _held(boundary: str, axis: str, stretch: float = 1.0) -> str:
    """The displacement of a uniform stretch along ``axis`` on a boundary."""
    value = f'{{expression: "{stretch - 1!r} * {axis}"}}' if stretch != 1 else "0 m"
    return (
        f"{{type: prescribed_displacement, boundaries: {boundary}, displacement_{axis}: {value}}}"
    )


def _pushed(axis: str, stress: float) -> str:
    return f"{{type: traction, boundaries: loaded, traction_{axis}: {stress!r} Pa}}"


def _solve(
    write_model: Callable[[str, str], Path],
    out: Path,
    name: str,
    h: float,
    conditions: list[str],
    *,
    space: str = "2d",
    size: tuple[float, ...] = (LENGTH, HEIGHT),
    origin: tuple[float, ...] = (0, -HEIGHT / 2),
    sides: str = "middle: xmin, loaded: xmax",
    names: str = "middle, loaded",
    options: str = RUBBER,
    nu: float = 0.5,
    modes: int = 1,
    more: str = "",
    load: str = "{type: stationary}",
) -> Any:
    """Compress a body of shear modulus 1 Pa and look for its load factors."""
    text = MODEL.format(
        name=name,
        space=space,
        names=names,
        primitive="box" if space == "3d" else "rectangle",
        size="[" + ", ".join(f"{s} m" for s in size) + "]",
        origin="[" + ", ".join(f"{s} m" for s in origin) + "]",
        sides=f"{{{sides}}}",
        h=h,
        e=2 * (1 + nu),
        nu=nu,
        options=options,
        conditions="\n".join(f"      - {c}" for c in conditions),
        modes=modes,
        more=more,
        load=load,
    )
    report = run(write_model(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    assert all(mode.residual < 1e-6 for mode in report.result.modes)
    return report


def _factors(report: Any) -> list[float]:
    return [mode.load_factor for mode in report.result.modes]


def test_the_exact_states_reduce_to_the_classical_ones() -> None:
    kh = 0.02  # Euler, E / (1 - nu^2) = 4 mu: strain (k H)^2 / 12 to first order
    assert 1 - _block(kh) == pytest.approx(kh**2 / 12, rel=1e-3)
    assert _block(60.0) == pytest.approx(0.5437, abs=1e-4)
    for wave in (1.0, 5.0):  # the extrapolation is exact at the critical state
        assert _extrapolated(_block(wave * HEIGHT), wave, 1.0) == pytest.approx(1, abs=1e-9)
    t = 0.004  # thin shell, nu = 1/2: strain t / (R sqrt(3 (1 - nu^2))) = 2 t / (3 R)
    k = 9**0.25 / math.sqrt(t)
    assert 1 - _tube(k, 1 - t / 2, 1 + t / 2) == pytest.approx(2 * t / 3, rel=2e-2)


WAVE = math.pi / (2 * LENGTH)
HALF = (1 + _block(WAVE * HEIGHT)) / 2  # half of the critical strain, 13 %

CASES = {
    "block": (
        HALF,
        [_held("middle", "x"), _held("loaded", "y", 1 / HALF), _pushed("x", HALF - HALF**-3)],
        {},
        (0.1, 0.05, 0.025),
        _extrapolated(HALF, WAVE, 2.2),
    ),
    "tube": (
        (b := _tube(math.pi / TUBE, INNER, OUTER)),
        [_held("middle", "z"), _held("loaded", "z", b).replace("* z", "* z * t/1[s]")],
        {
            "space": "2d_axisymmetric",
            "size": (OUTER - INNER, TUBE),
            "origin": (INNER, 0),
            "sides": "middle: ymin, loaded: ymax",
            "load": RAMP,
        },
        (0.05, 0.025, 0.0125),
        1.0,
    ),
}


@pytest.mark.parametrize("case", CASES)
def test_bifurcation_of_a_finite_compression(
    case: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    stretch, conditions, more, sizes, exact = CASES[case]
    errors, cells = [], []
    for h in sizes:
        name = f"{case}_{round(1e4 * h)}"
        report = _solve(write_model, shared_dir, name, h, conditions, **more)
        errors.append(abs(_factors(report)[0] / exact - 1))
        cells.append(report.manifest["mesh"]["cells"])
    points = itertools.pairwise(zip(cells, errors, strict=True))
    rates = [2 * math.log(e / f) / math.log(n / m) for (m, e), (n, f) in points]
    print(
        f"{case}: stretch {stretch}, factor {exact}, errors of the factor {errors}, rates {rates}"
    )
    [settings] = report.manifest["engine"]["eigensolver"]
    assert settings["problem"] == "indefinite"
    assert errors[-1] < 1e-5 and rates[-1] > 3.5


def test_the_block_in_3d(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    width = 0.15
    report = _solve(
        write_model,
        shared_dir,
        "block_3d",
        0.12,
        [_held("sides", "z"), *CASES["block"][1]],
        space="3d",
        size=(LENGTH, HEIGHT, width),
        origin=(0, -HEIGHT / 2, 0),
        sides="middle: xmin, loaded: xmax, sides: [zmin, zmax]",
        names="middle, loaded, sides",
    )
    exact = CASES["block"][4]
    print(f"block 3D: factors {_factors(report)}, exact {exact}")
    assert _factors(report)[0] == pytest.approx(exact, rel=5e-3)


def test_small_strains_against_the_other_forms(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    clamped = ["{type: fixed, boundaries: middle}", _pushed("x", -1e-3)]
    found = {}
    for name, nu, options in (
        ("rubber", 0.49, RUBBER),
        ("displacement", 0.49, "material_model: neo_hookean"),
        ("incompressible", 0.5, RUBBER),
        ("linear", 0.5, "formulation: mixed"),
    ):
        report = _solve(
            write_model,
            shared_dir,
            name,
            0.5,
            clamped,
            size=(10.0, 1.0),
            origin=(0, 0),
            options=options,
            nu=nu,
            modes=2,
        )
        found[name] = _factors(report)
    print(f"slender column: {found}")
    assert found["rubber"] == pytest.approx(found["displacement"], rel=1e-2)
    assert found["incompressible"][0] == pytest.approx(found["linear"][0], rel=2e-2)


def test_what_is_refused(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    with pytest.raises(AssertionError, match="does not take normalization: stiffness"):
        _solve(
            write_model,
            shared_dir,
            "scaled",
            0.2,
            CASES["block"][1],
            more=", normalization: stiffness",
        )
    a = 0.99
    walls = [_held("middle", "x"), _held("loaded", "x", a), _held("floor", "y")]
    with pytest.raises(AssertionError, match="leave its pressure undetermined"):
        _solve(
            write_model,
            shared_dir,
            "enclosed",
            0.2,
            [*walls, _held("top", "y", 1 / a)],
            origin=(0, 0),
            sides="middle: xmin, loaded: xmax, floor: ymin, top: ymax",
            names="middle, loaded, floor, top",
        )

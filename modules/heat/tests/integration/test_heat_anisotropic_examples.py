r"""The anisotropic examples ``circuit_board`` and ``angle_ply_laminate`` against closed forms.

1. ``examples/thermal/circuit_board``: the conductivity of the board is that of its
   layers in parallel (in plane) and in series (through), which a source of the
   example rounds to 17.4 and 0.26 W/(m K). The temperature of the orthotropic box
   with a flux ``q`` on the footprint ``c x c`` and convection ``h`` on both faces is
   a double cosine series, ``T - T_air = sum q X_m X_n phi_mn(z) cos cos``, with
   ``gamma_mn^2 = (k_in/k_through) (pi/a)^2 (m^2 + n^2)`` across the thickness.
2. ``examples/thermal/angle_ply_laminate``: away from the ends the temperature of two
   layers at +-45 degrees is ``T0 + G x + theta(y, z)``. ``K_yy`` is the same in both,
   so ``theta`` solves one orthotropic Laplace equation with the odd edge flux
   ``K_yy d(theta)/dy = -+K_xy G``: a sine series in z that gives the edge
   temperature and the effective conductivity
   ``K_xx - K_xy^2/K_yy sum (b_n^2/2) tanh(xi_n)/xi_n``.
   The half-turn about the x axis, (y, z) -> (-y, -z), swaps the layers, so
   ``theta(-y, -z) = theta(y, z)``. With both layers at +45 degrees the strip conducts
   as one ply, ``2 k_1 k_2/(k_1 + k_2)``.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLES = Path(__file__).parents[4] / "examples" / "thermal"


def _run(path: Path, out: Path) -> tuple[dict[str, list[dict[str, float]]], dict[str, Any]]:
    """Run a model; return the rows of each probe (SI) and the run manifest."""
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    probes: dict[str, list[dict[str, float]]] = {}
    with (out / "steady_heat_probes.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            name = row.pop("probe")
            values = {key: float(row[key]) for key in ("y [m]", "temperature [K]")}
            probes.setdefault(name, []).append(values)
    return probes, report.manifest


def _heat_flows(manifest: dict[str, Any]) -> dict[str, float]:
    return {
        e["boundary"]: e["value"]
        for e in manifest["boundary_quantities"]
        if e["name"] == "heat_flow"
    }


# -- 1: circuit board --------------------------------------------------------------------------

BOARD, COPPER, SIDE, CHIP = 1.59e-3, 70e-6, 50e-3, 7.5e-3  # m: H, t_cu, a, c
POWER, H_AIR, T_AIR = 2.0, 10.0, 298.15  # W, W/(m^2 K), K
K_IN = (390 * COPPER + 0.25 * (BOARD - COPPER)) / BOARD
K_THROUGH = BOARD / (COPPER / 390 + (BOARD - COPPER) / 0.25)


def _board_temperature(x: float, y: float, z: float, terms: int = 400) -> float:
    """The double cosine series, in K."""

    def mode(n: int, s: float) -> float:
        if n == 0:
            return CHIP / SIDE
        a = n * math.pi / SIDE
        return 2 * math.sin(a * CHIP) / (n * math.pi) * math.cos(a * s)

    along_x = [mode(m, x) for m in range(terms)]
    along_y = [mode(n, y) for n in range(terms)]
    total = 0.0
    for m in range(terms):
        for n in range(terms):
            g = math.pi / SIDE * math.sqrt((m * m + n * n) * K_IN / K_THROUGH)
            if g == 0:
                phi = (1 + H_AIR * z / K_THROUGH) / (H_AIR * (2 + H_AIR * BOARD / K_THROUGH))
            else:  # A (cosh gz + r sinh gz), divided by exp(gH)/2
                r, e = H_AIR / (K_THROUGH * g), math.exp(-2 * g * BOARD)
                up, down = (
                    (1 + r) * math.exp(g * (z - BOARD)),
                    (1 - r) * math.exp(-g * (z + BOARD)),
                )
                phi = (up + down) / (
                    K_THROUGH * g * ((1 + r) - (1 - r) * e) + H_AIR * ((1 + r) + (1 - r) * e)
                )
            total += along_x[m] * along_y[n] * phi
    return T_AIR + POWER / (4 * CHIP**2) * total


def test_circuit_board_matches_the_cosine_series(shared_dir: Path) -> None:
    assert round(K_IN, 1) == 17.4  # the values of the example's source
    assert round(K_THROUGH, 2) == 0.26
    probes, manifest = _run(EXAMPLES / "circuit_board" / "model.yaml", shared_dir / "out")
    flows = _heat_flows(manifest)
    print(f"board: {probes}, {flows}")
    matrix = manifest["anisotropic_materials"]["board"]["thermal_conductivity"]["matrix_si"]
    assert [matrix[i][i] for i in range(3)] == pytest.approx([K_IN, K_IN, K_THROUGH], rel=1e-9)
    points = {
        "component": (0.0, 0.0, BOARD),
        "below": (0.0, 0.0, 0.0),
        "edge": (SIDE, 0.0, 0.0),
    }
    for name, point in points.items():
        (row,) = probes[name]
        assert row["temperature [K]"] == pytest.approx(_board_temperature(*point), abs=0.1), name
    # The mesh leaves a scatter of some 0.03 K near the component (README), 0.1 % of its rise.
    # The quarter model gives off a quarter of the power through its two faces.
    assert flows["top"] + flows["bottom"] + flows["footprint"] == pytest.approx(0, abs=1e-6)


# -- 2: angle-ply laminate ---------------------------------------------------------------------

K_1, K_2 = 3.50, 0.79  # W/(m K), along and across the fibres
WIDTH, PLY = 4e-3, 0.5e-3  # m
K_XX, K_XY = (K_1 + K_2) / 2, (K_1 - K_2) / 2  # at +-45 degrees; K_yy = K_xx
GAUGE = 8e-3  # m, between the probes gauge_a and gauge_b


def _modes(terms: int = 2000) -> list[tuple[float, float, float]]:
    """``(b_n, lambda_n, mu_n)``: 1 = sum b_n sin(lambda_n z) on a layer."""
    modes = []
    for n in range(terms):
        wave = (2 * n + 1) * math.pi / (2 * PLY)
        modes.append((2 / (wave * PLY), wave, wave * math.sqrt(K_2 / K_XX)))
    return modes


def _effective_conductivity() -> float:
    lost = sum(b**2 / 2 * math.tanh(m * WIDTH / 2) / (m * WIDTH / 2) for b, _, m in _modes())
    return K_XX - K_XY**2 / K_XX * lost


def _theta(y: float, z: float, gradient: float) -> float:
    """The part of the temperature that varies over the section, in K."""
    total = 0.0
    for b, wave, m in _modes(200):  # sinh(m y)/cosh(m w/2) without overflow
        decay = math.exp(m * (abs(y) - WIDTH / 2)) - math.exp(-m * (abs(y) + WIDTH / 2))
        shape = math.copysign(decay / (1 + math.exp(-m * WIDTH)), y)
        total += b / m * math.sin(wave * z) * shape
    return -K_XY / K_XX * gradient * total


def _gauge(probes: dict[str, list[dict[str, float]]], flow: float) -> tuple[float, float]:
    """Mean gradient between the gauge points and the conductivity it gives, as in a bench test."""
    (a,), (b,) = probes["gauge_a"], probes["gauge_b"]
    gradient = (b["temperature [K]"] - a["temperature [K]"]) / GAUGE
    return gradient, flow / (2 * PLY * WIDTH * -gradient)


def test_laminate_matches_the_edge_effect_series(shared_dir: Path) -> None:
    probes, manifest = _run(EXAMPLES / "angle_ply_laminate" / "model.yaml", shared_dir / "out")
    flows = _heat_flows(manifest)
    gradient, effective = _gauge(probes, flows["cold"])
    print(f"laminate: k_eff {effective!r}, series {_effective_conductivity()!r}, {flows}")
    assert flows["hot"] == pytest.approx(-flows["cold"], rel=1e-8)
    assert effective == pytest.approx(_effective_conductivity(), rel=2e-3)
    assert 2 * K_1 * K_2 / (K_1 + K_2) < effective < K_XX  # one ply alone; no edges

    inner, outer = probes["inner_line"], probes["outer_line"]
    middle = 303.15  # half-way between the ends, on the axis
    for z, line in ((-PLY, inner), (PLY, outer)):
        for row in line:
            exact = middle + _theta(row["y [m]"], z, gradient)
            print(z, row, exact)
            assert row["temperature [K]"] == pytest.approx(exact, abs=5e-3)
    # The half-turn about x swaps the two layers.
    for low, high in zip(inner, reversed(outer), strict=True):
        assert low["y [m]"] == pytest.approx(-high["y [m]"], abs=1e-12)
        assert low["temperature [K]"] == pytest.approx(high["temperature [K]"], abs=5e-3)


def test_both_layers_at_plus_45_conduct_as_one_ply(
    shared_dir: Path, write_model: Callable[[str, str], Path]
) -> None:
    text = (EXAMPLES / "angle_ply_laminate" / "model.yaml").read_text(encoding="utf-8")
    minus, plus = "{e1: [1, -1, 0], e2: [1, 1, 0]}", "{e1: [1, 1, 0], e2: [-1, 1, 0]}"
    assert text.count(minus) == 1
    path = write_model("unbalanced", text.replace(minus, plus))
    probes, manifest = _run(path, shared_dir / "out")
    _, effective = _gauge(probes, _heat_flows(manifest)["cold"])
    print(f"one ply: k_eff {effective!r}")
    assert effective == pytest.approx(2 * K_1 * K_2 / (K_1 + K_2), rel=5e-3)

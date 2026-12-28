r"""Modes of cavities against closed solutions (ADR 0072, note on cavity modes).

In a box with metal walls :math:`(\omega/c)^2 = \pi^2 (m^2/a^2 + n^2/b^2 + p^2/d^2)`: one mode
if one index is zero, two if none is. With a dielectric in :math:`z < h` the modes are TE or TM to
z, with :math:`\beta_i^2 = \varepsilon_i \mu_i k^2 - k_t^2` in each part,
:math:`k_t^2 = \pi^2 (m^2/a^2 + n^2/b^2)` and :math:`l = d - h`:

.. math::

    \frac{\mu_1 \tan \beta_1 h}{\beta_1} + \frac{\mu_2 \tan \beta_2 l}{\beta_2} = 0 \quad (TE),
    \\
    \frac{\beta_1 \tan \beta_1 h}{\varepsilon_1} + \frac{\beta_2 \tan \beta_2 l}{\varepsilon_2} = 0
    \quad (TM).
"""

from __future__ import annotations

import cmath
import itertools
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from omphys.interfaces.api import run
from omphys_rf.domain.constants import EPS_0, LIGHT_SPEED, MU_0, surface_resistance

pytestmark = pytest.mark.integration

A, B, D = 1.0, 0.6, 0.8
MODEL = f"""\
schema_version: 1
name: box
geometry:
  space: 3d
  regions: [low, high]
  boundaries: [sides, ends]
  source:
    shapes:
      l: {{primitive: box, size: [{A} m, {B} m, {D / 2} m]}}
      h: {{primitive: box, size: [{A} m, {B} m, {D / 2} m], origin: [0 m, 0 m, {D / 2} m]}}
    regions: {{low: l, high: h}}
    boundaries:
      sides: [l.xmin, l.xmax, l.ymin, l.ymax, h.xmin, h.xmax, h.ymin, h.ymax]
      ends: [l.zmin, h.zmax]
mesh: {{max_size: SIZE m}}
materials:
  slab: {{regions: low, properties: {{relative_permittivity: EPS, relative_permeability: MU}}}}
  air: {{regions: high, properties: {{relative_permittivity: EPSHIGH}}}}
physics:
  box:
    type: cavity_modes
    discretization: {{degree: DEGREE}}
    boundary_conditions:
      - {{type: perfect_SIDES_conductor, boundaries: sides}}
      - {{type: perfect_ENDS_conductor, boundaries: ends}}
studies:
  main: {{steps: [{{type: eigenfrequency, modes: 10}}]}}
"""
Write = Callable[[str, str], Path]


def _modes(write: Write, name: str, **given: Any) -> tuple[list[dict[str, Any]], int]:
    values = {
        "SIZE": 0.2,
        "EPSHIGH": 1,
        "EPS": 1,
        "MU": 1,
        "DEGREE": 2,
        "SIDES": "electric",
        "ENDS": "electric",
    } | given
    text = MODEL
    for key, value in values.items():
        text = text.replace(key, str(value))
    path = write(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    return report.manifest["modes"], report.manifest["mesh"]["cells"]


def _squares(modes: list[dict[str, Any]]) -> np.ndarray:
    """``(omega / c)^2`` of the modes, in 1/m^2."""
    return np.array([(2 * math.pi * m["frequency"] / LIGHT_SPEED) ** 2 for m in modes])


def _box(count: int) -> np.ndarray:
    found = []
    for m, n, p in itertools.product(range(8), repeat=3):
        if (inside := (m > 0) + (n > 0) + (p > 0)) >= 2:
            square = math.pi**2 * ((m / A) ** 2 + (n / B) ** 2 + (p / D) ** 2)
            found += [square] * (2 if inside == 3 else 1)
    return np.array(sorted(found)[:count])


def _half_filled(eps: float, count: int, mu: float = 1) -> np.ndarray:
    half = D / 2

    def part(square: float) -> tuple[float, float]:
        """``sin(beta h) / beta`` and ``cos(beta h)``, real for either sign of ``beta^2``."""
        beta = cmath.sqrt(square) or 1e-9
        return (cmath.sin(beta * half) / beta).real, cmath.cos(beta * half).real

    found = []
    grid = np.linspace(1e-3, 60.0, 3001)
    for m, n in itertools.product(range(6), repeat=2):
        across = (math.pi * m / A) ** 2 + (math.pi * n / B) ** 2

        def te(square: float, across: float = across) -> float:
            (s1, c1), (s2, c2) = part(eps * mu * square - across), part(square - across)
            return mu * s1 * c2 + c1 * s2

        def tm(square: float, across: float = across) -> float:
            low, high = eps * mu * square - across, square - across
            (s1, c1), (s2, c2) = part(low), part(high)
            return low * s1 * c2 + eps * high * c1 * s2

        for function, there in ((te, m + n > 0), (tm, m * n > 0)):
            if not there:
                continue
            signs = np.sign([function(x) for x in grid])
            for i in np.flatnonzero(signs[:-1] != signs[1:]):
                low, high = grid[i], grid[i + 1]
                for _ in range(60):
                    middle = (low + high) / 2
                    if np.sign(function(middle)) == signs[i]:
                        low = middle
                    else:
                        high = middle
                found.append(low)
    return np.array(sorted(found)[:count])


@pytest.mark.parametrize("eps", [1, 4])
def test_ten_modes_of_a_box(eps: int, write_model: Write) -> None:
    """None missing, none extra, repeated ones as often as they are; and the rates."""
    exact = _half_filled(eps, 10) if eps != 1 else _box(10)
    for degree, last, least in ((1, 4e-2, 1.7), (2, 1e-3, 3.3)):
        errors, lengths = [], []
        for size in (0.2, 0.1):
            modes, cells = _modes(
                write_model, f"box{eps}_{degree}_{size}", EPS=eps, DEGREE=degree, SIZE=size
            )
            assert not [m for m in modes if m["frequency"] == 0]
            errors.append(np.abs(_squares(modes) / exact - 1).max())
            lengths.append(cells ** (-1 / 3))
        rate = math.log(errors[0] / errors[1]) / math.log(lengths[0] / lengths[1])
        print(f"eps {eps}, degree {degree}: largest errors {errors}, rate {rate:.2f}")
        assert errors[1] < last
        assert rate > least


def test_the_closed_solution_of_the_filled_box_without_a_dielectric() -> None:
    assert _half_filled(1, 6) == pytest.approx(_box(6), rel=1e-9)


def test_magnetic_walls_all_around(write_model: Write) -> None:
    """The dual box: same frequencies; the multiplier is free by a constant."""
    modes, _ = _modes(write_model, "dual", SIDES="magnetic", ENDS="magnetic", EPS=2, EPSHIGH=2)
    assert _squares(modes) * 2 == pytest.approx(_box(10), rel=2e-2)


def test_a_magnetic_material_in_half_of_the_box(write_model: Write) -> None:
    """``mu_r`` 3 and ``eps_r`` 2: the TE modes tell the two apart, the TM ones too."""
    exact = _half_filled(2, 10, mu=3)
    assert np.abs(_half_filled(3, 10, mu=2) / exact - 1).max() > 0.02  # not the same if swapped
    modes, _ = _modes(write_model, "magnetic", EPS=2, MU=3, SIZE=0.1)
    errors = np.abs(_squares(modes) / exact - 1)
    print(f"eps 2 and mu 3: largest error {errors.max()}")
    assert errors.max() < 2e-3


def test_the_run_says_how_well_the_mesh_resolves_each_mode(write_model: Write) -> None:
    """``cells_per_wavelength`` falls as one over the frequency; the note names the first mode."""

    def solved(name: str, size: float, degree: int) -> tuple[list[dict[str, Any]], str]:
        given = {"SIZE": size, "EPSHIGH": 1, "EPS": 4, "MU": 1, "DEGREE": degree}
        text = MODEL.replace("SIDES", "magnetic").replace("ENDS", "electric")
        for key, value in given.items():
            text = text.replace(key, str(value))
        path = write_model(name, text)
        report = run(path, path.parent / name)
        assert report.ok, [str(p) for p in report.problems]
        return report.manifest["modes"], " | ".join(report.manifest["engine"].get("notes", []))

    modes, notes = solved("fine", 0.1, 2)
    static, waves = modes[0], modes[1:]
    assert (static["flag"], static["rigid"], static["frequency"]) == ("static", False, 0)
    assert "cells_per_wavelength" not in static
    products = [m["cells_per_wavelength"] * m["frequency"] for m in waves]
    assert products == pytest.approx([products[0]] * len(waves), rel=1e-9)
    # c / 2 is the speed in the dielectric; the mean edge is between one and two max_size
    assert 1 < LIGHT_SPEED / 2 / products[0] / 0.1 < 2
    assert "too coarse" not in notes

    modes, notes = solved("coarse", 0.2, 1)
    first = next(m for m in modes[1:] if m["cells_per_wavelength"] < 22)
    assert f"too coarse for the modes from {first['frequency']:.4g} Hz up" in notes
    assert notes.count("too coarse") == 1


def test_two_separate_conductors_hold_a_static_field(
    write_model: Write, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Metal ends, magnetic sides: a uniform field at 0 Hz, then the modes of the box.

    TM to z: m and n not both zero, any p; TE: none zero. Of every mode the integral of
    ``eps |E|^2`` is 1 J.
    """
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.output import FieldOutput

    squares = []
    written = FieldOutput.write

    def write(self: FieldOutput, field: Any, at: float = 0.0) -> None:
        dx = ufl.dx(field.function_space.mesh)
        squares.append(
            [
                MPI.COMM_WORLD.allreduce(
                    fem.assemble_scalar(fem.form(field[i] ** 2 * dx)), op=MPI.SUM
                )
                for i in range(3)
            ]
        )
        written(self, field, at)

    monkeypatch.setattr(FieldOutput, "write", write)
    modes, _ = _modes(write_model, "plates", SIDES="magnetic", EPS=3, EPSHIGH=3)
    exact = []
    for m, n, p in itertools.product(range(6), repeat=3):
        if m + n > 0:
            square = math.pi**2 * ((m / A) ** 2 + (n / B) ** 2 + (p / D) ** 2)
            exact += [square] * (1 + (m > 0 and n > 0 and p > 0))
    assert [m["frequency"] == 0 for m in modes] == [True] + [False] * 9
    assert _squares(modes[1:]) * 3 == pytest.approx(sorted(exact)[:9], rel=2e-2)
    energies = 3 * EPS_0 * np.array(squares)
    assert energies.sum(axis=1) == pytest.approx([1.0] * 10, rel=1e-6)
    assert energies[0] == pytest.approx([0, 0, 1], abs=1e-9)


def test_modes_around_a_frequency(write_model: Write) -> None:
    exact = np.sqrt(_box(40)) * LIGHT_SPEED / (2 * math.pi)
    wanted = 0.5 * (exact[5] + exact[6])
    text = MODEL.replace("modes: 10", f"modes: 3, around: {wanted} Hz")
    for key, value in (("SIZE", 0.15), ("EPSHIGH", 1), ("EPS", 1), ("MU", 1), ("DEGREE", 2)):
        text = text.replace(key, str(value))
    text = text.replace("SIDES", "electric").replace("ENDS", "electric")
    path = write_model("around", text)
    report = run(path, path.parent / "around")
    assert report.ok, [str(p) for p in report.problems]
    nearest = sorted(sorted(exact, key=lambda f: abs(f**2 - wanted**2))[:3])
    assert [m["frequency"] for m in report.manifest["modes"]] == pytest.approx(nearest, rel=5e-3)


COPPER = 5.8e7  # S/m


def _solved(write: Write, name: str, text: str, **given: Any) -> tuple[list[dict[str, Any]], str]:
    values = {"SIZE": 0.1, "EPSHIGH": 1, "EPS": 1, "MU": 1, "DEGREE": 2} | given
    for key, value in values.items():
        text = text.replace(key, str(value))
    path = write(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    return report.manifest["modes"], " | ".join(report.manifest["engine"].get("notes", []))


def _metal(walls: str) -> str:
    return MODEL.replace(
        "{type: perfect_SIDES_conductor, boundaries: sides}",
        f"{{type: surface_impedance, boundaries: sides, {walls}}}",
    ).replace(
        "{type: perfect_ENDS_conductor, boundaries: ends}",
        f"{{type: surface_impedance, boundaries: ends, {walls}}}",
    )


def _quality_of_a_box(
    sizes: tuple[float, float, float], m: int, p: int, metal: float, *, ends: bool = True
) -> float:
    """The closed Q of the mode with the field along ``b`` and ``m, p`` half waves in ``a, d``.

    ``E = sin(m pi x / a) sin(p pi z / d)``: the energy and the squares of H on the six walls,
    or on the four without those in ``z``.
    """
    a, b, d = sizes
    kx, kz = m * math.pi / a, p * math.pi / d
    omega = LIGHT_SPEED * math.hypot(kx, kz)
    upright = 2 * b * (kx**2 * d / 2 + ends * kz**2 * a / 2)  # x = 0, a and z = 0, d
    flat = 2 * (kx**2 + kz**2) * a * d / 4  # y = 0, b
    lost = surface_resistance(omega, metal) / (omega * MU_0) ** 2 * (upright + flat)
    return omega * EPS_0 * a * b * d / 4 / lost


def test_the_closed_quality_factor_of_a_copper_box() -> None:
    """The textbook formula of TE101, D. M. Pozar, Microwave Engineering, section 6.3."""
    a, b, d = A, B, D
    k = math.pi * math.hypot(1 / a, 1 / d)
    eta = math.sqrt(MU_0 / EPS_0)
    resistance = surface_resistance(LIGHT_SPEED * k, COPPER)
    textbook = (k * a * d) ** 3 * b * eta / (2 * math.pi**2 * resistance)
    textbook /= 2 * a**3 * b + 2 * b * d**3 + a**3 * d + a * d**3
    assert _quality_of_a_box((a, b, d), 1, 1, COPPER) == pytest.approx(textbook, rel=1e-4)


def test_quality_factor_of_a_copper_box(write_model: Write) -> None:
    """TE101 and the other modes with one index zero, which are alone at their frequency."""
    exact: dict[float, float] = {}
    for i, j in itertools.product(range(1, 4), repeat=2):
        for sizes in ((A, B, D), (B, A, D), (A, D, B)):
            frequency = LIGHT_SPEED / 2 * math.hypot(i / sizes[0], j / sizes[2])
            exact[frequency] = _quality_of_a_box(sizes, i, j, COPPER)
    text = _metal(f"electrical_conductivity: {COPPER} S/m").replace("modes: 10", "modes: 3")
    largest = {}
    for degree, size in ((1, 0.1), (1, 0.05), (2, 0.2), (2, 0.1)):
        modes, notes = _solved(
            write_model, f"copper{degree}_{size}", text, DEGREE=degree, SIZE=size
        )
        errors = []
        for mode in modes:
            near = min(exact, key=lambda f: abs(f - mode["frequency"]))
            errors.append(mode["quality_factor"] / exact[near] - 1)
            assert mode["wall_quality_factor"] == mode["quality_factor"]
            assert "dielectric_quality_factor" not in mode
        print(f"degree {degree}, size {size}: Q {modes[0]['quality_factor']:.0f}, errors {errors}")
        assert "surface resistance" in notes
        largest[degree, size] = max(abs(e) for e in errors)
    assert largest[1, 0.05] < min(7e-3, largest[1, 0.1] / 2)
    assert largest[2, 0.1] < min(1.5e-3, largest[2, 0.2] / 5)

    ends = "{type: perfect_electric_conductor, boundaries: ends}"
    some = MODEL.replace("{type: perfect_ENDS_conductor, boundaries: ends}", ends).replace(
        "{type: perfect_SIDES_conductor, boundaries: sides}",
        f"{{type: surface_impedance, boundaries: sides, electrical_conductivity: {COPPER} S/m}}",
    )
    modes, _ = _solved(write_model, "some", some.replace("modes: 10", "modes: 1"))
    alone = _quality_of_a_box((A, B, D), 1, 1, COPPER, ends=False)
    print(f"perfect ends: {modes[0]['quality_factor'] / alone - 1}")
    assert modes[0]["quality_factor"] == pytest.approx(alone, rel=1.5e-3)


def test_quality_factor_of_a_filled_box(write_model: Write) -> None:
    """Whatever the mode: ``eps / eps''`` and ``omega eps / sigma``; the inverses add up."""
    text = MODEL.replace("SIDES", "electric").replace("ENDS", "electric")
    slab = "relative_permeability: MU"
    lossy = text.replace(slab, f"{slab}, dielectric_loss: 4e-3, electrical_conductivity: 1e-5 S/m")
    air = "{relative_permittivity: EPSHIGH"
    lossy = lossy.replace(air, f"{air}, dielectric_loss: 4e-3, electrical_conductivity: 1e-5 S/m")
    modes, notes = _solved(write_model, "filled", lossy, SIZE=0.2, EPS=2, EPSHIGH=2)
    for mode in modes:
        inverse = 2e-3 + 1e-5 / (2 * math.pi * mode["frequency"] * 2 * EPS_0)
        assert mode["quality_factor"] == pytest.approx(1 / inverse, rel=1e-9)
        assert mode["dielectric_quality_factor"] == mode["quality_factor"]
        assert "wall_quality_factor" not in mode
    assert "some modes share a frequency" in notes  # TE and TM with no index zero

    both = _metal(f"electrical_conductivity: {COPPER} S/m").replace(
        slab, f"{slab}, dielectric_loss: 1e-4"
    )
    modes, _ = _solved(write_model, "both", both.replace("modes: 10", "modes: 2"), SIZE=0.2)
    for mode in modes:
        parts = 1 / mode["wall_quality_factor"] + 1 / mode["dielectric_quality_factor"]
        assert 1 / mode["quality_factor"] == pytest.approx(parts)

    modes, _ = _solved(write_model, "none", text.replace("modes: 10", "modes: 2"), SIZE=0.2)
    assert not [m for m in modes if "quality_factor" in m]


def test_where_the_quality_factor_does_not_hold(write_model: Write) -> None:
    text = _metal("electrical_conductivity: 100 S/m, thickness: 5 mm")
    modes, notes = _solved(write_model, "poor", text.replace("modes: 10", "modes: 2"), SIZE=0.2)
    assert modes[0]["quality_factor"] < 100
    assert "wall sides is thinner than 3 skin depths" in notes
    assert notes.count("the losses are not small") == 1
    # 100 omega eps_0 is 1.33 S/m at the first mode and 1.74 S/m at the second one
    text = _metal("electrical_conductivity: 1.5 S/m")
    modes, notes = _solved(write_model, "earth", text.replace("modes: 10", "modes: 2"), SIZE=0.2)
    assert f"wall ends is not a good conductor at {modes[1]['frequency']:.4g} Hz" in notes

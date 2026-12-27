"""Eigenvalue steps of the mixed u-p form (ADR 0051, PR 6; ADR 0037).

The pressure has no inertia and no geometric stiffness: its rows and columns of ``M`` and
``K_sigma`` are zero, which puts eigenvalues at infinity that must not show up as modes.

- Incompressible square and cube with sides that slide freely (zero normal displacement):
  only the shear waves are left, ``omega^2 = (mu / rho) pi^2 (l^2 + m^2 + n^2)`` with as many
  independent divergence-free polarisations as the indices allow. The whole list, copies
  included, says that no mode is missing and none is spurious; rate 4 of ``omega^2`` (P2).
  The constant pressure is undetermined there (``K - s M`` is singular for every ``s``).
- The same square at nu = 0.4999, where P1 displacements lock (first ``omega^2`` far too
  high), and at nu = 0.3, where the mixed form gives the modes of the displacement form.
- Incompressible square held on every side: the Stokes eigenvalue problem, whose first
  eigenvalue on the unit square is 52.344691168 (reference value in Gedicke and Khan,
  *Arnold-Winther mixed finite elements for Stokes eigenvalue problems*, arXiv:1712.06816).
- Fixed-free column in plane strain: load factors and prestressed frequencies against the
  P2 displacement form at nu = 0.3, against Euler at nu = 0.5, the two paths against each
  other, and the incompressible neo-Hookean (tangent at the solution) against the linear form.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

STOKES = 52.344691168  # first eigenvalue on the unit square, mu / rho = 1

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [body]
  boundaries: [{names}]
  source: {{primitive: {primitive}, size: {size}, sides: {sides}}}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: body
    properties: {{youngs_modulus: {e!r} Pa, poissons_ratio: {nu}, density: 1 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    options: {{{options}}}
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
studies:
  modes:
    steps:
{steps}
"""

PLANE = {"left": "xmin", "right": "xmax", "bottom": "ymin", "top": "ymax"}
SOLID = {**PLANE, "back": "zmin", "front": "zmax"}
MIXED = "formulation: mixed"
SLIDING = [
    f"{{type: prescribed_displacement, boundaries: [{a}, {b}], displacement_{axis}: 0 m}}"
    for a, b, axis in (("left", "right", "x"), ("bottom", "top", "y"), ("back", "front", "z"))
]
HELD = ["{type: fixed, boundaries: [left, right, bottom, top]}"]


def _solve(
    write_model: Callable[[str, str], Path],
    out: Path,
    name: str,
    *,
    nu: float,
    h: float,
    conditions: list[str],
    steps: list[str],
    options: str = MIXED,
    degree: int = 2,
    size: tuple[float, ...] = (1, 1),
) -> Any:
    """Run a box with shear modulus 1 Pa and density 1 kg/m^3."""
    sides = SOLID if len(size) == 3 else PLANE
    text = MODEL.format(
        name=name,
        space=f"{len(size)}d",
        names=", ".join(sides),
        primitive="box" if len(size) == 3 else "rectangle",
        size="[" + ", ".join(f"{s} m" for s in size) + "]",
        sides="{" + ", ".join(f"{k}: {v}" for k, v in sides.items()) + "}",
        h=h,
        e=2 * (1 + nu),
        nu=nu,
        options=options,
        degree=degree,
        conditions="\n".join(f"      - {c}" for c in conditions),
        steps="\n".join(f"      - {s}" for s in steps),
    )
    report = run(write_model(name, text), out / name)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    assert all(mode.residual < 1e-6 for mode in report.result.modes)
    return report


def _values(report: Any, step: int = 1) -> list[float]:
    return [mode.eigenvalue for mode in report.result.modes if mode.step == step]


def _modes(count: int, more: str = "") -> str:
    return f"{{type: eigenfrequency, modes: {count}{more}}}"


@pytest.mark.parametrize("nu", [0.5, 0.4999])
def test_sliding_square_has_the_shear_waves_only(
    write_model: Callable[[str, str], Path], shared_dir: Path, nu: float
) -> None:
    exact = [math.pi**2 * s for s in (2, 5, 5, 8, 10, 10, 13, 13)]
    errors = []
    for h in (0.2, 0.1):
        name = f"square_{nu}_{h}".replace(".", "")
        report = _solve(
            write_model, shared_dir, name, nu=nu, h=h, conditions=SLIDING[:2], steps=[_modes(8)]
        )
        found = _values(report)
        assert len(found) == len(exact)
        errors.append([f / e - 1 for f, e in zip(found, exact, strict=True)])
    print(f"sliding square, nu {nu}: relative errors of omega^2 {errors}")
    assert max(abs(e) for e in errors[1]) < 2e-3
    rate = math.log2(errors[0][0] / errors[1][0])
    print(f"rate of the first omega^2: {rate}")
    assert 3.5 < rate < 4.6


def test_sliding_cube_keeps_every_polarisation(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    report = _solve(
        write_model,
        shared_dir,
        "cube",
        nu=0.5,
        h=0.25,
        conditions=SLIDING,
        steps=[_modes(5)],
        size=(1, 1, 1),
    )
    exact = [math.pi**2 * s for s in (2, 2, 2, 3, 3)]
    print(f"sliding cube: {_values(report)}, exact {exact}")
    assert _values(report) == pytest.approx(exact, rel=2e-2)


def test_displacement_form_agrees_at_low_ratio_and_locks_near_one_half(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    def square(name: str, nu: float, **more: Any) -> list[float]:
        steps = [_modes(6)]
        return _values(
            _solve(
                write_model,
                shared_dir,
                name,
                nu=nu,
                h=0.1,
                conditions=SLIDING[:2],
                steps=steps,
                **more,
            )
        )

    plain = "formulation: displacement"
    assert square("mixed_03", 0.3) == pytest.approx(
        square("displacement_03", 0.3, options=plain), rel=1e-3
    )
    exact = 2 * math.pi**2
    locked = square("locked", 0.4999, options=plain, degree=1)[0]
    print(f"nu 0.4999, P1 displacement: first omega^2 {locked / exact} of the exact one")
    assert locked > 1.3 * exact


def test_held_square_against_the_stokes_eigenvalue(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors = []
    for h in (0.2, 0.1):
        name = f"held_{h}".replace(".", "")
        report = _solve(
            write_model,
            shared_dir,
            name,
            nu=0.5,
            h=h,
            conditions=HELD,
            steps=[_modes(3, ", normalization: max")],
        )
        errors.append(_values(report)[0] / STOKES - 1)
    print(f"held square: relative errors {errors}, rate {math.log2(errors[0] / errors[1])}")
    assert 0 < errors[1] < 5e-4
    assert math.log2(errors[0] / errors[1]) > 3.3


def test_mode_file_holds_the_displacement_scaled_by_its_own_values(
    write_model: Callable[[str, str], Path], shared_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx import eigen

    largest: list[float] = []

    class Kept(eigen.FieldOutput):  # type: ignore[misc, name-defined]
        def write(self, u: Any, time: float = 0.0) -> None:
            assert u.function_space.num_sub_spaces == 2  # ux and uy, not (u, p)
            assert u.function_space.element.basix_element.degree == 2
            largest.append(u.function_space.mesh.comm.allreduce(u.x.array.max(), op=MPI.MAX))
            super().write(u, time)

    monkeypatch.setattr(eigen, "FieldOutput", Kept)
    _solve(
        write_model,
        shared_dir,
        "largest",
        nu=0.5,
        h=0.2,
        conditions=HELD,
        steps=[_modes(3, ", normalization: max")],
    )
    assert largest == pytest.approx([1.0] * 3, abs=1e-12)


LENGTH = 10.0  # m, column of unit thickness
PRESSURE = 1e-3  # Pa, axial compression
COLUMN = [
    "{type: fixed, boundaries: left}",
    f"{{type: traction, boundaries: right, traction_x: -{PRESSURE} Pa}}",
]


def _column(
    write_model: Callable[[str, str], Path], out: Path, name: str, nu: float, options: str
) -> Any:
    steps = ["{type: stationary}", _modes(2, ", prestress: previous")]
    if "neo" not in options:  # its modes need the tangent at a solution
        steps += [_modes(2), "{type: buckling, modes: 2}"]
    return _solve(
        write_model,
        out,
        name,
        nu=nu,
        h=0.5,
        conditions=COLUMN,
        steps=steps,
        options=options,
        size=(LENGTH, 1),
    )


def test_column_buckling_and_prestressed_modes(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    mixed = _column(write_model, shared_dir, "column_mixed", 0.3, MIXED)
    plain = _column(write_model, shared_dir, "column_plain", 0.3, "formulation: displacement")
    for step in (2, 3, 4):
        print(f"nu 0.3, step {step}: mixed {_values(mixed, step)}, P2 {_values(plain, step)}")
        assert _values(mixed, step) == pytest.approx(_values(plain, step), rel=2e-3)

    half = _column(write_model, shared_dir, "column_half", 0.5, MIXED)
    bending = 2 * 1.5 / (1 - 0.5**2) / 12  # E / (1 - nu^2) I, N m^2 per metre of depth
    euler = math.pi**2 * bending / (4 * LENGTH**2) / PRESSURE
    factor = _values(half, 4)[0]
    free, loaded = _values(half, 3)[0], _values(half, 2)[0]
    beam = (1.8751040687 / LENGTH) ** 4 * bending
    print(f"nu 0.5: load factor {factor}, Euler {euler}; omega^2 {free}, beam {beam}")
    assert factor == pytest.approx(euler, rel=1e-2)
    assert free == pytest.approx(beam, rel=1e-2)

    rubber = "material_model: incompressible_neo_hookean, formulation: mixed"
    tangent = _column(write_model, shared_dir, "column_rubber", 0.5, rubber)
    print(f"prestressed omega^2: linear {loaded}, neo-Hookean {_values(tangent, 2)[0]}")
    assert loaded == pytest.approx(free * (1 - 1 / factor), rel=2e-2)
    assert _values(tangent, 2)[0] == pytest.approx(loaded, rel=1e-2)


def test_buckling_of_the_mixed_neo_hookean_is_refused(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    with pytest.raises(AssertionError, match="buckling step does not take material_model"):
        _solve(
            write_model,
            shared_dir,
            "rubber_buckling",
            nu=0.5,
            h=0.5,
            conditions=COLUMN,
            steps=["{type: stationary}", "{type: buckling, modes: 1}"],
            options="material_model: incompressible_neo_hookean, formulation: mixed",
            size=(LENGTH, 1),
        )

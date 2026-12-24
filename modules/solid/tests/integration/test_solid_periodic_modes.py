"""Natural frequencies of a periodic elastic strip, and its modal masses (ADR 0052, rest of PR 4).

``[0, L] x [0, H]`` in plane strain, tied from x = 0 to x = L, on rollers at y = 0 and H
(``u_y = 0``, no shear). The modes are plane waves with ``p = 2 pi m / L`` (periodic) or
``(2m - 1) pi / L`` (antiperiodic) along x and ``q = n pi / H`` across:

- pressure waves, ``omega^2 = c_p^2 (p^2 + q^2)``, n = 0, 1, ..., without p = q = 0;
- shear waves, ``omega^2 = c_s^2 (p^2 + q^2)``, n = 1, 2, ...;
- the rigid translation along x (periodic only).

Each p > 0 counts twice. The whole list is compared in order. Modal masses: the rigid
mode has all the mass along x and the others none; with an antiperiodic
constraint they are not given. The modes written satisfy the constraint and
``phi^T M phi = 1`` with the mass of the whole field. Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")

LENGTH, HEIGHT = 1.0, 0.6  # m
E, NU, RHO = 1000.0, 0.3, 10.0  # Pa, dimensionless, kg/m^3
SHEAR = E / (2 * (1 + NU)) / RHO  # c_s^2, m^2/s^2
PRESSURE = SHEAR * 2 * (1 - NU) / (1 - 2 * NU)  # c_p^2, m^2/s^2
COUNT = 14

MODEL = f"""\
schema_version: 1
name: strip
geometry:
  space: 2d
  regions: [strip]
  boundaries: [left, right, bottom, top]
  source:
    primitive: rectangle
    size: [{LENGTH} m, {HEIGHT} m]
    sides: {{left: xmin, right: xmax, bottom: ymin, top: ymax}}
mesh: {{max_size: @H@ m}}
constraints:
  tie:
    type: periodic
    source: left
    target: right
    translation: [{LENGTH} m, 0 m]
    antiperiodic: @ANTI@
materials:
  m:
    regions: strip
    properties: {{youngs_modulus: {E} Pa, poissons_ratio: {NU}, density: {RHO} kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    discretization: {{degree: 2}}
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: [bottom, top], displacement_y: 0 m}}
studies:
  modes: {{steps: [{{type: eigenfrequency, modes: {COUNT}, normalization: @NORM@}}]}}
"""


def _exact(antiperiodic: bool) -> list[float]:
    """Return the first ``omega^2``, in 1/s^2, with their multiplicity."""
    values = [] if antiperiodic else [0.0]
    for m in range(1 if antiperiodic else 0, 10):
        along = (2 * m - 1 if antiperiodic else 2 * m) * math.pi / LENGTH
        for n in range(10):
            total = along**2 + (n * math.pi / HEIGHT) ** 2
            times = 2 if along else 1
            if total:
                values += [PRESSURE * total] * times
            if n:
                values += [SHEAR * total] * times
    return sorted(values)[:COUNT]


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Copies of the modes written, on the field's own space."""
    from omphys.infrastructure.fenicsx import eigen

    seen: list[Any] = []

    class Kept(eigen.FieldOutput):  # type: ignore[misc, name-defined]
        def write(self, u: Any, time: float = 0.0) -> None:
            seen.append(u.copy())
            super().write(u, time)

    monkeypatch.setattr(eigen, "FieldOutput", Kept)
    return seen


def _side(u: Any, x: float) -> dict[float, Any]:
    """Values of ``u`` at the nodes of a side, by height, from every process."""
    import numpy as np

    space = u.function_space
    owned = space.dofmap.index_map.size_local
    nodes = space.tabulate_dof_coordinates()[:owned]
    values = u.x.array[: 2 * owned].reshape(-1, 2)
    at = np.flatnonzero(np.isclose(nodes[:, 0], x))
    found: dict[float, Any] = {}
    for part in space.mesh.comm.allgather({round(float(nodes[i, 1]), 9): values[i] for i in at}):
        found.update(part)
    return found


@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
def test_every_wave_with_its_multiplicity(
    antiperiodic: bool,
    written: list[Any],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    exact = _exact(antiperiodic)
    errors = []
    for h in (0.1, 0.05):
        text = MODEL.replace("@H@", str(h)).replace("@ANTI@", str(antiperiodic).lower())
        name = f"waves_{h}"
        written.clear()
        report = run(write_model(name, text.replace("@NORM@", "mass")), shared_dir / name)
        assert report.ok, [str(p) for p in report.problems]
        assert report.result is not None
        modes = report.result.modes
        assert len(modes) == COUNT
        gaps = [abs(m.eigenvalue - b) for m, b in zip(modes, exact, strict=True)]
        errors.append(max(gaps) / exact[-1])
    order = math.log2(errors[0] / errors[1])
    print(f"elastic strip, antiperiodic {antiperiodic}: errors {errors}, order {order:.2f}")
    assert errors[1] < 1e-3
    assert order > 3.5

    comm = MPI.COMM_WORLD
    sign = -1 if antiperiodic else 1
    dx = ufl.dx(domain=written[0].function_space.mesh)
    gram = np.array(
        [
            [
                comm.allreduce(fem.assemble_scalar(fem.form(RHO * ufl.inner(a, b) * dx)))
                for b in written
            ]
            for a in written[:4]
        ]
    )
    assert np.allclose(gram, np.eye(4, COUNT), atol=1e-8)
    for mode in written:
        near, far = _side(mode, 0.0), _side(mode, LENGTH)
        assert near.keys() == far.keys() and len(near) > 4
        assert max(abs(far[y] - sign * near[y]).max() for y in near) < 1e-10

    notes = " ".join(report.manifest["engine"].get("notes", []))
    if antiperiodic:
        assert all(m.modal_mass is None for m in modes)
        assert "no participation factors" in notes
        for entry in report.manifest["modes"]:  # not available, never zero
            assert "rotated or antiperiodic" in entry["modal_mass_note"]
            assert not any(key.startswith("effective_mass") for key in entry)
        return
    mass = RHO * LENGTH * HEIGHT  # kg/m
    assert "no participation factors" not in notes
    assert "modal_mass_note" not in report.manifest["modes"][0]
    assert modes[0].zero
    assert modes[0].modal_mass.effective[0] == pytest.approx(mass, rel=1e-9)
    assert modes[0].modal_mass.free[0] == pytest.approx(mass, rel=1e-9)
    assert modes[0].modal_mass.total == pytest.approx(mass, rel=1e-9)
    assert max(m.modal_mass.effective[0] for m in modes[1:]) < 1e-9 * mass


@pytest.mark.parametrize("antiperiodic", [False, True], ids=["periodic", "antiperiodic"])
def test_the_largest_value_counts_the_target_nodes(
    antiperiodic: bool,
    written: list[Any],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    from mpi4py import MPI

    text = MODEL.replace("@H@", "0.1").replace("@ANTI@", str(antiperiodic).lower())
    report = run(write_model("largest", text.replace("@NORM@", "max")), shared_dir / "largest")
    assert report.ok, [str(p) for p in report.problems]
    for mode in written:
        size = MPI.COMM_WORLD.allreduce(float(abs(mode.x.array).max()), op=MPI.MAX)
        assert size == pytest.approx(1.0, abs=1e-12)

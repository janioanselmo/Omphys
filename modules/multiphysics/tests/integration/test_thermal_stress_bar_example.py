"""The example ``examples/multiphysics/thermal_stress_bar`` against its closed form (README).

A steel bar heated uniformly by 100 K between two rigid walls, in plane stress
on a smooth floor: sigma_xx = -E alpha dT everywhere, the walls push with
E alpha dT times the height, and the top rises by (1 + nu) alpha dT H.
The fields are linear, so P2 reproduces them to round-off.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLE = (
    Path(__file__).parents[4] / "examples" / "multiphysics" / "thermal_stress_bar" / "model.yaml"
)


def test_restrained_bar_matches_minus_e_alpha_delta_t(
    shared_dir: Path, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    from mpi4py import MPI

    e, nu, alpha, delta_t, height = 200e9, 0.3, 12e-6, 100.0, 0.05
    path = shared_dir / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        shutil.copy(EXAMPLE, path)
    MPI.COMM_WORLD.barrier()
    out = shared_dir / "out"
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    forces = {
        (q.name, q.boundary): q.value
        for q in report.result.boundary_quantities
        if q.physics == "solid"
    }
    stress = e * alpha * delta_t
    assert forces[("reaction_force_x", "left")] == pytest.approx(stress * height, rel=1e-9)
    assert forces[("reaction_force_x", "right")] == pytest.approx(-stress * height, rel=1e-9)
    mises = next(
        f for f in report.result.fields if f.physics == "solid" and f.name == "von_mises_stress"
    )
    assert mises.minimum == pytest.approx(stress, rel=1e-9)
    assert mises.maximum == pytest.approx(stress, rel=1e-9)
    rows = {r["probe"]: r for r in probe_rows(out / "steady_solid_probes.csv")}
    rise = (1 + nu) * alpha * delta_t * height
    assert float(rows["top_end"]["displacement[1] [m]"]) == pytest.approx(rise, rel=1e-9)
    assert float(rows["middle"]["displacement[1] [m]"]) == pytest.approx(rise / 2, rel=1e-9)
    assert abs(float(rows["middle"]["displacement[0] [m]"])) < 1e-12

"""The example ``examples/bio/muscle_slab`` against the closed form of its README.

Muscle from the tissue library (``bio/muscle``), blood parameters of ``bio/blood``:
``theta = T - T_eq`` is ``A cosh(m (L - x))`` with ``m^2 = omega_b rho_b c_b / k`` and
``A = h theta_inf / (h cosh(mL) + k m sinh(mL))``. P2 on 0.5 mm cells matches it to
round-off at the probes; the consistent surface heat flow equals ``h (T_s - T_inf)``.
"""

from __future__ import annotations

import math
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[4]
EXAMPLE = ROOT / "examples" / "bio" / "muscle_slab" / "model.yaml"


def test_muscle_slab_matches_the_closed_form(
    shared_dir: Path, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    from mpi4py import MPI

    k, omega, q_met = 0.495, 4.725e-4, 951.3  # bio/muscle
    rho_b, c_b, t_a = 1060.0, 3617.0, 310.15  # physics parameters
    length, h, t_inf = 0.03, 10.0, 298.15
    h_v = omega * rho_b * c_b
    m = math.sqrt(h_v / k)
    t_eq = t_a + q_met / h_v
    amplitude = h * (t_inf - t_eq) / (h * math.cosh(m * length) + k * m * math.sinh(m * length))

    path = shared_dir / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        shutil.copy(EXAMPLE, path)
    MPI.COMM_WORLD.barrier()
    report = run(path, shared_dir / "out", [ROOT / "data" / "materials"])
    assert report.ok, [str(p) for p in report.problems]
    rows = probe_rows(shared_dir / "out" / "steady_tissue_probes.csv")
    across = [r for r in rows if r["probe"] == "across"]
    assert len(across) == 31
    for row in across:
        x = float(row["x [m]"])
        exact = t_eq + amplitude * math.cosh(m * (length - x))
        assert float(row["temperature [K]"]) == pytest.approx(exact, abs=1e-6)
    surface = t_eq + amplitude * math.cosh(m * length)
    assert surface - 273.15 == pytest.approx(34.2632, abs=1e-4)  # README
    flows = {
        e["boundary"]: e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "heat_flow"
    }
    assert flows["surface"] == pytest.approx(h * (surface - t_inf), rel=1e-6)  # 92.63 W/m^2
    assert report.manifest["physics"]["tissue"]["parameters"]["blood_density"] == {
        "value": pytest.approx(1060.0),
        "unit": "kg/m^3",
    }

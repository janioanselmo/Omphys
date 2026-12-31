"""The example ``examples/bio/rf_ablation``: Joule with sigma(T), Pennes and Arrhenius damage.

No closed form covers the coupled, nonlinear ablation, so the run is checked
against what must hold whatever the mesh:

- **Kirchhoff:** the current leaving the active tip comes back through the
  grounded faces (the shaft and the axis carry none), to the solver's tolerance;
- **Joule power = U I:** the coupling's ``joule_power`` (the volume integral
  of sigma(T) |grad V|^2) equals the tip voltage times its current, the discrete
  energy identity of the Galerkin solution;
- **sigma(T) in its range:** the tissue stays between 37 °C and 100 °C, where
  the two-point table is the line sigma_0 (1 + alpha (T - T_0)) and no water boils;
- **a lesion:** the damage reaches Omega >= 1 around the tip and the lesion
  volume lies between half the volume heated above 60 °C beside the tip and a
  tenth of the liver.

The peak temperature and the lesion are also held to those of an independent program with its mesh
and time step converged (``benchmarks/validation/rf_ablation_reference``).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[4]
EXAMPLE = ROOT / "examples" / "bio" / "rf_ablation"
VOLTAGE = 22.0  # V, model.yaml
CONVERGED_PEAK = 89.434  # degC, results_ngsolve.json
CONVERGED_LESION = 675.71e-9  # m^3


def test_rf_ablation_example(
    shared_dir: Path, probe_rows: Callable[[Path], list[dict[str, str]]]
) -> None:
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        for name in ("model.yaml", "liver.step"):
            shutil.copy(EXAMPLE / name, shared_dir / name)
    MPI.COMM_WORLD.barrier()
    report = run(shared_dir / "model.yaml", shared_dir / "out", [ROOT / "data" / "materials"])
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None

    final = 120.0
    currents = {
        e["boundary"]: e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "current" and e["time"] == pytest.approx(final)
    }
    tip = -currents["active_tip"]  # A, into the tissue
    returned = currents["side"] + currents["bottom"] + currents["top"]
    print(f"tip current {tip:.6g} A, returned {returned:.6g} A")
    assert tip > 0
    assert returned == pytest.approx(tip, rel=1e-6)

    [coupling] = report.result.info["coupling"]
    power = {q["region"]: q["value"] for q in coupling["quantities"] if q["name"] == "joule_power"}
    print(f"Joule power {power[None]:.6g} W, U I {VOLTAGE * tip:.6g} W")
    assert power[None] == pytest.approx(VOLTAGE * tip, rel=1e-6)

    fields = {e["name"]: e for e in report.manifest["fields"] if e.get("time") == final}
    t_max = fields["temperature"]["max"] - 273.15
    print(f"max temperature {t_max:.2f} degC, max damage {fields['thermal_damage']['max']:.4g}")
    assert fields["temperature"]["min"] == pytest.approx(310.15, abs=1e-6)
    assert t_max == pytest.approx(CONVERGED_PEAK, abs=0.25)  # 0.11 K below it
    assert fields["thermal_damage"]["max"] > 1.0

    [lesion] = [
        e["value"]
        for e in report.manifest["region_quantities"]
        if e["name"] == "lesion_volume" and e["region"] is None and e["time"] == final
    ]
    rows = probe_rows(shared_dir / "out" / "ablation_tissue_probes.csv")
    across = sorted(
        (float(r["r [m]"]), float(r["temperature [K]"]))
        for r in rows
        if r["probe"] == "across" and float(r["time [s]"]) == pytest.approx(final)
    )
    hot = max(r for r, t in across if t >= 333.15)  # radius of 60 degC beside the tip
    core = 3.14159 * (hot**2 - 0.00075**2) * 0.010  # m^3, along the 10 mm active tip
    liver = 3.14159 * (0.02**2 * 0.04 - 0.00075**2 * 0.025)
    print(f"lesion {lesion * 1e6:.4f} cm^3; 60 degC at r = {hot * 1e3:.2f} mm")
    assert 0.5 * core < lesion < 0.1 * liver
    assert lesion == pytest.approx(CONVERGED_LESION, rel=0.01)  # within 0.5 % on two meshes

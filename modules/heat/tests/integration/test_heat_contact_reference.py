"""Cross-comparison of a contact resistance with a reference solution (ADR 0020, class 2).

Runs ``benchmarks/validation/heat_contact_reference/model.yaml`` (copper block in a steel
plate, ``R_c = 2e-4 m^2 K/W`` on the faces they share; P2, 4 mm, stationary and 300 s of
warm-up) and compares the manifest with an independent reference solution, read with the
case's own ``compare.py`` from the private tables ``reference/*.local.csv`` (not
distributed: the test is skipped without them). The reference is its finest mesh.

Measured on 2026-12-09 (case README), Omphys P2 4 mm - reference: contact flow +1.8e-5 W of
19.236 W stationary (the reference's own mesh spread 8.2e-6 W) and -8.0e-5 W at 299.5 s;
jump between the two points 0.5 mm on each side of the face -0.0023 K of 11.2 K; ``cold``
and ``top`` 3.4e-5 W stationary and up to 5.0e-4 W at 299.5 s (also on finer meshes: the
reference's side, supposition). The tolerances below are two to five times that.
"""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

from omphys.interfaces.api import run

CASE = Path(__file__).parents[4] / "benchmarks" / "validation" / "heat_contact_reference"
TABLES = ("stationary", "transient")
pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not all((CASE / "reference" / f"{table}.local.csv").is_file() for table in TABLES),
        reason="private reference tables not available (reference/*.local.csv)",
    ),
]

FLOW_TOLERANCE = 3e-4  # W, of about 20 W
TRANSIENT_OUTER_TOLERANCE = 1e-3  # W, cold and top at 299.5 s
POINT_TOLERANCE = {  # K; steel_corner is 1 mm from the re-entrant edge (Omphys +0.036 K)
    "copper_centre": 0.01,
    "copper_corner": 0.01,
    "steel_corner": 0.1,
    "plate_middle": 0.002,
    "copper_face": 0.01,
    "steel_face": 0.01,
}


def _compare() -> ModuleType:
    """Import the case's ``compare.py`` (a script, not a package)."""
    spec = importlib.util.spec_from_file_location("heat_contact_compare", CASE / "compare.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up
    spec.loader.exec_module(module)
    return module


def test_contact_matches_reference(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    compare = _compare()
    text = (CASE / "model.yaml").read_text(encoding="utf-8")
    step = (CASE.parent / "heat_plate_reference" / "plate.step").as_posix()
    text = text.replace("cad: ../heat_plate_reference/plate.step", f"cad: {step}")
    report = run(
        write_model("heat_contact_reference", text), shared_dir / "heat_contact_reference"
    )
    assert report.ok, [str(p) for p in report.problems]
    finest, _ = compare.stationary_reference()
    flows = report.manifest["boundary_quantities"]

    def flow(
        boundary: str, sides: tuple[str, str] | None = None, time: float | None = None
    ) -> float:
        (value,) = (
            e["value"]
            for e in flows
            if e["boundary"] == boundary
            and e.get("time") == time
            and (e.get("from"), e.get("to")) == (sides or (None, None))
        )
        return float(value)

    # The reference's contact flow from the jump and from the copper's balance agree to 1e-11 W.
    assert finest["joint_contact_W"] == pytest.approx(finest["joint_balance_W"], abs=1e-9)
    into_steel = flow("joint", ("copper", "steel"))
    assert into_steel == pytest.approx(finest["joint_balance_W"], abs=FLOW_TOLERANCE)
    assert flow("joint", ("steel", "copper")) == pytest.approx(-into_steel, abs=1e-9)
    assert flow("cold") + flow("top") == pytest.approx(20.0, abs=1e-8)
    for boundary in ("cold", "top"):
        reference = finest[f"heat_flow_{boundary}_W"]
        assert flow(boundary) == pytest.approx(reference, abs=FLOW_TOLERANCE)
    # Mean jump over the contact: Omphys' flow is the integral of h_c times the jump.
    area, h_c = 4e-4, 5000.0  # m^2, W/(m^2 K)
    mean_jump = into_steel / (h_c * area)
    tolerance = FLOW_TOLERANCE / (h_c * area)
    assert mean_jump == pytest.approx(finest["joint_jump_mean_K"], abs=tolerance)

    # Transient: Crank-Nicolson reports the mean flow of the last step at 299.5 s.
    found = compare.transient_reference(299.5)
    assert found is not None
    at_end = found[0]
    joint = at_end["joint_balance_W"]
    assert flow("joint", ("copper", "steel"), 299.5) == pytest.approx(joint, abs=FLOW_TOLERANCE)
    assert flow("joint", ("steel", "copper"), 299.5) == pytest.approx(-joint, abs=FLOW_TOLERANCE)
    for boundary in ("cold", "top"):
        reference = at_end[f"heat_flow_{boundary}_W"]
        assert flow(boundary, None, 299.5) == pytest.approx(
            reference, abs=TRANSIENT_OUTER_TOLERANCE
        )

    probes = {
        e["probe"]: e["value"]
        for e in report.manifest["probes"]
        if e["study"] == "steady" and e["kind"] == "point"
    }
    for name, tolerance in POINT_TOLERANCE.items():
        assert probes[name] == pytest.approx(finest[f"T_{name}_K"], abs=tolerance), name
    jump = probes["copper_face"] - probes["steel_face"]
    reference = finest["T_copper_face_K"] - finest["T_steel_face_K"]
    assert jump == pytest.approx(reference, abs=0.01)

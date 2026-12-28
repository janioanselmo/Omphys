"""``docs/how-to/model-a-waveguide.md``: its models run and give the numbers it shows."""

from __future__ import annotations

import cmath
import csv
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
PAGE = Path(__file__).parents[4] / "docs" / "how-to" / "model-a-waveguide.md"
# The block between two lengths of empty guide, by the theory of transmission lines.
S11, S21 = -0.310182 - 0.438322j, 0.074195 - 0.718454j


def _guide() -> list[str]:
    """The two complete models of the page: the load, and the load that warms."""
    text = PAGE.read_text(encoding="utf-8")
    models = re.findall(r"```yaml\n(schema_version.*?)```", text, re.DOTALL)
    assert len(models) == 2
    return models


def _run(write_model: Write, name: str, text: str) -> tuple[Path, dict[str, Any]]:
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    return path.parent / name, report.manifest


def _totals(manifest: dict[str, Any]) -> dict[str, float]:
    return {q["name"]: q["value"] for q in manifest["region_quantities"] if q["region"] is None}


def test_the_load(write_model: Write) -> None:
    total = _totals(_run(write_model, "load", _guide()[0])[1])
    s11 = complex(total["s_11_real"], total["s_11_imag"])
    s21 = complex(total["s_21_real"], total["s_21_imag"])
    print(abs(s11 - S11), abs(s21 - S21), abs(s11), abs(s21), total["dissipated_power"])
    # The page gives 8.3e-4 and 9.6e-4; the mesh depends a little on the version of Gmsh.
    assert abs(s11 - S11) < 2e-3
    assert abs(s21 - S21) < 2e-3
    faces = s11 * cmath.exp(2j * 158.238 * 0.015), s21 * cmath.exp(1j * 158.238 * 0.035)
    degrees = [cmath.phase(s) * 180 / cmath.pi for s in faces]
    assert degrees == pytest.approx([146.7, -126.7], abs=0.3)


def test_the_open_end(write_model: Write) -> None:
    """The absorbing end sends back 14 % of the amplitude, and the run says at which angle."""
    port = "{type: port, boundaries: outlet, number: 2}"
    text = _guide()[0]
    assert text.count(port) == 1
    text = text.replace(port, "{type: absorbing, boundaries: outlet}")
    manifest = _run(write_model, "open", text)[1]
    assert _totals(manifest)["s_11_modulus"] == pytest.approx(0.487, abs=2e-3)
    assert any("about 41 degrees" in note for note in manifest["engine"]["notes"])


def test_the_load_that_warms(write_model: Write) -> None:
    from mpi4py import MPI

    folder, manifest = _run(write_model, "heated", _guide()[1])
    total = _totals(manifest)
    [coupling] = manifest["engine"]["coupling"]
    [heat] = [
        q["value"]
        for q in coupling["quantities"]
        if q["name"] == "electromagnetic_power" and q["region"] is None
    ]
    print(total["dissipated_power"], heat)
    assert total["dissipated_power"] == pytest.approx(3.79, rel=5e-3)
    assert heat == pytest.approx(total["dissipated_power"] / 2, rel=1e-6)
    assert any("are not given to the temperature" in note for note in manifest["engine"]["notes"])
    if MPI.COMM_WORLD.rank == 0:
        with (folder / "main_step2_heat_probes.csv").open(encoding="utf-8", newline="") as stream:
            last = float(list(csv.DictReader(stream))[-1]["temperature [K]"])
        print(last)
        assert last == pytest.approx(327.8, abs=0.3)

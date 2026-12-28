"""``examples/rf/waveguide_window`` and its tutorial, against the transmission line."""

from __future__ import annotations

import importlib.util
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, sweep

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[4]
EXAMPLE = ROOT / "examples" / "rf" / "waveguide_window"
PAGE = ROOT / "docs" / "tutorials" / "waveguide-window.md"


@pytest.fixture
def model(shared_dir: Path) -> Path:
    from mpi4py import MPI

    path = shared_dir / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        shutil.copy(EXAMPLE / "model.yaml", path)
    MPI.COMM_WORLD.barrier()
    return path


def _compare() -> Any:
    spec = importlib.util.spec_from_file_location("waveguide_window", EXAMPLE / "compare.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _s(value: Any) -> tuple[complex, complex]:
    return (
        complex(value("s_11_real"), value("s_11_imag")),
        complex(value("s_21_real"), value("s_21_imag")),
    )


def test_the_page_shows_the_model() -> None:
    """Every piece of the model in the page is in the example, word for word."""
    pieces = re.findall(r"```yaml\n(.*?)```", PAGE.read_text(encoding="utf-8"), re.DOTALL)
    text = (EXAMPLE / "model.yaml").read_text(encoding="utf-8")
    assert len(pieces) == 4
    assert all(piece in text for piece in pieces)


def test_the_band(model: Path) -> None:
    compare = _compare()
    report = sweep(model, model.parent / "out")
    assert report.ok, report.problems
    assert len(report.points) == 7
    compared = compare.read(model.parent / "out")
    for point, (frequency, *from_file) in zip(report.summary["points"], compared, strict=True):
        results = point["results"]
        s11, s21 = _s(lambda name, r=results: r[f"total.waves.{name}"]["value"])
        assert [s11, s21] == from_file
        exact = compare.line(frequency)
        errors = abs(s11 - exact[0]), abs(s21 - exact[1])
        print(f"{frequency / 1e9:g} GHz: {abs(s11):.6f} {abs(s21):.6f}, errors {errors}")
        # At most 3.3e-4 and 4.4e-4 in the page; the mesh depends a little on Gmsh.
        assert max(errors) < 1e-3
        assert abs(s11) ** 2 + abs(s21) ** 2 == pytest.approx(1, abs=1e-4)


def test_the_dip_and_the_coarse_mesh(model: Path) -> None:
    compare = _compare()
    found = {}
    for name, frequency, size in (("dip", 9.735e9, "2.5 mm"), ("coarse", 12e9, "5 mm")):
        report = run(
            model, model.parent / name, parameters={"f": f"{frequency / 1e9} GHz", "h": size}
        )
        assert report.ok, report.problems
        totals = {
            q["name"]: q["value"]
            for q in report.manifest["region_quantities"]
            if q["region"] is None
        }
        s11, _ = _s(totals.__getitem__)
        found[name] = abs(s11), abs(s11 - compare.line(frequency)[0]), str(report.manifest)
        print(name, found[name][:2])
    assert found["dip"][0] < 5e-4
    assert "too coarse for the wave" not in found["dip"][2]
    # 3.3e-3 in the page, ten times the error with 2.5 mm.
    assert 1e-3 < found["coarse"][1] < 1e-2
    assert "too coarse for the wave" in found["coarse"][2]

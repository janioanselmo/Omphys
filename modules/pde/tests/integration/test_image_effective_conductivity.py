"""Effective conductivity of segmented images with periodic sides (ADR 0052, ADR 0060).

The case of ``benchmarks/validation/microstructure_conductivity``, with its own scripts: the
image becomes a VTK mesh with a region per phase, the sides are named by place, and two ``pde``
physics give the tensor. Against:

1. a laminate along the pixels, whose conductivities are the harmonic and the arithmetic mean;
2. a laminate at 45 degrees, whose steps cost an error proportional to the size of a pixel;
3. an image of DaRUS-5120 (one pixel of each four, to be quick) and the published tensor.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx_mpc")
pytest.importorskip("vtk")
pytest.importorskip("PIL")

CASE = Path(__file__).parents[4] / "benchmarks" / "validation" / "microstructure_conductivity"


@pytest.fixture
def case(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The modules ``compare`` and ``laminates`` of the case, imported from its folder."""
    names = ("image_to_mesh", "compare", "laminates")
    monkeypatch.syspath_prepend(str(CASE))
    for name in names:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield importlib.import_module("laminates")
    for name in names:
        sys.modules.pop(name, None)


def _tensor(case: Any, name: str, image: Any, folder: Path, ratio: float) -> Any:
    manifest = case.solve(name, image, folder, ratio)
    for entry in manifest["engine"]["constraints"]:  # both sides have the same nodes
        assert entry["masters"] == "matching"
    return np.array(case.effective(manifest, {"matrix": 1.0, "inclusions": ratio}))


def test_a_laminate_along_the_pixels_is_exact(case: Any, shared_dir: Path) -> None:
    found = _tensor(case, "straight", case.laminate("straight", 16), shared_dir, 5.0)
    assert found == pytest.approx([5 / 3, 3.0, 0.0], rel=1e-8, abs=1e-8)


def test_the_steps_of_an_oblique_interface_cost_first_order(case: Any, shared_dir: Path) -> None:
    exact = np.array(case.exact("diagonal", 5.0))
    errors = [
        np.abs(_tensor(case, "diagonal", case.laminate("diagonal", n), shared_dir, 5.0) - exact)
        for n in (16, 32)
    ]
    print(f"laminate at 45 degrees: {errors}")
    assert np.all(errors[0] < 0.025 * exact[0])
    assert errors[0] / errors[1] == pytest.approx(2.0, abs=0.15)


def test_an_image_gives_the_published_tensor(case: Any, shared_dir: Path) -> None:
    compare = sys.modules["compare"]
    image = compare.sampled("oblique", 4)
    found = _tensor(case, "oblique", image, shared_dir, 5.0)
    # xx, yy and the off-diagonal term: this image has the largest one of the data set.
    error = compare.differences(tuple(found), compare.reference()["oblique", 5.0])
    print(f"oblique, 100 x 100 pixels: {found}, {error} %")
    assert np.max(np.abs(error)) < 1.0

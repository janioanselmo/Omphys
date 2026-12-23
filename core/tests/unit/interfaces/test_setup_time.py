"""What checking a model may load: the setup stays short (no timing, so no flaky limit)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

SLAB = Path(__file__).parents[4] / "examples" / "thermal" / "copper_slab" / "model.yaml"

HEAVY = (
    "dolfinx",
    "ufl",
    "petsc4py",
    "slepc4py",
    "mpi4py",
    "gmsh",
    "matplotlib",
    "scipy.linalg",  # pint imports the bare scipy package (no submodule) when it is installed
    "scipy.sparse",
    "scipy.special",
    "scipy.stats",
    "SALib",
    "pandas",
    "pyvista",
    "vtk",
    "PySide6",
    "xml.sax",
    "urllib.request",
)
"""Modules that checking a model does not need."""

PROGRAM = """
import json, sys
import omphys.interfaces.api as api
from omphys.domain.shared import quantity

at_import = quantity._registry.cache_info().currsize
report = api.validate(sys.argv[1])
heavy = [name for name in sys.argv[2:] if name in sys.modules]
folder = quantity._registry().cache_folder
print(json.dumps([report.ok, at_import, heavy, str(folder)]))
"""


def test_checking_a_model_loads_no_heavy_module_and_uses_the_unit_cache(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-c", PROGRAM, str(SLAB), *HEAVY],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "OMPHYS_UNIT_CACHE": str(tmp_path)},
    )
    ok, registries_at_import, heavy, folder = json.loads(done.stdout)
    assert ok
    assert registries_at_import == 0, "the unit registry is built while importing the API"
    assert heavy == []
    assert Path(folder).parent == tmp_path, "the registry does not come from the cache"
    assert list(tmp_path.glob("pint-*/*.pickle"))

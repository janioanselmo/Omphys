"""The engine takes no options from the folder of the run."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SCRIPT = """
import os
from omphys.infrastructure.engine import start_engine
folder = os.getcwd()
start_engine()
assert os.getcwd() == folder
import dolfinx.jit, ffcx.options
from petsc4py import PETSc
start_engine()
print("omphys_test" in PETSc.Options().getAll(), dolfinx.jit.get_options()["timeout"] == 77,
      ffcx.options.get_options()["epsilon"] == 1e-13)
"""


def test_no_options_are_read_from_the_folder_of_the_run(tmp_path: Path) -> None:
    (tmp_path / ".petscrc").write_text("-omphys_test 1\n")
    (tmp_path / "petscrc").write_text("-omphys_test 1\n")
    (tmp_path / "dolfinx_jit_options.json").write_text('{"timeout": 77}')
    (tmp_path / "ffcx_options.json").write_text('{"epsilon": 1e-13}')
    drop = ("PMI", "PMIX", "HYDRA", "MPI_")  # an MPI launcher around the tests
    done = subprocess.run(
        [sys.executable, "-P", "-c", SCRIPT],
        cwd=tmp_path,
        env={k: v for k, v in os.environ.items() if not k.startswith(drop)},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == ["False", "False", "False"]


MESH = "$MeshFormat\n4.1 0 8\n$EndMeshFormat\n"


def test_gmsh_runs_no_options_beside_a_mesh(tmp_path: Path) -> None:
    import gmsh

    from omphys.infrastructure.gmsh.meshfile import open_mesh

    mesh, written = tmp_path / "part.msh", tmp_path / "written.txt"
    mesh.write_text(MESH)
    mesh.with_name("part.msh.opt").write_text(f'Printf("x") > "{written.as_posix()}";\n')
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        open_mesh(gmsh, mesh)
    finally:
        gmsh.finalize()
    assert not written.exists()

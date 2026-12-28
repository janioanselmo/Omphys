"""Gmsh leaves the variables of the process as they were."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from omphys.infrastructure.gmsh.session import start_gmsh


@pytest.mark.skipif(sys.platform != "win32", reason="Gmsh changes PATH on Windows")
def test_programs_are_still_found_after_gmsh_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    gmsh = pytest.importorskip("gmsh")
    whole = os.pathsep.join([os.environ["PATH"], *(rf"C:\folder {n}" for n in range(60))])
    monkeypatch.setenv("PATH", whole)
    start_gmsh(gmsh)
    gmsh.finalize()
    # Without `env`, a program gets the variables of the process, and not those Python remembers.
    code = "import os; print(os.environ['PATH'])"
    ran = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert ran.stdout.strip().endswith(whole[-200:])

"""What a model and its files may not do: run a script, write or load a file."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.shared import InvariantViolationError
from omphys.domain.study.settings import EigenSolverSettings
from omphys.infrastructure.gmsh.meshfile import open_mesh


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("eps_view", "ascii:out.txt"),
        ("eps_monitor", "ascii"),
        ("st_pc_type", "python"),
        ("st_pc_python_type", "a.B"),
        ("eps_target", "/tmp/x"),
        ("log_view", ""),
        ("options_file", "x"),
        ("mat_mumps_ooc_tmpdir", "x"),
    ],
)
def test_a_raw_option_is_a_number_or_a_choice(name: str, value: str) -> None:
    with pytest.raises(InvariantViolationError, match="eigensolver option"):
        EigenSolverSettings(options=((name, value),))


def test_the_options_of_the_eigensolver_are_still_taken() -> None:
    options = {"eps_ncv": "40", "st_pc_factor_mat_solver_type": "mumps", "pep_tol": "1e-8"}
    assert EigenSolverSettings(options=tuple(options.items())).option_map == options


class _Gmsh:
    """A Gmsh that says what it was asked to open, and what was beside it."""

    def __init__(self) -> None:
        self.opened: list[tuple[str, bytes, list[str]]] = []

    def open(self, name: str) -> None:
        path = Path(name)
        self.opened.append(
            (name, path.read_bytes(), sorted(p.name for p in path.parent.iterdir()))
        )


MESH = "$MeshFormat\n4.1 0 8\n$EndMeshFormat\n"


@pytest.mark.parametrize("text", ['Printf("x");\n', "\n$MeshFormat\n", '$Other\nPrintf("x");\n'])
def test_only_a_mesh_is_given_to_gmsh(tmp_path: Path, text: str) -> None:
    mesh = tmp_path / "part.msh"
    mesh.write_text(text)
    gmsh = _Gmsh()
    with pytest.raises(SimulationError, match="is not a Gmsh mesh file"):
        open_mesh(gmsh, mesh)
    assert not gmsh.opened


def test_a_mesh_is_opened_without_the_options_beside_it(tmp_path: Path) -> None:
    mesh = tmp_path / "part.msh"
    mesh.write_text(MESH)
    gmsh = _Gmsh()
    open_mesh(gmsh, mesh)
    (tmp_path / "part.msh.opt").write_text("")
    open_mesh(gmsh, mesh)
    (plain, _, _), (copy, content, beside) = gmsh.opened
    assert plain == str(mesh)
    assert Path(copy).parent != tmp_path
    assert content == mesh.read_bytes()
    assert beside == ["mesh.msh"]


def test_gmsh_runs_no_options_beside_a_mesh(tmp_path: Path) -> None:
    gmsh = pytest.importorskip("gmsh", exc_type=ImportError)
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

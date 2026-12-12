"""Parts of the field output that do not need dolfinx: which files a field gets."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.domain.results import OutputFormat
from omphys.infrastructure.fenicsx.output import (
    mode_file,
    output_files,
    vtk_files,
    writes_lossless,
)


@pytest.mark.parametrize(
    ("family", "degree", "geometry_degree", "expected"),
    [
        ("P", 1, 1, False),  # P1 on a linear mesh: XDMF holds it exactly
        ("P", 2, 1, True),  # P2 on a linear mesh: XDMF keeps only the nodes
        ("P", 3, 1, True),
        ("P", 2, 2, False),  # P2 on a quadratic mesh: XDMF holds it exactly
        ("Q", 2, 1, True),  # Lagrange on quadrilaterals and hexahedra
        ("DQ", 2, 1, True),
        ("P", 0, 1, False),  # lower degree than the geometry: not a high-order field
        ("N1E", 2, 1, False),  # not Lagrange: VTX cannot write it
    ],
)
def test_only_high_order_lagrange_fields_are_written_without_loss(
    family: str, degree: int, geometry_degree: int, expected: bool
) -> None:
    assert writes_lossless(family, degree, geometry_degree) is expected


@pytest.mark.parametrize(
    ("degree", "expected"),
    [
        (0, False),  # DG0: XDMF holds it exactly, as cell values
        (1, True),  # DG1 on a linear mesh: XDMF keeps only the cell midpoints
        (2, True),
    ],
)
def test_discontinuous_fields_of_degree_one_or_more_are_written_without_loss(
    degree: int, expected: bool
) -> None:
    assert writes_lossless("P", degree, 1, discontinuous=True) is expected


def test_a_field_gets_xdmf_and_hdf5_files(tmp_path: Path) -> None:
    assert output_files(tmp_path, "main_heat", lossless=False) == (
        tmp_path / "main_heat.xdmf",
        tmp_path / "main_heat.h5",
    )


def test_a_high_order_field_also_gets_a_vtx_folder(tmp_path: Path) -> None:
    assert output_files(tmp_path, "main_step2_heat", lossless=True) == (
        tmp_path / "main_step2_heat.xdmf",
        tmp_path / "main_step2_heat.h5",
        tmp_path / "main_step2_heat.bp",
    )


def test_vtk_files_are_a_collection_and_a_parallel_grid_per_instant(tmp_path: Path) -> None:
    assert vtk_files(tmp_path, "main_heat", instants=2, processes=2) == (
        tmp_path / "main_heat.pvd",
        tmp_path / "main_heat000000.pvtu",
        tmp_path / "main_heat_p0_000000.vtu",
        tmp_path / "main_heat_p1_000000.vtu",
        tmp_path / "main_heat000001.pvtu",
        tmp_path / "main_heat_p0_000001.vtu",
        tmp_path / "main_heat_p1_000001.vtu",
    )
    assert vtk_files(tmp_path, "main_heat", instants=0) == (tmp_path / "main_heat.pvd",)


def test_vtk_files_come_after_xdmf_and_vtx(tmp_path: Path) -> None:
    both = (OutputFormat.VTK, OutputFormat.XDMF)
    assert output_files(tmp_path, "s", lossless=True, formats=both, instants=1) == (
        tmp_path / "s.xdmf",
        tmp_path / "s.h5",
        tmp_path / "s.bp",
        tmp_path / "s.pvd",
        tmp_path / "s000000.pvtu",
        tmp_path / "s_p0_000000.vtu",
    )


def test_vtk_alone_writes_no_xdmf_file(tmp_path: Path) -> None:
    vtk = (OutputFormat.VTK,)
    assert output_files(tmp_path, "s", lossless=False, formats=vtk, instants=1) == (
        tmp_path / "s.pvd",
        tmp_path / "s000000.pvtu",
        tmp_path / "s_p0_000000.vtu",
    )
    # The lossless VTX folder goes with XDMF (Jânio, 08/12/2026): none with VTK alone.
    assert tmp_path / "s.bp" not in output_files(tmp_path, "s", lossless=True, formats=vtk)


def test_no_format_gives_no_files(tmp_path: Path) -> None:
    assert output_files(tmp_path, "main_heat", lossless=True, formats=(), instants=3) == ()


@pytest.mark.parametrize(
    ("formats", "name"),
    [
        ((OutputFormat.XDMF,), "modes.xdmf"),
        ((OutputFormat.VTK, OutputFormat.XDMF), "modes.xdmf"),
        ((OutputFormat.VTK,), "modes.pvd"),
        ((), None),
    ],
)
def test_the_mode_shapes_file_follows_the_formats(
    tmp_path: Path, formats: tuple[OutputFormat, ...], name: str | None
) -> None:
    expected = None if name is None else tmp_path / name
    assert mode_file(tmp_path, "modes", formats) == expected

"""Parts of the field output that do not need dolfinx: which files a field gets."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.infrastructure.fenicsx.output import output_files, writes_lossless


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

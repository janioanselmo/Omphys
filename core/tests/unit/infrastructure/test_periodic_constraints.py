"""Periodic constraints in the adapters, without dolfinx or Gmsh (ADR 0052)."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.domain.physics import Rotation
from omphys.domain.shared import Quantity
from omphys.infrastructure.fenicsx.constraints import (
    MISSING,
    _own_relation,
    refuse_constraints,
    require_constraints_support,
)
from omphys.infrastructure.gmsh.periodic import _Copies, inverse, match_sides, moved

from ..application.test_validate_constraints import periodic
from ..application.test_validate_model import base, messages, run


def _model(data: dict[str, Any]) -> SimulationModel:
    report = run(data)
    assert report.model is not None, messages(report)
    return report.model


def test_a_model_without_constraints_goes_on() -> None:
    require_constraints_support(_model(base()))


def test_constraints_without_dolfinx_mpc(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "dolfinx_mpc", None)  # import fails
    with pytest.raises(SimulationError) as error:
        require_constraints_support(_model(periodic()))
    assert str(error.value) == MISSING
    assert "conda install -c conda-forge dolfinx_mpc" in MISSING
    assert "win-64" in MISSING
    assert "WSL" in MISSING


def test_constraints_with_dolfinx_mpc_go_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "dolfinx_mpc", types.ModuleType("dolfinx_mpc"))
    require_constraints_support(_model(periodic()))


def test_paths_without_constraints_support_refuse_a_constrained_physics() -> None:
    model = _model(periodic())
    label = str(model.physics[0].label)
    with pytest.raises(SimulationError) as error:
        refuse_constraints(model, [label], "a transient step")
    assert str(error.value) == (
        f"periodic constraint cell_x on physics {label}: a transient step is not supported "
        "yet (ADR 0052)"
    )
    refuse_constraints(_model(base()), [label], "a transient step")  # nothing to refuse


def test_the_inverse_of_a_map_brings_a_point_back() -> None:
    zero, one = Quantity.parse("0 m"), Quantity.parse("1 m")
    affine = Rotation(Quantity.parse("50 deg"), (one, zero, one), (1.0, 2.0, 3.0)).affine()
    point = (0.3, -0.4, 0.5)
    assert moved(inverse(affine), moved(affine, point)) == pytest.approx(point)
    assert moved(affine, point) != pytest.approx(point)


def test_a_face_copies_one_other_and_never_itself() -> None:
    copies = _Copies()
    assert copies.add(2, 4, 1, {14: 11})
    assert copies.add(2, 4, 1, {14: 11})  # the same pair, for another physics
    assert not copies.add(2, 4, 2, {})  # 4 has the mesh of 1
    assert not copies.add(2, 1, 4, {11: 14})  # 1 would copy its own copy
    assert copies.add(2, 5, 2, {11: 12, 13: 13})  # an edge on the axis is its own image
    assert not copies.add(2, 6, 3, {12: 14})  # edge 12 of 14, of 11, of 12
    assert copies.add(2, 3, 6, {14: 12})  # the other way round it has no closed chain
    assert copies.of[2, 5] == 2 and (2, 6) not in copies.of


def test_nothing_to_match_in_1d_or_without_constraints() -> None:
    assert match_sides(None, _model(base())) == {}


def _turn(degrees: float, axis: tuple[float, float, float]) -> Any:
    np = pytest.importorskip("numpy")
    zero = Quantity.parse("0 m")
    affine = Rotation(Quantity.parse(f"{degrees} deg"), (zero, zero, zero), axis).affine()
    return np.array(affine).reshape(4, 4)[:3, :3]


def test_a_scalar_on_the_axis_is_free_or_zero() -> None:
    np = pytest.importorskip("numpy")
    assert _own_relation(np.eye(1)) == [{0: 1.0}]
    assert _own_relation(-np.eye(1)) == [{}]


def test_a_vector_on_the_axis_keeps_its_axial_part() -> None:
    assert _own_relation(_turn(120, (0, 0, 1))) == [{}, {}, {2: pytest.approx(1.0)}]
    x, y, z = _own_relation(_turn(90, (1, 2, 0)))  # u = (n . u) n: x follows y, z is zero
    assert (x, y, z) == ({1: pytest.approx(0.5)}, {1: 1.0}, {})
    assert _own_relation(_turn(90, (1, 2, 0))[:2, :2] * 0) == [{}, {}]


def test_an_antiperiodic_vector_on_the_axis() -> None:
    assert _own_relation(-_turn(60, (0, 0, 1))) == [{}, {}, {}]
    # a half-turn already reverses the vectors across the axis: they stay free
    assert _own_relation(-_turn(180, (0, 0, 1))) == [{0: 1.0}, {1: 1.0}, {}]

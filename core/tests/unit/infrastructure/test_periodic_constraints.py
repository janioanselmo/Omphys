"""Periodic constraints in the adapters, without dolfinx or Gmsh (ADR 0052)."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import SimulationModel
from omphys.infrastructure.fenicsx.constraints import (
    MISSING,
    refuse_constraints,
    require_constraints_support,
)
from omphys.infrastructure.gmsh.periodic import set_periodic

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


class _FakeGmsh:
    """Just what :func:`set_periodic` reads: entity centres, and what it sets."""

    def __init__(self, centres: dict[int, tuple[float, float, float]]) -> None:
        self.centres = centres
        self.calls: list[tuple[int, list[int], list[int], list[float]]] = []
        occ = types.SimpleNamespace(getCenterOfMass=lambda dim, tag: self.centres[tag])
        mesh = types.SimpleNamespace(setPeriodic=self._set)
        self.model = types.SimpleNamespace(occ=occ, mesh=mesh)

    def _set(self, dim: int, tags: list[int], masters: list[int], affine: list[float]) -> None:
        self.calls.append((dim, tags, masters, affine))


def test_set_periodic_pairs_each_target_with_its_source() -> None:
    model = _model(periodic(target=["right"]))
    gmsh = _FakeGmsh({1: (0.0, 0.5, 0.5), 2: (0.01, 0.5, 0.5)})
    set_periodic(gmsh, model, 3, {"left": [1], "right": [2], "hot": [3]}, 1e-9)
    [(dim, targets, sources, affine)] = gmsh.calls
    assert (dim, targets, sources) == (2, [2], [1])
    assert affine[3] == pytest.approx(0.01)


def test_set_periodic_reports_the_gap() -> None:
    model = _model(periodic())
    gmsh = _FakeGmsh({1: (0.0, 0.5, 0.5), 2: (0.02, 0.5, 0.5)})
    with pytest.raises(SimulationError, match=r"does not map left onto right; largest gap 0\.01"):
        set_periodic(gmsh, model, 3, {"left": [1], "right": [2]}, 1e-9)


def test_set_periodic_needs_faces_on_both_sides() -> None:
    model = _model(periodic())
    with pytest.raises(SimulationError, match="the target boundaries have no faces"):
        set_periodic(_FakeGmsh({1: (0.0, 0.0, 0.0)}), model, 3, {"left": [1]}, 1e-9)


def test_set_periodic_leaves_1d_alone() -> None:
    gmsh = _FakeGmsh({})
    set_periodic(gmsh, _model(periodic()), 1, {}, 1e-9)
    assert gmsh.calls == []

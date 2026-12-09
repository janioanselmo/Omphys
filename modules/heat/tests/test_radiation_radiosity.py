"""Radiosity balance and distributed view factors (ADR 0022, PR 4), pure numpy.

- :func:`irradiation` against the net-radiation equations written in the radiosities
  (Incropera, ch. 13) for textbook enclosures: two infinite parallel plates, a
  three-surface duct with a re-radiating wall, an open enclosure; energy conservation.
- View factors with the rows distributed among "processes" (threads sharing a fake
  communicator): bitwise the same for any number of processes, and equal to the serial
  path to round-off; the cache key is known before computing.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from omphys_heat.infrastructure.radiation import (  # noqa: E402
    ViewFactorSettings,
    compute_axisymmetric_view_factors,
    compute_view_factors,
    correct_view_factors,
    irradiation,
    radiosity,
    view_factor_key,
)
from omphys_heat.infrastructure.radiation.shapes import box, polyline  # noqa: E402
from omphys_heat.infrastructure.radiation.surfaces import SurfaceMesh  # noqa: E402

SIGMA = 5.670374419e-8


def _by_radiosity(
    factors: Any, ambient: Any, eps: Any, temperatures: Any, t_amb: Any, fixed: Any
) -> tuple[Any, Any]:
    """Net flux q (W/m²) and radiosity J by the textbook equations in J.

    Surfaces with ``fixed`` True have their temperature; the others are re-radiating
    (q = 0, temperature unknown). Black-body ambient at ``t_amb`` through ``ambient``.
    """
    n = eps.size
    eb = SIGMA * temperatures**4
    a = np.zeros((n, n))
    b = np.zeros(n)
    for i in range(n):
        if fixed[i] and eps[i] < 1:
            # (Eb_i - J_i) eps/(1-eps) = sum_j F_ij (J_i - J_j) + F_amb (J_i - Eb_amb)
            k = eps[i] / (1 - eps[i])
            a[i, i] += k + factors[i].sum() - factors[i, i] + ambient[i]
            for j in range(n):
                if j != i:
                    a[i, j] -= factors[i, j]
            b[i] = k * eb[i] + ambient[i] * SIGMA * t_amb[i] ** 4
        elif fixed[i]:
            a[i, i] = 1.0
            b[i] = eb[i]
        else:  # re-radiating: sum_j F_ij (J_i - J_j) + F_amb (J_i - Eb_amb) = 0
            a[i, i] += factors[i].sum() - factors[i, i] + ambient[i]
            for j in range(n):
                if j != i:
                    a[i, j] -= factors[i, j]
            b[i] = ambient[i] * SIGMA * t_amb[i] ** 4
    j_rad = np.linalg.solve(a, b)
    g = factors @ j_rad + ambient * SIGMA * t_amb**4
    return j_rad - g, j_rad


def test_two_infinite_plates() -> None:
    f = np.array([[0.0, 1.0], [1.0, 0.0]])
    eps = np.array([0.8, 0.3])
    t = np.array([600.0, 300.0])
    e = eps * SIGMA * t**4
    g = irradiation(f, np.zeros(2), eps, e, np.zeros(2))
    q = e - eps * g
    expected = SIGMA * (t[0] ** 4 - t[1] ** 4) / (1 / eps[0] + 1 / eps[1] - 1)
    assert q[0] == pytest.approx(expected, rel=1e-13)
    assert q[1] == pytest.approx(-expected, rel=1e-13)
    j = radiosity(eps, e, g)
    assert g == pytest.approx(f @ j, rel=1e-14)


def test_three_surface_duct_with_a_reradiating_wall() -> None:
    # Equilateral triangular duct: F_ij = 1/2; surface 3 insulated (re-radiating).
    f = np.full((3, 3), 0.5) - 0.5 * np.eye(3)
    eps = np.array([0.7, 0.4, 0.5])
    t = np.array([900.0, 400.0, 0.0])
    q_ref, j_ref = _by_radiosity(
        f, np.zeros(3), eps, t, np.zeros(3), np.array([True, True, False])
    )
    # The re-radiating wall: its temperature makes q = 0, i.e. sigma T^4 = G = J.
    t[2] = (j_ref[2] / SIGMA) ** 0.25
    e = eps * SIGMA * t**4
    g = irradiation(f, np.zeros(3), eps, e, np.zeros(3))
    q = e - eps * g
    assert q == pytest.approx(q_ref, rel=1e-12, abs=1e-9)
    assert abs(q[2]) < 1e-9 * abs(q[0])
    assert abs(q.sum()) < 1e-12 * abs(q[0])  # closed: conserved (equal areas)


def test_open_enclosure_sends_the_rest_to_the_ambient() -> None:
    # Two strips of width w facing each other at a distance h (crossed strings), open ends.
    w, h = 1.0, 0.25
    f12 = np.sqrt(1 + (h / w) ** 2) - h / w
    f = np.array([[0.0, f12], [f12, 0.0]])
    ambient = 1 - f.sum(axis=1)
    eps = np.array([0.9, 0.6])
    t = np.array([800.0, 500.0])
    t_amb = np.array([300.0, 300.0])
    q_ref, _ = _by_radiosity(f, ambient, eps, t, t_amb, np.array([True, True]))
    e = eps * SIGMA * t**4
    g = irradiation(f, ambient, eps, e, SIGMA * t_amb**4)
    q = e - eps * g
    assert q == pytest.approx(q_ref, rel=1e-12)
    assert q.sum() > 0  # both lose to the colder ambient on balance


def test_a_closed_enclosure_of_perfect_reflectors_is_singular() -> None:
    f = np.array([[0.0, 1.0], [1.0, 0.0]])
    with pytest.raises(np.linalg.LinAlgError):
        irradiation(f, np.zeros(2), np.zeros(2), np.zeros(2), np.zeros(2))


# ----------------------------------------------------------------- distributed rows


class _Threads:
    """A fake communicator of ``size`` threads (``allgather`` through a barrier)."""

    def __init__(self, size: int) -> None:
        self.size = size
        self.barrier = threading.Barrier(size)
        self.slots: list[Any] = [None] * size

    def rank_view(self, rank: int) -> Any:
        shared = self

        class View:
            def __init__(self) -> None:
                self.rank, self.size = rank, shared.size

            def allgather(self, sendobj: Any) -> list[Any]:
                shared.slots[rank] = sendobj
                shared.barrier.wait()
                gathered = list(shared.slots)
                shared.barrier.wait()
                return gathered

        return View()


def _distributed(size: int, compute: Any) -> list[Any]:
    """Run ``compute(comm)`` on ``size`` threads; return each one's result."""
    comm = _Threads(size)
    results: list[Any] = [None] * size
    errors: list[BaseException] = []

    def work(rank: int) -> None:
        try:
            results[rank] = compute(comm.rank_view(rank))
        except BaseException as error:  # noqa: BLE001  # pragma: no cover - reported below
            errors.append(error)
            comm.barrier.abort()

    threads = [threading.Thread(target=work, args=(r,)) for r in range(size)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if errors:
        raise errors[0]
    return results


L_CAVITY = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2)]
"""A concave 2D cavity (listed counterclockwise: radiates inwards); occlusion matters."""


@pytest.mark.parametrize(
    "surface",
    [polyline(L_CAVITY, 4, closed=True), box([1.0, 2.0, 0.5], 2)],
    ids=["2d_l_cavity", "3d_box"],
)
def test_distributed_rows_are_the_same_on_any_number_of_processes(
    surface: SurfaceMesh, monkeypatch: pytest.MonkeyPatch
) -> None:
    from omphys_heat.infrastructure.radiation import view_factors

    monkeypatch.setattr(view_factors, "_PAIRS_PER_BLOCK", 5 * surface.n_facets)  # 5 rows
    settings = ViewFactorSettings(rays=8)
    one = _distributed(1, lambda comm: compute_view_factors(surface, settings, comm=comm))[0]
    for size in (2, 3):
        for result in _distributed(
            size, lambda comm: compute_view_factors(surface, settings, comm=comm)
        ):
            assert np.array_equal(result.exchange_areas, one.exchange_areas)
            assert np.array_equal(result.areas, one.areas)
            assert result.key == one.key
    serial = compute_view_factors(surface, settings)
    scale = serial.exchange_areas.max()
    symmetric = 0.5 * (one.exchange_areas + one.exchange_areas.T)
    assert np.abs(symmetric - serial.exchange_areas).max() < 1e-3 * scale  # rays differ
    assert one.key == serial.key == view_factor_key(surface, settings)
    corrected = correct_view_factors(one, closed=True)
    assert corrected.factors.sum(axis=1) == pytest.approx(1.0, abs=1e-12)


def test_distributed_axisymmetric_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    from omphys_heat.infrastructure.radiation import view_factors

    monkeypatch.setattr(view_factors, "_PAIRS_PER_BLOCK", 1000)
    # Concentric spheres as (r, z) arcs: the inner one radiates outwards, the outer inwards.
    angles = np.linspace(-np.pi / 2, np.pi / 2, 9)
    arc = np.stack([np.cos(angles), np.sin(angles)], axis=-1)  # upwards: normal to the axis
    inner, outer = arc[::-1], 2 * arc
    vertices = np.concatenate([inner, outer])
    segments = [[k, k + 1] for k in range(8)] + [[9 + k, 10 + k] for k in range(8)]
    surface = SurfaceMesh(vertices, np.array(segments), np.array([0] * 8 + [1] * 8))
    settings = ViewFactorSettings(method="unobstructed")
    one = _distributed(
        1, lambda comm: compute_axisymmetric_view_factors(surface, 16, settings, comm=comm)
    )[0]
    [first, second] = _distributed(
        2, lambda comm: compute_axisymmetric_view_factors(surface, 16, settings, comm=comm)
    )
    assert np.array_equal(first.exchange_areas, one.exchange_areas)
    assert np.array_equal(second.exchange_areas, one.exchange_areas)
    serial = compute_axisymmetric_view_factors(surface, 16, settings)
    assert one.exchange_areas == pytest.approx(serial.exchange_areas, rel=1e-12, abs=1e-15)
    assert one.key == view_factor_key(surface, settings, 16)
    assert one.factors[0, 1] == pytest.approx(1.0, abs=1e-6)  # the inner sees only the outer

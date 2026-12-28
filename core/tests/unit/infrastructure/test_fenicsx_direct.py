"""Which systems the direct solver may scale (``direct._Retry``), without FEniCSx."""

from __future__ import annotations

from types import SimpleNamespace

from omphys.infrastructure.fenicsx.direct import _Retry


class _Solver:
    """A solver whose operator is not the matrix it factorises, which nothing may replace."""

    def getOperators(self) -> tuple[SimpleNamespace, SimpleNamespace]:  # noqa: N802
        return SimpleNamespace(handle=1), SimpleNamespace(handle=2)


def test_an_operator_apart_from_the_matrix_is_not_scaled() -> None:
    retry = _Retry([3, 2])
    assert not retry._scale(_Solver())
    assert not retry._scale(_Solver(), 10)
    assert retry._scaled is None

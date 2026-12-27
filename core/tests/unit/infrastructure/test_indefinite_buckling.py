"""Load factors of an indefinite buckling problem (ADR 0051): which are kept, and the notes."""

from __future__ import annotations

import pytest

from omphys.application.ports.eigen import EigenPairs
from omphys.infrastructure.fenicsx.eigen import _factor_notes, _load_factors, _real_factors


def test_complex_pairs_are_left_out_and_noted() -> None:
    pairs = EigenPairs(
        values=(-1.5, 1.2, 1.2, 2.0, 3.0),
        vectors=("reversed", "a", "b", "first", "second"),
        residuals=(1e-9,) * 5,
        converged=5,
        imaginary=(0.0, 0.7, -0.7, 0.0, 0.0),
        errors=(1e-9, 1e-9, 1e-9, 1e-9, 0.5),
    )
    found = _load_factors(_real_factors(pairs), 2)
    assert [vector for _, vector, _ in found] == ["first", "second", "reversed"]
    assert [factor for factor, _, _ in found] == pytest.approx([2.0, 3.0, -1.5])
    complex_pair, doubt = _factor_notes(pairs, found)
    assert "1 complex pair(s)" in complex_pair and "1.2 +- 0.7 i" in complex_pair
    assert "load factor(s) 3 by more than 0.001" in doubt
    alone = _load_factors(_real_factors(pairs), 1)[:1]
    assert _factor_notes(pairs, alone)[0] == complex_pair
    assert not _factor_notes(EigenPairs((2.0,), ("x",), (0.0,), 1, (0.0,), (0.0,)), alone[:0])

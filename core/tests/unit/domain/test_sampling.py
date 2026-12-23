"""Distributions and sensitivity studies (ADR 0058)."""

from __future__ import annotations

import math
from dataclasses import replace

import pytest

from omphys.domain.shared import InvariantViolationError, Quantity
from omphys.domain.sweep import (
    Combination,
    Distribution,
    Method,
    Normal,
    SensitivityStudy,
    UncertainParameter,
    Uniform,
)


def q(text: str) -> Quantity:
    return Quantity.parse(text)


def test_uniform_quantiles() -> None:
    d = Uniform(q("0 degC"), q("100 degC"))
    assert d.quantile(0.0) == q("0 degC")
    assert d.quantile(0.25).si_value == pytest.approx(298.15)
    assert d.quantile(1.0) == q("100 degC")


def test_log_uniform_quantiles() -> None:
    d = Uniform(q("1 m"), q("100 m"), log=True)
    assert d.quantile(0.5).si_value == pytest.approx(10.0)
    assert (d.quantile(0.0), d.quantile(1.0)) == (q("1 m"), q("100 m"))


def test_normal_quantiles() -> None:
    d = Normal(q("20 degC"), Quantity.parse("5 K"))
    assert d.quantile(0.5).si_value == pytest.approx(293.15)
    assert d.quantile(0.8413447460685429).si_value == pytest.approx(298.15)
    assert math.isfinite(d.quantile(0.0).si_value)
    assert math.isfinite(d.quantile(1.0).si_value)
    assert not d.bounded


def test_truncated_normal_quantiles() -> None:
    # Half normal: P(X < x) = 2 Phi(x) - 1 for x > 0, so its median is Phi^-1(0.75).
    d = Normal(q("0 m"), q("1 m"), low=q("0 m"))
    assert d.quantile(0.5).si_value == pytest.approx(0.6744897501960817)
    both = replace(d, high=q("1 m"))
    assert both.bounded
    assert both.quantile(0.0).si_value == pytest.approx(0.0, abs=1e-12)
    assert both.quantile(1.0).si_value == pytest.approx(1.0, rel=1e-12)
    assert both.quantile(1.0).si_value <= 1.0


@pytest.mark.parametrize(
    ("make", "expected"),
    [
        (lambda: Uniform(q("2 m"), q("1 m")), "min must be below max"),
        (lambda: Uniform(q("1 m"), q("2 s")), "same dimension"),
        (lambda: Uniform(q("0 m"), q("1 m"), log=True), "positive min"),
        (lambda: Normal(q("1 m"), q("0 m")), "std must be positive"),
        (lambda: Normal(q("1 m"), q("1 s")), "same dimension"),
        (lambda: Normal(q("0 m"), q("1 m"), low=q("50 m")), "almost none"),
    ],
)
def test_bad_distributions(make: object, expected: str) -> None:
    with pytest.raises(InvariantViolationError, match=expected):
        make()  # type: ignore[operator]


def study(method: Method = Method.SOBOL, samples: int = 8, **options: object) -> SensitivityStudy:
    d: Distribution = Uniform(q("1 m"), q("2 m"))
    inputs = tuple(UncertainParameter(name, d) for name in ("a", "b", "c"))
    return replace(SensitivityStudy(inputs, method, samples), **options)  # type: ignore[arg-type]


def test_sizes() -> None:
    assert (study().block, study().size) == (5, 40)
    assert study(second_order=True).block == 8
    assert study(Method.MORRIS, 10).size == 40


@pytest.mark.parametrize(
    ("method", "samples", "options", "expected"),
    [
        (Method.SOBOL, 10, {}, "power of 2"),
        (Method.SOBOL, 1, {}, "at least 2"),
        (Method.SOBOL, 4096, {}, "20480 runs"),
        (Method.SOBOL, 8, {"seed": -1}, "negative"),
        (Method.SOBOL, 8, {"confidence": 1.0}, "between 0 and 1"),
        (Method.SOBOL, 8, {"resamples": 1}, "resamples"),
        (Method.SOBOL, 8, {"inputs": ()}, "at least two"),
        (Method.MORRIS, 8, {"levels": 5}, "even"),
        (Method.MORRIS, 8, {"second_order": True}, "needs method: sobol"),
        (
            Method.MORRIS,
            8,
            {
                "inputs": (
                    UncertainParameter("a", Normal(q("1 m"), q("1 m"))),
                    UncertainParameter("b", Uniform(q("1 m"), q("2 m"))),
                )
            },
            "distribution of a",
        ),
    ],
)
def test_bad_studies(
    method: Method, samples: int, options: dict[str, object], expected: str
) -> None:
    with pytest.raises(InvariantViolationError, match=expected):
        study(method, samples, **options)


def test_design_becomes_a_zip_sweep() -> None:
    sweep = study().sweep([(0.0, 0.5, 1.0), (1.0, 0.0, 0.25)])
    assert sweep.combination is Combination.ZIP
    first, second = sweep.points()
    assert [v.si_value for v in first.overrides.values()] == [1.0, 1.5, 2.0]
    assert [v.si_value for v in second.overrides.values()] == [2.0, 1.0, 1.25]

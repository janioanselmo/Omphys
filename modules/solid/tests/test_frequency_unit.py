"""The frequencies in Hz of a solid: around a mode, and those of the damping ratios."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate_text

EXAMPLE = Path(__file__).parents[3] / "examples" / "solid" / "cantilever_modes" / "model.yaml"
MODES, DEGREE = "        modes: 6 ", "    discretization: {degree: 2}\n"


def _problems(*, around: str = "", damping: str = "") -> list[str]:
    text = EXAMPLE.read_text(encoding="utf-8")
    assert text.count(MODES) == text.count(DEGREE) == 1
    text = text.replace("\ngeometry:", "\nparameters: {w: 1000 rad/s, a: 2 rad/s}\n\ngeometry:", 1)
    if around:
        text = text.replace(MODES, f"        around: {around}\n{MODES}")
    if damping:
        text = text.replace(DEGREE, f"{DEGREE}    damping: {{rayleigh: {damping}}}\n")
    return [p.message for p in validate_text(text, EXAMPLE.parent).problems]


def _ratios(frequency: str) -> str:
    second = "{frequency: 400 Hz, ratio: 0.02}"
    return f"{{ratios: [{{frequency: {frequency}, ratio: 0.02}}, {second}]}}"


@pytest.mark.parametrize("value", ["1000 rad/s", "$w", "$(1*w)", "$(1000[rad/s])"])
def test_an_angular_frequency_is_refused_with_the_value_in_hertz(value: str) -> None:
    (problem,) = _problems(around=value)
    assert "1000 rad/s is an angular frequency: write 159.155 Hz" in problem
    (problem,) = _problems(damping=_ratios(f'"{value}"'))
    assert "1000 rad/s is an angular frequency: write 159.155 Hz" in problem


@pytest.mark.parametrize("value", ["159 Hz", "0.159 kHz", "159 1/s", "$(w/(2*pi))"])
def test_a_frequency_goes_on_as_it_was(value: str) -> None:
    assert _problems(around=value) == []
    assert _problems(damping=_ratios(f'"{value}"')) == []


def test_a_rate_takes_what_it_took() -> None:
    """The coefficient of the mass is in 1/s, not in Hz: only a frequency has the 2 pi."""
    assert _problems(damping='{mass: "$(1*a)", stiffness: 2e-5 s}') == []
    (problem,) = _problems(damping="{mass: 2 rad/s, stiffness: 2e-5 s}")
    assert "must have the dimension of 1/s" in problem

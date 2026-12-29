"""An angular frequency is no frequency in Hz: 2 pi apart, and the results would not show it."""

from __future__ import annotations

from pathlib import Path

import pytest

from omphys.interfaces.api import validate_text

EXAMPLE = Path(__file__).parents[3] / "examples" / "rf" / "waveguide_window" / "model.yaml"
PARAMETER, FREQUENCY = "f: 10 GHz", "{frequency: $f}"


def _problems(parameter: str, frequency: str) -> list[str]:
    text = EXAMPLE.read_text(encoding="utf-8")
    assert text.count(PARAMETER) == text.count(FREQUENCY) == 1
    text = text[: text.index("\nsweep:")]  # its values are in GHz
    text = text.replace(PARAMETER, parameter).replace(FREQUENCY, f"{{frequency: {frequency}}}")
    return [p.message for p in validate_text(text, EXAMPLE.parent).problems]


@pytest.mark.parametrize(
    ("parameter", "frequency"),
    [
        (PARAMETER, "1e10 rad/s"),
        (PARAMETER, "'$(1e10[rad/s])'"),
        ("f: 1e10 rad/s", "$f"),
        ("f: 1e10 rad/s", "$(f)"),
        ("f: 5e9 rad/s", "$(2*f)"),
        ("w: 1e10 rad/s\n  f: $(1*w)", "$f"),
        ("w: 1e10 rad/s\n  f: $(1*w)", "'$(max(f, 1[Hz]))'"),
        ("dt: 1e-10 s\n  f: $(1[rad]/dt)", "$f"),
    ],
)
def test_an_angular_frequency_is_refused_with_the_value_in_hertz(
    parameter: str, frequency: str
) -> None:
    (problem,) = _problems(parameter, frequency)
    assert "1e+10 rad/s is an angular frequency: write 1.59155e+09 Hz" in problem


def test_a_calculated_value_of_a_sweep_is_refused_where_it_is_written() -> None:
    text = EXAMPLE.read_text(encoding="utf-8").replace(PARAMETER, "w: 1e10 rad/s\n  f: 10 GHz")
    for value, wrong in (("$(2*w)", True), ("$(2*w/(2*pi))", False)):
        sweep = text.replace("f: [8 GHz, 9 GHz,", f"f: [8 GHz, '{value}',")
        assert sweep != text
        problems = validate_text(sweep, EXAMPLE.parent).problems
        assert [p.location for p in problems] == (
            [("sweep", "parameters", "f", 1)] if wrong else []
        )
        assert all("2e+10 rad/s is an angular frequency" in p.message for p in problems)


def test_turns_and_degrees_are_angles_too() -> None:
    assert "write 1e+10 Hz" in _problems(PARAMETER, "6e11 rpm")[0]
    assert "write 1e+10 Hz" in _problems("f: 3.6e12 deg/s", "$(f)")[0]


@pytest.mark.parametrize(
    ("parameter", "frequency"),
    [
        (PARAMETER, "10 GHz"),
        (PARAMETER, "1e10 1/s"),
        ("f: 1e10 1/s", "$(2*f)"),
        ("f: 6.3e10 rad/s", "$(f/(2*pi))"),
        ("f: 6.3e10 rad/s", "$(f/6.2832)"),
        ("f: 6.3e10 rad/s", "$(f*0.159)"),
        ("f: 6.3e10 rad/s", "'$(f/360[deg])'"),
        ("w: 6.3e10 rad/s\n  two_pi: 6.283185\n  f: $(w/two_pi)", "$f"),
        ("f: 100 ps", "$(1/f)"),
    ],
)
def test_a_frequency_goes_on_as_it_was(parameter: str, frequency: str) -> None:
    assert _problems(parameter, frequency) == []

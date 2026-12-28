"""A stationary potential, then the heat it gives in time, on one adaptive mesh (ADR 0071)."""

from __future__ import annotations

import re
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[4] / "benchmarks" / "verification" / "adaptive_mesh")
)

from chain_cases import Chain, chain_density, chain_text
from transient_cases import measure_in_time

pytestmark = pytest.mark.integration


def test_joule_heating_in_two_steps(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The exact temperature is that of the balance, held from the start.

    The potential is singular at the corner and the temperature is not: the step of the
    potential decides the mesh.
    """
    chain = Chain("corner")
    [shape] = chain.exact()["heat"]
    text = chain_text(chain, 0.25, "target_energy_error: 0.08")
    text = text.replace(
        "    properties:\n",
        "    properties:\n      density: 1 kg/m^3\n      heat_capacity: 1 J/(kg*K)\n",
    ).replace(
        "    type: heat_transfer\n",
        f'    type: heat_transfer\n    initial: {{temperature: {{expression: "1[K]*{shape}"}}}}\n',
    )
    text, count = re.subn(
        r"      - type: stationary\n.*\n",
        "      - {type: stationary, physics: [electric]}\n"
        "      - {type: transient, physics: [heat], span: {end: 0.2 s, step: 0.05 s}}\n",
        text,
    )
    assert count == 1
    rounds, manifest = measure_in_time(
        write_model, shared_dir / "out", "chain", text, chain_density(chain)
    )
    assert all(0.7 < value < 1.3 for value in rounds["heat"].efficiency)
    found = manifest["engine"]["adaptive"]
    assert found["norm"] == "energy, integrated over time in the transient steps"
    assert found["target_reached"]
    electric, heat = found["rounds"][-1]["steps"]
    assert (electric["step"], heat["step"]) == (1, 2)
    key = "estimated_relative_energy_error"
    assert heat[key] < electric[key] == found["rounds"][-1][key]

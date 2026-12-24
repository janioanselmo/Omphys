"""The water of the stirred tank: a preCICE participant that knows nothing of Omphys.

The water is well stirred, so it has one temperature ``T`` and a heat capacity ``C``, and
the plate gives it the heat flow ``Q``:

    C dT/dt = Q

Each time window is one step. The flow that arrives is taken as the mean of the window.
It is the smallest partner there can be; replace it by your own program.

Run it in this folder, next to ``omphys run model.yaml`` (see README.md).
"""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import precice

HEAT_CAPACITY = 0.8 * 4180.0
"""0.8 kg of water per metre of plate, 4180 J/(kg K): in J/K."""

START = 293.15
"""Initial temperature of the water, in K."""


def main() -> None:
    """Follow the plate from the first window to the last; write ``water.csv``."""
    participant = precice.Participant("Water", "precice-config.xml", 0, 1)
    vertices = participant.set_mesh_vertices("Water-Mesh", np.array([[0.01, 0.02]]))

    def give(temperature: float) -> None:
        participant.write_data(
            "Water-Mesh", "Water-Temperature", vertices, np.array([temperature])
        )

    time, water = 0.0, START
    if participant.requires_initial_data():
        give(water)
    participant.initialize()
    rows = [(time, water)]

    checkpoint = (time, water)
    while participant.is_coupling_ongoing():
        if participant.requires_writing_checkpoint():
            checkpoint = (time, water)
        dt = participant.get_max_time_step_size()
        [flow] = participant.read_data("Water-Mesh", "Heat-Flow", vertices, dt)
        time, water = time + dt, water + dt * flow / HEAT_CAPACITY
        give(water)
        participant.advance(dt)
        if participant.requires_reading_checkpoint():  # the window did not converge yet
            time, water = checkpoint
        else:
            rows.append((time, water))
    participant.finalize()

    with Path("water.csv").open("w", encoding="utf-8", newline="") as stream:
        table = csv.writer(stream)
        table.writerow(["time [s]", "temperature [K]"])
        table.writerows(rows)
    print(f"water: {START:.3f} K at the start, {water:.3f} K at t = {time:g} s")


if __name__ == "__main__":
    main()

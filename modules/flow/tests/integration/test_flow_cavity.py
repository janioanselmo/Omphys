"""Lid-driven cavity against Ghia, Ghia and Shin (1982), Re 100 and 400.

Ghia, Ghia and Shin, "High-Re solutions for incompressible flow using the Navier-Stokes
equations and a multigrid method", J. Comput. Phys. 48, 387-411,
https://doi.org/10.1016/0021-9991(82)90058-4, tables I and II (129 x 129 grid): u on the
vertical and v on the horizontal line through the centre, for a unit lid and cavity. The
values were copied from two public transcriptions that agree with each other
(github.com/Kandil2001/LidCavity_Solver_Comparison, matlab/validation/ghia_data.m, and
github.com/GuiCT/accelerating-ldcflow-solution, matlab/plots/CentroGeometrico_N128.m), not
from the paper itself.

One tabulated value is left out of the comparison: v = -0.23827 at x = 0.9063 for Re 400
lies far off the smooth curve through its neighbours (-0.22847 at 0.9453 and -0.44993 at
0.8594), and the solution here is -0.390. Both transcriptions have it, so it is taken as a
misprint of the table; the test checks instead that the solution is monotonic there.

The model is ``examples/flow/lid_driven_cavity``; holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

EXAMPLE = Path(__file__).parents[4] / "examples" / "flow" / "lid_driven_cavity" / "model.yaml"

# fmt: off
Y = [0.9766, 0.9688, 0.9609, 0.9531, 0.8516, 0.7344, 0.6172, 0.5000, 0.4531, 0.2813,
     0.1719, 0.1016, 0.0703, 0.0625, 0.0547]
U = {
    100: [0.84123, 0.78871, 0.73722, 0.68717, 0.23151, 0.00332, -0.13641, -0.20581, -0.21090,
          -0.15662, -0.10150, -0.06434, -0.04775, -0.04192, -0.03717],
    400: [0.75837, 0.68439, 0.61756, 0.55892, 0.29093, 0.16256, 0.02135, -0.11477, -0.17119,
          -0.32726, -0.24299, -0.14612, -0.10338, -0.09266, -0.08186],
}
X = [0.9688, 0.9609, 0.9531, 0.9453, 0.9063, 0.8594, 0.8047, 0.5000, 0.2344, 0.2266,
     0.1563, 0.0938, 0.0781, 0.0703, 0.0625]
V = {
    100: [-0.05906, -0.07391, -0.08864, -0.10313, -0.16914, -0.22445, -0.24533, 0.05454,
          0.17527, 0.17507, 0.16077, 0.12317, 0.10890, 0.10091, 0.09233],
    400: [-0.12146, -0.15663, -0.19254, -0.22847, -0.23827, -0.44993, -0.38598, 0.05186,
          0.30174, 0.30203, 0.28124, 0.22965, 0.20920, 0.19713, 0.18360],
}
# fmt: on
OUTLIERS = {(400, "v", 0.9063)}
"""Tabulated values not compared (module docstring)."""


@pytest.mark.parametrize("reynolds", [100, 400])
def test_against_ghia(
    reynolds: int,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    text = EXAMPLE.read_text(encoding="utf-8").split("probes:")[0] + "probes:\n"
    text += "".join(f"  u{i}: {{point: [5 mm, {10 * y!r} mm]}}\n" for i, y in enumerate(Y))
    text += "".join(f"  v{i}: {{point: [{10 * x!r} mm, 5 mm]}}\n" for i, x in enumerate(X))
    name = f"cavity_{reynolds}"
    report = run(
        write_model(name, text),
        shared_dir / name,
        parameters={"viscosity": f"{0.1 / reynolds!r} Pa*s"},
    )
    assert report.ok and report.result is not None, report.problems
    lid = 0.01  # m/s
    found = {
        p.probe: {c: low / lid for c, low, _ in p.components}
        for p in report.result.probes
        if p.field == "velocity"
    }
    print(f"cavity Re {reynolds}: {report.result.info}")
    largest = {}
    for axis, table, where in (("x", U, Y), ("y", V, X)):
        letter = "u" if axis == "x" else "v"
        rows = [
            (s, g, found[f"{letter}{i}"][axis])
            for i, (s, g) in enumerate(zip(where, table[reynolds], strict=True))
        ]
        for s, g, ours in rows:
            print(f"  {letter} at {s}: Ghia {g:+.5f}, omphys {ours:+.5f}, {ours - g:+.5f}")
        largest[letter] = max(
            abs(ours - g) for s, g, ours in rows if (reynolds, letter, s) not in OUTLIERS
        )
    print(f"  largest differences {largest}")
    flows = [
        abs(q.value) for q in report.result.boundary_quantities if q.name == "volumetric_flow"
    ]
    assert max(flows) < 1e-12 * lid * 0.01
    assert max(largest.values()) < 0.01
    at = {x: found[f"v{i}"]["y"] for i, x in enumerate(X)}
    assert at[0.9453] > at[0.9063] > at[0.8594]


def test_continuation_in_a_closed_cavity(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """At Re 2000 Newton fails from the Stokes flow, and the pseudo-transient continuation solves.

    Its pressure has a mass, so it is not known up to a constant, unlike that of the flow.
    """
    text = EXAMPLE.read_text(encoding="utf-8").split("probes:")[0]
    text = text.replace("max_size: 0.25 mm", "max_size: 0.5 mm")
    report = run(
        write_model("continued", text),
        shared_dir / "continued",
        parameters={"viscosity": "0.05 mPa*s"},
    )
    assert report.ok and report.result is not None, report.problems
    info = report.result.info
    print({k: v for k, v in info.items() if k.startswith("newton")})
    assert info["newton_continued"] == 1


def test_failure_says_what_helps_a_stationary_flow(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """Re 10000 on 10 cells per side: no solution is found, and there is no time step to cut."""
    text = EXAMPLE.read_text(encoding="utf-8").split("probes:")[0]
    text = text.replace("max_size: 0.25 mm", "max_size: 1 mm")
    report = run(
        write_model("unresolved", text),
        shared_dir / "unresolved",
        parameters={"viscosity": "0.01 mPa*s"},
    )
    message = " ".join(str(p) for p in report.problems)
    print(message)
    assert not report.ok
    assert "a finer mesh, a lower Reynolds number" in message
    assert "solver.max_iterations above 100" in message
    assert "time step" not in message

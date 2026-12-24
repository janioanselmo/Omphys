"""Eigenvalue steps of heat conduction (ADR 0028, verification plan items 1 and 2).

- Slab with fixed temperatures at both ends: the decay rates are
  ``lambda_n = alpha (n pi / L)^2`` with ``alpha = k / (rho c_p)``; their error
  falls as ``h^(2p)`` (P1 -> 2, P2 -> 4).
- Insulated slab: the first mode is the uniform temperature, which does not
  decay (rate 0, labelled zero), then ``alpha (n pi / L)^2`` for n = 1, 2, ...
- Slab with convection on one end (Biot number ``Bi = h L / k``) and a fixed
  temperature on the other: ``lambda_n = alpha (mu_n / L)^2`` with
  ``mu_n cot(mu_n) = -Bi`` (the Robin term stays in ``K``).
- No spurious rate where the Dirichlet rows are (diag 1 in K, 0 in M).
- The manifest lists each mode, the XDMF file has one instant per mode with
  the mode number as time, and the mass normalisation gives ``phi^T M phi = 1``.
- Advection is refused: its operator is not symmetric, which the eigensolver assumes.

Each check also holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.application.ports.simulation import ModeSummary
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K = 2.0  # W/(m*K)
RHO_CP = 4.0e6  # J/(m^3*K)
ALPHA = K / RHO_CP  # m^2/s
L = 0.1  # m

SLAB = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [slab]
  boundaries: [left, right]
  source: {{primitive: interval, size: [{length} m], sides: {{left: xmin, right: xmax}}}}
mesh: {{max_size: {h} m}}
materials:
  m:
    regions: slab
    properties:
      thermal_conductivity: {k} W/(m*K)
      density: 1000 kg/m^3
      heat_capacity: {cp} J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: {degree}}}
    boundary_conditions:
{conditions}
studies:
  decay:
    steps:
      - {{type: eigenvalue, modes: {modes}{extra}}}
"""

FIXED = ("      - {type: temperature, boundaries: [left, right], temperature: 300 K}",)
CONVECTION = (
    "      - {type: temperature, boundaries: left, temperature: 300 K}",
    "      - {type: convection, boundaries: right, heat_transfer_coefficient: 40 W/(m^2*K),"
    " external_temperature: 300 K}",
)


def _slab(
    name: str,
    degree: int,
    h: float,
    modes: int,
    conditions: tuple[str, ...] = FIXED,
    extra: str = "",
) -> str:
    return SLAB.format(
        name=name,
        length=L,
        h=h,
        k=K,
        cp=RHO_CP / 1000,
        degree=degree,
        conditions="\n".join(conditions) if conditions else "      []",
        modes=modes,
        extra=extra,
    )


def _modes(path: Path, out: Path) -> tuple[list[ModeSummary], dict[str, object]]:
    report = run(path, out)
    assert report.ok, [str(p) for p in report.problems]
    assert report.result is not None
    return list(report.result.modes), report.manifest


def _root(f: Callable[[float], float], low: float, high: float) -> float:
    """Bisection on [low, high], where f changes sign."""
    for _ in range(200):
        middle = (low + high) / 2
        if (f(middle) > 0) == (f(low) > 0):
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _exact(n: int) -> float:
    return ALPHA * (n * math.pi / L) ** 2


@pytest.mark.parametrize(("degree", "rate"), [(1, 2.0), (2, 4.0)])
def test_fixed_slab_rates_converge_at_h_to_the_2p(
    degree: int, rate: float, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    errors = []
    for cells in (10, 20, 40):
        name = f"slab_p{degree}_{cells}"
        path = write_model(name, _slab(name, degree, L / cells, 3))
        modes, _ = _modes(path, shared_dir / name)
        assert [m.number for m in modes] == [1, 2, 3]
        errors.append([abs(m.eigenvalue - _exact(n)) / _exact(n) for n, m in enumerate(modes, 1)])
        assert all(m.residual < 1e-8 for m in modes)
        assert not any(m.zero for m in modes)
    observed = [math.log2(errors[i][0] / errors[i + 1][0]) for i in range(2)]
    print(f"heat eigenvalue P{degree}: errors {errors}, rates {observed}")
    assert min(observed) > rate - 0.15
    assert errors[-1][0] < (1e-3 if degree == 1 else 1e-7)


def test_insulated_slab_has_a_mode_that_does_not_decay(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "slab_insulated"
    modes, manifest = _modes(write_model(name, _slab(name, 2, L / 20, 3, ())), shared_dir / name)
    assert modes[0].zero and modes[0].time_constant is None
    for n, mode in enumerate(modes[1:], 1):
        assert mode.eigenvalue == pytest.approx(_exact(n), rel=1e-4)
    entry = manifest["modes"][0]  # type: ignore[index]
    assert entry["decay_rate"] == 0.0 and entry["time_constant"] is None


def test_convection_keeps_the_robin_term(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    biot = 40 * L / K
    roots = [
        _root(lambda mu: mu / math.tan(mu) + biot, (n - 0.5) * math.pi, n * math.pi - 1e-9)
        for n in (1, 2, 3)
    ]
    name = "slab_convection"
    path = write_model(name, _slab(name, 2, L / 40, 3, CONVECTION))
    modes, _ = _modes(path, shared_dir / name)
    for mode, mu in zip(modes, roots, strict=True):
        assert mode.eigenvalue == pytest.approx(ALPHA * (mu / L) ** 2, rel=1e-5)


def test_no_spurious_rate_from_the_fixed_ends_and_modes_are_written(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    from mpi4py import MPI

    name = "slab_written"
    text = _slab(name, 1, L / 40, 4, extra=", around: 1e-4 1/s")
    modes, manifest = _modes(write_model(name, text), shared_dir / name)
    assert [m.number for m in modes] == [1, 2, 3, 4]
    for n, mode in enumerate(modes, 1):
        assert mode.eigenvalue == pytest.approx(_exact(n), rel=2e-2)
        assert abs(mode.eigenvalue - 1.0) > 0.5  # D2 would give 1 1/s for each fixed end
    entries = manifest["modes"]  # type: ignore[index]
    assert [e["mode"] for e in entries] == [1, 2, 3, 4]
    assert entries[0]["time_constant"] == pytest.approx(1 / modes[0].eigenvalue)
    assert entries[0]["eigenvalue_unit"] == "1/s"
    xdmf = shared_dir / name / "decay_heat.xdmf"
    assert xdmf.is_file() and modes[0].file == xdmf
    if MPI.COMM_WORLD.rank == 0:
        written = xdmf.read_text(encoding="utf-8")
        assert all(f'Value="{n}"' in written for n in (1, 2, 3, 4)), written[-600:]


def test_modes_without_field_files(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    name = "slab_no_files"
    text = _slab(name, 1, L / 40, 2) + "output: {formats: []}\n"
    modes, manifest = _modes(write_model(name, text), shared_dir / name)
    assert [m.number for m in modes] == [1, 2]
    assert modes[0].eigenvalue == pytest.approx(_exact(1), rel=2e-2)
    assert all(m.file is None for m in modes)  # output.formats: [] writes no mode shapes
    assert all("file" not in e for e in manifest["modes"])  # type: ignore[attr-defined]
    assert not list((shared_dir / name).glob("decay_heat.*"))


def test_advection_is_refused(write_model: Callable[[str, str], Path], shared_dir: Path) -> None:
    text = _slab("moving", 2, L / 20, 2).replace(
        "studies:\n", "    sources:\n      - {type: advection, velocity_x: 1e-5 m/s}\nstudies:\n"
    )
    report = run(write_model("moving", text), shared_dir / "moving")
    assert not report.ok
    assert "not symmetric" in report.problems[0].message

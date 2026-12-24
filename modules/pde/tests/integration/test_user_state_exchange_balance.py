"""An exchange between a field that stores and a state variable: is it conserved (ADR 0042)?

The smallest case, a closed box: uniform ``u`` (a transient ``pde``, damping 1) and a state
``y`` (``bound`` in the model) that takes what ``u`` gives, ``u' = -(k u - k y)`` and
``y' = k u - k y``, from ``u = 1``, ``y = 0``. Exact: ``u + y = 1`` always and
``y = (1 - exp(-2 k t)) / 2``, so 1/2 each once ``k t`` is large, however stiff the exchange.

- **``coupling: implicit``** (decision of 23/12/2026): the variable takes the carrier's rule,
  solved inside its forms, so the box is closed for any ``k``.
- **``coupling: explicit``** (the default): the variable has a scheme of its own, so the amounts
  given and taken differ. The run measures the difference and notes it, with its size,
  which here must be the box's true error.

Serial and ``mpirun -n 2``.
"""

from __future__ import annotations

import csv
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

BOX = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [box]
  boundaries: [start, end]
  source: {{primitive: interval, size: [1 m], sides: {{start: xmin, end: xmax}}}}
mesh: {{max_size: 0.5 m}}
materials: {{}}
parameters: {{k: {k} 1/s}}
physics:
  u:
    type: pde
    equation:
      form: coefficient
      field: u
      unit: "1"
      source_unit: 1/s
      coefficients:
        damping: 1
        diffusion: 1 m^2/s
        absorption: {{expression: "k"}}
        source: {{expression: "{source}"}}
    initial: {{u: 1}}
state_variables:
  bound: {{physics: u, rate: "{rate}", initial: 0, coupling: {coupling}, scheme: {scheme}}}
studies:
  main:
    steps: [{{type: transient, span: {{end: {end} s, step: 1 s}}, scheme: {time_scheme}}}]
probes:
  at: {{point: [0.3 m]}}
output: {{formats: []}}
"""
WARNING = re.compile(r"state variable bound .*up to ([0-9.e+-]+) % of")


def _last(path: Path, name: str) -> float:
    """The last value of ``name`` at the probe, read on rank 0 and shared."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    value = None
    if comm.rank == 0:
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        value = float(rows[-1][next(key for key in rows[0] if key.startswith(f"{name} ["))])
    found: float = comm.bcast(value, root=0)
    return found


def _box(
    write_model: Callable[[str, str], Path],
    folder: Path,
    k: float,
    *,
    coupling: str = "implicit",
    scheme: str = "exponential",
    time_scheme: str = "backward_euler",
    rate: str = "k*u - k*bound",
    source: str = "k*bound",
    end: int = 20,
) -> tuple[float, float, float | None]:
    """Run a box; return ``u``, ``y`` at the end and the warned fraction (``None`` if none)."""
    name = f"box_{coupling}_{scheme}_{time_scheme}_{k:g}".replace(".", "p").replace("+", "")
    text = BOX.format(name=name, k=k, coupling=coupling, scheme=scheme, rate=rate,
                      time_scheme=time_scheme, source=source, end=end)  # fmt: skip
    out = folder / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    u = _last(out / "main_u_probes.csv", "u")
    y = _last(out / "main_u_bound_probes.csv", "bound")
    notes = [n for n in report.result.info.get("notes", ()) if "not conserved" in n]
    assert len(notes) <= 1
    warned = float(WARNING.search(notes[0]).group(1)) / 100 if notes else None
    print(f"{name}: u {u:.6f} y {y:.6f} u + y - 1 = {u + y - 1:+.2e}, warned {warned}")
    return u, y, warned


@pytest.mark.parametrize("scheme", ["exponential", "explicit", "implicit"])  # none is used
@pytest.mark.parametrize("k", [0.1, 1.0, 46.0, 1000.0])
def test_a_closed_box_is_conserved(
    write_model: Callable[[str, str], Path], shared_dir: Path, k: float, scheme: str
) -> None:
    u, y, warned = _box(write_model, shared_dir, k, scheme=scheme)
    assert u + y == pytest.approx(1.0, abs=1e-9)
    assert u - y == pytest.approx((1 + 2 * k) ** -20.0, abs=1e-9)  # backward Euler's, 20 steps
    assert warned is None


@pytest.mark.parametrize("scheme", ["exponential", "implicit"])
@pytest.mark.parametrize("k", [0.5, 1.0, 5.0])
def test_the_run_warns_with_the_true_error(
    write_model: Callable[[str, str], Path], shared_dir: Path, scheme: str, k: float
) -> None:
    """The box starts with nothing in ``y`` and errs to one side: the worst error is the last."""
    u, y, warned = _box(write_model, shared_dir, k, coupling="explicit", scheme=scheme)
    assert warned is not None
    assert warned == pytest.approx(abs(u + y - 1) / y, rel=0.02)


@pytest.mark.parametrize("k", [46.0, 1000.0])
def test_the_stiff_box_that_locks_is_warned(
    write_model: Callable[[str, str], Path], shared_dir: Path, k: float
) -> None:
    """The field cannot change: ``u`` stays 1 and ``y`` follows it, so the total doubles."""
    u, y, warned = _box(write_model, shared_dir, k, coupling="explicit")
    assert u + y == pytest.approx(2.0, abs=1e-3)  # the defect, measured
    assert warned == pytest.approx(1.0, rel=0.02)


@pytest.mark.parametrize("k", [0.01, 0.5, 46.0])
def test_crank_nicolson_conserves_from_its_first_step(
    write_model: Callable[[str, str], Path], shared_dir: Path, k: float
) -> None:
    """Its two start-up steps, each two backward Euler halves, included."""
    u, y, warned = _box(write_model, shared_dir, k, time_scheme="crank_nicolson", end=4)
    assert u + y == pytest.approx(1.0, abs=1e-9)
    assert u - y == pytest.approx((1 + k) ** -4.0 * ((1 - k) / (1 + k)) ** 2, abs=1e-9)
    assert warned is None


def test_a_state_the_field_does_not_read_is_not_warned(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    """The same stiff rate, but nothing reads ``y``: there is no exchange to conserve."""
    _, _, warned = _box(write_model, shared_dir, 5.0, source="k*0.5")
    assert warned is None

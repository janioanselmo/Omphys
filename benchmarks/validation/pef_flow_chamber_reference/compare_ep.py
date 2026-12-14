r"""Stage 3: the cell-scale model with electroporation, against the reference export E5.

**Omphys runs** (``build_models.py ep_*``, ``omphys sweep``; one folder per case,
``results/<variant>/point_<i>``, one set of files per transient step of the study
``pulses``, stems ``pulses_step<n>_electric``):

* the potential on the probes every few degrees on the faces of the membrane and of
  the wall: the transmembrane voltage as the jump of the potential, Vm(theta, t), at the
  pole and its largest value over the angles (the same for the wall, Vw);
* the pore density ``Nt`` on the probes (``..._Nt_probes.csv``): at the pole probe and
  along the membrane's mid-line, Nt(theta, t); its minimum, maximum and mean over the
  membrane (``..._Nt_regions.csv``);
* the region integrals (``..._regions.csv``): mean of |grad V| d_m, of logNt and of
  the membrane conductivity, and the fractions of the membrane (wall) above the
  thresholds;
* the memory: every reset of ``N_eq`` is in the manifest (``engine.events``).

**E5** (folder in ``OMPHYS_REFERENCE_E5``): per case and reference variant, a series table
``e5_<case>_<variant>_grid.csv`` (fixed output grid) or ``..._steps.csv`` (the solver's
steps), first column ``t (s)``, the pole probes, ``N_eq``, the membrane and wall
operators (``maxop_mem(...)``, ``aveop_mem(...)``, ``maxop_wall(...)``,
``aveop_wall(...)``); and ``e5_<case>_<variant>_profiles.csv``, long format (``time
label``, ``t (s)``, ``theta from top pole (deg)``, ``Vm=|E|*d_m (V)``, ``Nt (1/m^2)``,
...). Columns are found by the start of their names; ``nan`` cells are skipped.

**Quantities and provisional tolerances** (plan of the benchmark, stage 3; replaced by the
reference's own spread, E6, once measured):

* Vm and Vw at the pole and their largest values: within 1 % on the plateau of every
  pulse (``PLATEAU``), relative to the reference at each instant;
* log10 Nt at the pole, of its maximum and of its mean, logNt (maximum, mean) and
  log10 N_eq at every reset: within 0.05 at the end of every pulse, at the end of the
  run and at the resets;
* the fractions (logNt above D2, D4, D6; Vm, Vw above their thresholds): within 0.02
  at every instant of the overlap; their integrals in time within 3 %;
* the instants at which Vm at the pole crosses its two thresholds, up and down, in each
  pulse: within 20 ns;
* the profiles Vm(theta) (within 1 % of its largest value) and log10 Nt(theta) (within
  0.05) at the reference's labelled instants inside the run.

Two Omphys variants of one case are compared with the same functions (mesh and time
step convergence). The reference's values are private: the report goes to the terminal
and to ``results/ep_comparison.md`` (git-ignored), and with ``--out DIR`` also to that
folder. Without ``parameters.local.yaml``, its ``electroporation`` block, a run or the
E5 folder, each part says ``skipped`` and the script exits with 0.

Usage (any Python with NumPy, PyYAML and pint)::

    python compare_ep.py [--out DIR] [variant ...]
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

import numpy as np

CASE_DIR = Path(__file__).resolve().parent
LOCAL = CASE_DIR / "parameters.local.yaml"
RESULTS = CASE_DIR / "results"
E5_ROOT = "OMPHYS_REFERENCE_E5"  # folder of the reference export E5 (full micro model)
STUDY = "pulses"
PHYSICS = "electric"
# Provisional tolerances (plan, stage 3).
TOL_VOLTAGE = 0.01  # relative, on the plateau
TOL_LOG = 0.05  # absolute, in log10
TOL_FRACTION = 0.02  # absolute
TOL_INTEGRAL = 0.03  # relative
TOL_CROSSING = 20e-9  # s
# The plateau of pulse k: from t_k + PLATEAU[0] w to t_k + w - PLATEAU[1] w (after the
# membrane has charged, before the falling edge).
PLATEAU = (0.375, 0.05)


# --------------------------------------------------------------------------- series


@dataclass(frozen=True)
class Series:
    """A scalar in time: increasing instants (s) and values, without ``nan``."""

    time: np.ndarray
    value: np.ndarray

    @classmethod
    def of(cls, time: Iterable[float], value: Iterable[float]) -> Series:
        """Sort by time, keep the last value of a repeated instant, drop ``nan``."""
        t, v = np.asarray(list(time), float), np.asarray(list(value), float)
        keep = ~(np.isnan(t) | np.isnan(v))
        t, v = t[keep], v[keep]
        order = np.argsort(t, kind="stable")
        t, v = t[order], v[order]
        last = np.append(np.diff(t) > 0, True)[: t.size]  # the last of equal instants
        return cls(t[last], v[last])

    def at(self, times: np.ndarray | float) -> np.ndarray:
        """Linear interpolation (``nan`` outside the instants)."""
        times = np.atleast_1d(np.asarray(times, float))
        out = np.interp(times, self.time, self.value)
        out[(times < self.time[0]) | (times > self.time[-1])] = np.nan
        return out

    def within(self, windows: list[tuple[float, float]]) -> np.ndarray:
        """Mask of the instants inside any of the windows (ends included)."""
        mask = np.zeros(self.time.shape, bool)
        for a, b in windows:
            mask |= (self.time >= a) & (self.time <= b)
        return mask

    def map(self, function: Callable[[np.ndarray], np.ndarray]) -> Series:
        """Return ``function`` of the values at the same instants."""
        return Series(self.time, function(self.value))


@dataclass(frozen=True)
class Pulses:
    """Timing of the pulse train (s): pulse starts, width and edge half-width."""

    starts: tuple[float, ...]
    width: float
    edge: float
    end: float

    def plateaus(self) -> list[tuple[float, float]]:
        """Return the plateau of every pulse (``PLATEAU``)."""
        a, b = PLATEAU
        return [(t + a * self.width, t + (1 - b) * self.width) for t in self.starts]

    def ends(self) -> list[float]:
        """End of every pulse: the falling edge over."""
        return [t + self.width + self.edge for t in self.starts]

    def windows(self) -> list[tuple[float, float]]:
        """From the start of every rising edge to the start of the next pulse (or the end)."""
        nexts = [*self.starts[1:], self.end]
        return [(t - self.edge, n - self.edge) for t, n in zip(self.starts, nexts, strict=True)]


# --------------------------------------------------------------------------- comparisons


def plateau_error(found: Series, reference: Series, pulses: Pulses) -> float:
    """Largest relative difference on the plateaus, at the instants of ``found``."""
    mask = found.within(pulses.plateaus())
    if not mask.any():
        return math.nan
    ref = reference.at(found.time[mask])
    ok = ~np.isnan(ref) & (ref != 0)
    if not ok.any():
        return math.nan
    errors = (found.value[mask][ok] - ref[ok]) / np.abs(ref[ok])
    return float(errors[np.argmax(np.abs(errors))])


def log_differences(found: Series, reference: Series, instants: Iterable[float]) -> list[float]:
    """log10(found) - log10(reference) at each instant (both interpolated)."""
    times = np.asarray(list(instants), float)
    if times.size == 0:
        return []
    with np.errstate(divide="ignore", invalid="ignore"):
        diff = np.log10(found.at(times)) - np.log10(reference.at(times))
    return [float(v) for v in diff]


def value_differences(found: Series, reference: Series, instants: Iterable[float]) -> list[float]:
    """Found - reference at each instant (both interpolated)."""
    times = np.asarray(list(instants), float)
    return [float(v) for v in found.at(times) - reference.at(times)] if times.size else []


def largest_difference(found: Series, reference: Series) -> float:
    """Largest |found - reference| at the instants of ``found`` within the reference's span."""
    ref = reference.at(found.time)
    ok = ~np.isnan(ref)
    return float(np.max(np.abs(found.value[ok] - ref[ok]))) if ok.any() else math.nan


def time_integral(series: Series, start: float, end: float) -> float:
    """Trapezoidal integral over [start, end] (s times the unit), the ends interpolated."""
    inside = (series.time > start) & (series.time < end)
    t = np.concatenate(([start], series.time[inside], [end]))
    v = np.concatenate((series.at(start), series.value[inside], series.at(end)))
    if np.isnan(v).any():
        return math.nan
    return float(np.sum(np.diff(t) * (v[1:] + v[:-1]) / 2))


def integral_error(found: Series, reference: Series) -> float:
    """Relative difference of the integrals in time over the common span.

    When the reference's integral is zero the absolute difference is returned.
    """
    start = max(found.time[0], reference.time[0])
    end = min(found.time[-1], reference.time[-1])
    if end <= start:
        return math.nan
    a, b = time_integral(found, start, end), time_integral(reference, start, end)
    return (a - b) / abs(b) if b else a - b


def crossings(series: Series, level: float, windows: list[tuple[float, float]]) -> list[tuple]:
    """First upward and last downward crossing of ``level`` in each window (linear).

    ``None`` where the series does not cross in that direction.
    """
    out = []
    for a, b in windows:
        mask = series.within([(a, b)])
        t, v = series.time[mask], series.value[mask] - level
        up = down = None
        for i in range(len(t) - 1):
            if v[i] < 0 <= v[i + 1] and up is None:
                up = t[i] - v[i] * (t[i + 1] - t[i]) / (v[i + 1] - v[i])
            if v[i] >= 0 > v[i + 1]:
                down = t[i] - v[i] * (t[i + 1] - t[i]) / (v[i + 1] - v[i])
        out.append((up, down))
    return out


def crossing_error(
    found: Series, reference: Series, level: float, windows: list[tuple[float, float]]
) -> tuple[float, int]:
    """Largest |found - reference| crossing instant, and the crossings that do not pair."""
    largest, unpaired = 0.0, 0
    for pair_f, pair_r in zip(
        crossings(found, level, windows), crossings(reference, level, windows), strict=True
    ):
        for f, r in zip(pair_f, pair_r, strict=True):
            if (f is None) != (r is None):
                unpaired += 1
            elif f is not None and r is not None:
                largest = max(largest, abs(f - r))
    return largest, unpaired


def profile_error(
    theta: np.ndarray, found: np.ndarray, ref_theta: np.ndarray, reference: np.ndarray
) -> float:
    """Largest |found - reference| over the angles of ``found`` (reference interpolated)."""
    order = np.argsort(ref_theta)
    ref = np.interp(theta, ref_theta[order], reference[order])
    return float(np.max(np.abs(found - ref)))


def verdict(error: float, tolerance: float) -> str:
    """``pass``, ``FAIL`` or ``-`` (no value)."""
    if error is None or (isinstance(error, float) and math.isnan(error)):
        return "-"
    return "pass" if abs(error) <= tolerance else "FAIL"


# --------------------------------------------------------------------------- Omphys runs


def _step_files(folder: Path, suffix: str) -> list[Path]:
    """Return the files ``pulses[_step<n>]_electric<suffix>`` of a run, in step order."""
    pattern = re.compile(rf"^{STUDY}(?:_step(\d+))?_{PHYSICS}{re.escape(suffix)}$")
    found = []
    for path in folder.iterdir():
        match = pattern.match(path.name)
        if match:
            found.append((int(match.group(1) or 0), path))
    return [path for _, path in sorted(found)]


def _value_column(header: list[str], name: str) -> int:
    (index,) = (i for i, h in enumerate(header) if h.startswith(f"{name} ["))
    return index


def read_probe_series(paths: Iterable[Path], name: str) -> dict[str, Series]:
    """Probe name -> series of field ``name`` over the probe CSV files of every step."""
    times: dict[str, list[float]] = {}
    values: dict[str, list[float]] = {}
    for path in paths:
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.reader(stream)
            header = next(reader)
            column = _value_column(header, name)
            for row in reader:
                if not row[column]:
                    continue
                times.setdefault(row[1], []).append(float(row[0]))
                values.setdefault(row[1], []).append(float(row[column]))
    return {probe: Series.of(times[probe], values[probe]) for probe in times}


def read_region_series(paths: Iterable[Path]) -> dict[tuple[str, str], Series]:
    """(quantity, region) -> series, over the ``_regions.csv`` files of every step."""
    times: dict[tuple[str, str], list[float]] = {}
    values: dict[tuple[str, str], list[float]] = {}
    for path in paths:
        with path.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                key = (row["quantity"], row["region"])
                times.setdefault(key, []).append(float(row["time [s]"]))
                values.setdefault(key, []).append(float(row["value"]))
    return {key: Series.of(times[key], values[key]) for key in times}


def region_quantity(series: dict[tuple[str, str], Series], name: str, region: str) -> Series:
    """Return the series of ``name`` in ``region``, or its total (empty region)."""
    return series.get((name, region)) or series[name, ""]


@dataclass(frozen=True)
class EpRun:
    """Series of one stage 3 run (SI units)."""

    vm_pole: Series
    vw_pole: Series
    vm_max: Series  # largest |E| d_m over the membrane (region series), else the largest jump
    vw_max: Series  # idem over the wall
    vm_max_jump: Series  # largest jump of the potential over the probe angles
    vw_max_jump: Series
    nt_pole: Series
    nt_max: Series
    nt_mean: Series
    regions: dict[str, Series]
    resets: Series  # N_eq after every reset
    theta: np.ndarray  # deg, the probe angles
    vm_profile: dict[float, np.ndarray] = field(default_factory=dict)  # t -> Vm(theta)
    nt_profile: dict[float, np.ndarray] = field(default_factory=dict)  # t -> Nt(theta)

    def profile_at(self, which: str, time: float) -> np.ndarray | None:
        """Vm(theta) or Nt(theta) at ``time``, linear between the two nearest outputs."""
        profile = self.vm_profile if which == "vm" else self.nt_profile
        instants = np.array(sorted(profile))
        if instants.size == 0 or not instants[0] <= time <= instants[-1]:
            return None
        i = int(np.searchsorted(instants, time))
        if instants[i] == time or i == 0:
            return profile[float(instants[i])]
        t0, t1 = instants[i - 1], instants[i]
        s = (time - t0) / (t1 - t0)
        return (1 - s) * profile[float(t0)] + s * profile[float(t1)]


def _stack(series: dict[str, Series], names: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Return the instants of the first name and the values of ``names`` (rows) at them."""
    time = series[names[0]].time
    return time, np.array([series[name].at(time) for name in names])


def read_run(folder: Path) -> EpRun:
    """Read the probes, region series and manifest of one stage 3 run."""
    potential = read_probe_series(_step_files(folder, "_probes.csv"), "electric_potential")
    pores = read_probe_series(_step_files(folder, "_Nt_probes.csv"), "Nt")
    angles = sorted({int(name[-3:]) for name in potential if name.startswith("membrane_out_")})

    def jumps(outer: str, inner: str) -> tuple[np.ndarray, np.ndarray]:
        t, out = _stack(potential, [f"{outer}_{a:03d}" for a in angles])
        inside = np.array([potential[f"{inner}_{a:03d}"].at(t) for a in angles])
        return t, out - inside

    time, vm = jumps("membrane_out", "membrane_in")
    _, vw = jumps("wall_out", "membrane_out")
    t_nt, nt = _stack(pores, [f"membrane_mid_{a:03d}" for a in angles])
    integrals = read_region_series(_step_files(folder, "_regions.csv"))
    pores_regions = read_region_series(_step_files(folder, "_Nt_regions.csv"))
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    recorded = manifest.get("engine", {}).get("events", [])  # the backend's changes (ADR 0043)
    changes = [c for c in recorded if c.get("variable") == "N_eq"]
    vm_jump = Series.of(time, np.max(np.abs(vm), axis=0))
    vw_jump = Series.of(time, np.max(np.abs(vw), axis=0))
    # The reference's largest values are pointwise, |E| d at the nodes of the shell's
    # elements (faces included); the jump is d times the field averaged across the shell,
    # a few per cent lower in the wall, where the radial field falls like 1/r^2.
    vm_pointwise = integrals.get(("membrane_max_vm", "membrane"))
    vw_pointwise = integrals.get(("wall_max_vw", "wall"))
    return EpRun(
        vm_pole=Series.of(time, np.abs(vm[0])),
        vw_pole=Series.of(time, np.abs(vw[0])),
        vm_max=vm_pointwise or vm_jump,
        vw_max=vw_pointwise or vw_jump,
        vm_max_jump=vm_jump,
        vw_max_jump=vw_jump,
        nt_pole=pores.get("pole_membrane", pores[f"membrane_mid_{angles[0]:03d}"]),
        nt_max=region_quantity(pores_regions, "Nt_max", "membrane"),
        nt_mean=region_quantity(pores_regions, "Nt_mean", "membrane"),
        regions={name: region_quantity(integrals, name, region) for name, region in REGIONS},
        resets=Series.of([c["time_s"] for c in changes], [c["value"] for c in changes]),
        theta=np.array(angles, float),
        vm_profile={float(t): np.abs(vm[:, i]) for i, t in enumerate(time)},
        nt_profile={float(t): nt[:, i] for i, t in enumerate(t_nt)},
    )


REGIONS = (
    ("membrane_mean_vm", "membrane"),
    ("membrane_mean_logNt", "membrane"),
    ("membrane_mean_sigma", "membrane"),
    ("membrane_frac_D2", "membrane"),
    ("membrane_frac_D4", "membrane"),
    ("membrane_frac_D6", "membrane"),
    ("membrane_frac_vm_low", "membrane"),
    ("membrane_frac_vm_high", "membrane"),
    ("wall_frac_vw_low", "wall"),
    ("wall_frac_vw_high", "wall"),
)


# --------------------------------------------------------------------------- E5


def read_table(path: Path) -> dict[str, np.ndarray]:
    """Columns of a CSV table with one header line, by header (``nan`` kept)."""
    with path.open(encoding="utf-8", newline="") as stream:
        rows = [row for row in csv.reader(stream) if row]
    header, data = rows[0], rows[1:]

    def number(text: str) -> float:
        try:
            return float(text)
        except ValueError:
            return math.nan

    return {name: np.array([number(row[i]) for row in data]) for i, name in enumerate(header)}


def column(table: dict[str, np.ndarray], prefix: str) -> np.ndarray | None:
    """Return the one column whose name starts with ``prefix``, or ``None``."""
    names = [name for name in table if name.startswith(prefix)]
    if len(names) > 1:
        msg = f"more than one column starts with {prefix!r}: {names}"
        raise ValueError(msg)
    return table[names[0]] if names else None


# Omphys quantity -> E5 column prefix, and how it is compared: "voltage" on the plateaus,
# "log" at the ends of the pulses and of the run, "fraction" at every instant and in time.
E5_COLUMNS: dict[str, tuple[str, str]] = {
    "vm_pole": ("Vm_pole", "voltage"),
    "vw_pole": ("Vw_pole", "voltage"),
    "vm_max": ("maxop_mem(abs(Vm", "voltage"),
    "vw_max": ("maxop_wall(abs(Vw", "voltage"),
    "vm_max_jump": ("maxop_mem(abs(Vm", "voltage"),
    "vw_max_jump": ("maxop_wall(abs(Vw", "voltage"),
    "nt_pole": ("Nt_pole at", "log"),  # not the "Nt_pole probe ..." column
    "nt_max": ("maxop_mem(Nt", "log"),
    "nt_mean": ("aveop_mem(Nt", "log"),
    "logNt_max": ("maxop_mem(logNt", "logNt"),
    "membrane_mean_logNt": ("aveop_mem(logNt", "logNt"),
    "membrane_frac_D2": ("aveop_mem(H_D2", "fraction"),
    "membrane_frac_D4": ("aveop_mem(H_D4", "fraction"),
    "membrane_frac_D6": ("aveop_mem(H_D6", "fraction"),
    "membrane_frac_vm_low": ("aveop_mem(H_Vm_low", "fraction"),
    "membrane_frac_vm_high": ("aveop_mem(H_Vm_high", "fraction"),
    "wall_frac_vw_low": ("aveop_wall(H_Vw_low", "fraction"),
    "wall_frac_vw_high": ("aveop_wall(H_Vw_high", "fraction"),
    "membrane_mean_sigma": ("aveop_mem(ec.sigmarr", "log"),
}


def run_quantities(run: EpRun, nt0: float) -> dict[str, Series]:
    """Return the Omphys series under the names of ``E5_COLUMNS``."""
    quantities = {
        "vm_pole": run.vm_pole,
        "vw_pole": run.vw_pole,
        "vm_max": run.vm_max,
        "vw_max": run.vw_max,
        "vm_max_jump": run.vm_max_jump,
        "vw_max_jump": run.vw_max_jump,
        "nt_pole": run.nt_pole,
        "nt_max": run.nt_max,
        "nt_mean": run.nt_mean,
        "logNt_max": run.nt_max.map(lambda n: np.log10(1 + n / nt0)),
    }
    quantities.update(run.regions)
    return quantities


def e5_quantities(table: dict[str, np.ndarray]) -> dict[str, Series]:
    """Return the E5 series under the names of ``E5_COLUMNS`` (the columns found)."""
    time = column(table, "t (s)")
    if time is None:
        msg = "an E5 table needs the column 't (s)'"
        raise ValueError(msg)
    out = {}
    for name, (prefix, _) in E5_COLUMNS.items():
        values = column(table, prefix)
        if values is not None and not np.isnan(values).all():
            out[name] = Series.of(time, values)
    return out


@dataclass
class Row:
    """One line of the comparison: quantity, measure, value, tolerance."""

    quantity: str
    measure: str
    error: float
    tolerance: float
    unit: str = ""

    def text(self) -> str:
        """Return the row of a Markdown table."""
        value = "-" if math.isnan(self.error) else f"{self.error:+.3g}{self.unit}"
        return (
            f"| {self.quantity} | {self.measure} | {value} | "
            f"{self.tolerance:g}{self.unit} | {verdict(self.error, self.tolerance)} |"
        )


def _largest(values: list[float]) -> float:
    finite = [v for v in values if not math.isnan(v)]
    return max(finite, key=abs) if finite else math.nan


def compare_series(
    found: dict[str, Series],
    reference: dict[str, Series],
    pulses: Pulses,
    thresholds: tuple[float, float],
    resets: tuple[Series, Series] | None = None,
) -> list[Row]:
    """Every quantity present on both sides, with its measure and tolerance."""
    rows = []
    instants = [*pulses.ends(), pulses.end]
    for name, (_, kind) in E5_COLUMNS.items():
        if name not in found or name not in reference:
            continue
        f, r = found[name], reference[name]
        if kind == "voltage":
            rows.append(Row(name, "plateau, relative", plateau_error(f, r, pulses), TOL_VOLTAGE))
        elif kind == "log":
            error = _largest(log_differences(f, r, instants))
            rows.append(Row(name, "log10 at pulse ends and end", error, TOL_LOG))
        elif kind == "logNt":
            error = _largest(value_differences(f, r, instants))
            rows.append(Row(name, "at pulse ends and end", error, TOL_LOG))
        else:
            rows.append(Row(name, "every instant", largest_difference(f, r), TOL_FRACTION))
            rows.append(
                Row(name, "integral in time, relative", integral_error(f, r), TOL_INTEGRAL)
            )
    if "vm_pole" in found and "vm_pole" in reference:
        for level in thresholds:
            error, unpaired = crossing_error(
                found["vm_pole"], reference["vm_pole"], level, pulses.windows()
            )
            measure = f"crossings of {level:g} V" + (f" ({unpaired} unpaired)" if unpaired else "")
            rows.append(Row("vm_pole", measure, error if not unpaired else math.inf, TOL_CROSSING))
    if resets is not None:
        error = _largest(reset_differences(*resets))
        rows.append(Row("N_eq", "log10 after every reset", error, TOL_LOG))
    return rows


def reset_differences(resets: Series, reference: Series) -> list[float]:
    """log10 of each reset value minus log10 of the reference's next value after it.

    ``resets`` holds the value set at each reset instant; ``reference`` is the
    memory as a series in time (its value changes at the instant, so the first
    sample after it holds the new one). Resets after the reference's last sample
    are skipped.
    """
    out = []
    for t, value in zip(resets.time, resets.value, strict=True):
        i = int(np.searchsorted(reference.time, t, side="right"))
        if i < reference.time.size and value > 0 and reference.value[i] > 0:
            out.append(math.log10(value) - math.log10(reference.value[i]))
    return out


def read_e5_profiles(path: Path) -> dict[float, dict[str, np.ndarray]]:
    """Instant (s) -> {"theta", "vm", "nt"} of an E5 profile table."""
    table = read_table(path)
    time, theta = column(table, "t (s)"), column(table, "theta")
    vm, nt = column(table, "Vm="), column(table, "Nt (")
    if time is None or theta is None or vm is None or nt is None:
        return {}
    out = {}
    for t in np.unique(time):
        mask = time == t
        out[float(t)] = {"theta": theta[mask], "vm": vm[mask], "nt": nt[mask]}
    return out


def compare_profiles(run: EpRun, profiles: dict[float, dict[str, np.ndarray]]) -> list[Row]:
    """Vm(theta) and log10 Nt(theta) at the reference's instants inside the run."""
    rows = []
    for t, ref in sorted(profiles.items()):
        vm, nt = run.profile_at("vm", t), run.profile_at("nt", t)
        if vm is not None and np.max(np.abs(ref["vm"])) > 0:
            error = profile_error(run.theta, vm, ref["theta"], ref["vm"])
            error /= float(np.max(np.abs(ref["vm"])))
            rows.append(Row("Vm(theta)", f"t = {t:.9g} s, of its largest", error, TOL_VOLTAGE))
        if nt is not None:
            with np.errstate(divide="ignore", invalid="ignore"):
                error = profile_error(run.theta, np.log10(nt), ref["theta"], np.log10(ref["nt"]))
            rows.append(Row("log10 Nt(theta)", f"t = {t:.9g} s", error, TOL_LOG))
    return rows


def e5_tables(root: Path, case: str) -> dict[str, Path]:
    """Map each reference variant to the series table of ``case`` (grid preferred)."""
    found: dict[str, Path] = {}
    for kind in ("steps", "grid"):  # grid last: it wins
        for path in sorted(root.glob(f"e5_{case}_*_{kind}.csv")):
            variant = path.name[len(f"e5_{case}_") : -len(f"_{kind}.csv")]
            found[variant] = path
    return found


# --------------------------------------------------------------------------- report


def _table(rows: list[Row]) -> list[str]:
    return [
        "| quantity | measure | Omphys - reference | tolerance | |",
        "| --- | --- | --- | --- | --- |",
        *(row.text() for row in rows),
        "",
    ]


def main(argv: list[str]) -> None:
    """Compare the stage 3 runs found in ``results/``; print and write the report."""
    out = None
    if "--out" in argv:
        at = argv.index("--out")
        out = Path(argv[at + 1])
        argv = argv[:at] + argv[at + 2 :]
    if not LOCAL.exists():
        print("parameters.local.yaml not available: skipped")
        return
    import pint
    import yaml
    from build_models import EP_VARIANTS, MICRO_CASES, ep_pulse_times

    local = yaml.safe_load(LOCAL.read_text(encoding="utf-8"))
    if "electroporation" not in local:
        print("no electroporation block in parameters.local.yaml: skipped")
        return
    ureg = pint.UnitRegistry()

    def si(text: str) -> float:
        return float(ureg.Quantity(str(text)).to_base_units().magnitude)

    params, ep = local["parameters"], local["electroporation"]
    starts, width, end, _ = ep_pulse_times(local)
    pulses = Pulses(tuple(starts), width, si(params["edge_smoothing"]), end)
    thresholds = (si(ep["Vm_low"]), si(ep["Vm_high"]))
    nt0 = si(ep["Nt0"])
    variants = argv or [v for v in EP_VARIANTS if (RESULTS / v).is_dir()]
    lines = ["# Stage 3: cell-scale model with electroporation (PRIVATE)\n"]
    lines.append(
        f"Tolerances (provisional): voltages {TOL_VOLTAGE:.0%} on the plateaus, log10 "
        f"{TOL_LOG}, fractions {TOL_FRACTION}, integrals in time {TOL_INTEGRAL:.0%}, "
        f"crossings {TOL_CROSSING * 1e9:g} ns.\n"
    )
    runs: dict[tuple[str, str], EpRun] = {}
    for variant in variants:
        for i, case in enumerate(MICRO_CASES):
            folder = RESULTS / variant / f"point_{i:03d}"
            if folder.is_dir():
                runs[variant, case] = read_run(folder)
    if not runs:
        lines.append("No stage 3 run in results/: skipped\n")
    for case in MICRO_CASES:
        mine = [(v, run) for (v, c), run in runs.items() if c == case]
        for (v_a, a), (v_b, b) in pairwise(mine):
            lines.append(f"## {case}: {v_a} against {v_b} (Omphys convergence)\n")
            quantities = (run_quantities(a, nt0), run_quantities(b, nt0))
            rows = compare_series(*quantities, pulses, thresholds)
            lines.extend(_table(rows))
    e5 = os.environ.get(E5_ROOT)
    if not e5 or not Path(e5).is_dir():
        lines.append(f"E5: {E5_ROOT} not set or not a folder: skipped\n")
    else:
        root = Path(e5)
        for (variant, case), run in runs.items():
            for ref_variant, path in e5_tables(root, case).items():
                raw = read_table(path)
                memory = column(raw, "N_eq")
                resets = None
                if memory is not None:
                    resets = (run.resets, Series.of(raw["t (s)"], memory))
                lines.append(f"## {case}: Omphys {variant} against E5 {ref_variant}\n")
                rows = compare_series(
                    run_quantities(run, nt0), e5_quantities(raw), pulses, thresholds, resets
                )
                profiles = root / f"e5_{case}_{ref_variant}_profiles.csv"
                if profiles.exists():
                    rows.extend(compare_profiles(run, read_e5_profiles(profiles)))
                lines.extend(_table(rows))
    report = "\n".join(lines) + "\n"
    print(report)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "ep_comparison.md").write_text(report, encoding="utf-8")
    if out is not None:
        out.mkdir(parents=True, exist_ok=True)
        (out / "ep_comparison.md").write_text(report, encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])

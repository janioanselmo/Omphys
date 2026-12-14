"""Run a series of the performance study and write its CSV files (ADR 0055).

Run in the FEM environment (not under MPI: it starts ``mpirun`` itself), e.g.::

    python benchmarks/performance/run_series.py --series pilot --out results/pilot

Each run (tool x case x processes x repetition) is a fresh ``mpirun`` under a time
limit, writing one JSON record (``records/``); the first ``warmup`` repetitions fill
the JIT cache and are kept out of the summary. A record already on disk is not run
again, so an interrupted series resumes where it stopped. At the end:

- ``machine.json``: CPU, cores, memory, power settings, versions, the lock's hash;
- ``series.csv``: one row per run;
- ``summary.csv``: per tool, case and process count, the median, minimum and maximum
  of each time and the median peak memory, plus the Omphys / FEniCSx ratio of the
  median wall times.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

from cases import PRIMARY_FIELD, Case  # noqa: E402
from profiling import PHASES  # noqa: E402

SCRIPTS = {"omphys": HERE / "run_omphys.py", "fenicsx": HERE / "run_fenicsx.py"}
COLUMNS = [
    "tool", "case", "physics", "dimension", "degree", "size_m", "solver", "processes",
    "repetition", "warmup", "ok", "error", "cells", "vertices", "dofs", "time_steps",
    "wall_s", *(f"{p}_s" for p in PHASES), "process_s", "peak_rss_max_mib",
    "peak_rss_sum_mib", "load_1min", "field_min", "field_max",
]  # fmt: skip


def load_series(path: Path, name: str) -> dict[str, Any]:
    """Return the series ``name`` of the YAML file ``path``."""
    import yaml

    series = yaml.safe_load(path.read_text(encoding="utf-8"))
    if name not in series:
        msg = f"no series {name!r} in {path}; there are {', '.join(series)}"
        raise SystemExit(msg)
    return dict(series[name])


def expand(blocks: Iterable[dict[str, list[Any]]]) -> list[Case]:
    """Return the cases of the series: each block's Cartesian product, no repeats, in order."""
    seen: dict[str, Case] = {}
    for block in blocks:
        keys = ("physics", "dimension", "degree", "size", "solver")
        for values in itertools.product(*(block[k] for k in keys)):
            case = Case(*values)
            seen.setdefault(case.key, case)
    return list(seen.values())


def plan(series: dict[str, Any]) -> Iterator[tuple[str, Case, int, int]]:
    """(tool, case, processes, repetition) of every run, warm-ups first for each point.

    The tools alternate inside each repetition, so a slow drift of the machine (heat,
    another program) touches both the same way.
    """
    total = int(series.get("warmup", 1)) + int(series["repetitions"])
    for case in expand(series["cases"]):
        for processes in series["processes"]:
            for repetition in range(total):
                for tool in series["tools"]:
                    if tool == "fenicsx" and not case.has_plain_equivalent:
                        continue
                    yield tool, case, int(processes), repetition


def run_one(
    tool: str,
    case: Case,
    processes: int,
    record: Path,
    workdir: Path,
    timeout: float,
    log_view: Path | None,
) -> dict[str, Any]:
    """Run one ``mpirun`` and return its record (a failed one if it did not finish)."""
    command = [
        "mpirun", "-n", str(processes), sys.executable, str(SCRIPTS[tool]), case.key,
        "--workdir", str(workdir), "--record", str(record),
    ]  # fmt: skip
    if log_view is not None:
        command += ["--log-view", str(log_view)]
    env = {**os.environ, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
    env.setdefault("UCX_TLS", "self,sm,tcp")
    load = os.getloadavg()[0] if hasattr(os, "getloadavg") else None
    started = time.perf_counter()
    try:
        done = subprocess.run(
            command, env=env, timeout=timeout, capture_output=True, text=True, check=False
        )
        error = "" if done.returncode == 0 else f"exit {done.returncode}: {done.stderr[-500:]}"
    except subprocess.TimeoutExpired:
        error = f"timeout after {timeout:g} s"
    elapsed = time.perf_counter() - started
    result: dict[str, Any] = {}
    if record.exists():
        result = json.loads(record.read_text(encoding="utf-8"))
    if error or not result:
        result = {"ok": False, "error": error or "no record written"}
    result.update({"process_s": round(elapsed, 3), "load_1min": load})
    record.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def row(
    record: dict[str, Any], tool: str, case: Case, processes: int, rep: int, warm: bool
) -> dict[str, Any]:
    """CSV row of one run."""
    fields = record.get("fields") or {}
    primary = PRIMARY_FIELD[case.physics]
    first = next((v for k, v in fields.items() if k.split(".")[-1] == primary), [None, None])
    return {
        **dict.fromkeys(COLUMNS, ""),
        **{k: record.get(k, "") for k in COLUMNS},
        "tool": tool,
        "case": case.key,
        "physics": case.physics,
        "dimension": case.dimension,
        "degree": case.degree,
        "size_m": case.size,
        "solver": case.solver,
        "processes": processes,
        "repetition": rep,
        "warmup": warm,
        "ok": bool(record.get("ok")),
        "error": record.get("error", ""),
        "field_min": first[0],
        "field_max": first[1],
    }


def summarize(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Median, minimum and maximum per tool, case and process count (warm-ups left out)."""
    groups: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
    for r in rows:
        if r["ok"] and not r["warmup"]:
            groups.setdefault((r["tool"], r["case"], int(r["processes"])), []).append(r)
    out: list[dict[str, Any]] = []
    for (tool, key, processes), runs in groups.items():
        entry: dict[str, Any] = {"tool": tool, "case": key, "processes": processes}
        first = runs[0]
        for name in ("physics", "dimension", "degree", "size_m", "solver", "cells", "dofs"):
            entry[name] = first[name]
        entry["runs"] = len(runs)
        for column in ("wall_s", *(f"{p}_s" for p in PHASES), "process_s"):
            values = [float(r[column]) for r in runs if r.get(column) not in ("", None)]
            if values:
                entry[f"{column}_median"] = statistics.median(values)
                entry[f"{column}_min"] = min(values)
                entry[f"{column}_max"] = max(values)
        memory = [float(r["peak_rss_sum_mib"]) for r in runs if r["peak_rss_sum_mib"] != ""]
        entry["peak_rss_sum_mib_median"] = statistics.median(memory) if memory else ""
        out.append(entry)
    plain = {(e["case"], e["processes"]): e for e in out if e["tool"] == "fenicsx"}
    for entry in out:
        other = plain.get((entry["case"], entry["processes"]))
        if entry["tool"] == "omphys" and other and other.get("wall_s_median"):
            entry["overhead_ratio"] = entry["wall_s_median"] / other["wall_s_median"]
            entry["same_dofs"] = entry["dofs"] == other["dofs"]
    return out


def check_same_problem(rows: list[dict[str, Any]], rtol: float = 1e-6) -> list[str]:
    """Cases where Omphys and plain FEniCSx disagree on the unknowns or the field maximum."""
    found: dict[tuple[str, int], dict[str, Any]] = {}
    issues: list[str] = []
    for r in rows:
        if r["ok"]:
            found.setdefault((r["case"], int(r["processes"])), {})[r["tool"]] = r
    for (key, processes), tools in sorted(found.items()):
        if {"omphys", "fenicsx"} <= tools.keys():
            a, b = tools["omphys"], tools["fenicsx"]
            if a["dofs"] != b["dofs"]:
                issues.append(f"{key} n={processes}: unknowns {a['dofs']} != {b['dofs']}")
            high_a, high_b = float(a["field_max"]), float(b["field_max"])
            if abs(high_a - high_b) > rtol * max(abs(high_b), 1e-300):
                issues.append(f"{key} n={processes}: field max {high_a:.9g} != {high_b:.9g}")
    return issues


def machine() -> dict[str, Any]:
    """Return what the numbers depend on: CPU, cores, memory, power settings and versions."""
    info: dict[str, Any] = {
        "recorded": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "logical_cpus": os.cpu_count(),
    }
    cpuinfo = _read("/proc/cpuinfo")
    models = [
        line.split(":", 1)[1].strip() for line in cpuinfo.splitlines() if "model name" in line
    ]
    info["cpu"] = models[0] if models else platform.processor()
    cores = {line for line in cpuinfo.splitlines() if line.startswith(("physical id", "core id"))}
    info["physical_cores_seen"] = len({c for c in cores if c.startswith("core id")}) or None
    for line in _read("/proc/meminfo").splitlines():
        if line.startswith("MemTotal"):
            info["memory_gib"] = round(int(line.split()[1]) / 1024**2, 1)
    info["wsl"] = "microsoft" in _read("/proc/version").lower()
    governor = _read("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor").strip()
    info["cpu_governor"] = governor or None
    info["windows_power_plan"] = _command(["powercfg.exe", "/getactivescheme"])
    info["windows_cpu"] = _command(
        ["powershell.exe", "-NoProfile", "-Command",
         "(Get-CimInstance Win32_Processor | Select-Object -First 1 | ForEach-Object "
         "{ $_.Name + ' | cores ' + $_.NumberOfCores + ' | threads ' "
         "+ $_.NumberOfLogicalProcessors })"]
    )  # fmt: skip
    info["windows_on_battery"] = _command(
        ["powershell.exe", "-NoProfile", "-Command",
         "(Get-CimInstance Win32_Battery | Select-Object -First 1).BatteryStatus"]
    )  # fmt: skip
    mpirun = (_command(["mpirun", "--version"]) or "").splitlines()
    info["mpirun"] = [line.strip() for line in mpirun if "ersion" in line][:2]
    info["versions"] = _versions()
    lock = ROOT / "conda-lock.yml"
    if lock.exists():
        info["conda_lock_sha256"] = hashlib.sha256(lock.read_bytes()).hexdigest()
    info["git_commit"] = _command(["git", "-C", str(ROOT), "rev-parse", "HEAD"]) or _head(ROOT)
    status = _command(["git", "-C", str(ROOT), "status", "--porcelain=v1", "--branch"])
    # None: git could not read the checkout (a Windows worktree seen from WSL)
    info["git_dirty"] = None if status is None else len(status.splitlines()) > 1
    return info


def _versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for name in (
        "dolfinx",
        "basix",
        "ufl",
        "ffcx",
        "petsc4py",
        "mpi4py",
        "gmsh",
        "numpy",
        "omphys",
    ):
        try:
            module = __import__(name)
            versions[name] = str(getattr(module, "__version__", "?"))
        except ImportError:
            continue
    try:
        from petsc4py import PETSc

        versions["petsc"] = ".".join(str(v) for v in PETSc.Sys.getVersion())
    except ImportError:
        pass
    return versions


def _head(root: Path) -> str | None:
    """Commit of the checkout read from ``.git`` without git (a Windows worktree in WSL)."""
    dot = root / ".git"
    folder = dot
    if dot.is_file():  # a worktree: "gitdir: F:/.../.git/worktrees/<name>"
        target = dot.read_text(encoding="utf-8").split(":", 1)[1].strip()
        if not Path(target).exists() and target[1:2] == ":":  # Windows path, seen from WSL
            target = f"/mnt/{target[0].lower()}{target[2:]}"
        folder = Path(target)
    head = _read(str(folder / "HEAD")).strip()
    if not head.startswith("ref: "):
        return head or None
    ref = head[5:]
    common = folder
    if (folder / "commondir").exists():
        common = (folder / _read(str(folder / "commondir")).strip()).resolve()
    for base in (folder, common):
        if value := _read(str(base / ref)).strip():
            return value
    for line in _read(str(common / "packed-refs")).splitlines():
        if line.endswith(" " + ref):
            return line.split()[0]
    return None


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _command(command: list[str]) -> str | None:
    if shutil.which(command[0]) is None:
        return None
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() or None


def write_csv(path: Path, rows: list[dict[str, Any]], columns: list[str] | None = None) -> None:
    """Write ``rows`` with ``columns`` (default: every key, in order of appearance)."""
    if columns is None:
        columns = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    """Run the series; return 1 if a run failed or the two tools disagree."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--series", default="pilot", help="name of the series in the file")
    parser.add_argument("--file", type=Path, default=HERE / "series.yaml")
    parser.add_argument("--out", type=Path, required=True, help="folder of the results")
    parser.add_argument("--only", default="", help="run only cases whose key contains this")
    parser.add_argument("--max-processes", type=int, default=0, help="skip larger counts")
    parser.add_argument("--log-view", action="store_true", help="keep PETSc's -log_view")
    parser.add_argument("--dry-run", action="store_true", help="list the runs and stop")
    args = parser.parse_args(argv)

    series = load_series(args.file, args.series)
    if args.max_processes:
        series["processes"] = [n for n in series["processes"] if n <= args.max_processes]
    runs = [r for r in plan(series) if args.only in r[1].key]
    warm = int(series.get("warmup", 1))
    if args.dry_run:
        for tool, case, processes, rep in runs:
            print(tool, case.key, processes, rep)
        print(f"{len(runs)} runs")
        return 0
    records, workdir = args.out / "records", args.out / "work"
    records.mkdir(parents=True, exist_ok=True)
    (args.out / "machine.json").write_text(json.dumps(machine(), indent=2) + "\n", "utf-8")
    rows: list[dict[str, Any]] = []
    for number, (tool, case, processes, rep) in enumerate(runs, start=1):
        record = records / f"{tool}-{case.key}-n{processes}-r{rep}.json"
        if record.exists():
            result = json.loads(record.read_text(encoding="utf-8"))
        else:
            log = records / f"{record.stem}.log_view.txt" if args.log_view else None
            result = run_one(
                tool, case, processes, record, workdir, float(series["timeout_s"]), log
            )
            status = "ok" if result.get("ok") else f"FAILED ({result.get('error', '')[:80]})"
            print(
                f"[{number}/{len(runs)}] {record.stem}: {result.get('wall_s', 0):.2f} s {status}",
                flush=True,
            )
        rows.append(row(result, tool, case, processes, rep, rep < warm))
    write_csv(args.out / "series.csv", rows, COLUMNS)
    summary = summarize(rows)
    write_csv(args.out / "summary.csv", summary)
    issues = check_same_problem([r for r in rows if not r["warmup"]])
    for issue in issues:
        print("DIFFERENT PROBLEM:", issue)
    failed = sum(1 for r in rows if not r["ok"])
    print(f"{len(rows)} runs, {failed} failed; {args.out / 'summary.csv'}")
    return 1 if failed or issues else 0


if __name__ == "__main__":
    raise SystemExit(main())

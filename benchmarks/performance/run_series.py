"""Run a series of the performance study and write its CSV files (ADR 0055).

Run in the FEM environment (not under MPI: it starts ``mpirun`` itself), e.g.::

    python benchmarks/performance/run_series.py --series pilot --out results/pilot

Each run (tool x case x processes x repetition) is a fresh ``mpirun`` under a time
limit, writing one JSON record (``records/``); the first ``warmup`` repetitions fill
the JIT cache and are kept out of the summary. A record already on disk is not run
again, so an interrupted series resumes where it stopped. At the end:

- ``machine.json``: CPU, cores, memory, power settings, versions, the lock's hash;
- ``series.csv``: one row per run recorded so far, those of earlier sessions included;
- ``summary.csv``: per tool, case and process count, the median, minimum and maximum
  of each time and the median peak memory, plus the Omphys / FEniCSx ratio of the
  median wall times.
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import itertools
import json
import os
import platform
import shutil
import signal
import statistics
import subprocess
import sys
import time
import tomllib
from collections.abc import Iterable, Iterator
from datetime import datetime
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
    "linear_solves", "linear_iterations", "wall_s", *(f"{p}_s" for p in PHASES), "process_s",
    "peak_rss_max_mib", "peak_rss_sum_mib", "load_1min", "field_min", "field_max",
]  # fmt: skip


POWER_KEY = r"HKLM:\SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes"
POWER_MODES = {
    "ded574b5-45a0-4f42-8737-46345c09c238": "best performance",
    "00000000-0000-0000-0000-000000000000": "balanced",
    "961cc777-2547-4f9d-8174-7d86181b8a7a": "best power efficiency",
}
"""Power modes of Windows 11 (the slider of the settings), by identifier."""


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


def points(series: dict[str, Any]) -> list[tuple[Case, int]]:
    """(case, processes) of the series in order, no repeats.

    A block may have its own ``processes``, instead of those of the series: weak scaling
    needs one mesh size per process count.
    """
    seen: dict[tuple[str, int], tuple[Case, int]] = {}
    for block in series["cases"]:
        for case in expand([block]):
            for processes in block.get("processes", series["processes"]):
                seen.setdefault((case.key, int(processes)), (case, int(processes)))
    return list(seen.values())


def selected(case: Case, patterns: Iterable[str]) -> bool:
    """Whether the case's key contains one of ``patterns`` (``*`` allowed); true without any."""
    wanted = [f"*{pattern}*" for pattern in patterns if pattern]
    return not wanted or any(fnmatch.fnmatchcase(case.key, pattern) for pattern in wanted)


def plan(series: dict[str, Any]) -> Iterator[tuple[str, Case, int, int]]:
    """(tool, case, processes, repetition) of every run, warm-ups first for each point.

    The tools alternate inside each repetition, so a slow drift of the machine (heat,
    another program) touches both the same way.
    """
    total = int(series.get("warmup", 1)) + int(series["repetitions"])
    for case, processes in points(series):
        for repetition in range(total):
            for tool in series["tools"]:
                if tool == "fenicsx" and not case.has_plain_equivalent:
                    continue
                yield tool, case, processes, repetition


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
    code, stderr = _run_group(command, env, timeout)
    if code is None:
        error = f"timeout after {timeout:g} s"
    else:
        error = "" if code == 0 else f"exit {code}: {stderr[-500:]}"
    elapsed = time.perf_counter() - started
    result: dict[str, Any] = {}
    if record.exists():
        result = json.loads(record.read_text(encoding="utf-8"))
    if error or not result:
        result = {"ok": False, "error": error or "no record written"}
    result.update({"process_s": round(elapsed, 3), "load_1min": load})
    record.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return result


def _run_group(command: list[str], env: dict[str, str], timeout: float) -> tuple[int | None, str]:
    """Run ``command``; return its exit code (``None`` past ``timeout`` s) and its stderr.

    Past the limit, or if the driver itself is stopped, the whole process group is ended:
    stopping ``mpirun`` alone could leave its processes running next to the following runs.
    """
    child = subprocess.Popen(
        command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        errors="replace", start_new_session=True,
    )  # fmt: skip
    try:
        _, stderr = child.communicate(timeout=timeout)
    except BaseException as stop:
        for number in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(child.pid, number)
                child.communicate(timeout=10)
                break
            except ProcessLookupError:
                break
            except subprocess.TimeoutExpired:
                continue
        if isinstance(stop, subprocess.TimeoutExpired):
            return None, ""
        raise
    return child.returncode, stderr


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
        entry["linear_iterations"] = first.get("linear_iterations", "")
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
    """Cases where Omphys and plain FEniCSx disagree.

    On the unknowns, on the field maximum (``rtol``) or, with the iterative solver, on the
    iterations (more than one per linear solve): then one of the two solves another problem,
    or with another preconditioner.
    """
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
            work_a, work_b = a.get("linear_iterations", ""), b.get("linear_iterations", "")
            if "iterative" in key and "" not in (work_a, work_b):
                solves = int(b.get("linear_solves") or 1)
                if abs(int(work_a) - int(work_b)) > solves:  # one iteration more or less each
                    issues.append(f"{key} n={processes}: linear iterations {work_a} != {work_b}")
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
    # The "power mode" of the Windows settings, on top of the plan; empty: never changed
    info["windows_power_mode"] = _command(
        ["powershell.exe", "-NoProfile", "-Command",
         f"(Get-ItemProperty '{POWER_KEY}').ActiveOverlayAcPowerScheme"]
    )  # fmt: skip
    if name := POWER_MODES.get(info["windows_power_mode"] or ""):
        info["windows_power_mode"] = name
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
    # `omphys` above is the version of the installed package; with PYTHONPATH the code that
    # runs is the checkout's
    project = tomllib.loads(_read(str(ROOT / "core/pyproject.toml"))).get("project", {})
    info["omphys_checkout_version"] = project.get("version")
    info["omphys_from_checkout"] = _imports_checkout()
    lock = ROOT / "conda-lock.yml"
    if lock.exists():
        info["conda_lock_sha256"] = hashlib.sha256(lock.read_bytes()).hexdigest()
    info["git_commit"] = _command(["git", "-C", str(ROOT), "rev-parse", "HEAD"]) or _head(ROOT)
    # The results of a series are written inside the checkout: they do not make it dirty
    status = _command(
        ["git", "-C", str(ROOT), "status", "--porcelain=v1", "--branch", "--", ".",
         ":(exclude)benchmarks/performance/results"]
    )  # fmt: skip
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


def _imports_checkout() -> bool:
    """Whether ``import omphys`` takes the package from this checkout."""
    try:
        import omphys
    except ImportError:
        return False
    return Path(omphys.__file__).resolve().is_relative_to(ROOT)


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
        done = subprocess.run(
            command, capture_output=True, text=True, errors="replace", timeout=30, check=False
        )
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


def _record(records: Path, tool: str, case: Case, processes: int, rep: int) -> Path:
    """File of the record of one run."""
    return records / f"{tool}-{case.key}-n{processes}-r{rep}.json"


def main(argv: list[str] | None = None) -> int:
    """Run the series; return 1 if a run failed or the two tools disagree."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--series", default="pilot", help="name of the series in the file")
    parser.add_argument("--file", type=Path, default=HERE / "series.yaml")
    parser.add_argument("--out", type=Path, required=True, help="folder of the results")
    parser.add_argument(
        "--only", nargs="+", default=[], metavar="PATTERN",
        help="run only the cases whose key contains one of these ('*' allowed: '2d-p1-*-direct')",
    )  # fmt: skip
    parser.add_argument(
        "--deadline", type=datetime.fromisoformat, metavar="'YYYY-MM-DD HH:MM'",
        help="start no run after this local time (the one running is left to finish)",
    )  # fmt: skip
    parser.add_argument("--max-processes", type=int, default=0, help="skip larger counts")
    parser.add_argument("--log-view", action="store_true", help="keep PETSc's -log_view")
    parser.add_argument("--dry-run", action="store_true", help="list the runs and stop")
    args = parser.parse_args(argv)

    series = load_series(args.file, args.series)
    if args.max_processes:
        for block in [series, *(b for b in series["cases"] if "processes" in b)]:
            block["processes"] = [n for n in block["processes"] if n <= args.max_processes]
    everything = list(plan(series))
    runs = [r for r in everything if selected(r[1], args.only)]
    warm = int(series.get("warmup", 1))
    records, workdir = args.out / "records", args.out / "work"
    if args.dry_run:
        for run in runs:
            print(*(getattr(value, "key", value) for value in run))
        done = sum(_record(records, *run).exists() for run in runs)
        print(f"{len(runs)} runs, {done} already recorded, {len(runs) - done} to run")
        return 0
    records.mkdir(parents=True, exist_ok=True)
    (args.out / "machine.json").write_text(json.dumps(machine(), indent=2) + "\n", "utf-8")
    for number, (tool, case, processes, rep) in enumerate(runs, start=1):
        record = _record(records, tool, case, processes, rep)
        if record.exists():
            continue
        if args.deadline is not None and datetime.now() >= args.deadline:
            print(f"deadline: stopped before run {number} of {len(runs)}", flush=True)
            break
        log = records / f"{record.stem}.log_view.txt" if args.log_view else None
        result = run_one(tool, case, processes, record, workdir, float(series["timeout_s"]), log)
        status = "ok" if result.get("ok") else f"FAILED ({result.get('error', '')[:80]})"
        print(
            f"{time.strftime('%H:%M:%S')} [{number}/{len(runs)}] {record.stem}: "
            f"{result.get('wall_s', 0):.2f} s {status}",
            flush=True,
        )
    # Every record of the series, so that running it in parts ends with the whole CSV
    rows: list[dict[str, Any]] = []
    for tool, case, processes, rep in everything:
        record = _record(records, tool, case, processes, rep)
        if record.exists():
            result = json.loads(record.read_text(encoding="utf-8"))
            rows.append(row(result, tool, case, processes, rep, rep < warm))
    write_csv(args.out / "series.csv", rows, COLUMNS)
    summary = summarize(rows)
    write_csv(args.out / "summary.csv", summary)
    issues = check_same_problem([r for r in rows if not r["warmup"]])
    for issue in issues:
        print("DIFFERENT PROBLEM:", issue)
    failed = sum(1 for r in rows if not r["ok"])
    print(f"{len(rows)} of {len(everything)} runs recorded, {failed} failed; {args.out}")
    return 1 if failed or issues else 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Check that this machine is ready for a series whose numbers count (ADR 0055).

    python benchmarks/performance/preflight.py --out results/2026-12-24-i7-8565U

Reads only: no setting of the machine is changed and no program is stopped. Each check
prints one line; the exit code is 1 if one fails. ``--accept <check>`` lets a failed check
pass (it is still printed), ``--wait`` gives the load time to come down.

Checks: ``commit`` (clean checkout, the one ``omphys`` is imported from, and the commit of
the records already in ``--out``), ``lock`` (the conda packages are those of
``conda-lock.yml``), ``power`` (mains power, and Windows set not to sleep on it), ``load``
(load average, and the CPU use Windows sees when under WSL) and ``others`` (no other
simulation or test run).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from run_series import ROOT, _command, _read, machine  # noqa: E402

MAX_LOAD = 0.5
"""One-minute load average above which something else is running."""

MAX_WINDOWS_CPU = 25
"""CPU use seen by Windows, in %, above which something else is running."""

SIMULATION = re.compile(r"mpirun|mpiexec|hydra_pmi_proxy|pytest|omphys|dolfinx|gmsh|run_\w+\.py")
"""Command lines that are taken for a simulation or a test run."""


def locked_packages(lock: Path) -> set[str]:
    """``name-version-build`` of the linux-64 conda packages of a lock file."""
    import yaml

    found = set()
    for package in yaml.safe_load(lock.read_text(encoding="utf-8"))["package"]:
        if package["manager"] == "conda" and package["platform"] == "linux-64":
            found.add(re.sub(r"\.(conda|tar\.bz2)$", "", package["url"].rsplit("/", 1)[1]))
    return found


def check_lock(prefix: Path, lock: Path) -> list[str]:
    """Differences between the conda environment ``prefix`` and the lock file."""
    installed = {path.stem for path in (prefix / "conda-meta").glob("*.json")}
    if not installed:
        return [f"{prefix} is not a conda environment"]
    wanted = locked_packages(lock)
    return [
        *(f"not installed: {name}" for name in sorted(wanted - installed)),
        *(f"not in the lock: {name}" for name in sorted(installed - wanted)),
    ]


def check_commit(info: dict[str, Any], out: Path | None) -> list[str]:
    """Return what is wrong with the checkout, given :func:`run_series.machine`."""
    problems = []
    if info["git_dirty"] is None:
        problems.append("git cannot read this checkout: run from a clone in the Linux file system")
    elif info["git_dirty"]:
        problems.append("the checkout has changes that are not committed (git status)")
    if not info["omphys_from_checkout"]:
        problems.append("omphys is not imported from this checkout (set PYTHONPATH)")
    earlier = None if out is None else _read(str(out / "machine.json"))
    if earlier:
        before = json.loads(earlier)
        for key in ("git_commit", "conda_lock_sha256"):
            if before.get(key) != info.get(key):
                problems.append(
                    f"{out} was measured with another {key} ({before.get(key)}): use that one "
                    "or another folder"
                )
    return problems


def sleeps_after(report: str) -> int | None:
    """Seconds without use after which Windows sleeps on mains power (0: never).

    From ``powercfg /query``, whose text depends on the language: the last two numbers are
    the settings on mains power and on battery.
    """
    values = re.findall(r"0x([0-9a-fA-F]{8})", report)
    return int(values[-2], 16) if len(values) >= 2 else None


def check_power(info: dict[str, Any]) -> list[str]:
    """Mains power and no sleep, as Windows tells them (WSL), or the Linux power supplies."""
    if not info["wsl"]:
        supplies = Path("/sys/class/power_supply")
        batteries = [_read(str(p / "status")).strip() for p in supplies.glob("BAT*")]
        return ["on battery"] if "Discharging" in batteries else []
    problems = []
    line = _command(
        ["powershell.exe", "-NoProfile", "-Command",
         "Add-Type -AssemblyName System.Windows.Forms; "
         "[string][System.Windows.Forms.SystemInformation]::PowerStatus.PowerLineStatus"]
    )  # fmt: skip
    if line != "Online":
        problems.append(f"not on mains power (Windows says {line})")
    for setting in ("STANDBYIDLE", "HIBERNATEIDLE"):
        report = _command(["powercfg.exe", "/query", "SCHEME_CURRENT", "SUB_SLEEP", setting])
        if seconds := sleeps_after(report or ""):
            problems.append(f"Windows sleeps after {seconds / 60:g} min on mains power: {setting}")
    return problems


def check_load(info: dict[str, Any]) -> list[str]:
    """Load of Linux, and of Windows under WSL (its programs do not show in the former)."""
    problems = []
    load = os.getloadavg()[0]
    if load > MAX_LOAD:
        problems.append(f"load average {load:.2f}, above {MAX_LOAD}")
    if info["wsl"]:
        time.sleep(3)  # the CPU the previous checks used
        used = _command(
            ["powershell.exe", "-NoProfile", "-Command",
             "Start-Sleep 5; (Get-CimInstance Win32_Processor | "
             "Measure-Object LoadPercentage -Average).Average"]
        )  # fmt: skip
        try:
            percent = float((used or "").replace(",", "."))
        except ValueError:
            problems.append("the CPU use of Windows could not be read")
        else:
            if percent > MAX_WINDOWS_CPU:
                problems.append(f"Windows uses {percent:g} % of the CPU, above {MAX_WINDOWS_CPU}")
    return problems


def other_simulations(processes: dict[int, tuple[int, str]], me: int) -> list[str]:
    """Return the simulations among ``processes`` (pid: parent, command) but ``me`` and parents."""
    mine = set()
    while me in processes and me not in mine:
        mine.add(me)
        me = processes[me][0]
    return [
        f"pid {pid}: {command[:100]}"
        for pid, (_, command) in sorted(processes.items())
        if pid not in mine and SIMULATION.search(command)
    ]


def _processes() -> dict[int, tuple[int, str]]:
    found = {}
    for folder in Path("/proc").glob("[0-9]*"):
        command = _read(str(folder / "cmdline")).replace("\0", " ").strip()
        stat = _read(str(folder / "stat")).rpartition(")")[2].split()
        if command and len(stat) > 1:
            found[int(folder.name)] = (int(stat[1]), command)
    return found


def main(argv: list[str] | None = None) -> int:
    """Run the checks; return 1 if one that was not accepted fails."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="folder of the results, to resume into")
    parser.add_argument("--only", nargs="+", default=[], metavar="CHECK", help="only these")
    parser.add_argument("--accept", nargs="+", default=[], metavar="CHECK", help="may fail")
    parser.add_argument("--wait", type=float, default=0.0, help="minutes to wait for the load")
    args = parser.parse_args(argv)

    info = machine()
    checks: dict[str, Callable[[], list[str]]] = {
        "commit": lambda: check_commit(info, args.out),
        "lock": lambda: check_lock(Path(sys.prefix), ROOT / "conda-lock.yml"),
        "power": lambda: check_power(info),
        "others": lambda: other_simulations(_processes(), os.getpid()),
        "load": lambda: check_load(info),
    }
    unknown = {*args.only, *args.accept} - checks.keys()
    if unknown:
        parser.error(f"unknown check {', '.join(sorted(unknown))}; there are {', '.join(checks)}")
    failed = False
    until = time.monotonic() + 60 * args.wait
    for name, check in checks.items():
        if args.only and name not in args.only:
            continue
        problems = check()
        while problems and name in ("others", "load") and time.monotonic() < until:
            print(f"{name}: {problems[0]}; checked again in 30 s", flush=True)
            time.sleep(30)
            problems = check()
        accepted = name in args.accept
        failed = failed or bool(problems and not accepted)
        print(f"{name}: {'ok' if not problems else 'accepted' if accepted else 'FAILED'}")
        for problem in problems[:10]:
            print(f"  {problem}")
        if len(problems) > 10:
            print(f"  and {len(problems) - 10} more")
    print(
        f"power plan: {info['windows_power_plan']}; power mode: {info['windows_power_mode']}; "
        f"omphys {info['omphys_checkout_version']} at {info['git_commit']}"
    )
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())

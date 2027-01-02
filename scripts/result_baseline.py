r"""Keep what a released version of Omphys computes, to compare a later one with it (C1, C2).

    python scripts/result_baseline.py list 1.6.1                  # the models
    python scripts/result_baseline.py prepare 1.6.1 --work WORK   # needs git and PyYAML
    python scripts/result_baseline.py run 1.6.1 --work WORK       # with the released image
    python scripts/result_baseline.py run 1.6.1 --work WORK --engine here --repeat 2
    python scripts/result_baseline.py run 2.0.0rc1 --models 1.6.1 --work WORK    # a later engine
    python scripts/result_baseline.py compare 1.6.0 1.6.1
    python scripts/result_baseline.py prepare 1.99.99 --work WORK     # every tag of 1.x
    python scripts/result_baseline.py open 1.99.99 --work WORK        # the code here, no engine

The models are those of ``examples/`` and ``benchmarks/`` in the tags from v1.0.0 to the version.
One that is the same in several tags, with the files it reads, counts once: comments do not count.
``prepare`` writes the files of the tags to ``WORK``. ``run`` needs only the standard library: it
solves one model at a time and writes ``benchmarks/compatibility/<version>/<model>.json``. Models
that have their file are skipped, so a run that was interrupted goes on where it stopped; one that
was stopped by the time limit or by the system is tried again. ``--only``, ``--skip`` and
``--part 2/5`` choose a part of the list, for several machines: their files go in one folder.

``--engine here`` uses the Omphys of the Python that runs this script, for a computer without
Docker. It stops if any part of Omphys there has another version. ``packages`` makes such a Python
from an environment that has the FEM stack: a small one, with links to it and the packages of
PyPI, that leaves the environment as it is::

    python scripts/result_baseline.py packages 1.6.1 --to WORK/python-1.6.1
    WORK/python-1.6.1/bin/python scripts/result_baseline.py run 1.6.1 --work WORK --engine here

A model that fails is a result too: its message is kept. The numbers are in SI. ``--repeat 2``
solves each model twice and keeps the difference as the third value of a number: it is the noise,
and a comparison asks for no less than ten times that.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import textwrap
import time
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "benchmarks" / "compatibility"
CHANGES = STORE / "intended_changes.yaml"
IMAGE = "ghcr.io/janioanselmo/omphys"
FOLDERS = ("examples", "benchmarks")
SECONDS = 5400
"""Time limit of a model; the longest one measured took 50 minutes, on a busy machine."""
PARTNER_SECONDS = 120
"""The same for one side of a co-simulation: with preCICE there, it waits for the other."""
PRECICE = "preCICE and the other side of the co-simulation"
RELATIVE = 1e-6
"""Relative difference that a comparison accepts where no noise was measured. Two runs of 1.6.1 on
one computer gave the same 12 digits in 23 of 24 models; in the other, only a flow that balances
moved, by 4e-14 W/m. This leaves room for another processor, which is not measured yet."""
NOISE_FACTOR = 10.0
ROUNDING = 1e-9
"""Part of the natural size of a quantity under which a number is the rounding of a zero. The
largest one between 1.6.1 on two computers was 1e-10, a reaction across the load of a cantilever;
the reaction along that load, which balances it, was itself off by 8e-10 of it."""

PACKAGES = (
    *("omphys", "omphys-battery", "omphys-bio", "omphys-chemistry", "omphys-cosim"),
    *("omphys-electric", "omphys-flow", "omphys-heat", "omphys-multiphysics", "omphys-pde"),
    *("omphys-solid", "omphys-species"),
)
"""What the released image has, all in one version."""

_VALIDATION = "benchmarks/validation/"
_ABLATION = ("make_mesh.py", "ablation.msh")
RECIPES: dict[str, tuple[tuple[str, ...], ...]] = {
    f"{_VALIDATION}capacitor_fringing_reference/model.yaml": (("make_mesh.py", "capacitor.msh"),),
    f"{_VALIDATION}hydrogen_thermal_diffusivity_reference/model.yaml": (
        ("make_mesh.py", "square.msh"),
    ),
    f"{_VALIDATION}rf_ablation_reference/model.yaml": (_ABLATION,),
    f"{_VALIDATION}rf_ablation_reference/exact_isothermal.yaml": (_ABLATION,),
    f"{_VALIDATION}rf_ablation_reference/published.yaml": (
        (*_ABLATION, "--published", "--near", "0.02", "--surface", "0.3", "--far", "2"),
    ),
    f"{_VALIDATION}microstructure_conductivity/model.yaml": (
        ("image_to_mesh.py", "reference/rectangles.png", "microstructure.vtk"),
    ),
    f"{_VALIDATION}petri_electrodes_reference/model.template.yaml": (
        ("make_mesh.py", "petri.msh", "--parameters", "parameters.example.yaml"),
        (
            *("build_model.py", "--parameters", "parameters.example.yaml"),
            *("--output", "model.example.yaml"),
        ),
    ),
}
"""Python commands that write what a model needs and is not in the repository, in its folder."""
WRITTEN = {f"{_VALIDATION}petri_electrodes_reference/model.template.yaml": "model.example.yaml"}
"""The model that a recipe writes from a template."""
LEFT_OUT = {
    f"{_VALIDATION}pef_flow_chamber_reference/*": "its values are not in the repository",
}
GUIDES_LEFT_OUT = {
    "docs/explanation/architecture.md": "a sketch of the format, with blocks that were planned",
    "docs/reference/model-file.md#1@1.[01].0": "no version ran it: an eigenvalue step with a "
    "tabulated density, which `validate` refuses too since 1.3.0 (#523)",
}
"""Models of the guides that are not opened, with the reason."""

NOT_SOLVED = {
    "cylinder_vortex_shedding@1.1.0": "the same mesh, steps and values as "
    "cylinder_vortex_shedding@1.6.0, which gives the cell sizes as parameters; each takes 13 to "
    "22 minutes",
}
"""Models that are listed and not solved, with the reason: their record has it."""

_THERMAL_STRESS = f"{_VALIDATION}thermal_stress_reference/"
_HELD = 210e9 * 1.248e-5 * 280
"""Stress, in Pa, of its carbon steel held while it warms by the 280 K between its two sides."""
SCALES: dict[str, dict[str, tuple[float, str]]] = {
    f"{_THERMAL_STRESS}joint.yaml": {
        "main.1.solid.reaction_force": (_HELD * math.pi * (0.05**2 - 0.04**2), "N"),
    },
    f"{_THERMAL_STRESS}pad.yaml": {
        "main.1.solid.reaction_force": (_HELD * 0.03**2, "N"),
    },
    f"{_THERMAL_STRESS}strip.yaml": {
        "main.1.solid.reaction_force": (_HELD * 0.01, "N/m"),
    },
    "examples/multiphysics/thermal_stress_bar/model.yaml": {
        "steady.1.heat.heat_flow": (50.0 * 100 / 1.0 * 0.05, "W/m"),
    },
}
"""Size of a quantity that is zero in every place, but for rounding: the reactions of a body that
nothing loads and the heat flow of a bar at one temperature. It is by hand, for no number of the
results has it: the stress of the held steel over the section, and the flow that the 100 K to which
the bar is warmed would give along it.
"""

Numbers = dict[str, list[Any]]
"""``<what> [<where>]`` to value, unit and, if there is any, the difference between two runs."""


# ------------------------------------------------------------------------------ the models
@dataclass(frozen=True)
class Case:
    """A model of one or more tags, and how to solve it."""

    id: str
    path: str
    """In the repository, in the last tag that has it."""
    first: str
    last: str
    key: str
    """Of what the model says and of the files it reads."""
    sweep: bool = False
    needs: str = ""
    """What the released engine does not bring: such a model is expected to fail."""

    @property
    def folder(self) -> str:
        """Folder of the model, among the files that ``prepare`` wrote."""
        return posixpath.join(self.last, posixpath.dirname(self.path))

    @property
    def model(self) -> str:
        """Name of the file to solve, in that folder."""
        return WRITTEN.get(self.path, posixpath.basename(self.path))


def number(version: str) -> tuple[int, ...]:
    """Return ``v1.6.1`` or ``1.6.1`` as numbers; a text that is no version comes after all."""
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version)
    return tuple(map(int, found.groups())) if found else (10**6,)


def _git(*arguments: str) -> bytes:
    return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, check=True).stdout


def tags(version: str) -> list[str]:
    """Return the tags of the final versions from v1.0.0 to ``version``, in order."""
    found = [t for t in _git("tag").decode().split() if re.fullmatch(r"v\d+\.\d+\.\d+", t)]
    found = [t for t in found if (1, 0, 0) <= number(t) <= number(version)]
    return sorted(found, key=number)


def _texts(node: Any) -> Iterator[str]:
    if isinstance(node, Mapping):
        for value in node.values():
            yield from _texts(value)
    elif isinstance(node, list):
        for value in node:
            yield from _texts(value)
    elif isinstance(node, str):
        yield node


def files_read(path: str, tree: Mapping[str, str], data: Mapping[str, Any]) -> dict[str, str]:
    """Return the files that a model names, or its recipe, and their hashes.

    Parameters
    ----------
    path : str
        The model.
    tree : mapping of str to str
        Hash of each file of the tag.
    data : mapping of str to Any
        What each YAML file of the tag says.
    """
    folder = posixpath.dirname(path)
    names = [name for command in RECIPES.get(path, ()) for name in command]
    waiting = [posixpath.normpath(posixpath.join(folder, n)) for n in names]
    waiting += _named(path, data)
    found: dict[str, str] = {}
    while waiting:
        file = waiting.pop()
        if file in tree and file != path and file not in found:
            found[file] = tree[file]
            waiting += _named(file, data)
    return {posixpath.relpath(file, folder): found[file] for file in sorted(found)}


def _named(file: str, data: Mapping[str, Any]) -> list[str]:
    folder = posixpath.dirname(file)
    return [
        posixpath.normpath(posixpath.join(folder, text))
        for text in _texts(data.get(file))
        if text and len(text) < 200 and "\n" not in text
    ]


def _needs(model: Mapping[str, Any]) -> str:
    cosimulation = model.get("co_simulation")
    kind = cosimulation.get("type") if isinstance(cosimulation, Mapping) else None
    if kind == "precice":
        return PRECICE
    if kind == "battery_cell":
        return "PyBaMM"
    types = {p.get("type") for p in (model.get("physics") or {}).values() if isinstance(p, dict)}
    return "omphys-rf" if types & {"electromagnetic_waves", "cavity_modes"} else ""


def _short(path: str) -> str:
    name = path.removesuffix(".yaml").removesuffix(".template").removesuffix("/model")
    for start in (_VALIDATION, "examples/", "benchmarks/"):
        name = name.removeprefix(start)
    return name.replace("/", ".")


def cases_of(versions: Sequence[tuple[str, Mapping[str, str], Mapping[str, Any]]]) -> list[Case]:
    """Return the different models of some tags.

    Parameters
    ----------
    versions : sequence of tuple
        For each tag, in order: its name, the hash of each file and what each YAML file says.
    """
    seen: dict[str, Case] = {}
    for tag, tree, data in versions:
        for path, model in data.items():
            if not isinstance(model, Mapping) or not {"schema_version", "studies"} <= set(model):
                continue
            if any(fnmatchcase(path, pattern) for pattern in LEFT_OUT):
                continue
            said = json.dumps([model, files_read(path, tree, data)], sort_keys=True, default=str)
            key = hashlib.sha256(said.encode()).hexdigest()[:16]
            first = seen[key].first if key in seen else tag
            identity = f"{_short(path)}@{first.removeprefix('v')}"
            seen[key] = Case(identity, path, first, tag, key, needs=_needs(model))
            if "sweep" in model:
                sweep = replace(seen[key], id=f"{identity}.sweep", sweep=True)
                seen[f"{key}.sweep"] = sweep
    return sorted(seen.values(), key=lambda case: case.id)


def read_tags(names: Iterable[str]) -> list[tuple[str, dict[str, str], dict[str, Any]]]:
    """Read the files of the models of some tags from git."""
    import yaml

    said: dict[str, Any] = {}
    versions = []
    for tag in names:
        tree = {}
        for line in _git("ls-tree", "-r", "-z", tag, "--", *FOLDERS).decode().split("\0"):
            if line:
                about, path = line.split("\t", 1)
                tree[path] = about.split()[2]
        data = {}
        for path, blob in tree.items():
            if path.endswith((".yaml", ".yml")):
                if blob not in said:
                    said[blob] = yaml.safe_load(_git("cat-file", "blob", blob))
                data[path] = said[blob]
        versions.append((tag, tree, data))
    return versions


def prepare(version: str, work: Path) -> list[Case]:
    """Write the files of the tags and the list of the models to a folder."""
    cases = cases_of(read_tags(tags(version)))
    for tag in sorted({case.last for case in cases}, key=number):
        shutil.rmtree(work / tag, ignore_errors=True)
        archive = _git(
            *("-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", tag, "--", *FOLDERS)
        )
        with tarfile.open(fileobj=io.BytesIO(archive)) as files:
            files.extractall(work / tag, filter="data")
    text = json.dumps([asdict(case) for case in cases], indent=1)
    (work / f"cases-{version}.json").write_text(text + "\n", encoding="utf-8")
    return cases


def chosen(
    cases: Sequence[Case], only: Sequence[str], skip: Sequence[str], part: tuple[int, int]
) -> list[Case]:
    """Return the models that match, and of those every ``part[1]``-th from ``part[0]``."""
    kept = [
        case
        for case in cases
        if (not only or any(fnmatchcase(case.id, p) for p in only))
        and not any(fnmatchcase(case.id, p) for p in skip)
    ]
    return kept[part[0] - 1 :: part[1]]


# ------------------------------------------------------------------------------ the engine
@dataclass(frozen=True)
class Outcome:
    """How a command ended."""

    code: int
    seconds: float
    output: str
    errors: str


@dataclass(frozen=True)
class Engine:
    """Python with Omphys, in the released image or here; it works in ``work``."""

    work: Path
    image: str = ""
    """Empty for the Python that runs this script."""

    def command(self, arguments: Sequence[str], folder: str, limit: int) -> list[str]:
        """Return the command that runs Python in a folder of ``work``, stopped at the limit."""
        stopped = ["timeout", "-k", "30", str(limit)]
        if not self.image:
            return [*stopped, sys.executable, *arguments]
        user: list[str] = []
        if sys.platform != "win32":  # the files are of who runs it, not of the image's user
            user = ["--user", f"{os.getuid()}:{os.getgid()}"]
        environment = [part for k, v in self.settings().items() for part in ("-e", f"{k}={v}")]
        mount = ["-v", f"{self.work}:/work", "-w", posixpath.join("/work", folder)]
        docker = ["docker", "run", "--rm", *user, *mount, *environment, self.image]
        return [*docker, *stopped, "python", *arguments]

    def settings(self) -> dict[str, str]:
        """Return the environment: one thread, and a cache of compiled forms in ``work``."""
        cache = "/work/cache" if self.image else str(self.work / "cache")
        one = {f"{name}_NUM_THREADS": "1" for name in ("OMP", "OPENBLAS", "MKL")}
        return {**one, "UCX_TLS": "self,sm,tcp", "XDG_CACHE_HOME": cache}

    def python(self, arguments: Sequence[str], folder: str, limit: int) -> Outcome:
        """Run Python with some arguments."""
        (self.work / "cache").mkdir(parents=True, exist_ok=True)
        start = time.monotonic()
        done = subprocess.run(
            self.command(arguments, folder, limit),
            cwd=self.work / folder,
            env=os.environ if self.image else {**os.environ, **self.settings()},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return Outcome(done.returncode, time.monotonic() - start, done.stdout, done.stderr)


_ABOUT = """
import importlib.metadata as m, json, platform
parts = {}
for d in m.distributions():
    name = (d.metadata["Name"] or "").lower()
    if name == "omphys" or name.startswith("omphys-"):
        parts.setdefault(name, d.version)
others = {}
for name in ("fenics-dolfinx", "petsc4py", "slepc4py", "gmsh", "numpy", "scipy"):
    try:
        others[name] = m.version(name)
    except m.PackageNotFoundError:
        pass
try:
    import gmsh
    others["gmsh"] = gmsh.__version__
except (ImportError, OSError):
    pass
cpu = ""
try:
    lines = open("/proc/cpuinfo", encoding="utf-8").read().splitlines()
    cpu = next(x.split(":", 1)[1].strip() for x in lines if x.startswith("model name"))
except (OSError, StopIteration):
    pass
print(json.dumps({"parts": parts, "stack": {**others, "python": platform.python_version()},
                  "processor": cpu}))
"""


def about(engine: Engine, version: str) -> dict[str, Any]:
    """Return the versions of the engine.

    Raises
    ------
    SystemExit
        If it does not start or if a part of Omphys has another version.
    """
    outcome = engine.python(["-c", _ABOUT], ".", 300)
    if outcome.code:
        raise SystemExit(f"the engine does not start:\n{outcome.errors.strip()[-2000:]}")
    found: dict[str, Any] = json.loads(outcome.output.strip().splitlines()[-1])
    other = {name: v for name, v in found["parts"].items() if v != version}
    if other or "omphys" not in found["parts"]:
        raise SystemExit(f"the engine is not Omphys {version}: {other or 'no omphys there'}")
    return {
        "omphys": version,
        "modules": ", ".join(sorted(set(found["parts"]) - {"omphys"})),
        "where": engine.image or "packages",
        **found["stack"],
        "processor": found["processor"],
    }


def make_packages(version: str, to: Path) -> None:
    """Make a Python with the published packages and links to the FEM stack of this one.

    What this one has of Omphys, such as an editable install, is left out.
    """
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(to)], check=True)
    place = "lib/python{}.{}/site-packages".format(*sys.version_info)
    for entry in sorted((Path(sys.prefix) / place).iterdir()):
        if not re.match(r"(_editable_impl_|__editable__\W*)?omphys|__pycache__", entry.name):
            (to / place / entry.name).symlink_to(entry)
    wanted = [f"{name}=={version}" for name in PACKAGES]
    pip = [sys.executable, "-m", "pip", "install", "--no-deps", "--only-binary", ":all:"]
    subprocess.run([*pip, "--quiet", "--target", str(to / place), *wanted], check=True)


# ------------------------------------------------------------------------------ the migration
_YAML_BLOCK = re.compile(r"^( *)```yaml[^\n]*\n(.*?)^ *```", re.MULTILINE | re.DOTALL)


def guide_models(pages: Iterable[tuple[str, str, str]]) -> dict[str, str]:
    """Return the complete models written in the guides, each text once.

    Parameters
    ----------
    pages : iterable of tuple
        Tag, path and text of each page, the tags in order.
    """
    found: dict[str, str] = {}
    seen = set()
    for tag, path, page in pages:
        blocks = (textwrap.dedent(block) for _, block in _YAML_BLOCK.findall(page))
        models = [b for b in blocks if re.search(r"^schema_version:", b, re.MULTILINE)]
        for count, text in enumerate(models, 1):
            if text in seen or not re.search(r"^studies:", text, re.MULTILINE):
                continue
            seen.add(text)  # one that is left out is, in the later tags too
            name = f"{path}#{count}@{tag.removeprefix('v')}"
            if not any(fnmatchcase(n, p) for n in (name, path) for p in GUIDES_LEFT_OUT):
                found[name] = text
    return found


def read_guides(names: Iterable[str]) -> Iterator[tuple[str, str, str]]:
    """Read the guides and the pages next to the examples of some tags from git."""
    for tag in names:
        listed = _git("ls-tree", "-r", "-z", "--name-only", tag).decode().split("\0")
        for path in listed:
            if path.endswith(".md") and not path.startswith(("docs/adr/", "governance/")):
                yield tag, path, _git("cat-file", "blob", f"{tag}:{path}").decode()


def not_opened(text: str, folder: Path) -> list[str]:
    """Return why a model of 1.x is not the same model here, before and after ``omphys migrate``.

    It is read as it is, which migrates it in memory, and as ``omphys migrate`` writes it. Both
    have to be valid and the same model, and the written one has to need nothing more.
    """
    from omphys.interfaces.api import migrate_text, validate_text

    as_it_is = validate_text(text, folder)
    if not as_it_is.ok:
        return [f"refused: {problem}" for problem in as_it_is.problems]
    written = migrate_text(text)
    if not written.ok:
        return [f"not migrated: {problem}" for problem in written.problems]
    if not written.needed:
        return ["it is not a file of an older version"]
    if migrate_text(written.after).needed:
        return ["what the migration writes needs another migration"]
    migrated = validate_text(written.after, folder)
    if not migrated.ok:
        return [f"refused once migrated: {problem}" for problem in migrated.problems]
    return [] if migrated.model == as_it_is.model else ["another model once migrated"]


def open_all(
    cases: Sequence[Case], guides: Mapping[str, str], work: Path, old: str, new: str
) -> int:
    """Open the models with the Omphys of this Python; return how many it does not open.

    A refusal that an intended change covers, by its ``status``, is shown and not counted.
    """
    import yaml

    changes = changes_between(
        yaml.safe_load(CHANGES.read_text(encoding="utf-8"))["changes"], old, new
    )
    models = {}
    for case in cases:
        folder = work / case.folder
        if case.path in WRITTEN:  # the model, and not the mesh, which needs Gmsh
            subprocess.run([sys.executable, *RECIPES[case.path][-1]], cwd=folder, check=True)
        models[case.id] = (folder / case.model).read_text(encoding="utf-8"), folder
    models |= {name: (text, work) for name, text in guides.items()}
    refused = 0
    for name, (text, folder) in models.items():
        problems = not_opened(text, folder)
        reason = _reason(changes, name, "status") if problems else ""
        refused += bool(problems) and not reason
        for problem in problems[:5]:
            print(f"{name}: {problem}" + (f" [{reason}]" if reason else ""))
    print(f"{len(cases)} models and {len(guides)} of the guides; {refused} do not open")
    return refused


# ------------------------------------------------------------------------------ the numbers
def _put(numbers: Numbers, what: str, where: Iterable[object], value: object, unit: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int | float | None):
        return
    places = ", ".join(str(place) for place in where)
    name = f"{what} [{places}]" if places else what
    numbers[name] = [None if value is None else float(f"{value:.12g}"), unit]


def _head(entry: Mapping[str, Any], name: str) -> str:
    place = [entry[key] for key in ("study", "step", "physics") if entry.get(key) is not None]
    return ".".join(map(str, [*place, name]))


NOT_A_RESULT = {
    *("step", "mode", "residual", "eigenvalue_error", "total_mass"),
    *(f"{name}_{d}" for name in ("participation_factor", "free_mass") for d in "xyz"),
}
"""Numbers of a mode that say how it was solved, are the same for all, or have any sign."""


def manifest_numbers(manifest: Mapping[str, Any]) -> Numbers:
    """Return the extremes, probes, integrals, flows, modes and matrices of each step."""
    numbers: Numbers = {}
    for entry in manifest.get("fields", ()):
        for end in ("min", "max"):
            what = f"field.{_head(entry, entry['name'])}"
            _put(numbers, what, [end], entry.get(end), entry["unit"])
    for entry in manifest.get("boundary_quantities", ()):
        sides = [f"{entry['from']} to {entry['to']}"] if "from" in entry else []
        what = f"boundary.{_head(entry, entry['name'])}"
        _put(numbers, what, [entry["boundary"] or "all", *sides], entry["value"], entry["unit"])
    for entry in manifest.get("region_quantities", ()):
        what = f"region.{_head(entry, entry['name'])}"
        _put(numbers, what, [entry.get("region") or "all"], entry["value"], entry["unit"])
    for entry in manifest.get("probes", ()):
        what = f"probe.{_head(entry, entry['field'])}"
        for key in ("value", "min", "max"):
            values = entry.get(key)
            stat = [] if key == "value" else [key]
            if isinstance(values, list):
                for component, value in zip(entry["components"], values, strict=True):
                    place = [entry["probe"], component, *stat]
                    _put(numbers, what, place, value, entry["unit"])
            elif key in entry:
                _put(numbers, what, [entry["probe"], *stat], values, entry["unit"])
    for entry in manifest.get("modes", ()):
        rigid = entry["eigenvalue"] == 0.0  # any motion of a free body: its masses are too
        for key, value in entry.items():
            if rigid and key.startswith("effective_mass"):
                continue
            if key not in NOT_A_RESULT and isinstance(value, int | float):
                unit = entry.get(f"{key}_unit") or _mode_unit(key, entry)
                _put(numbers, f"mode.{_head(entry, key)}", [entry["mode"]], value, unit)
    for entry in (manifest.get("engine") or {}).get("matrices", ()):
        for row, values in zip(entry["rows"], entry["values"], strict=True):
            for column, value in zip(entry["columns"], values, strict=True):
                what = f"matrix.{_head(entry, entry['name'])}"
                _put(numbers, what, [row, column], value, entry["unit"])
    return numbers


def manifest_scales(manifest: Mapping[str, Any]) -> Numbers:
    """Return the size of the effective masses of each step: the mass of the body."""
    scales: Numbers = {}
    for entry in manifest.get("modes", ()):
        if "total_mass" in entry:
            unit = str(entry.get("mass_unit", ""))
            _put(scales, _head(entry, "effective_mass"), [], entry["total_mass"], unit)
    return scales


def _mode_unit(key: str, entry: Mapping[str, Any]) -> str:
    if key.startswith("eigenvalue"):
        return str(entry.get("eigenvalue_unit", ""))
    if key.startswith("effective_mass"):
        return str(entry.get("mass_unit", ""))
    return {"decay_rate": "1/s", "load_factor": "1"}.get(key, "")


def history_numbers(folder: Path) -> Numbers:
    """Return the smallest, largest and mean value of each series that a run wrote as a table.

    A probe on a line is one series, with every point at every instant. The mean, over the rows,
    is what sees a change in the middle of a transient step or of a line.
    """
    numbers: Numbers = {}
    for file in sorted(folder.glob("*.csv")):
        kind = re.search(r"_(probes|regions|boundaries)$", file.stem)
        if kind is None:
            continue
        series: dict[tuple[str, tuple[str, ...], str], list[float]] = defaultdict(list)
        with file.open(encoding="utf-8", newline="") as stream:
            for row in csv.DictReader(stream):
                for name, place, unit, value in _row(kind[1], row):
                    if value:
                        series[name, place, unit].append(float(value))
        for (name, place, unit), values in series.items():
            if len(values) < 2:
                continue
            what = f"history.{file.stem[: kind.start()]}.{name}"
            _put(numbers, what, [*place, "min"], min(values), unit)
            _put(numbers, what, [*place, "max"], max(values), unit)
            _put(numbers, what, [*place, "mean"], sum(values) / len(values), unit)
            _put(numbers, f"{what}.rows", place, len(values), "1")
    return numbers


def _row(kind: str, row: Mapping[str, str]) -> Iterator[tuple[str, tuple[str, ...], str, str]]:
    """Name, place, unit and value of what is in a row of a table."""
    if kind != "probes":
        place = [row.get("region") or row.get("boundary") or "all"]
        if row.get("from"):
            place.append(f"{row['from']} to {row['to']}")
        yield row["quantity"], tuple(place), row["unit"], row["value"]
        return
    for column, value in row.items():
        name, _, unit = column.rpartition(" [")
        if not name or name == "time" or (name in {"x", "y", "z", "r"} and unit == "m]"):
            continue
        field_name, bracket, component = name.partition("[")
        place = [row["probe"], *([component.rstrip("]")] if bracket else [])]
        yield field_name, tuple(place), unit.removesuffix("]"), value


def sweep_numbers(summary: Mapping[str, Any]) -> Numbers:
    """Return the table of a sweep, and which points failed."""
    numbers: Numbers = {}
    columns = summary.get("columns", {})
    for point in summary.get("points", ()):
        done = point.get("status") in {"done", "skipped"}
        _put(numbers, "sweep.solved", [point["index"]], int(done), "1")
        for name, result in (point.get("results") or {}).items():
            if name in columns:
                _put(numbers, name, [f"point {point['index']}"], result["value"], result["unit"])
    return numbers


def with_noise(runs: Sequence[Numbers]) -> Numbers:
    """Return the numbers of the first run, with the largest difference to the others if any."""
    first, *others = runs
    kept: Numbers = {}
    for name, (value, unit) in first.items():
        there = [run[name][0] for run in others if name in run]
        known = [abs(v - value) for v in there if v is not None and value is not None]
        spread = max(known, default=0.0)
        kept[name] = [value, unit, float(f"{spread:.2g}")] if spread else [value, unit]
    return kept


# ------------------------------------------------------------------------------ a run
def _tail(outcome: Outcome, work: Path) -> str:
    """Return the end of what a command said, without the folders of the computer."""
    text = outcome.errors.strip() or outcome.output.strip()
    for folder in (str(work), "/work"):
        text = text.replace(f"{folder}/", "")
    return text[-2000:]


def _status(outcome: Outcome, limit: int) -> str:
    if outcome.code == 0:
        return "done"
    if outcome.code == 124 or (outcome.code in {137, -9} and outcome.seconds >= limit):
        return "timeout"
    return "killed" if outcome.code in {137, -9} else "failed"


@dataclass
class _Solved:
    status: str
    seconds: float
    message: str = ""
    warnings: list[str] = field(default_factory=list)
    mesh: dict[str, Any] = field(default_factory=dict)
    engine: dict[str, Any] = field(default_factory=dict)
    numbers: Numbers = field(default_factory=dict)
    scales: Numbers = field(default_factory=dict)


def solve(engine: Engine, case: Case, limit: int, keep: bool = False) -> _Solved:
    """Solve a model once and read its numbers; the results are deleted afterwards."""
    out = PurePosixPath("out", case.id)
    folder = engine.work / out
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    if case.needs == PRECICE:
        limit = min(limit, PARTNER_SECONDS)
    root = "/work" if engine.image else str(engine.work)
    commands = [list(command) for command in RECIPES.get(case.path, ())]
    verb = "sweep" if case.sweep else "run"
    commands.append(["-m", "omphys", verb, case.model, "-o", f"{root}/{out}"])
    spent = 0.0
    for command in commands:
        outcome = engine.python(command, case.folder, limit)
        spent += outcome.seconds
        status = _status(outcome, limit)
        if status != "done":
            break
    if status in {"timeout", "killed"}:  # a form half compiled would stop the next runs
        shutil.rmtree(engine.work / "cache", ignore_errors=True)
    solved = _Solved(status, round(spent, 1))
    if status != "done":
        solved.message = _tail(outcome, engine.work)
    lines = f"{outcome.output}\n{outcome.errors}".splitlines()
    said = (line.strip() for line in lines)
    solved.warnings = [w for w in dict.fromkeys(said) if w.startswith("warning:")]
    first = folder / "point_000" if case.sweep else folder
    if (first / "manifest.json").exists():
        manifest = json.loads((first / "manifest.json").read_text(encoding="utf-8"))
        solved.mesh = {key: manifest["mesh"][key] for key in ("cells", "vertices")}
        told = manifest.get("engine") or {}
        names = ("unknowns", "time_steps", "newton_iterations", "dolfinx", "petsc")
        solved.engine = {key: told[key] for key in names if key in told}
        if not case.sweep:
            solved.numbers = manifest_numbers(manifest) | history_numbers(folder)
            solved.scales = manifest_scales(manifest)
    if case.sweep and (folder / "sweep.json").exists():
        summary = json.loads((folder / "sweep.json").read_text(encoding="utf-8"))
        solved.numbers = sweep_numbers(summary)
    if not keep:
        shutil.rmtree(folder, ignore_errors=True)
    return solved


def record(case: Case, runs: Sequence[_Solved], told: Mapping[str, Any]) -> dict[str, Any]:
    """Return what is kept of a model."""
    first = next((run for run in runs if run.status != "done"), runs[0])
    entry: dict[str, Any] = {
        "model": {"path": case.path, "first": case.first, "last": case.last, "key": case.key},
        "engine": dict(told),
        "status": first.status,
    }
    if case.needs:
        entry["needs"] = case.needs
    if first.message:
        entry["message"] = first.message
    if first.warnings:
        entry["warnings"] = first.warnings
    entry["mesh"] = first.mesh
    entry["run"] = {**first.engine, "seconds": [run.seconds for run in runs]}
    if len(runs) > 1:
        entry["run"]["same_mesh"] = all(run.mesh == first.mesh for run in runs)
    scales = dict(first.scales)
    for name, (value, unit) in SCALES.get(case.path, {}).items():
        _put(scales, name, [], value, unit)
    if scales and first.status == "done":  # where a zero has nothing else to be next to
        entry["scales"] = scales
    entry["numbers"] = with_noise([run.numbers for run in runs]) if first.status == "done" else {}
    return entry


def text_of(entry: Mapping[str, Any]) -> str:
    """Return a record as JSON with one line for each number."""
    head = json.dumps({k: v for k, v in entry.items() if k != "numbers"}, indent=1)
    lines = [
        f"  {json.dumps(name)}: {json.dumps(value)}" for name, value in entry["numbers"].items()
    ]
    body = "{\n" + ",\n".join(lines) + "\n }" if lines else "{}"
    return f'{head.removesuffix("}").rstrip()},\n "numbers": {body}\n}}\n'


def finished(file: Path, case: Case) -> bool:
    """Whether a model has its result: solved, refused or left out, and still the same model."""
    try:
        entry = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    same = entry.get("model", {}).get("key") == case.key
    return same and entry.get("status") in {"done", "failed", "skipped"}


def run_all(
    engine: Engine,
    version: str,
    cases: Sequence[Case],
    out: Path,
    *,
    limit: int = SECONDS,
    repeat: int = 1,
    again: bool = False,
    keep: bool = False,
) -> None:
    """Solve the models that have no result yet, one after another."""
    left = [c for c in cases if again or not finished(out / f"{c.id}.json", c)]
    print(f"{len(cases)} models, {len(cases) - len(left)} finished before", flush=True)
    if not left:
        return
    told = about(engine, version)
    out.mkdir(parents=True, exist_ok=True)
    for count, case in enumerate(left, 1):
        reason = NOT_SOLVED.get(case.id)
        runs = [_Solved("skipped", 0.0, reason)] if reason else []
        while len(runs) < repeat and all(run.status == "done" for run in runs):
            runs.append(solve(engine, case, limit, keep))
        file = out / f"{case.id}.json"
        part = file.with_suffix(".part")
        part.write_text(text_of(record(case, runs, told)), encoding="utf-8", newline="\n")
        part.replace(file)
        seconds = " + ".join(f"{run.seconds:.0f}" for run in runs)
        print(f"{count}/{len(left)} {case.id}: {runs[-1].status}, {seconds} s", flush=True)


# ------------------------------------------------------------------------------ comparison
@dataclass(frozen=True)
class Difference:
    """What is not the same of a model."""

    case: str
    what: str
    size: float = 0.0
    """How many times what is accepted."""
    reason: str = ""
    """The intended change that explains it, or that it is no loss."""


def _groups(numbers: Numbers) -> dict[str, float]:
    """Return the largest size of each quantity over its places, the scale of values near 0."""
    sizes: dict[str, float] = defaultdict(float)
    for name, (value, *_) in numbers.items():
        what = name.partition(" [")[0]
        sizes[what] = max(sizes[what], abs(value or 0.0))
    return sizes


_NAME = re.compile(r"(field|boundary|probe|mode|history)\.(.+)\.([^.]+)")
_COMPONENT = re.compile(r"(reaction_force|force|effective_mass)_[xyzr]")


def _quantity(name: str) -> tuple[str, str, str] | None:
    """Return the kind, the place and the quantity of a number, one for the axes of a vector."""
    found = _NAME.fullmatch(name.partition(" [")[0])
    if found is None:
        return None
    vector = _COMPONENT.fullmatch(found[3])
    return found[1], found[2], vector[1] if vector else found[3]


def zeros(numbers: Numbers, scales: Mapping[str, Sequence[Any]] | None = None) -> set[str]:
    """Return the numbers that are zero but for rounding, next to the natural size of each.

    That size is the largest of the same quantity, in the same unit, in the same step of the same
    physics: over the boundaries, the probes, the modes, the axes of a vector and the whole field.
    A series is of every step of its physics, or of the one in its name. Where all of them are as
    small, as the reactions of a body that nothing loads, the size is that of ``scales``, which a
    record keeps by study, step, physics and quantity; without it no number counts as zero.
    """
    sizes: dict[tuple[str, str, str], float] = defaultdict(float)
    known = {name: found for name in numbers if (found := _quantity(name))}
    told = [(found, numbers[name]) for name, found in known.items()]
    for name, kept in (scales or {}).items():
        where, _, what = name.rpartition(".")
        told.append((("scale", where, what), list(kept)))
    for (kind, place, quantity), (value, unit, *_) in told:
        places = {place}
        if kind != "history":  # the name of a series has the step where the study has several
            study, *step, physics = place.split(".")
            places |= {f"{study}_{physics}", f"{study}_step{'.'.join(step)}_{physics}"}
        for where in places:
            key = where, quantity, unit
            sizes[key] = max(sizes[key], abs(value or 0.0))
    return {
        name
        for name, (_, place, quantity) in known.items()
        if (value := numbers[name][0]) is not None
        and abs(value) <= ROUNDING * sizes[place, quantity, numbers[name][1]]
    }


def largest_difference(old: Mapping[str, Any], new: Mapping[str, Any]) -> tuple[float, str]:
    """Return the largest difference, as a part of the size of its quantity, and its number."""
    scales = _groups(old["numbers"])
    found = [(0.0, "")]
    for name, (value, *_) in old["numbers"].items():
        now = new["numbers"].get(name, [None])[0]
        scale = scales[name.partition(" [")[0]]
        if value is not None and now is not None and scale:
            found.append((abs(now - value) / scale, name))
    return max(found, key=lambda pair: pair[0])


def _reason(changes: Sequence[Mapping[str, Any]], case: str, name: str) -> str:
    for change in changes:
        affects = change.get("affects") or {}
        models, numbers = affects.get("models", ["*"]), affects.get("numbers", [])
        if any(fnmatchcase(case, m) for m in models) and any(
            fnmatchcase(name, n) for n in numbers
        ):
            return str(change["id"])
    return ""


def compare_records(
    case: str,
    old: Mapping[str, Any],
    new: Mapping[str, Any],
    changes: Sequence[Mapping[str, Any]] = (),
    relative: float = RELATIVE,
) -> list[Difference]:
    """Return the differences between two records of a model, the largest first."""
    if old["status"] != new["status"]:
        said = str(new.get("message") or old.get("message") or "").strip().splitlines()
        what = f"{old['status']} before, {new['status']} now: {said[-1] if said else ''}"
        solved = "it is solved now" if new["status"] == "done" else ""
        return [Difference(case, what, reason=solved or _reason(changes, case, "status"))]
    if old["mesh"] != new["mesh"]:
        cells = [str(r["mesh"].get("cells")) for r in (old, new)]
        what = f"another mesh, {' and '.join(cells)} cells: the numbers are not compared"
        return [Difference(case, what, reason=_reason(changes, case, "mesh"))]
    found = []
    scales = _groups(old["numbers"])
    nothing = zeros(old["numbers"], old.get("scales")) & zeros(new["numbers"], new.get("scales"))
    for name in sorted(old["numbers"].keys() | new["numbers"].keys()):
        before, now = old["numbers"].get(name), new["numbers"].get(name)
        reason = _reason(changes, case, name)
        if before is None or now is None:
            what = f"{name} is new" if before is None else f"{name} is gone"
            if before is not None:  # a number more is no loss
                found.append(Difference(case, what, float("inf"), reason))
            continue
        if before[1] != now[1] or (before[0] is None) != (now[0] is None):
            what = f"{name}: {before[:2]} before, {now[:2]} now"
            found.append(Difference(case, what, float("inf"), reason))
        elif before[0] is not None and name not in nothing:
            noise = max([*before[2:], *now[2:]], default=0.0)
            accepted = max(relative * scales[name.partition(" [")[0]], NOISE_FACTOR * noise)
            change = abs(now[0] - before[0])
            if change > accepted:
                size = change / accepted if accepted else float("inf")
                what = f"{name}: {before[0]:g} before, {now[0]:g} now ({change:.2g} {now[1]})"
                found.append(Difference(case, what, size, reason))
    return sorted(found, key=lambda difference: -difference.size)


def changes_between(entries: Sequence[Mapping[str, Any]], old: str, new: str) -> list[Any]:
    """Return the intended changes after one version and up to another.

    Those of ``next`` count for a version after every one of the list, as a candidate.
    """
    versions = [str(entry["version"]) for entry in entries]
    last = max((number(v) for v in versions if v != "next"), default=())
    return [
        entry
        for entry, version in zip(entries, versions, strict=True)
        if (number(new) > last if version == "next" else number(old) < number(version))
        and (version == "next" or number(version) <= number(new))
    ]


def compare(old: Path, new: Path, relative: float, largest: bool = False) -> int:
    """Print the differences between two folders of results; return how many are not explained."""
    import yaml

    entries = yaml.safe_load(CHANGES.read_text(encoding="utf-8"))["changes"]
    changes = changes_between(entries, old.name, new.name)
    before, now = ({f.stem: f for f in folder.glob("*.json")} for folder in (old, new))
    open_ones = same = 0
    for case in sorted(before):
        if case not in now:
            print(f"{case}: no result in {new.name}")
            open_ones += 1
            continue
        records = [json.loads(f.read_text(encoding="utf-8")) for f in (before[case], now[case])]
        found = compare_records(case, records[0], records[1], changes, relative)
        if largest and records[0]["mesh"] == records[1]["mesh"]:
            part, name = largest_difference(records[0], records[1])
            print(f"{case}: at most {part:.1e} of its size {name}".rstrip())
        unexplained = [d for d in found if not d.reason]
        same += not found
        open_ones += len(unexplained)
        for difference in [*unexplained[:5], *[d for d in found if d.reason][:2]]:
            why = f" [{difference.reason}]" if difference.reason else ""
            print(f"{case}: {difference.what}{why}")
        if len(unexplained) > 5:
            print(f"{case}: and {len(unexplained) - 5} more")
    print(f"{same} of {len(before)} models are the same; {open_ones} differences to explain")
    return open_ones


# ------------------------------------------------------------------------------ the command
def _part(text: str) -> tuple[int, int]:
    found = re.fullmatch(r"(\d+)/(\d+)", text)
    if not found or not 1 <= int(found[1]) <= int(found[2]):
        raise argparse.ArgumentTypeError("write it as 2/5, the second of five parts")
    return int(found[1]), int(found[2])


def _version(text: str) -> str:
    if number(text) == (10**6,):
        raise argparse.ArgumentTypeError("write the version as 1.6.1")
    return text.removeprefix("v")


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="show the models")
    writing = commands.add_parser("prepare", help="write the files of the tags to WORK")
    running = commands.add_parser("run", help="solve the models and keep their numbers")
    opening = commands.add_parser("open", help="open the models with the Omphys of this Python")
    for command in (listing, writing, opening):
        command.add_argument("version", type=_version)
    running.add_argument("version", help="that of the engine, such as 1.6.1 or 2.0.0rc1")
    running.add_argument("--models", type=_version, help="version prepared (default: the same)")
    for command in (writing, running, opening):
        command.add_argument("--work", type=Path, required=True, help="folder for the files")
    for command in (listing, running, opening):
        command.add_argument("--only", action="append", default=[], metavar="PATTERN")
        command.add_argument("--skip", action="append", default=[], metavar="PATTERN")
        command.add_argument("--part", type=_part, default=(1, 1), metavar="N/PARTS")
    running.add_argument("--engine", choices=("docker", "here"), default="docker")
    running.add_argument("--image", help=f"default: {IMAGE}:VERSION")
    running.add_argument("--out", type=Path, help="default: benchmarks/compatibility/VERSION")
    running.add_argument("--timeout", type=int, default=SECONDS, help="seconds for each model")
    running.add_argument("--repeat", type=int, default=1, help="times each model is solved")
    running.add_argument("--again", action="store_true", help="also those that have a result")
    running.add_argument("--keep", action="store_true", help="leave the results in WORK/out")
    making = commands.add_parser("packages", help="make a Python with the published packages")
    making.add_argument("version")
    making.add_argument("--to", type=Path, required=True, help="new folder for it")
    comparing = commands.add_parser("compare", help="compare two versions")
    comparing.add_argument("old", help="version, or a folder of results")
    comparing.add_argument("new")
    comparing.add_argument("--relative", type=float, default=RELATIVE)
    comparing.add_argument(
        "--largest", action="store_true", help="say the largest difference of every model"
    )
    return parser.parse_args(argv)


def _list(version: str, options: argparse.Namespace) -> None:
    versions = read_tags(tags(version))
    cases = chosen(cases_of(versions), options.only, options.skip, options.part)
    for case in cases:
        needs = f"  (needs {case.needs})" if case.needs else ""
        print(f"{case.id}  {case.first} to {case.last}{needs}")
    print(f"{len(cases)} models of {len(versions)} tags; left out:")
    for pattern, reason in LEFT_OUT.items():
        print(f"  {pattern}: {reason}")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line."""
    options = _arguments(argv)
    if options.command == "compare":
        folders = [Path(p) if Path(p).is_dir() else STORE / p for p in (options.old, options.new)]
        for folder in folders:
            if not folder.is_dir():
                raise SystemExit(f"no results in {folder}")
        return 1 if compare(folders[0], folders[1], options.relative, options.largest) else 0
    if options.command == "list":
        _list(options.version, options)
        return 0
    if options.command == "packages":
        make_packages(options.version, options.to.resolve())
        return 0
    work = options.work.resolve()
    if options.command == "prepare":
        work.mkdir(parents=True, exist_ok=True)
        print(f"{len(prepare(options.version, work))} models in {work}")
        return 0
    models = getattr(options, "models", None) or options.version
    listed = work / f"cases-{models}.json"
    if not listed.exists():
        raise SystemExit(f"no {listed}: run prepare {models} first")
    cases = [Case(**entry) for entry in json.loads(listed.read_text(encoding="utf-8"))]
    if options.command == "open":
        from omphys import __version__

        some = chosen(cases, options.only, options.skip, options.part)
        guides = {} if options.only else guide_models(read_guides(tags(models)))
        return 1 if open_all(some, guides, work, "1.0.0", __version__) else 0
    image = "" if options.engine == "here" else options.image or f"{IMAGE}:{options.version}"
    run_all(
        Engine(work, image),
        options.version,
        chosen(cases, options.only, options.skip, options.part),
        (options.out or STORE / options.version).resolve(),
        limit=options.timeout,
        repeat=options.repeat,
        again=options.again,
        keep=options.keep,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

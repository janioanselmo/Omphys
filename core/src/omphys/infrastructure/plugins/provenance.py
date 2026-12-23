"""``ProvenanceSource`` adapter: package versions and commits (RNF-02).

Versions come from ``importlib.metadata``. The commit comes from one of:

- the source the package was imported from, when it is a git checkout outside
  ``site-packages`` (an editable install, or ``PYTHONPATH``): ``git rev-parse
  HEAD`` there, and ``dirty`` when tracked files differ from it;
- the ``vcs_info.commit_id`` of the package's ``direct_url.json`` (PEP 610),
  for ``pip install git+https://...``.

Neither is required: without git, outside a checkout or from a wheel the
entry carries only the version.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import subprocess
from collections.abc import Callable, Iterable, Mapping, Sequence
from importlib.metadata import Distribution, EntryPoint, PackageNotFoundError
from pathlib import Path
from typing import Any

from omphys.infrastructure.plugins.coupling_catalog import (
    COSIMULATION_TYPE_ENTRY_POINT_GROUP,
    COUPLING_ENTRY_POINT_GROUP,
)
from omphys.infrastructure.plugins.installed import entry_points
from omphys.infrastructure.plugins.physics_catalog import PHYSICS_ENTRY_POINT_GROUP

CORE_DISTRIBUTION = "omphys"
CORE_PACKAGE = "omphys"
GIT_TIMEOUT_S = 5.0
"""Longest wait for one ``git`` call; past it the commit is left out."""


def _git(folder: Path, *args: str) -> str | None:
    """Output of ``git -C folder args``, or ``None`` when git fails or is missing."""
    try:
        done = subprocess.run(
            ["git", "-C", str(folder), *args],
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


@functools.cache
def checkout_commit(folder: Path) -> tuple[str, bool] | None:
    """Commit checked out in the git work tree holding ``folder``, and whether it is dirty.

    ``None`` outside a work tree, inside ``site-packages`` or without git.
    """
    if "site-packages" in folder.parts or "dist-packages" in folder.parts:
        return None
    commit = _git(folder, "rev-parse", "HEAD")
    if not commit:
        return None
    status = _git(folder, "status", "--porcelain", "--untracked-files=no")
    return commit, bool(status)


def _vcs_commit(distribution: Distribution) -> str | None:
    """``vcs_info.commit_id`` of the distribution's ``direct_url.json`` (PEP 610)."""
    try:
        text = distribution.read_text("direct_url.json")
        data = json.loads(text) if text else None
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    vcs = data.get("vcs_info")
    commit = vcs.get("commit_id") if isinstance(vcs, dict) else None
    return commit if isinstance(commit, str) and commit else None


def package_folder(package: str) -> Path | None:
    """Folder the top-level ``package`` is imported from, without importing it."""
    try:
        spec = importlib.util.find_spec(package)
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    if spec.submodule_search_locations:
        return Path(next(iter(spec.submodule_search_locations)))
    return Path(spec.origin).parent if spec.origin else None


def package_entry(
    distribution: Distribution,
    package: str,
    *,
    commit_of: Callable[[Path], tuple[str, bool] | None] = checkout_commit,
) -> dict[str, Any]:
    """Manifest entry of a package: ``distribution``, ``version``, ``commit``, ``dirty``.

    Parameters
    ----------
    distribution : Distribution
        The installed distribution.
    package : str
        Its top-level import package, whose source folder is checked for a checkout.
    commit_of : callable, optional
        Finds the commit of a folder (tests pass a fake one).
    """
    entry: dict[str, Any] = {
        "distribution": str(distribution.metadata["Name"]),
        "version": distribution.version,
    }
    folder = package_folder(package)
    found = commit_of(folder) if folder is not None else None
    if found is not None:
        entry["commit"], entry["dirty"] = found
        entry["source"] = "checkout"
    elif (commit := _vcs_commit(distribution)) is not None:
        entry["commit"] = commit
        entry["source"] = "vcs"
    return entry


class PackageProvenance:
    """Find the core's and the used modules' distributions through ``importlib.metadata``.

    Parameters
    ----------
    physics_group, coupling_group, cosimulation_group : str, optional
        Entry-point groups where modules publish physics, couplings and kinds of
        co-simulation (tests use other ones).
    """

    def __init__(
        self,
        physics_group: str = PHYSICS_ENTRY_POINT_GROUP,
        coupling_group: str = COUPLING_ENTRY_POINT_GROUP,
        cosimulation_group: str = COSIMULATION_TYPE_ENTRY_POINT_GROUP,
    ) -> None:
        """Store the entry-point groups."""
        self._groups = (physics_group, coupling_group, cosimulation_group)

    def describe(
        self, physics: Sequence[str], couplings: Sequence[str], cosimulation: Sequence[str] = ()
    ) -> Mapping[str, Any]:
        """Return ``{"core": ..., "modules": [...]}``; see :class:`ProvenanceSource`."""
        result: dict[str, Any] = {}
        try:
            core = Distribution.from_name(CORE_DISTRIBUTION)
        except PackageNotFoundError:
            core = None
        if core is not None:
            result["core"] = package_entry(core, CORE_PACKAGE)
        modules: dict[str, dict[str, Any]] = {}
        for group, names in zip(self._groups, (physics, couplings, cosimulation), strict=True):
            for entry_point in _entry_points(group, names):
                distribution = entry_point.dist
                if distribution is None:
                    continue
                name = str(distribution.metadata["Name"])
                if name not in modules:
                    package = entry_point.module.split(".")[0]
                    modules[name] = {**package_entry(distribution, package), "provides": []}
                if entry_point.name not in modules[name]["provides"]:
                    modules[name]["provides"].append(entry_point.name)
        result["modules"] = [modules[name] for name in sorted(modules)]
        return result


def _entry_points(group: str, names: Iterable[str]) -> list[EntryPoint]:
    wanted = set(names)
    found = [ep for ep in entry_points(group=group) if ep.name in wanted]
    return sorted(found, key=lambda ep: ep.name)

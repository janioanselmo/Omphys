"""Whether a finished point of a sweep was solved by the packages installed now (RNF-02)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def package_label(entry: Mapping[str, Any]) -> str:
    """``omphys 1.0.1 (commit 0123abc, dirty)``, from a package's entry of ``provenance``."""
    text = f"{entry.get('distribution', '?')} {entry.get('version', '?')}"
    if commit := entry.get("commit"):
        text += f" (commit {str(commit)[:12]}{', dirty' if entry.get('dirty') else ''})"
    return text


def version_changes(manifest: Mapping[str, Any], now: Mapping[str, Any]) -> str | None:
    """Say which packages of a finished point are not the ones installed now.

    Parameters
    ----------
    manifest : mapping
        The manifest of the point.
    now : mapping
        ``omphys_version`` and, when known, ``provenance``, as a run of the same model
        would record them now.

    Returns
    -------
    str or None
        ``omphys 1.1.0; this is omphys 1.2.0``, with only the packages that differ in
        version or commit; ``None`` when none does. A manifest without ``provenance``
        tells the version of the core only, and only that is compared.
    """
    detailed = all(isinstance(m.get("provenance"), Mapping) for m in (manifest, now))
    old, new = _labels(manifest, detailed), _labels(now, detailed)
    changed = [name for name, label in new.items() if old.get(name) != label]
    if not changed:
        return None
    before = ", ".join(old.get(name, f"{name} (version not recorded)") for name in changed)
    return f"{before}; this is {', '.join(new[name] for name in changed)}"


def _labels(manifest: Mapping[str, Any], detailed: bool) -> dict[str, str]:
    """Label of each package by its name, the core first; without ``detailed``, only the core."""
    provenance = manifest["provenance"] if detailed else {}
    core = provenance.get("core")
    first = dict(core) if isinstance(core, Mapping) else {}
    first |= {"distribution": "omphys", "version": manifest.get("omphys_version")}
    entries: list[Mapping[str, Any]] = [first]
    entries += [m for m in provenance.get("modules") or () if isinstance(m, Mapping)]
    return {str(e.get("distribution")): package_label(e) for e in entries if e.get("version")}

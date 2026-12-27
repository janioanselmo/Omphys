"""Manifest adapters: JSON manifests and CSV tables, written by MPI rank 0 only."""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from omphys.infrastructure.io.plain_json import json_text


def _rank() -> int:
    try:
        from mpi4py import MPI
    except ImportError:
        return 0
    return int(MPI.COMM_WORLD.rank)


def _barrier() -> None:
    try:
        from mpi4py import MPI
    except ImportError:
        return
    MPI.COMM_WORLD.barrier()


class JsonManifestWriter:
    """Write the run manifest as indented JSON (only on MPI rank 0).

    A number that is not finite is written as ``null``: JSON has no other way to say it.

    Every process waits until the file is written, so it exists for all of
    them when ``write`` returns.
    """

    def write(self, path: Path, manifest: Mapping[str, Any]) -> None:
        """Write ``manifest`` to ``path``, creating the folder if needed."""
        if _rank() == 0:
            path.parent.mkdir(parents=True, exist_ok=True)
            text = json_text(manifest, indent=2) + "\n"
            path.write_text(text, encoding="utf-8")
        _barrier()


class JsonManifestReader:
    """Read a manifest written by :class:`JsonManifestWriter` (every process reads it)."""

    def read(self, path: Path) -> Mapping[str, Any] | None:
        """Return the manifest, or ``None`` if the file is missing or not a JSON object."""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None


class CsvTableWriter:
    """Write a table as CSV, comma-separated, with a header line (only on MPI rank 0)."""

    def write(self, path: Path, header: Sequence[str], rows: Sequence[Sequence[Any]]) -> None:
        """Write ``header`` and ``rows`` to ``path``; floats keep their full precision."""
        if _rank() == 0:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(header)
                writer.writerows(
                    [repr(v) if isinstance(v, float) else v for v in row] for row in rows
                )
        _barrier()

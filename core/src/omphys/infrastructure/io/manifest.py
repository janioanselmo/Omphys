"""``ManifestWriter`` adapter: JSON file, written by MPI rank 0 only."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any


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

    Every process waits until the file is written, so it exists for all of
    them when ``write`` returns.
    """

    def write(self, path: Path, manifest: Mapping[str, Any]) -> None:
        """Write ``manifest`` to ``path``, creating the folder if needed."""
        if _rank() == 0:
            path.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(manifest, indent=2, default=str) + "\n"
            path.write_text(text, encoding="utf-8")
        _barrier()

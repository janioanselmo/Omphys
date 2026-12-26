"""Change cells of a FreeCAD document and recompute it; runs **inside FreeCAD** (ADR 0067).

:mod:`~omphys.infrastructure.freecad.recompute` copies this file to a temporary folder, next to a
copy of the document and a ``job.json``, and starts ``freecadcmd`` with it. Nothing of the
model is put into code: the cells and their contents are data of ``job.json``. The outcome goes to
``result.json``, written last, because the exit code of ``freecadcmd`` says nothing.

It must not import anything of Omphys: the Python is that of FreeCAD.
"""

import contextlib
import faulthandler
import json
import os
import sys
import threading
import traceback
from pathlib import Path
from typing import Any

NAME = "omphys_recompute"
"""Name of the copy, without suffix: FreeCAD imports the file it is given as a module."""


def end_with_parent() -> None:
    """End this process when the one that started it is gone, which closes its standard input."""
    with contextlib.suppress(OSError):
        while os.read(0, 1024):
            pass
    os._exit(3)


def read_back(value: Any) -> dict[str, Any]:
    """Describe the value of a cell: its number, in FreeCAD's units, and its kind."""
    if isinstance(value, bool) or not hasattr(value, "Unit"):
        number = isinstance(value, int | float) and not isinstance(value, bool)
        return {"value": value if number else str(value), "kind": "" if number else "text"}
    return {"value": float(value.Value), "kind": str(value.Unit.Type)}


def recompute(folder: Path, job: dict[str, Any]) -> dict[str, Any]:
    """Set the cells, recompute, save a copy, and say what became of it."""
    import FreeCAD  # type: ignore[import-not-found, unused-ignore]

    document = FreeCAD.openDocument(str(folder / job["document"]))
    # An object of an add-on that is not installed loses its class in silence: it then
    # counts as recomputed, and keeps its shape.
    lifeless = [
        item.Name
        for item in document.Objects
        if "Python" in item.TypeId and getattr(item, "Proxy", None) is None
    ]
    for cell in job["cells"]:
        document.getObject(cell["sheet"]).set(cell["address"], cell["content"])
    document.recompute()
    cells = [
        read_back(document.getObject(cell["sheet"]).get(cell["address"])) for cell in job["cells"]
    ]
    document.saveCopy(str(folder / job["output"]))
    version = ".".join(str(part) for part in FreeCAD.Version()[:3])
    FreeCAD.closeDocument(document.Name)
    return {"freecad": version, "cells": cells, "lifeless": lifeless}


def main() -> None:
    """Do the job of the folder of this file, and end FreeCAD at once.

    FreeCAD would run the script a second time after an exception, and would then wait for
    commands.
    """
    folder = Path(__file__).resolve().parent
    job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
    # In C, so also while FreeCAD computes: a process that Omphys cannot stop ends by itself.
    with (folder / "timeout.log").open("w") as log:
        faulthandler.dump_traceback_later(job["seconds"], exit=True, file=log)
        threading.Thread(target=end_with_parent, daemon=True).start()
        try:
            result = recompute(folder, job)
        except BaseException as error:  # noqa: BLE001 - every failure is reported
            traceback.print_exc()
            result = {"error": f"{type(error).__name__}: {error}"}
        partial = folder / "result.tmp"
        partial.write_text(json.dumps(result), encoding="utf-8")
        partial.replace(folder / "result.json")
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)


if __name__ == NAME:
    main()

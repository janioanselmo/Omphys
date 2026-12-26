"""Stands for ``freecadcmd`` in the unit tests: does the job without FreeCAD, or fails like it.

It changes the contents of the cells in ``Document.xml`` and nothing else. ``FAKE_FREECAD`` says
how it fails; ``FAKE_FREECAD_LOG`` names a file that gets a line per call.
"""

import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path

folder = Path(sys.argv[1]).parent
job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
mode = os.environ.get("FAKE_FREECAD", "")
with Path(os.environ["FAKE_FREECAD_LOG"]).open("a", encoding="utf-8") as log:
    known = {k: os.environ.get(k) for k in ("PYTHONPATH", "PMI_RANK", "TMPDIR")}
    log.write(json.dumps({"cells": job["cells"], "folder": str(folder), **known}) + "\n")

print("FreeCAD says something")
if mode == "exception":  # FreeCAD prints it, and ends with 0
    print("Exception while processing file")
    sys.exit(0)
if mode == "hang":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    Path(os.environ["FAKE_FREECAD_LOG"]).with_name("child.pid").write_text(str(child.pid))
    time.sleep(60)

cells = []
with (
    zipfile.ZipFile(folder / job["document"]) as source,
    zipfile.ZipFile(folder / job["output"], "w") as target,
):
    for name in source.namelist():
        data = source.read(name)
        if name == "Document.xml":
            text = data.decode()
            for cell in job["cells"]:
                start = text.index(f'<Object name="{cell["sheet"]}">')
                old = re.compile(rf'(<Cell address="{cell["address"]}" content=")[^"]*')
                text = text[:start] + old.sub(rf"\g<1>{cell['content']}", text[start:], count=1)
                number, _, unit = cell["content"].removeprefix("=").partition(" ")
                kind = {"mm": "Length", "deg": "Angle", "": ""}[unit]
                cells.append({"value": float(number), "kind": kind})
            if mode == "invalid":  # what FreeCAD writes for an object that it cannot compute
                text = text.replace('name="Drill" id', 'name="Drill" Invalid="1" Error="No" id')
            if mode == "lost":  # the binder of a face that is gone refers to the whole object
                start = text.index('<Object name="Hole">')
                text = text[:start] + re.sub(r'sub="Face\d+"', 'sub=""', text[start:], count=1)
            data = text.encode()
        target.writestr(name, data)
if mode == "text":
    cells = [{"value": "-1 mm", "kind": "text"} for _ in cells]
if mode == "other value":
    cells = [{"value": 7.0, "kind": "Length"} for _ in cells]
result = {"freecad": "9.8.7", "cells": cells, "lifeless": ["Cut"] if mode == "add-on" else []}
if mode == "error":
    result = {"error": "RuntimeError: no"}
if mode == "nothing saved":
    (folder / job["output"]).unlink()
(folder / "result.json").write_text(json.dumps(result), encoding="utf-8")

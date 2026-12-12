"""Write the runnable model of the Petri dish benchmark, ``model.local.yaml``.

The committed ``model.template.yaml`` refers to every value of the author's model as a
parameter (``$name``); the values are in ``parameters.local.yaml`` (git-ignored, the
author's decision of 2026-12-12; ``parameters.example.yaml`` is its template, with
fictitious values). This script appends the file's ``parameters`` block to the template
and writes ``model.local.yaml`` (git-ignored too), the model that ``omphys run`` and
``omphys bench`` use.

Usage (any Python with PyYAML)::

    python build_model.py                                  # parameters.local.yaml
    python build_model.py --parameters parameters.example.yaml --output model.example.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

import yaml

CASE_DIR = Path(__file__).resolve().parent
TEMPLATE = CASE_DIR / "model.template.yaml"
LOCAL = CASE_DIR / "parameters.local.yaml"
OUTPUT = CASE_DIR / "model.local.yaml"


def read_parameters(path: Path) -> dict[str, Any]:
    """Return the file's contents; stop with a hint if it is missing."""
    if not path.exists():
        sys.exit(f"{path.name} not found: copy parameters.example.yaml and fill it in")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("parameters"), dict):
        sys.exit(f"{path.name}: no 'parameters' block")
    return data


def model_text(parameters: dict[str, Any], template: Path = TEMPLATE) -> str:
    """Return the template followed by the ``parameters`` block."""
    text = template.read_text(encoding="utf-8")
    block = yaml.safe_dump({"parameters": parameters}, sort_keys=False, allow_unicode=True)
    return f"{text.rstrip()}\n\n{block}"


def main(argv: list[str] | None = None) -> None:
    """Parse the arguments and write the model."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parameters", type=Path, default=LOCAL, help="parameter file")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="model to write")
    args = parser.parse_args(argv)
    data = read_parameters(args.parameters)
    args.output.write_text(model_text(data["parameters"]), encoding="utf-8")
    print(f"wrote {args.output}")


if __name__ == "__main__":
    main()

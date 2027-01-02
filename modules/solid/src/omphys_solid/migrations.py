"""Migrators of the blocks of the solid, by schema version of the module (ADR 0056, 0091)."""

from __future__ import annotations

from collections.abc import Mapping, MutableMapping
from typing import Any

from omphys.application.dto.migration import Migrator, put_after

TYPES = frozenset({"solid_mechanics", "solid_mechanics_plane_stress"})
"""The physics of this module."""


def _write_degree(document: MutableMapping[str, Any]) -> list[str]:
    """Write the element degree 1 in each solid that gives none, as version 1 read it."""
    physics = document.get("physics")
    if not isinstance(physics, Mapping):
        return []
    others = [
        block.get("discretization")
        for block in physics.values()
        if isinstance(block, Mapping) and block.get("type") not in TYPES
    ]
    notes = []
    for label, block in physics.items():
        if not isinstance(block, MutableMapping) or block.get("type") not in TYPES:
            continue
        given = block.get("discretization")
        if "discretization" not in block:
            put_after(block, "type", "discretization", {"degree": 1})
        elif given is None:
            block["discretization"] = {"degree": 1}
        elif not isinstance(given, MutableMapping) or "degree" in given:
            continue
        elif any(given is other for other in others):  # a YAML alias: only the solid changes
            block["discretization"] = {**given, "degree": 1}
        else:
            given["degree"] = 1
        notes.append(f"physics.{label}: it has no element degree, and is now written with 1")
    return notes


MIGRATORS = (
    Migrator(
        "solid",
        1,
        "a solid without an element degree has degree 2; it had 1",
        _write_degree,
        examples=(
            (
                {
                    "physics": {
                        "beam": {"type": "solid_mechanics"},
                        "plate": {
                            "type": "solid_mechanics_plane_stress",
                            "discretization": {"quadrature_degree": 4},
                        },
                        "pad": {"type": "solid_mechanics", "discretization": {"degree": 2}},
                        "heat": {"type": "heat_transfer"},
                    }
                },
                {
                    "physics": {
                        "beam": {"type": "solid_mechanics", "discretization": {"degree": 1}},
                        "plate": {
                            "type": "solid_mechanics_plane_stress",
                            "discretization": {"quadrature_degree": 4, "degree": 1},
                        },
                        "pad": {"type": "solid_mechanics", "discretization": {"degree": 2}},
                        "heat": {"type": "heat_transfer"},
                    }
                },
            ),
        ),
        core=2,
    ),
)
"""Published in the entry-point group ``omphys.migrations``."""

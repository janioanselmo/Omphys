"""An adaptive run that hardly moves says so while it goes on (ADR 0023, note of 2026-12-31).

The four marches that adapt the step: one field, several fields, a coupled group and a second
order in time. The rule itself is lowered here, so that an ordinary run meets it; that it is not
met by a run that is only stiff is in the unit tests, with a dose that does drag in
``modules/heat``.

Each check holds under ``mpirun -n 2``, where only the first process warns.
"""

from __future__ import annotations

import json
import warnings
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("dolfinx")

from omphys.domain.study import adaptive
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

SOLID = {"youngs_modulus": "1 GPa", "poissons_ratio": 0.3, "density": "1000 kg/m^3"}
PLASTIC = {
    "thermal_conductivity": "1 W/(m*K)",
    "density": "1000 kg/m^3",
    "heat_capacity": "1000 J/(kg*K)",
    "electrical_conductivity": "1 S/m",
    "dynamic_viscosity": "1 Pa*s",
}
ABSOLUTE = {"second_order": "1 nm", "several_fields": "0.1 um/s"}
HEAT = {
    "type": "heat_transfer",
    "boundary_conditions": [{"type": "temperature", "boundaries": "f", "temperature": "300 K"}],
    "initial": {"temperature": "350 K"},
}
CURRENT = {
    "type": "electric_currents",
    "boundary_conditions": [
        {"type": "electric_potential", "boundaries": "q", "electric_potential": "1 V"},
        {"type": "ground", "boundaries": "f"},
    ],
}
JOULE = {"joule": {"type": "joule_heating", "physics": {"electric": "v", "heat": "u"}}}
CASES: dict[str, dict[str, Any]] = {
    "one_field": {"physics": {"u": HEAT}},
    "coupled": {"physics": {"u": HEAT, "v": CURRENT}, "couplings": JOULE},
    "several_fields": {
        "physics": {
            "u": {
                "type": "laminar_flow",
                "boundary_conditions": [{"type": "slip", "boundaries": "f"}],
                "sources": [{"type": "body_force", "force_density_y": "1 N/m^3"}],
                "initial": {"velocity_x": "0 m/s"},
            }
        }
    },
    "second_order": {
        "physics": {
            "u": {
                "type": "solid_mechanics",
                "dynamics": "dynamic",
                "boundary_conditions": [{"type": "fixed", "boundaries": "f"}],
                "sources": [{"type": "body_force", "force_density_x": "1 kN/m^3"}],
            }
        }
    },
}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _model(case: str) -> dict[str, Any]:
    """Return the case on a plate of 10 mm, over two transient steps."""
    end = 0.001 if case == "second_order" else 1.0
    settings: dict[str, Any] = {"tolerance": 1e-4}
    if case in ABSOLUTE:
        settings["absolute_tolerance"] = ABSOLUTE[case]
    first = {
        "type": "transient",
        "span": {"end": f"{end} s", "step": f"{end / 2} s"},
        "adaptive": settings,
    }
    then = {**first, "span": {"start": f"{end} s", "end": f"{2 * end} s", "step": f"{end / 2} s"}}
    properties = SOLID if case == "second_order" else PLASTIC
    return {
        "schema_version": 1,
        "name": "plate",
        "geometry": {
            "space": "2d",
            "regions": ["a"],
            "boundaries": ["q", "f"],
            "source": {
                "primitive": "rectangle",
                "size": ["10 mm", "10 mm"],
                "sides": {"q": "xmin", "f": "xmax"},
            },
        },
        "mesh": {"max_size": "3 mm"},
        "materials": {"m": {"regions": "a", "properties": properties}},
        "studies": {"s": {"steps": [first, then]}},
        "output": {"formats": []},
        **CASES[case],
    }


class _Events:
    def __init__(self) -> None:
        self.warnings: list[str] = []

    def emit(self, event: str, fields: dict[str, Any]) -> None:
        if event == "warning":
            self.warnings.append(fields["message"])


@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.parametrize("dragging", [True, False], ids=["dragging", "moving"])
def test_it_is_said_once_in_each_step_of_the_study(
    folder: Path, case: str, dragging: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    if dragging:
        for name, value in (("WATCHED", 3), ("REFUSED", 0.0), ("FAR", 1.0)):
            monkeypatch.setattr(adaptive, name, value)
    path = folder / "m.yaml"
    if comm.rank == 0:
        path.write_text(json.dumps(_model(case)), encoding="utf-8")
    comm.Barrier()
    events = _Events()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        report = run(path, folder / "out", progress=events)
    assert report.ok, [str(p) for p in report.problems]
    texts = [str(w.message) for w in caught if "hardly moves" in str(w.message)]
    said = [m for m in events.warnings if "hardly moves" in m]
    notes = [n for n in report.manifest["engine"].get("notes", []) if "hardly moves" in n]
    expected = [f"study s, step {i}: the adaptive time step hardly moves at t = " for i in (1, 2)]
    assert [n[: len(e)] for n, e in zip(notes, expected, strict=dragging)] == (
        expected if dragging else []
    )
    assert texts == (notes if comm.rank == 0 else [])
    assert said == [f"RuntimeWarning: {text}" for text in texts]

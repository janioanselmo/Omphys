"""The flow and the force on a side one element wide between two fixed ones.

Every node of such a side is fixed, by the conditions of its neighbours. It used to be taken for
a fixed one, and got a part of their reaction beside the flow prescribed on it. It also runs under
``mpirun -n 2``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

SLAB = {
    "space": "2d",
    "regions": ["a"],
    "boundaries": ["left", "right", "bottom", "top"],
    "source": {
        "primitive": "rectangle",
        "size": ["2 m", "1 m"],
        "sides": {"left": "xmin", "right": "xmax", "bottom": "ymin", "top": "ymax"},
    },
}
HEAT = {"thermal_conductivity": "1 W/(m*K)"}
SOLID = {"youngs_modulus": "1 kPa", "poissons_ratio": "0.3"}


def _on(boundaries: Any, kind: str, **values: str) -> dict[str, Any]:
    return {"type": kind, "boundaries": boundaries, **values}


def _flows(
    tmp_path: Path, geometry: Any, material: Any, physics: Any, size: str = "1 m"
) -> dict[tuple[str, str], float]:
    """Solve a stationary model; return what it reports on the outer boundaries."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    folder = Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))
    path = folder / "model.yaml"
    model = {
        "schema_version": 1,
        "name": "narrow",
        "geometry": geometry,
        "mesh": {"max_size": size},
        "materials": {"m": {"regions": geometry["regions"], "properties": material}},
        "physics": {"it": physics},
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }
    if comm.rank == 0:
        path.write_text(yaml.safe_dump(model), encoding="utf-8")
    comm.barrier()
    report = run(path, folder / "out")
    assert report.ok, [str(p) for p in report.problems]
    return {
        (e["name"], e["boundary"]): e["value"]
        for e in report.manifest["boundary_quantities"]
        if "from" not in e
    }


@pytest.mark.parametrize("size", ["1 m", "0.25 m"])
def test_a_prescribed_flux_is_the_flow_of_its_side(tmp_path: Path, size: str) -> None:
    flows = _flows(
        tmp_path,
        SLAB,
        HEAT,
        {
            "type": "heat_transfer",
            "discretization": {"degree": 1},
            "boundary_conditions": [
                _on(["left", "bottom", "top"], "temperature", temperature="300 K"),
                _on(["right"], "heat_flux", heat_flux="1 W/m^2"),
            ],
        },
        size,
    )
    assert flows["heat_flow", "right"] == pytest.approx(-1.0, rel=1e-9)
    assert sum(v for (name, _), v in flows.items() if name == "heat_flow") == pytest.approx(
        0.0, abs=1e-9
    )


def test_nothing_flows_through_an_insulated_side(tmp_path: Path) -> None:
    flows = _flows(
        tmp_path,
        SLAB,
        HEAT,
        {
            "type": "heat_transfer",
            "discretization": {"degree": 1},
            "boundary_conditions": [
                _on(["left", "bottom", "top"], "temperature", temperature="300 K")
            ],
            "sources": [{"type": "heat_source", "regions": ["a"], "power_density": "1 W/m^3"}],
        },
    )
    assert flows["heat_flow", "right"] == pytest.approx(0.0, abs=1e-9)
    assert sum(v for (name, _), v in flows.items() if name == "heat_flow") == pytest.approx(2.0)


def test_a_side_on_rollers_has_no_force_along_them(tmp_path: Path) -> None:
    """It holds y alone: the x of its nodes is held by the fixed sides."""
    flows = _flows(
        tmp_path,
        SLAB,
        SOLID,
        {
            "type": "solid_mechanics",
            "discretization": {"degree": 1},
            "boundary_conditions": [
                _on(["left", "bottom", "top"], "fixed"),
                _on(["right"], "prescribed_displacement", displacement_y="0 m"),
            ],
            "sources": [{"type": "body_force", "regions": ["a"], "force_density_x": "1 N/m^3"}],
        },
    )
    assert flows["reaction_force_x", "right"] == pytest.approx(0.0, abs=1e-9)
    total = sum(v for (name, _), v in flows.items() if name == "reaction_force_x")
    assert abs(total) == pytest.approx(2.0)


def test_a_condition_on_a_one_sided_interface_beside_a_contact(tmp_path: Path) -> None:
    """A physics on part of the regions, with a contact: the run raised a ValueError."""
    square = {"primitive": "rectangle", "size": ["1 m", "1 m"]}
    flows = _flows(
        tmp_path,
        {
            "space": "2d",
            "regions": ["a", "b", "c"],
            "boundaries": ["low", "right"],
            "interfaces": {"joint": {"between": ["a", "b"]}, "left": {"between": ["a", "c"]}},
            "source": {
                "shapes": {
                    "sa": square,
                    "sb": {**square, "origin": ["1 m", "0 m"]},
                    "sc": {**square, "origin": ["-1 m", "0 m"]},
                },
                "regions": {"a": "sa", "b": "sb", "c": "sc"},
                "boundaries": {"low": ["sc.xmin"], "right": ["sb.xmax"]},
            },
        },
        HEAT,
        {
            "type": "heat_transfer",
            "regions": ["a", "b"],
            "boundary_conditions": [
                _on(["left"], "heat_flux", heat_flux="1 W/m^2"),
                _on(["right"], "temperature", temperature="300 K"),
                _on(["joint"], "thermal_contact", contact_resistance="1 m^2*K/W"),
            ],
        },
        "0.5 m",
    )
    assert flows["heat_flow", "right"] == pytest.approx(1.0, rel=1e-9)
    assert flows["heat_flow", "left"] == pytest.approx(-1.0, rel=1e-9)

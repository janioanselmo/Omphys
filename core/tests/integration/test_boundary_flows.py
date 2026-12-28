"""The boundary flows a physics declares are those its formulation reports (ADR 0053).

``PhysicsInterface.boundary_flows`` is for forms: nothing checks it in a run, so this test does,
for every physics of the repository and in both directions. The other quantities of the
boundaries are integrals, which a co-simulation cannot send; they are listed here one by one, so
that a new one has to be put on one side or the other. It also runs under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml

from omphys.infrastructure.fenicsx.context import BoundaryReaction
from omphys.interfaces.api import installed_interfaces, run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

NOT_FLOWS = {
    "heat_transfer": {"net_radiation", "enthalpy_flow"},
    "bioheat": {"net_radiation", "enthalpy_flow"},
    "electric_currents": {"contact_power"},
    "electrostatics": {"layer_energy", "maxwell_force"},
    "laminar_flow": {"volumetric_flow"},
    "electromagnetic_waves": {"outgoing_power", "wall_dissipated_power"},
}
"""What each formulation reports and does not declare, on purpose: integrals of an expression."""

ONE = ["1 cm", "1 cm"]
SQUARE = {
    "regions": ["body"],
    "boundaries": ["left", "right", "around"],
    "source": {
        "primitive": "rectangle",
        "size": ["1 cm", "1 cm"],
        "sides": {"left": "xmin", "right": "xmax", "around": ["ymin", "ymax"]},
    },
}
FRAME = {
    "regions": ["body"],
    "boundaries": ["left", "right", "hole"],
    "source": {
        "shapes": {
            "all": {"primitive": "rectangle", "size": ["3 cm", "3 cm"]},
            "gap": {
                "primitive": "rectangle",
                "origin": ["1 cm", "1 cm"],
                "size": ["1 cm", "1 cm"],
            },
        },
        "regions": {"body": {"difference": ["all", "gap"]}},
        "boundaries": {
            "left": "all.xmin",
            "right": "all.xmax",
            "hole": ["gap.xmin", "gap.xmax", "gap.ymin", "gap.ymax"],
        },
    },
}
PAIR = {
    "regions": ["body", "other"],
    "boundaries": ["left", "right"],
    "interfaces": {"joint": {"between": ["body", "other"]}},
    "source": {
        "shapes": {
            "a": {"primitive": "rectangle", "size": ["1 cm", "1 cm"]},
            "b": {"primitive": "rectangle", "origin": ["1 cm", "0 cm"], "size": ["1 cm", "1 cm"]},
        },
        "regions": {"body": "a", "other": "b"},
        "boundaries": {"left": "a.xmin", "right": "b.xmax"},
    },
}


def _on(boundary: str, kind: str, **values: str) -> dict[str, str]:
    return {"type": kind, "boundaries": boundary, **values}


def _heat(kind: str, **more: Any) -> list[tuple[dict[str, Any], dict[str, str], dict[str, Any]]]:
    held = _on("left", "temperature", temperature="300 K")
    walls = _on("hole", "surface_to_surface", emissivity="0.8")
    carried = {"type": "advection", "velocity_x": "1 mm/s", "velocity_y": "0 mm/s"}
    material = {
        "thermal_conductivity": "1 W/(m*K)",
        "density": "1000 kg/m^3",
        "heat_capacity": "1000 J/(kg*K)",
    }
    if kind == "bioheat":
        material["blood_perfusion_rate"] = "1e-3 1/s"
    return [
        (FRAME, material, {"type": kind, "boundary_conditions": [held, walls], **more}),
        (
            SQUARE,
            material,
            {"type": kind, "boundary_conditions": [held], "sources": [carried], **more},
        ),
    ]


STEEL = {"youngs_modulus": "200 GPa", "poissons_ratio": "0.3"}
VOLTAGES = [
    _on("left", "electric_potential", electric_potential="1 V"),
    _on("right", "ground"),
]
MODELS: Mapping[str, list[tuple[dict[str, Any], dict[str, str], dict[str, Any]]]] = {
    "heat_transfer": _heat("heat_transfer"),
    "bioheat": _heat(
        "bioheat",
        parameters={
            "blood_density": "1060 kg/m^3",
            "blood_heat_capacity": "3617 J/(kg*K)",
            "arterial_temperature": "310 K",
        },
    ),
    "electric_currents": [
        (
            PAIR,
            {"electrical_conductivity": "1 S/m"},
            {
                "boundary_conditions": [
                    *VOLTAGES,
                    _on("joint", "electrical_contact", contact_resistance="1e-3 ohm*m^2"),
                ]
            },
        )
    ],
    "electrostatics": [
        (
            PAIR,
            {"relative_permittivity": "2"},
            {
                "options": {"maxwell_force": "conductors"},
                "boundary_conditions": [
                    *VOLTAGES,
                    _on(
                        "joint",
                        "thin_dielectric_layer",
                        thickness="0.1 mm",
                        relative_permittivity="3",
                    ),
                ],
            },
        )
    ],
    "species_transport": [
        (
            SQUARE,
            {"diffusivity": "1e-9 m^2/s"},
            {"boundary_conditions": [_on("left", "concentration", concentration="1 mol/m^3")]},
        )
    ],
    "solid_mechanics": [(SQUARE, STEEL, {"boundary_conditions": [_on("left", "fixed")]})],
    "solid_mechanics_plane_stress": [
        (SQUARE, STEEL, {"boundary_conditions": [_on("left", "fixed")]})
    ],
    "laminar_flow": [
        (
            SQUARE,
            {"density": "1000 kg/m^3", "dynamic_viscosity": "1 Pa*s"},
            {
                "boundary_conditions": [
                    _on("left", "wall"),
                    _on("right", "wall"),
                    _on("around", "wall", wall_velocity_x="1 mm/s"),
                ]
            },
        )
    ],
    "pde": [
        (
            SQUARE,
            {},
            {
                "equation": {
                    "form": "coefficient",
                    "field": "u",
                    "unit": "K",
                    "source_unit": "K/s",
                    "coefficients": {"diffusion": "1 m^2/s"},
                },
                "boundary_conditions": [_on("left", "dirichlet", u="1 K")],
            },
        )
    ],
    "cavity_modes": [],
    "electromagnetic_waves": [
        (
            {
                "space": "3d",
                "regions": ["body"],
                "boundaries": ["open", "metal"],
                "source": {
                    "primitive": "box",
                    "size": ["1 cm", "1 cm", "1 cm"],
                    "sides": {"open": "xmax", "metal": ["xmin", "ymin", "ymax", "zmin", "zmax"]},
                },
            },
            {"relative_permittivity": "4"},
            {
                "parameters": {"frequency": "10 GHz"},
                "discretization": {"degree": 1},
                "boundary_conditions": [
                    _on("open", "absorbing"),
                    _on("metal", "surface_impedance", electrical_conductivity="1e6 S/m"),
                ],
                "sources": [
                    {
                        "type": "current_density",
                        "regions": "body",
                        "current_density_real_z": "1 A/m^2",
                    }
                ],
            },
        )
    ],
}
"""For each physics, models that together make it report everything it can on a boundary.

None for a formulation without ``boundary_quantities``.
"""


def _document(
    kind: str, geometry: dict[str, Any], material: dict[str, str], physics: dict[str, Any]
) -> dict[str, Any]:
    document = {
        "schema_version": 1,
        "name": "flows",
        "geometry": {"space": "2d", **geometry},
        "mesh": {"max_size": "5 mm"},
        "physics": {"it": {"type": kind, **physics}},
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }
    if material:
        document["materials"] = {"m": {"regions": geometry["regions"], "properties": material}}
    return document


def _name(item: Any) -> str:
    """Return the name of a quantity, without the component of a vector."""
    name = str(item.name)
    return name[:-2] if name[-2:] in ("_x", "_y", "_z", "_r") else name


DECLARED = {str(physics.name): physics for physics in installed_interfaces().physics}


def test_there_is_a_model_for_every_physics_installed() -> None:
    # the engine image leaves out the modules in development, so a model may have no physics
    assert set(DECLARED) <= set(MODELS)


@pytest.mark.parametrize("kind", sorted(set(MODELS) & set(DECLARED)))
def test_the_flows_declared_are_those_reported(
    kind: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mpi4py import MPI

    from omphys.infrastructure.fenicsx.backend import load_formulation

    formulation = type(load_formulation(kind))
    if not MODELS[kind]:
        assert not hasattr(formulation, "boundary_quantities"), "give it a model"
        assert not DECLARED[kind].boundary_flows
        return
    original = formulation.boundary_quantities
    flows: set[str] = set()
    integrals: set[str] = set()

    def noted(self: Any, *arguments: Any, **options: Any) -> Any:
        items = original(self, *arguments, **options)
        for item in items:
            (flows if isinstance(item, BoundaryReaction) else integrals).add(_name(item))
        return items

    monkeypatch.setattr(formulation, "boundary_quantities", noted)
    comm = MPI.COMM_WORLD
    folder = Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))
    for number, (geometry, material, physics) in enumerate(MODELS[kind]):
        path = folder / f"{number}.yaml"
        if comm.rank == 0:
            text = yaml.safe_dump(_document(kind, geometry, material, physics))
            path.write_text(text, encoding="utf-8")
        comm.barrier()
        report = run(path, folder / f"out_{number}")
        assert report.ok, report.problems
    assert flows == {str(name) for name in DECLARED[kind].boundary_flows}
    assert integrals == NOT_FLOWS.get(kind, set())

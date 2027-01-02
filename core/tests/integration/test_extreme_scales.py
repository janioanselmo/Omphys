"""The same model from 1 nm to 1 km, with loads from 1e-12 to 1e12 (``EXTREME_SCALES``).

Every quantity of a model is written in other units of length, mass, time, temperature, current
and amount of substance, and read as if it were in SI: the equations do not change, so each result
must be the one of the first model in those units, to rounding. An absolute tolerance, in the
engine or in a library, breaks it. The units are chosen so that the materials keep their values
where they can, which leaves the size and the load: 1 W/(m*K) in a part of 1 nm, 1e-12 K warmer.

The mesh comes from a file, with its ``unit``: the same nodes at every size. OpenCASCADE builds
no shape of some nanometres (``test_gmsh_small_shapes``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Quantity
from omphys.domain.shared.quantity import unit_dimension
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

EXTREMES = [(1e-9, 1e-12), (1e-9, 1e12), (1e3, 1e-12), (1e3, 1e12)]
"""Size, in m, and load, relative to the first model."""
FILE_UNITS = {1.0: "m", 1e-9: "nm", 1e-6: "um", 1e3: "km"}
SAME = 1e-6
"""Largest difference, relative to the largest value of that physics in that unit."""

_NUMBER = r"-?\d+\.?\d*(?:e-?\d+)?"
_VALUE = re.compile(rf"(~?)({_NUMBER}) (\S.*)")
_IN_EXPRESSION = re.compile(rf"({_NUMBER})\[([^\]]+)\]")


@dataclass(frozen=True)
class Units:
    """One unit of each base dimension, in SI, and the factor of the loads marked with ``~``."""

    length: float = 1.0
    mass: float = 1.0
    time: float = 1.0
    current: float = 1.0
    temperature: float = 1.0
    amount: float = 1.0
    load: float = 1.0

    def of(self, unit: str) -> float:
        """Return how many times larger a quantity of this unit becomes."""
        if unit in ("", "1", "faces"):
            return 1.0
        d, factor = unit_dimension(unit), 1.0
        for name in ("length", "mass", "time", "current", "temperature", "amount"):
            factor *= getattr(self, name) ** float(getattr(d, name))
        return factor

    def text(self, text: str) -> str:
        """Write a value, or the values in an expression, in these units."""

        def convert(number: str, unit: str, load: float = 1.0) -> tuple[str, str]:
            value = Quantity.of(float(number), unit, difference=True).si_value
            return repr(value * self.of(unit) * load), unit_dimension(unit).base_units()

        if whole := _VALUE.fullmatch(text):
            return " ".join(convert(whole[2], whole[3], self.load if whole[1] else 1.0))
        return _IN_EXPRESSION.sub(lambda m: "{}[{}]".format(*convert(m[1], m[2])), text)

    def model(self, model: Any) -> Any:
        """Write every value of a model in these units."""
        if isinstance(model, dict):
            return {
                k: v if k in ("unit", "source_unit") else self.model(v) for k, v in model.items()
            }
        if isinstance(model, list):
            return [self.model(v) for v in model]
        return self.text(model) if isinstance(model, str) else model


# ------------------------------------------- the size and the load, with the same materials


def _thermal(size: float, load: float) -> Units:
    """Temperatures times ``load``; a time that keeps the diffusivity."""
    return Units(length=size, time=size**2, mass=load * size**5, temperature=load)


def _electric(size: float, load: float) -> Units:
    """Potentials times ``load``; conductivities and the vacuum permittivity stay."""
    return Units(length=size, mass=load**2 / size, current=load * size)


def _elastic(size: float, load: float) -> Units:
    return Units(length=size, time=size, mass=size**3, load=load)


def _as_stiff(size: float, load: float) -> Units:
    """Stresses and moduli times ``load``, for what is not proportional to the load."""
    return Units(length=size, time=size, mass=load * size**3)


def _diluted(size: float, load: float) -> Units:
    return Units(length=size, time=size**2, amount=load * size**3)


def _viscous(size: float, load: float) -> Units:
    return Units(length=size, time=size**2, mass=size**3, load=load)


def _radiating(size: float, load: float) -> Units:
    """The same constant of Stefan and Boltzmann; temperatures times the cube root of ``load``."""
    warmer = load ** (1 / 4)
    return Units(length=size, mass=load, temperature=warmer)


def _resistive(size: float, load: float) -> Units:
    """Potentials times the root of ``load``, which warm by ``load``."""
    return Units(length=size, mass=load / size, current=load**0.5 * size, temperature=load)


def _waves(size: float, load: float) -> Units:
    """The same speed of light and vacuum permeability; powers times ``load``."""
    return Units(length=size, time=size, mass=load * size, current=load**0.5)


# ---------------------------------------------------------------------------------- the models

SIDES = ["left", "right", "bottom", "top"]
HEAT = [
    {
        "thermal_conductivity": "2 W/(m*K)",
        "density": "3 kg/m^3",
        "heat_capacity": "5 J/(kg*K)",
    },
    {
        "thermal_conductivity": "7 W/(m*K)",
        "density": "2 kg/m^3",
        "heat_capacity": "4 J/(kg*K)",
    },
]
WARMER = {"expression": "2[W/(m*K)]*(1 + (temperature/1[K])^2)"}
STEEL = [
    {"youngs_modulus": "200 Pa", "poissons_ratio": 0.3, "density": "3 kg/m^3"},
    {"youngs_modulus": "70 Pa", "poissons_ratio": 0.25, "density": "2 kg/m^3"},
]
SIGMA = [{"electrical_conductivity": "2 S/m"}, {"electrical_conductivity": "7 S/m"}]
STATIONARY = {"type": "stationary"}
ITERATIVE = {**STATIONARY, "solver": {"linear_solver": "iterative"}}
CLAMPED = {"type": "fixed", "boundaries": "left"}
COOLED = {
    "type": "convection",
    "boundaries": "right",
    "heat_transfer_coefficient": "3 W/(m^2*K)",
    "external_temperature": "1 K",
}


def _on(kind: str, side: Any, **values: Any) -> dict[str, Any]:
    return {"type": kind, "boundaries": side, **values}


def _transient(end: str, step: str, **more: Any) -> dict[str, Any]:
    return {"type": "transient", "span": {"end": end, "step": step}, **more}


def _model(
    physics: dict[str, Any], materials: list[dict[str, Any]], step: Any = STATIONARY, **more: Any
) -> dict[str, Any]:
    """Two halves, ``a`` and ``b``, of a square of 1 m, with a probe in ``a``."""
    return {
        "schema_version": 1,
        "name": "scales",
        "geometry": {
            "space": "2d",
            "regions": ["a", "b"],
            "boundaries": SIDES,
            "interfaces": {"middle": {"between": ["a", "b"]}},
            "source": {"mesh": "square.msh"},
        },
        "materials": {
            name: {"regions": name, "properties": given}
            for name, given in zip("ab", materials, strict=False)
        },
        "physics": physics,
        "studies": {"s": {"steps": [step]}},
        "probes": {"inside": {"point": ["0.3 m", "0.4 m"]}},
        "output": {"formats": []},
        **more,
    }


def _heat(step: Any = STATIONARY, first: Any = "2 W/(m*K)", **more: Any) -> dict[str, Any]:
    heat = {
        "type": "heat_transfer",
        "boundary_conditions": [_on("temperature", "left", temperature="0 K"), COOLED],
        "sources": [{"type": "heat_source", "regions": "a", "power_density": "11 W/m^3"}],
        "initial": {"temperature": "0.5 K"},
    }
    return _model(
        {"heat": heat}, [{**HEAT[0], "thermal_conductivity": first}, HEAT[1]], step, **more
    )


def _currents() -> dict[str, Any]:
    conditions = [
        _on("electric_potential", "left", electric_potential="5 V"),
        _on("ground", "right"),
    ]
    return {"type": "electric_currents", "boundary_conditions": conditions}


def _joule() -> dict[str, Any]:
    heat = _heat()["physics"]["heat"]
    materials = [{**one, **other} for one, other in zip(SIGMA, HEAT, strict=True)]
    return _model(
        {"electric": _currents(), "heat": {**heat, "sources": []}},
        materials,
        {**STATIONARY, "coupling_strategy": "monolithic"},
        couplings={
            "joule": {"type": "joule_heating", "physics": {"electric": "electric", "heat": "heat"}}
        },
    )


def _solid(step: Any = STATIONARY, **more: Any) -> dict[str, Any]:
    pull = _on("traction", "right", traction_x="~0.1 Pa", traction_y="~-0.3 Pa")
    solid = {"type": "solid_mechanics", "boundary_conditions": [CLAMPED, pull], **more}
    return _model({"solid": solid}, STEEL, step)


def _electrostatics() -> dict[str, Any]:
    electric = {
        **_currents(),
        "type": "electrostatics",
        "options": {"maxwell_force": "conductors"},
    }
    return _model(
        {"electric": electric}, [{"relative_permittivity": 2}, {"relative_permittivity": 5}]
    )


def _species() -> dict[str, Any]:
    species = {
        "type": "species_transport",
        "boundary_conditions": [_on("concentration", "left", concentration="3 mol/m^3")],
        "sources": [
            {
                "type": "michaelis_menten",
                "maximum_rate": "20 mol/(m^3*s)",
                "michaelis_constant": "0.5 mol/m^3",
            }
        ],
    }
    return _model({"species": species}, [{"diffusivity": "2 m^2/s"}, {"diffusivity": "7 m^2/s"}])


def _flow() -> dict[str, Any]:
    flow = {
        "type": "laminar_flow",
        "options": {"inertia": False},
        "boundary_conditions": [
            _on("wall", ["left", "right", "bottom"]),
            _on("wall", "top", wall_velocity_x="~1 m/s"),
        ],
    }
    return _model({"flow": flow}, [{"density": "3 kg/m^3", "dynamic_viscosity": "0.1 Pa*s"}] * 2)


def _equation() -> dict[str, Any]:
    equation = {
        "form": "coefficient",
        "field": "u",
        "unit": "mol/m^3",
        "source_unit": "mol/(m^3*s)",
        "coefficients": {
            "diffusion": "2 m^2/s",
            "absorption": "3 1/s",
            "source": {"expression": "5[mol/(m^3*s)] - 1[m^3/(mol*s)]*u^2"},
        },
    }
    held = _on("dirichlet", "left", u="0 mol/m^3")
    return _model({"eq": {"type": "pde", "equation": equation, "boundary_conditions": [held]}}, [])


def _tissue() -> dict[str, Any]:
    tissue = {
        **_heat()["physics"]["heat"],
        "type": "bioheat",
        "parameters": {
            "blood_density": "2 kg/m^3",
            "blood_heat_capacity": "3 J/(kg*K)",
            "arterial_temperature": "2 K",
        },
    }
    return _model({"tissue": tissue}, [{**m, "blood_perfusion_rate": "0.7 1/s"} for m in HEAT])


def _radiation() -> dict[str, Any]:
    model = _heat()
    model["physics"]["heat"]["boundary_conditions"] = [
        _on("temperature", "left", temperature="100 K"),
        _on("radiation", "right", emissivity=0.8, ambient_temperature="400 K"),
    ]
    return model


def _periodic() -> dict[str, Any]:
    strip = {"type": "periodic", "source": ["bottom"], "target": ["top"]}
    return _heat(constraints={"strip": {**strip, "translation": ["0 m", "1 m"]}})


def _expansion() -> dict[str, Any]:
    heat = {
        "type": "heat_transfer",
        "boundary_conditions": [
            _on("temperature", "left", temperature="0 K"),
            _on("temperature", "right", temperature="~4 K"),
        ],
    }
    solid = {
        "type": "solid_mechanics",
        "boundary_conditions": [{**CLAMPED, "boundaries": ["left", "right"]}],
    }
    expands = {"thermal_expansion_coefficient": "1e-3 1/K"}
    coupling = {
        "type": "thermal_expansion",
        "physics": {"heat": "heat", "solid": "solid"},
        "reference_temperature": "0 K",
    }
    return _model(
        {"heat": heat, "solid": solid},
        [{**one, **other, **expands} for one, other in zip(HEAT, STEEL, strict=True)],
        couplings={"expansion": coupling},
    )


def _events() -> dict[str, Any]:
    """The air outside warms at 0.3, 0.8, 1.3 and 1.8 s, by what the hottest point has then."""
    model = _heat(_transient("2 s", "0.25 s"))
    air = {**COOLED, "external_temperature": {"expression": "outside"}}
    model["physics"]["heat"]["boundary_conditions"][1] = air
    model["global_variables"] = {"outside": {"unit": "K", "initial": "1 K"}}
    model["events"] = {
        "warmer": {
            "physics": "heat",
            "at": {"start": "0.3 s", "period": "0.5 s"},
            "set": "outside",
            "value": "outside + temperature",
            "region": "b",
            "aggregate": "max",
        }
    }
    return model


CASES: dict[str, tuple[Callable[[], dict[str, Any]], Callable[[float, float], Units]]] = {
    "heat": (_heat, _thermal),
    "heat-iterative": (lambda: _heat(ITERATIVE), _thermal),
    "heat-k(T)": (lambda: _heat(first=WARMER), _thermal),
    "heat-radiation": (_radiation, _radiating),
    "heat-transient": (_events, _thermal),
    "heat-periodic": (_periodic, _thermal),
    "currents": (lambda: _model({"electric": _currents()}, SIGMA), _electric),
    "electrostatics": (_electrostatics, _electric),
    "joule-monolithic": (_joule, _resistive),
    "solid": (_solid, _elastic),
    "solid-neo-hookean": (
        lambda: _solid(options={"material_model": "neo_hookean"}),
        _as_stiff,
    ),
    "thermal-expansion": (_expansion, _elastic),
    "species": (_species, _diluted),
    "flow": (_flow, _viscous),
    "pde": (_equation, _diluted),
    "bioheat": (_tissue, _thermal),
}


# ----------------------------------------------------------------------------------- the runs


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A folder seen by every process, with the mesh of the square in its own unit."""
    import gmsh
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    place = tmp_path_factory.mktemp("scales") if comm.rank == 0 else None
    shared = Path(comm.bcast(str(place) if place else None, root=0))
    if comm.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            occ = gmsh.model.occ
            halves = [(2, occ.addRectangle(x, 0, 0, 0.5, 1)) for x in (0, 0.5)]
            occ.fragment(halves, [])
            occ.synchronize()
            where = {"left": (0, 0.0), "right": (0, 1.0), "bottom": (1, 0.0), "top": (1, 1.0)}
            for name, (axis, level) in where.items():
                edges = [
                    tag
                    for _, tag in gmsh.model.getEntities(1)
                    if abs(occ.getCenterOfMass(1, tag)[axis] - level) < 1e-6
                ]
                gmsh.model.addPhysicalGroup(1, edges, name=name)
            for name, (_, tag) in zip("ab", halves, strict=True):
                gmsh.model.addPhysicalGroup(2, [tag], name=name)
            gmsh.option.setNumber("Mesh.MeshSizeMax", 0.15)
            gmsh.model.mesh.generate(2)
            gmsh.write(str(shared / "square.msh"))
        finally:
            gmsh.finalize()
    comm.barrier()
    return shared


Results = dict[str, tuple[float, tuple[str, str]]]
"""Each number of a run, in the units of the first model, with its physics and unit."""


def _results(folder: Path, model: dict[str, Any], units: Units) -> Results:
    """Solve the model written in other units and bring every number of the manifest back."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    written = units.model(model)
    written["geometry"]["source"]["unit"] = FILE_UNITS[units.length]
    path = folder / "model.yaml"
    if comm.rank == 0:
        path.write_text(json.dumps(written), encoding="utf-8")  # JSON is YAML
    comm.barrier()
    report = run(path, folder / "out")
    assert not report.problems, report.problems
    assert not report.result.warnings, report.result.warnings
    comm.barrier()
    manifest = json.loads((folder / "out" / "manifest.json").read_text(encoding="utf-8"))
    found: Results = {}
    keys = {"fields": ("min", "max"), "boundary_quantities": ("value",), "probes": ("value",)}
    for part, names in {**keys, "region_quantities": ("value",)}.items():
        for index, entry in enumerate(manifest.get(part, [])):
            size = units.of(entry["unit"]) * units.load
            what = entry.get("name") or entry["field"]
            for name in names:
                values = entry[name] if isinstance(entry[name], list) else [entry[name]]
                for k, value in enumerate(values):
                    key = f"{part}[{index}] {entry['physics']}.{what}.{name}[{k}]"
                    found[key] = value / size, (entry["physics"], entry["unit"])
    return found


@pytest.mark.parametrize("name", CASES)
def test_the_size_and_the_load_change_no_digit(folder: Path, name: str) -> None:
    build, law = CASES[name]
    first = _results(folder, build(), Units())
    largest: dict[tuple[str, str], float] = {}
    for value, kind in first.values():
        largest[kind] = max(largest.get(kind, 0.0), abs(value))
    assert any(largest.values())
    for size, load in EXTREMES:
        found = _results(folder, build(), law(size, load))
        assert found.keys() == first.keys()
        wrong = {
            key: (value, found[key][0])
            for key, (value, kind) in first.items()
            if not abs(found[key][0] - value) <= SAME * largest[kind]
        }
        assert not wrong, f"{size:g} m, load {load:g}: {wrong}"

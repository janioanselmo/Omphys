"""A model without a single solution is refused; a result out of its physics says so (ADR 0086).

Everything goes through ``omphys run`` and holds under ``mpirun -n 2``.

- **Refused** in a stationary step, and in a transient one of a physics without storage: a part of
  a scalar field where only fluxes and sources act (heat, current, species, a ``pde``), alone,
  beside a held part across a gap of 1 um, joined by a contact to another loose part, or in a
  coupled group. The cases where the gradient is not the
  only thing in the equation are here too: a conductivity that depends on the temperature,
  transport by a flow, and a convection of zero.
- **Taken**: the same models with one thing that acts on the value: convection, radiation, a
  reaction, an outflow, an absorption, a source that reads the field, a perfusion, a contact or
  periodic sides joined to a held part, a value fixed on an interface, a transient step.
- **Notes** of the run: a temperature below 0 K, a field out of its data, the Reynolds number, a
  linear solid that moves or strains too much, elements of degree 1. Beside each, a model like it
  that is right and says nothing.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

HEAT = {
    "thermal_conductivity": "2 W/(m*K)",
    "density": "1000 kg/m^3",
    "heat_capacity": "1 J/(g*K)",
}
FLUX = {"type": "heat_flux", "boundaries": "q", "heat_flux": "1 kW/m^2"}
FIXED = {"type": "temperature", "boundaries": "f", "temperature": "20 degC"}
CONVECTION = {
    "type": "convection",
    "boundaries": "f",
    "heat_transfer_coefficient": "50 W/(m^2*K)",
    "external_temperature": "20 degC",
}
ALONG = {"type": "advection", "velocity_x": "1 mm/s"}


def _transient(end: str, step: str) -> dict[str, Any]:
    return {"type": "transient", "span": {"end": end, "step": step}}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _model(
    kind: str,
    conditions: list[dict[str, Any]],
    properties: dict[str, Any] = HEAT,
    sources: tuple[dict[str, Any], ...] = (),
    step: dict[str, Any] | None = None,
    **more: Any,
) -> dict[str, Any]:
    """Return a model of one physics on a plate of 10 mm, with a flux at ``q`` (x = 0)."""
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
        "physics": {
            "u": {
                "type": kind,
                "boundary_conditions": conditions,
                **({"sources": [{"regions": "a", **s} for s in sources]} if sources else {}),
                **more,
            }
        },
        "studies": {"s": {"steps": [step or {"type": "stationary"}]}},
        "output": {"formats": []},
    }


def _two(model: dict[str, Any], gap: str, face: bool = False) -> dict[str, Any]:
    """Return the model on two plates ``a`` and ``b``, ``gap`` apart, with an interface or not."""
    model = copy.deepcopy(model)
    geometry = model["geometry"]
    geometry["regions"] = ["a", "b"]
    size = ["10 mm", "10 mm"]
    geometry["source"] = {
        "shapes": {
            "s": {"primitive": "rectangle", "size": size},
            "t": {"primitive": "rectangle", "size": size, "origin": [gap, "0 mm"]},
        },
        "regions": {"a": "s", "b": "t"},
        "boundaries": {"q": "s.xmin", "f": "t.xmax"},
    }
    if face:
        geometry["interfaces"] = {"joint": {"between": ["a", "b"]}}
    model["materials"]["m"]["regions"] = ["a", "b"]
    return model


def _run(folder: Path, model: dict[str, Any]) -> Any:
    """Write a model once, run it on every process and return the report."""
    from mpi4py import MPI

    path = folder / "model.yaml"
    if MPI.COMM_WORLD.rank == 0:
        path.write_text(json.dumps(model), encoding="utf-8")  # JSON is YAML
    MPI.COMM_WORLD.barrier()
    return run(path, folder / "out")


def _refusal(folder: Path, model: dict[str, Any]) -> str:
    """Return the text of the refusal of a model, the same on every process."""
    from mpi4py import MPI

    report = _run(folder, model)
    [problem] = report.problems
    said = MPI.COMM_WORLD.allgather(problem.message)
    assert len(set(said)) == 1
    return str(problem.message)


def _notes(folder: Path, model: dict[str, Any]) -> list[str]:
    """Return the notes of a run that ends."""
    report = _run(folder, model)
    assert not report.problems, report.problems
    return list(report.result.info.get("notes", []))


# --------------------------------------------------------------------------- refused

MOLES = {"type": "molar_flux", "boundaries": "q", "molar_flux": "1 mol/(m^2*s)"}
SPECIES = {"diffusivity": "1e-9 m^2/s"}
CURRENT = {"type": "normal_current_density", "boundaries": "q", "current_density": "1 A/m^2"}
EQUATION = {
    "form": "coefficient",
    "field": "u",
    "unit": "K",
    "source_unit": "W/m^3",
    "coefficients": {"diffusion": "1 W/(m*K)"},
}
ABSORBING = {
    **EQUATION,
    "coefficients": {"diffusion": "1 W/(m*K)", "absorption": "100 W/(m^3*K)"},
}
ENTERING = {"type": "flux", "boundaries": "q", "flux": "1 W/m^2"}
OF_T = {
    "thermal_conductivity": {
        "table": {"temperature": ["200 K", "400 K"], "value": ["1 W/(m*K)", "2 W/(m*K)"]}
    }
}
JOINT = {
    "type": "thermal_contact",
    "boundaries": "joint",
    "contact_resistance": "1e-4 m^2*K/W",
}
WARM = {"type": "heat_source", "power_density": "1 kW/m^3"}


def _heat(*conditions: dict[str, Any], **more: Any) -> dict[str, Any]:
    return _model("heat_transfer", list(conditions), **more)


def _joule(strategy: str, *conditions: dict[str, Any]) -> dict[str, Any]:
    """Return a plate that carries a current between its ends and warms by it."""
    metal = {**HEAT, "electrical_conductivity": "1 S/m"}
    model = _heat(*conditions, properties=metal)
    model["physics"]["v"] = {
        "type": "electric_currents",
        "boundary_conditions": [
            {"type": "electric_potential", "boundaries": "q", "electric_potential": "1 V"},
            {"type": "ground", "boundaries": "f"},
        ],
    }
    model["couplings"] = {
        "joule": {"type": "joule_heating", "physics": {"electric": "v", "heat": "u"}}
    }
    model["studies"]["s"]["coupling_strategy"] = strategy
    return model


LOOSE = {
    "flux": _heat(FLUX),
    "nothing": _heat(),
    "source": _heat(sources=(WARM,)),
    "conductivity_of_the_temperature": _heat(FLUX, properties=OF_T),
    "carried": _heat(FLUX, sources=(ALONG,)),
    "convection_of_zero": _heat(FLUX, {**CONVECTION, "heat_transfer_coefficient": "0 W/(m^2*K)"}),
    "current": _model("electric_currents", [CURRENT], {"electrical_conductivity": "1 S/m"}),
    "species": _model("species_transport", [MOLES], SPECIES),
    "species_carried_to_a_wall": _model("species_transport", [MOLES], SPECIES, (ALONG,)),
    "pde": _model("pde", [ENTERING], HEAT, equation=EQUATION),
    "gap": _two(_heat(FLUX, FIXED), "10.001 mm"),
    "contact_of_loose_parts": _two(_heat(FLUX, JOINT), "10 mm", face=True),
    "coupled": _joule("segregated", FLUX),
    "one_system": _joule("monolithic", FLUX),
}


def _in_time(model: dict[str, Any], adaptive: bool = False) -> dict[str, Any]:
    """Return the model over two steps of 0.5 s, a temperature starting at 20 degC."""
    model = copy.deepcopy(model)
    step = _transient("1 s", "0.5 s")
    if adaptive:
        step["adaptive"] = {"tolerance": 1e-2}
    model["studies"]["s"]["steps"] = [step]
    for setup in model["physics"].values():
        if setup["type"] == "heat_transfer":
            setup["initial"] = {"temperature": "20 degC"}
    return model


METAL = {"electrical_conductivity": "1 S/m"}
GROUND = {"type": "ground", "boundaries": "f"}
FACE = {
    "type": "electrical_contact",
    "boundaries": "joint",
    "contact_resistance": "1e-4 ohm*m^2",
}


def _current(*conditions: dict[str, Any], **more: Any) -> dict[str, Any]:
    return _model("electric_currents", list(conditions), **{"properties": METAL, **more})


def _loose_joule(strategy: str) -> dict[str, Any]:
    """Return the plate that warms by a current, with nothing that fixes the potential."""
    model = _joule(strategy, FLUX)
    model["physics"]["v"]["boundary_conditions"] = [CURRENT]
    return model


LOOSE_IN_TIME = {
    "current": _in_time(_current(CURRENT)),
    "nothing": _in_time(_current()),
    "adaptive": _in_time(_current(CURRENT), adaptive=True),
    "gap": _in_time(_two(_current(CURRENT, GROUND), "10.001 mm")),
    "contact_of_loose_parts": _in_time(_two(_current(CURRENT, FACE), "10 mm", face=True)),
    "conductivity_of_the_field": _in_time(
        _current(
            CURRENT,
            properties={
                "electrical_conductivity": {
                    "expression": "1[S/m]*(1 + min(electric_potential/1[V], 0.5)^2)"
                }
            },
        )
    ),
    "pde": _in_time(_model("pde", [ENTERING], HEAT, equation=EQUATION)),
    "pde_absorption_of_zero": _in_time(
        _model(
            "pde",
            [ENTERING, {"type": "flux", "boundaries": "f", "absorption": "0 W/(m^2*K)"}],
            HEAT,
            equation=EQUATION,
        )
    ),
    "coupled": _in_time(_loose_joule("segregated")),
    "one_system": _in_time(_loose_joule("monolithic")),
    "adaptive_group": _in_time(_loose_joule("monolithic"), adaptive=True),
}


@pytest.mark.parametrize("case", sorted(LOOSE_IN_TIME))
def test_a_loose_part_without_storage_is_refused_in_time_too(folder: Path, case: str) -> None:
    said = _refusal(folder, LOOSE_IN_TIME[case])
    label = "v" if "physics v" in said else "u"
    assert (label == "v") == (case in {"coupled", "one_system", "adaptive_group"})
    field = "u" if case.startswith("pde") else "electric potential"
    where = "region a and region b" if case == "contact_of_loose_parts" else "region a"
    assert f"physics {label}: nothing fixes the {field} of {where}: only fluxes and" in said
    assert "stores nothing in time" in said and "a transient step has no single solution" in said
    assert ("look for a gap" in said) == (case == "gap")


@pytest.mark.parametrize("case", sorted(LOOSE))
def test_a_part_that_nothing_holds_is_refused(folder: Path, case: str) -> None:
    said = _refusal(folder, LOOSE[case])
    where = "region a and region b" if case == "contact_of_loose_parts" else "region a"
    field = {"current": "electric potential", "pde": "u"}.get(case, "temperature")
    field = "concentration" if case.startswith("species") else field
    assert f"physics u: nothing fixes the {field} of {where}: only fluxes and sources" in said
    assert ("look for a gap" in said) == (case == "gap")
    assert ("solve a transient step" in said) == (case not in {"current", "pde"})


def test_a_loose_piece_of_a_region_is_told_by_its_place(folder: Path) -> None:
    model = _two(_heat(FLUX, FIXED), "15 mm")
    model["geometry"]["regions"] = ["a"]
    model["geometry"]["source"]["regions"] = {"a": {"union": ["s", "t"]}}
    model["materials"]["m"]["regions"] = ["a"]
    said = _refusal(folder, model)
    assert "the temperature of the piece of region a at x = " in said
    assert "look for a gap" in said


# --------------------------------------------------------------------------- taken

HELD = {
    "convection": _heat(FLUX, CONVECTION),
    "radiation": _heat(
        FLUX,
        {
            "type": "radiation",
            "boundaries": "f",
            "emissivity": "0.9",
            "ambient_temperature": "20 degC",
        },
    ),
    "source_that_reads_the_field": _heat(
        FLUX,
        sources=(
            {
                "type": "heat_source",
                "power_density": {"expression": "-1e5[W/m^3]*(temperature/300[K] - 1)"},
            },
        ),
    ),
    "carried_from_a_fixed_side": _heat({**FIXED, "boundaries": "q"}, sources=(ALONG,)),
    "reaction": _model(
        "species_transport",
        [MOLES],
        SPECIES,
        ({"type": "reaction", "rate_constant": "1 1/s"},),
    ),
    "species_that_leaves_with_the_flow": _model(
        "species_transport", [MOLES, {"type": "outflow", "boundaries": "f"}], SPECIES, (ALONG,)
    ),
    "absorption": _model("pde", [ENTERING], HEAT, equation=ABSORBING),
    "absorption_of_a_boundary": _model(
        "pde",
        [ENTERING, {"type": "flux", "boundaries": "f", "absorption": "10 W/(m^2*K)"}],
        HEAT,
        equation=EQUATION,
    ),
    "perfusion": _model(
        "bioheat",
        [FLUX],
        {**HEAT, "blood_perfusion_rate": "0.01 1/s"},
        parameters={
            "blood_density": "1000 kg/m^3",
            "blood_heat_capacity": "4 kJ/(kg*K)",
            "arterial_temperature": "37 degC",
        },
    ),
    "contact_with_a_held_part": _two(_heat(FLUX, JOINT, FIXED), "10 mm", face=True),
    "value_on_an_interface": _two(
        _heat(FLUX, {**FIXED, "boundaries": "joint"}), "10 mm", face=True
    ),
    "transient": _heat(FLUX, step=_transient("1 s", "1 s")),
    "coupled": _joule("segregated", FLUX, CONVECTION),
    "one_system": _joule("monolithic", FLUX, CONVECTION),
}
HELD["transient"]["physics"]["u"]["initial"] = {"temperature": "20 degC"}


def _switched() -> dict[str, Any]:
    """Return an equation held by an absorption that an event turns on, with its flux, at 0.5 s."""
    flux = {"type": "flux", "boundaries": "f", "absorption": {"expression": "on*10[W/(m^2*K)]"}}
    entering = {**ENTERING, "flux": {"expression": "on*1[W/m^2]"}}
    model = _in_time(_model("pde", [entering, flux], HEAT, equation=EQUATION))
    model["global_variables"] = {"on": {"unit": "1", "initial": 0}}
    model["probes"] = {"p": {"point": ["5 mm", "5 mm"]}}
    model["events"] = {
        "close": {
            "physics": "u",
            "set": "on",
            "value": "1",
            "at": {"times": ["0.5 s"]},
            "probe": "p",
        }
    }
    return model


LATER = "if(t > 0.4[s], 10[W/(m^2*K)], 0[W/(m^2*K)])"
CHARGED = {**METAL, "relative_permittivity": "80"}
HELD_IN_TIME = {
    "ground": _in_time(_current(CURRENT, GROUND)),
    "potential_of_the_time": _in_time(
        _current(
            {
                "type": "electric_potential",
                "boundaries": "f",
                "electric_potential": {"expression": "if(t > 0.4[s], 1[V], 0[V])"},
            }
        )
    ),
    "contact_with_a_held_part": _in_time(
        _two(_current(CURRENT, FACE, GROUND), "10 mm", face=True)
    ),
    "absorption_from_an_instant_on": _in_time(
        _model(
            "pde",
            [
                {**ENTERING, "flux": {"expression": "if(t > 0.4[s], 1[W/m^2], 0[W/m^2])"}},
                {"type": "flux", "boundaries": "f", "absorption": {"expression": LATER}},
            ],
            HEAT,
            equation=EQUATION,
        )
    ),
    "absorption_switched_by_an_event": _switched(),
    "coupled": _in_time(_joule("segregated", FLUX)),
    "one_system": _in_time(_joule("monolithic", FLUX)),
    "electroquasistatic": _in_time(
        _current(
            CURRENT,
            GROUND,
            properties=CHARGED,
            options={"formulation": "electroquasistatic"},
            initial={"electric_potential": "0 V"},
        )
    ),
}


@pytest.mark.parametrize("case", sorted(HELD_IN_TIME))
def test_a_held_part_is_solved_in_time(folder: Path, case: str) -> None:
    report = _run(folder, HELD_IN_TIME[case])
    assert not report.problems, report.problems


@pytest.mark.parametrize("case", sorted(HELD))
def test_a_part_that_something_holds_is_solved(folder: Path, case: str) -> None:
    notes = _notes(folder, HELD[case])
    assert not [n for n in notes if "Péclet" not in n]


def test_periodic_sides_join_a_part_to_a_held_one(folder: Path) -> None:
    """Two plates apart, tied by the sides that face away: the second hangs on the first."""
    pytest.importorskip("dolfinx_mpc")
    model = _two(_heat({**FIXED, "boundaries": "top"}), "15 mm")
    model["geometry"]["boundaries"] = ["q", "f", "top"]
    model["geometry"]["source"]["boundaries"]["top"] = "s.ymax"
    assert "of region b" in _refusal(folder, model)
    model["constraints"] = {
        "tie": {"type": "periodic", "source": "q", "target": "f", "translation": ["25 mm", "0 mm"]}
    }
    report = _run(folder, model)
    assert not report.problems, report.problems
    [field] = report.result.fields
    assert (field.minimum, field.maximum) == pytest.approx((293.15, 293.15))


# --------------------------------------------------------------------------- notes


def test_a_temperature_below_absolute_zero(folder: Path) -> None:
    cold = {**FLUX, "heat_flux": "-1 MW/m^2"}
    [note] = _notes(folder, _heat(cold, FIXED))
    assert note.startswith("physics u: temperature goes down to -4706.85 K, below absolute zero")
    assert _notes(folder, _heat({**FLUX, "heat_flux": "-1 kW/m^2"}, FIXED)) == []


def test_a_thermal_shock_on_a_coarse_mesh(folder: Path) -> None:
    """The first step diffuses by 0.03 mm, a hundredth of a cell; after a minute, by 5 mm."""
    hot = {**FIXED, "boundaries": "q", "temperature": "100 degC"}
    model = _heat(hot, step=_transient("1 ms", "0.5 ms"))
    model["physics"]["u"]["initial"] = {"temperature": "20 degC"}
    [note] = _notes(folder, model)
    assert "out of its data (293.15 to 373.15 K)" in note and "too coarse" in note
    model["studies"]["s"]["steps"] = [_transient("2 min", "1 min")]
    assert _notes(folder, model) == []


def test_a_source_may_take_a_field_out_of_its_data(folder: Path) -> None:
    assert _notes(folder, _heat(FIXED, sources=({**WARM, "power_density": "1 MW/m^3"},))) == []


def _flow(speed: str, sides: str = "wall") -> dict[str, Any]:
    """Return water between two plates 10 mm apart, along x."""
    model = _model(
        "laminar_flow",
        [
            {"type": "inlet_velocity", "boundaries": "q", "normal_velocity": speed},
            {"type": "outlet", "boundaries": "f"},
            {"type": sides, "boundaries": "side"},
        ],
        {"density": "1000 kg/m^3", "dynamic_viscosity": "1 mPa*s"},
    )
    model["geometry"]["boundaries"].append("side")
    source = model["geometry"]["source"]
    source["size"] = ["40 mm", "10 mm"]
    source["sides"]["side"] = ["ymin", "ymax"]
    return model


def test_the_reynolds_number_of_a_duct(folder: Path) -> None:
    """Hydraulic diameter 2 H: Re = 3000 at 0.15 m/s, 5 % less from three cells across."""
    [note] = _notes(folder, _flow("0.15 m/s"))
    assert (
        "the Reynolds number is 2.86e+03 (mean speed 0.143 m/s" in note
        and "hydraulic diameter 0.02 m" in note
    )
    assert _notes(folder, _flow("0.05 m/s")) == []


def test_the_reynolds_number_of_a_duct_in_a_solid(folder: Path) -> None:
    """The wall is an interface with a region the flow is not solved in."""
    model = _two(_flow("0.15 m/s"), "0 mm")
    source = model["geometry"]["source"]
    source["shapes"]["s"]["size"] = ["40 mm", "10 mm"]
    source["shapes"]["t"] |= {"size": ["40 mm", "2 mm"], "origin": ["0 mm", "10 mm"]}
    source["boundaries"] = {"q": "s.xmin", "f": "s.xmax", "w": "s.ymin", "far": "t.ymax"}
    model["geometry"]["boundaries"] = ["q", "f", "w", "far"]
    model["geometry"]["interfaces"] = {"skin": {"between": ["a", "b"]}}
    flow = model["physics"]["u"]
    flow["regions"] = ["a"]
    [wall] = [c for c in flow["boundary_conditions"] if c["type"] == "wall"]
    wall["boundaries"] = ["w", "skin"]
    notes = _notes(folder, model)
    [note] = [n for n in notes if "Reynolds" in n]
    assert "the Reynolds number is 2.86e+03" in note and "hydraulic diameter 0.02 m" in note


def test_no_reynolds_number_without_walls_around(folder: Path) -> None:
    assert _notes(folder, _flow("0.15 m/s", "slip")) == []


def _beam(modulus: str, degree: int = 2, **more: Any) -> dict[str, Any]:
    """Return a cantilever of 100 mm x 10 mm with 100 kPa along its end."""
    model = _model(
        "solid_mechanics",
        [
            {"type": "fixed", "boundaries": "q"},
            {"type": "traction", "boundaries": "f", "traction_y": "-100 kPa"},
        ],
        {"youngs_modulus": modulus, "poissons_ratio": "0.3"},
        discretization={"degree": degree},
        **more,
    )
    model["geometry"]["source"]["size"] = ["100 mm", "10 mm"]
    return model


def test_a_linear_solid_that_moves_by_its_own_length(folder: Path) -> None:
    [note] = _notes(folder, _beam("200 MPa"))  # MPa for GPa
    assert "material_model linear_elastic is for small displacements" in note
    assert "its longest side has 0.1 m" in note
    assert _notes(folder, _beam("200 GPa")) == []


def test_a_linear_solid_that_strains_too_much(folder: Path) -> None:
    """A soft layer of 1 mm on a hard block of 20 mm: little displacement, much strain."""
    model = _two(_beam("200 GPa"), "20 mm")
    source = model["geometry"]["source"]
    source["shapes"]["s"]["size"] = ["20 mm", "10 mm"]
    source["shapes"]["t"]["size"] = ["1 mm", "10 mm"]
    conditions = [
        {"type": "fixed", "boundaries": "q"},
        {"type": "pressure", "boundaries": "f", "pressure": "100 kPa"},
    ]
    model["physics"]["u"]["boundary_conditions"] = conditions
    model["materials"] = {
        "hard": {
            "regions": "a",
            "properties": {"youngs_modulus": "200 GPa", "poissons_ratio": "0.3"},
        },
        "soft": {
            "regions": "b",
            "properties": {"youngs_modulus": "1 MPa", "poissons_ratio": "0.3"},
        },
    }
    [note] = _notes(folder, model)
    assert "the mean strain of region b is " in note


def test_elements_of_degree_1_in_a_solid(folder: Path) -> None:
    [note] = _notes(folder, _beam("200 GPa", degree=1))
    assert "elements of degree 1 are stiff in bending" in note


@pytest.mark.parametrize("held", [True, False])
def test_a_physics_on_a_piece_that_one_process_does_not_have(folder: Path, held: bool) -> None:
    """The check is collective: with two processes, one has no cell of the piece."""
    model = _two(_heat(FLUX, *([FIXED] if held else [])), "10 mm")
    model["geometry"]["source"]["shapes"]["t"]["size"] = ["1 mm", "1 mm"]
    model["geometry"]["source"]["boundaries"]["q"] = "t.ymin"
    model["mesh"] = {"max_size": "1 mm"}
    model["physics"]["u"]["regions"] = "b"
    if held:
        assert not any("absolute zero" in note for note in _notes(folder, model))
    else:
        assert "nothing fixes the temperature of region b" in _refusal(folder, model)

"""A property given by an expression that falls below its least value is told (ADR 0090).

Everything goes through ``omphys run`` and holds under ``mpirun -n 2``. Beside each model that
must be told of there is one that must not: the same one where the property stays positive, a
property that may be negative, one that is zero at a point.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import PropertyWarning
from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

pytest.importorskip("dolfinx")

HEAT = {"density": "1000 kg/m^3", "heat_capacity": "1 J/(g*K)"}
LINEAR = {"expression": "1[W/(m*K)]*(temperature - 200[K])/100[K]"}
STATIONARY = {"type": "stationary"}


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    """A folder seen by every MPI process (rank 0's ``tmp_path``)."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    return Path(comm.bcast(str(tmp_path) if comm.rank == 0 else None, root=0))


def _model(physics: dict[str, Any], materials: dict[str, Any], **more: Any) -> dict[str, Any]:
    """Two regions of 1 m side by side: ``a`` from x = 0 and ``b`` up to x = 2 m."""
    step = more.pop("step", STATIONARY)
    return {
        "schema_version": 1,
        "name": "signs",
        "geometry": {
            "space": "2d",
            "regions": ["a", "b"],
            "boundaries": ["left", "right"],
            "interfaces": {"joint": {"between": ["a", "b"]}},
            "source": {
                "shapes": {
                    "one": {"primitive": "rectangle", "size": ["1 m", "0.5 m"]},
                    "two": {
                        "primitive": "rectangle",
                        "size": ["1 m", "0.5 m"],
                        "origin": ["1 m", "0 m"],
                    },
                },
                "regions": {"a": "one", "b": "two"},
                "boundaries": {"left": "one.xmin", "right": "two.xmax"},
            },
        },
        "mesh": {"max_size": "0.25 m"},
        "materials": {
            name: {"regions": name, "properties": given} for name, given in materials.items()
        },
        "physics": physics,
        "studies": {"s": {"steps": [step]}},
        "output": {"formats": []},
        **more,
    }


def _warnings(folder: Path, model: dict[str, Any]) -> list[PropertyWarning]:
    """Run a model; return its warnings, the same on every process, all of them of properties."""
    from mpi4py import MPI

    comm = MPI.COMM_WORLD
    path = folder / "model.yaml"
    if comm.rank == 0:
        path.write_text(json.dumps(model), encoding="utf-8")  # JSON is YAML
    comm.barrier()
    report = run(path, folder / "out")
    assert not report.problems, report.problems
    found = list(report.result.warnings)
    assert all(isinstance(w, PropertyWarning) for w in found)
    assert all(other == found for other in comm.allgather(found))
    return found


def _fixed(boundary: str, value: Any) -> dict[str, Any]:
    return {"type": "temperature", "boundaries": boundary, "temperature": value}


def _heat(*conditions: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"heat": {"type": "heat_transfer", "boundary_conditions": list(conditions), **more}}


def _gives(conductivity: Any, **more: Any) -> dict[str, Any]:
    return {"thermal_conductivity": conductivity, **HEAT, **more}


# ------------------------------------------------------------------ the case of the ticket


@pytest.mark.parametrize(
    ("start", "end"), [("300 K", 325.698), ("100 K", 74.302)], ids=["right", "wrong"]
)
def test_the_other_solution_of_a_linear_conductivity(folder: Path, start: str, end: float) -> None:
    """Two roots of (T - 200 K)^2 = (100 K)^2 + 2 q L (100 K)/k_0, and the start chooses one."""
    flux = {"type": "heat_flux", "boundaries": "left", "heat_flux": "14.5 W/m^2"}
    physics = _heat(flux, _fixed("right", "300 K"), initial={"temperature": start})
    found = _warnings(folder, _model(physics, {"a": _gives(LINEAR), "b": _gives(LINEAR)}))
    if end > 200:
        assert not found
        return
    assert {w.material for w in found} == {"model/a", "model/b"}
    worst = min(found, key=lambda w: w.lowest)
    assert (worst.property, worst.regions, worst.bound) == ("thermal_conductivity", ("a",), 0)
    assert worst.lowest == pytest.approx((end - 200) / 100, rel=0.02)
    assert dict(worst.point)["x"] == pytest.approx(0, abs=1e-12)
    assert (worst.time, worst.since) == (None, None)


# ------------------------------------------------------------------------ where and when


def test_when_the_lowest_value_is_and_since_when_it_is_below(folder: Path) -> None:
    dips = {"expression": "1[W/(m*K)]*(0.5 + 0*x/1[m] + cos(pi*t/5[s]))"}  # least, -0.5, at 5 s
    physics = _heat(_fixed("left", "300 K"), initial={"temperature": "300 K"})
    step = {"type": "transient", "span": {"end": "10 s", "step": "1 s"}}
    given = {"a": _gives("1 W/(m*K)"), "b": _gives(dips)}
    [found] = _warnings(folder, _model(physics, given, step=step))
    assert found.lowest == pytest.approx(-0.5)
    assert (found.regions, found.time, found.since) == (("b",), 5, 4)


def test_a_principal_value_is_told_by_its_number(folder: Path) -> None:
    falls = {"expression": "1[W/(m*K)]*(1.5 - x/1[m])"}
    given = {"a": _gives("1 W/(m*K)"), "b": _gives({"principal": ["2 W/(m*K)", falls]})}
    physics = _heat(_fixed("left", "300 K"), _fixed("right", "310 K"))
    [found] = _warnings(folder, _model(physics, given))
    assert (found.property, found.regions) == ("thermal_conductivity[2]", ("b",))
    assert found.lowest == pytest.approx(-0.5)
    assert dict(found.point)["x"] == pytest.approx(2)


def test_a_source_that_gives_the_property_takes_the_place_of_the_material(folder: Path) -> None:
    """The expression of the material in ``b`` is not read there, and is not told of."""
    wrong = {"expression": "-1e-9[m^2/s]*(1 + x/1[m])"}
    own = {"expression": "1e-9[m^2/s]*(0.5 - concentration/1[mol/m^3])"}
    physics = {
        "c": {
            "type": "species_transport",
            "boundary_conditions": [
                {"type": "concentration", "boundaries": "left", "concentration": "0.1 mol/m^3"},
                {"type": "concentration", "boundaries": "right", "concentration": "1 mol/m^3"},
            ],
            "sources": [
                {"type": "diffusion", "regions": "b", "diffusivity": own},
                {"type": "diffusion", "regions": "a", "diffusivity": "1e-9 m^2/s"},
            ],
        }
    }
    found = _warnings(folder, _model(physics, {r: {"diffusivity": wrong} for r in "ab"}))
    assert [(w.source, w.material, w.regions) for w in found] == [("diffusion", "", ("b",))]
    assert found[0].lowest == pytest.approx(-0.5e-9)


# ----------------------------------------------------------- several physics and meshes

FALLING = {"expression": "1[S/m]*(1 - (temperature - 300[K])/50[K])"}


def _joule(strategy: str, electric_regions: Any, hot: str) -> dict[str, Any]:
    physics = _heat(
        _fixed("left", "300 K"), _fixed("right", hot), initial={"temperature": "300 K"}
    )
    physics["v"] = {
        "type": "electric_currents",
        "regions": electric_regions,
        "boundary_conditions": [
            {"type": "electric_potential", "boundaries": "right", "electric_potential": "0.1 V"},
            {"type": "ground", "boundaries": "left" if electric_regions != "b" else "joint"},
        ],
    }
    metal = _gives("1 W/(m*K)", electrical_conductivity=FALLING)
    model = _model(physics, {"a": metal, "b": metal})
    model["couplings"] = {
        "joule": {"type": "joule_heating", "physics": {"electric": "v", "heat": "heat"}}
    }
    if electric_regions == "b":
        model["couplings"]["joule"]["regions"] = "b"
    model["studies"]["s"]["coupling_strategy"] = strategy
    return model


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
@pytest.mark.parametrize("regions", [["a", "b"], "b"], ids=["whole", "part"])
def test_a_property_of_a_coupled_group_is_told_once(
    folder: Path, strategy: str, regions: Any
) -> None:
    """Also where the electric physics has a mesh of its own, a part of that of the heat."""
    [found] = _warnings(folder, _joule(strategy, regions, "400 K"))
    assert (found.physics, found.property) == ("v", "electrical_conductivity")
    assert found.regions == ("b",)
    assert found.lowest == pytest.approx(-1, rel=1e-3)
    assert dict(found.point)["x"] == pytest.approx(2)


@pytest.mark.parametrize("strategy", ["segregated", "monolithic"])
def test_a_coupled_group_in_range_says_nothing(folder: Path, strategy: str) -> None:
    assert not _warnings(folder, _joule(strategy, ["a", "b"], "320 K"))


def test_a_broken_field_is_read_on_each_side_of_a_contact(folder: Path) -> None:
    contact = {"type": "thermal_contact", "boundaries": "joint", "contact_resistance": "5 m^2*K/W"}
    falls = {"expression": "1[W/(m*K)]*(temperature - 302[K])/10[K]"}
    physics = _heat(_fixed("left", "300 K"), _fixed("right", "310 K"), contact)
    given = {"a": _gives("1 W/(m*K)"), "b": _gives(falls)}
    assert not _warnings(folder, _model(physics, given))  # 300 K is on the other side


def test_a_flow_with_a_negative_viscosity(folder: Path) -> None:
    """The path of a physics with several fields."""
    falls = {"expression": "1[Pa*s]*(1.9 - x/1[m])"}
    physics = {
        "flow": {
            "type": "laminar_flow",
            "boundary_conditions": [
                {"type": "inlet_velocity", "boundaries": "left", "normal_velocity": "1 mm/s"},
                {"type": "outlet", "boundaries": "right"},
            ],
        }
    }
    given = {"dynamic_viscosity": falls, "density": "1000 kg/m^3"}
    [found] = _warnings(folder, _model(physics, {"a": given, "b": given}))
    assert (found.property, found.regions) == ("dynamic_viscosity", ("b",))
    assert found.lowest == pytest.approx(-0.1)


def test_an_eigenvalue_step_looks_at_what_does_not_read_its_field(folder: Path) -> None:
    falls = {"expression": "1[W/(m*K)]*(1.95 - x/1[m])"}
    physics = _heat(_fixed("left", "300 K"), _fixed("right", "300 K"))
    step = {"type": "eigenvalue", "modes": 1}
    given = {"a": _gives("1 W/(m*K)"), "b": _gives(falls)}
    [found] = _warnings(folder, _model(physics, given, step=step))
    assert found.lowest == pytest.approx(-0.05)


def test_a_solution_that_jumps_from_node_to_node_is_told(folder: Path) -> None:
    """Every cell has a node where it is positive, but the others are far below zero.

    With D(c) = D_0 c/c_0 and steps too long for the mesh, Newton's method gives a concentration
    that changes sign between neighbour nodes, down to -0.93 mol/m^3.
    """
    own = {"diffusivity": {"expression": "1e-9[m^2/s]*concentration/1[mol/m^3]"}}
    entering = {"type": "concentration", "boundaries": "left", "concentration": "1 mol/m^3"}
    physics = {
        "c": {
            "type": "species_transport",
            "initial": {"concentration": "0 mol/m^3"},
            "boundary_conditions": [entering],
        }
    }
    step = {"type": "transient", "span": {"end": "100 s", "step": "5 s"}}
    model = _model(physics, {"a": own}, step=step)
    model["geometry"] = {
        "space": "1d",
        "regions": ["a"],
        "boundaries": ["left"],
        "source": {"primitive": "interval", "size": ["1 mm"], "sides": {"left": "xmin"}},
    }
    model["mesh"] = {"max_size": "0.025 mm"}
    assert any(w.lowest < -5e-10 for w in _warnings(folder, model))


# ------------------------------------------------------------------- what must not be told


@pytest.mark.parametrize("scheme", ["backward_euler", "crank_nicolson"])
def test_the_ripple_of_a_steep_front_is_not_told(folder: Path, scheme: str) -> None:
    """The concentration is below zero at nodes ahead of its front, and so is a D(c) = D_0 c/c_0.

    The front is right; the other solutions have a whole cell below zero, or a node far below.
    """
    own = {"diffusivity": {"expression": "1e-3[m^2/s]*concentration/1[mol/m^3]"}}
    entering = {"type": "concentration", "boundaries": "left", "concentration": "1 mol/m^3"}
    physics = {
        "c": {
            "type": "species_transport",
            "initial": {"concentration": "0 mol/m^3"},
            "boundary_conditions": [entering],
        }
    }
    step = {"type": "transient", "span": {"end": "400 s", "step": "20 s"}, "scheme": scheme}
    model = _model(physics, {"a": own, "b": own}, step=step)
    assert not _warnings(folder, model)
    from mpi4py import MPI

    if MPI.COMM_WORLD.rank == 0:
        manifest = json.loads((folder / "out" / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["fields"][0]["min"] < -1e-3  # there is a ripple at the end too


def test_zero_at_a_point_and_round_off_are_not_negative(folder: Path) -> None:
    zero = {"expression": "1[W/(m*K)]*(x/1[m] - 1e-9)"}
    physics = _heat(_fixed("left", "300 K"), _fixed("right", "310 K"))
    given = {"a": _gives(zero), "b": _gives({"expression": "1[W/(m*K)]*x/1[m]"})}
    assert not _warnings(folder, _model(physics, given))


# ------------------------------------------------ conditions, sources and greatest values


def _film(coefficient: str, outside: str = "300 K") -> dict[str, Any]:
    return {
        "type": "convection",
        "boundaries": "left",
        "heat_transfer_coefficient": {"expression": coefficient},
        "external_temperature": outside,
    }


def test_a_film_coefficient_below_zero_is_told_at_its_boundary(folder: Path) -> None:
    """The field there is 300 K at most; the same law is positive at the other end, 400 K.

    Steady, k = 1 W/(m K): h (T - 300 K) = (400 K - T) k / (2 m) at the left face.
    """
    law = "0.1[W/(m^2*K)]*(temperature - 380[K])/10[K]"
    physics = _heat(_film(law), _fixed("right", "400 K"), initial={"temperature": "300 K"})
    given = {r: _gives("1 W/(m*K)") for r in "ab"}
    found = _warnings(folder, _model(physics, given))
    places = [(w.condition, w.property, w.regions, w.owner()) for w in found]
    told = "boundary condition convection"
    assert places == [("convection", "heat_transfer_coefficient", ("left",), told)]
    temperature = 380 + 100 * found[0].lowest
    flow = found[0].lowest * (temperature - 300)
    assert flow == pytest.approx((400 - temperature) / 2, rel=1e-6)
    assert dict(found[0].point)["x"] == pytest.approx(0, abs=1e-12)


def test_only_the_faces_of_a_condition_count(folder: Path) -> None:
    """h is negative in the rest of the body, one node away from the boundary."""
    law = "1[W/(m^2*K)]*(0.1 - x/1[m])"
    physics = _heat(_film(law), _fixed("right", "400 K"))
    given = {r: _gives("1 W/(m*K)") for r in "ab"}
    assert not _warnings(folder, _model(physics, given))


@pytest.mark.parametrize(("top", "told"), [(1.5, True), (1.0, False)])
def test_an_emissivity_above_one_is_told(folder: Path, top: float, told: bool) -> None:
    faces = {
        "type": "radiation",
        "boundaries": "left",
        "emissivity": {"expression": f"{top}*(1 - y/1[m])"},
        "ambient_temperature": "300 K",
    }
    given = {r: _gives("1 W/(m*K)") for r in "ab"}
    found = _warnings(folder, _model(_heat(faces, _fixed("right", "400 K")), given))
    assert bool(found) is told
    if told:
        assert (found[0].above, found[0].bound, found[0].regions) == (True, 1, ("left",))
        assert found[0].lowest == pytest.approx(top)
        assert dict(found[0].point)["y"] == pytest.approx(0, abs=1e-12)


def test_a_poissons_ratio_above_one_half_is_told(folder: Path) -> None:
    physics = {
        "solid": {
            "type": "solid_mechanics",
            "boundary_conditions": [{"type": "fixed", "boundaries": "left"}],
        }
    }

    def given(end: float) -> dict[str, Any]:
        ratio = {"expression": f"0.3 + {end - 0.3}*x/2[m]"}
        return {r: {"youngs_modulus": "1 GPa", "poissons_ratio": ratio} for r in "ab"}

    assert not _warnings(folder, _model(physics, given(0.4999)))
    [found] = _warnings(folder, _model(physics, given(0.6)))
    assert (found.property, found.above, found.regions) == ("poissons_ratio", True, ("b",))
    assert (found.bound, found.lowest) == (0.5, pytest.approx(0.6))


def test_a_rate_constant_below_zero_is_told(folder: Path) -> None:
    reaction = {"type": "reaction", "rate_constant": {"expression": "1e-3[1/s]*(1.5 - x/1[m])"}}
    fixed = {"type": "concentration", "boundaries": "left", "concentration": "1 mol/m^3"}
    physics = {
        "c": {
            "type": "species_transport",
            "boundary_conditions": [fixed],
            "sources": [reaction],
        }
    }
    given = {r: {"diffusivity": "1e-2 m^2/s"} for r in "ab"}
    [found] = _warnings(folder, _model(physics, given))
    assert (found.source, found.property, found.regions) == ("reaction", "rate_constant", ("b",))
    assert found.lowest == pytest.approx(-0.5e-3)


def test_what_may_be_negative_is_not_told(folder: Path) -> None:
    """A Poisson's ratio, whose least value is -1, and a thermal expansion, which has none."""
    physics = _heat(_fixed("left", "300 K"), _fixed("right", "310 K"))
    physics["solid"] = {
        "type": "solid_mechanics",
        "discretization": {"degree": 2},
        "boundary_conditions": [{"type": "fixed", "boundaries": "left"}],
    }
    auxetic = _gives(
        "1 W/(m*K)",
        youngs_modulus="1 GPa",
        poissons_ratio={"expression": "-0.3*x/1[m]"},
        thermal_expansion_coefficient={"expression": "-1e-6[1/K]*(1 + x/1[m])"},
    )
    model = _model(physics, {"a": auxetic, "b": auxetic})
    model["couplings"] = {
        "expands": {
            "type": "thermal_expansion",
            "physics": {"heat": "heat", "solid": "solid"},
            "reference_temperature": "300 K",
        }
    }
    assert not _warnings(folder, model)


def test_a_coefficient_of_an_equation_of_the_user_has_no_sign(folder: Path) -> None:
    equation = {
        "u": {
            "type": "pde",
            "equation": {
                "form": "coefficient",
                "field": "u",
                "unit": "K",
                "source_unit": "W/m^3",
                "coefficients": {"diffusion": {"expression": "-1[W/(m*K)]*(1 + x/1[m])"}},
            },
            "boundary_conditions": [
                {"type": "dirichlet", "boundaries": "left", "u": "0 K"},
                {"type": "dirichlet", "boundaries": "right", "u": "1 K"},
            ],
        }
    }
    model = _model(equation, {})
    del model["materials"]
    assert not _warnings(folder, model)

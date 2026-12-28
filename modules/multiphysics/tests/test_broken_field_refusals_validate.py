"""Fields that jump on an interface (ADR 0020), where only the run refused them.

Modes, a co-simulated step, a monolithic group and the fields of physics solved before: the
validation says it at the step or the interface, in the words of the solver, which asks the
same rule. Each refusal is next to its nearest neighbour, which stays valid. None of these
tests needs the solver package; the geometry is complete, so that the models can be run.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.study import CouplingStrategy, Eigenvalue
from omphys.infrastructure.fenicsx.backend import FenicsxSolverBackend
from omphys.infrastructure.fenicsx.coupled import _check_broken
from omphys.interfaces.api import validate

MODEL = """\
schema_version: 1
name: jumps
geometry:
  space: 2d
  regions: [lower, upper]
  boundaries: [low, high]
  interfaces:
    joint: {between: [lower, upper]}
  source:
    shapes:
      a: {primitive: rectangle, size: [1 m, 1 m]}
      b: {primitive: rectangle, size: [1 m, 1 m], origin: [0 m, 1 m]}
    regions: {lower: a, upper: b}
    boundaries: {low: a.ymin, high: b.ymax}
mesh: {max_size: 0.5 m}
materials:
  m:
    regions: [lower, upper]
    properties:
      density: 1000 kg/m^3
      dynamic_viscosity: 1 Pa*s
      thermal_conductivity: 1 W/(m*K)
      heat_capacity: 1000 J/(kg*K)
      electrical_conductivity: 1 S/m
      relative_permittivity: 2
      diffusivity: 1 m^2/s
      youngs_modulus: 1 MPa
      poissons_ratio: 0.3
physics:
"""
CONTACT = {
    "heat": "thermal_contact, boundaries: joint, contact_resistance: 1 m^2*K/W",
    "electric": "electrical_contact, boundaries: joint, contact_resistance: 1 ohm*m^2",
    "layer": (
        "thin_resistive_layer, boundaries: joint, thickness: 1 mm, electrical_conductivity: 1 S/m"
    ),
    "static": (
        "thin_dielectric_layer, boundaries: joint, thickness: 1 mm, relative_permittivity: 2"
    ),
    "salt": "partition, boundaries: joint, partition_coefficient: 2",
    "solid": (
        "elastic_interface, boundaries: joint, normal_stiffness: 1 GPa/m, "
        "tangential_stiffness: 1 GPa/m"
    ),
}
TYPES = {
    "heat": ("heat_transfer", "temperature, boundaries: low, temperature: 300 K"),
    "electric": ("electric_currents", "electric_potential, boundaries: low, POTENTIAL"),
    "static": ("electrostatics", "electric_potential, boundaries: low, POTENTIAL"),
    "salt": ("species_transport", "concentration, boundaries: low, concentration: 1 mol/m^3"),
    "solid": ("solid_mechanics", "fixed, boundaries: low"),
}
INITIAL = {
    "heat": "    initial: {temperature: 300 K}\n",
    "salt": "    initial: {concentration: 0 mol/m^3}\n",
}
FLOW = """\
  flow:
    type: laminar_flow
    boundary_conditions:
      - {type: wall, boundaries: low}
      - {type: wall, boundaries: high, wall_velocity_x: 1 um/s}
"""
SALT_IN_HEAT = "{type: heat_source, power_density: {expression: '1[W/mol]*concentration'}}"
HEAT_IN_SALT = (
    "{type: species_source, production_rate: {expression: '1[mol/(m^3*s*K)]*temperature'}}"
)
CARRIED = (
    "{type: advection, velocity_x: {expression: velocity_x}, velocity_y: {expression: velocity_y}}"
)
STATIONARY = "{type: stationary}"
MODES = "{type: eigenvalue, modes: 1, around: 0 1/s}"
SPAN = "{type: transient, span: {end: 2 s, step: 1 s}}"
JUMPS = "a physics with a condition that breaks its field on an interface"
WITHOUT = (
    "leave the condition out (the field is then continuous), or mesh the layer it stands for "
    "(ADR 0020)"
)


def physics(label: str, contact: str = "", source: str = "") -> str:
    """Return a physics, with a condition that breaks its field and a source if given."""
    kind, held = TYPES[label]
    text = f"  {label}:\n    type: {kind}\n{INITIAL.get(label, '')}    boundary_conditions:\n"
    text += f"      - {{type: {held.replace('POTENTIAL', 'electric_potential: 1 V')}}}\n"
    if contact:
        text += f"      - {{type: {CONTACT[contact]}}}\n"
    return text + (f"    sources:\n      - {source}\n" if source else "")


def study(*steps: str, strategy: str = "") -> str:
    """Return the studies of a model."""
    chosen = f"    coupling_strategy: {strategy}\n" if strategy else ""
    return f"studies:\n  main:\n{chosen}    steps:\n" + "".join(f"      - {s}\n" for s in steps)


def only(step: str, *labels: str) -> str:
    """Return a step that solves some physics."""
    return f"{step[:-1]}, physics: [{', '.join(labels)}]}}"


def shared(label: str) -> str:
    """Return a co-simulation through the upper side."""
    return (
        "co_simulation:\n  type: precice\n  study: main\n  participant: Body\n"
        "  configuration: precice-config.xml\n  interfaces:\n"
        f"    skin:\n      physics: {label}\n      boundaries: [high]\n      mesh: Body-Mesh\n"
        "      read: {Outside: {name: outside, unit: Pa}}\n"
    )


def check(folder: Path, *parts: str) -> Any:
    """Validate a model made of the parts."""
    path = folder / "model.yaml"
    path.write_text(MODEL + "".join(parts), encoding="utf-8")
    return validate(path)


# -------------------------------------------------------------------------------- modes


@pytest.mark.parametrize("label", ["heat", "salt"])
def test_modes_of_a_field_that_jumps(label: str, tmp_path: Path) -> None:
    [problem] = check(tmp_path, physics(label, label), study(MODES)).problems
    refusal = (
        f"physics {label}: {JUMPS} ({CONTACT[label].partition(',')[0]}) is not solved in an "
        f"eigenvalue step yet; {WITHOUT}"
    )
    assert problem.message == f"study main, step 1: {refusal}"
    assert problem.location == ("studies", "main", "steps", 0, "physics")
    apart = check(
        tmp_path,
        physics(label, label),
        physics("heat" if label == "salt" else "salt"),
        study(only(STATIONARY, label), only(MODES, "heat" if label == "salt" else "salt")),
    )
    assert apart.ok, apart.problems  # the modes of the other physics
    with pytest.raises(SimulationError) as raised:  # before it needs the mesh or the engine
        FenicsxSolverBackend()._solve_modes(
            apart.model, None, [label], Eigenvalue(modes=1), tmp_path, ("main", 1), "", 0.0, {}
        )
    assert str(raised.value) == refusal


def test_modes_without_the_contact(tmp_path: Path) -> None:
    report = check(tmp_path, physics("heat"), study(MODES))
    assert report.ok, report.problems
    assert report.model.physics_setup("heat").broken_refusal("in an eigenvalue step") is None


@pytest.mark.parametrize("step", ["{type: eigenfrequency, modes: 1}", "{type: buckling}"])
def test_an_elastic_interface_is_refused_once(step: str, tmp_path: Path) -> None:
    """A vector field has its own rule (``broken_vector_refusals``): no second message."""
    steps = (STATIONARY, step)
    [problem] = check(tmp_path, physics("solid", "solid"), study(*steps)).problems
    assert "is solved in stationary and transient steps only" in problem.message
    assert check(tmp_path, physics("solid"), study(*steps)).ok


# ------------------------------------------------------------------------- co-simulation


@pytest.mark.parametrize(
    ("label", "contact"),
    [
        ("heat", "heat"),
        ("salt", "salt"),
        ("electric", "electric"),
        ("electric", "layer"),
        ("static", "static"),
    ],
)
def test_a_co_simulated_field_that_jumps(label: str, contact: str, tmp_path: Path) -> None:
    tail = (shared(label), study(SPAN))
    [problem] = check(tmp_path, physics(label, contact), *tail).problems
    refusal = (
        f"physics {label}: {JUMPS} ({CONTACT[contact].partition(',')[0]}) is not solved in a "
        f"co-simulation yet; {WITHOUT}"
    )
    assert problem.message == f"co-simulation interface skin: {refusal}"
    assert problem.location == ("co_simulation", "interfaces", "skin", "physics")
    whole = check(tmp_path, physics(label), *tail)
    assert whole.ok, whole.problems
    alone = check(tmp_path, physics(label, contact), study(SPAN))
    assert alone.ok, alone.problems
    assert alone.model.physics_setup(label).broken_refusal("in a co-simulation") == refusal


def test_a_contact_of_another_physics_in_the_co_simulated_step(tmp_path: Path) -> None:
    both = physics("heat") + physics("salt", "salt")
    report = check(tmp_path, both, shared("heat"), study(SPAN))
    assert report.ok, report.problems


@pytest.mark.integration
@pytest.mark.parametrize("exchanging", [True, False], ids=["co_simulated", "reads"])
def test_the_solver_says_the_same(exchanging: bool, tmp_path: Path) -> None:
    """Called without the validation's step: it stops before it needs the mesh."""
    pytest.importorskip("dolfinx")
    both = physics("heat", "heat", SALT_IN_HEAT) + physics("salt")
    model = check(tmp_path, both, study(STATIONARY)).model
    heat = model.physics_setup("heat")
    [step] = model.studies[0].steps
    with pytest.raises(SimulationError) as raised:
        FenicsxSolverBackend()._solve_one(
            model, None, heat, step, tmp_path, "", {}, participant=object() if exchanging else None
        )
    asked = heat.broken_refusal("in a co-simulation")
    assert str(raised.value) == (asked if exchanging else model.broken_reads_refusal("heat"))


# ------------------------------------------------------------------- fields solved before


@pytest.mark.parametrize(
    ("reader", "source", "other", "field"),
    [
        ("heat", SALT_IN_HEAT, "salt", "concentration through source heat_source: power_density"),
        (
            "salt",
            HEAT_IN_SALT,
            "heat",
            "temperature through source species_source: production_rate",
        ),
    ],
)
def test_a_field_that_jumps_reads_an_earlier_step(
    reader: str, source: str, other: str, field: str, tmp_path: Path
) -> None:
    both = physics(reader, reader, source) + physics(other)
    [problem] = check(
        tmp_path, both, study(only(STATIONARY, other), only(STATIONARY, reader))
    ).problems
    refusal = (
        f"physics {reader}: {JUMPS} ({CONTACT[reader].partition(',')[0]}) cannot read the fields "
        f"of other physics solved before it yet ({field}); solve them in the same step "
        "(ADR 0018, ADR 0020)"
    )
    assert problem.message == f"study main, step 2: {refusal}"
    assert problem.location == ("studies", "main", "steps", 1, "physics")
    together = check(tmp_path, both, study(STATIONARY))
    assert together.ok, together.problems
    assert together.model.broken_reads_refusal(reader) == refusal  # what the solver raises
    assert together.model.broken_reads_refusal(other) is None


def test_the_field_that_jumps_is_read_in_a_later_step(tmp_path: Path) -> None:
    both = physics("heat", "heat") + physics("salt", source=HEAT_IN_SALT)
    report = check(tmp_path, both, study(only(STATIONARY, "heat"), only(STATIONARY, "salt")))
    assert report.ok, report.problems


def test_a_field_that_jumps_carried_by_a_flow(tmp_path: Path) -> None:
    """The flow is solved first in the same step, and the heat then alone (ADR 0063)."""
    pytest.importorskip("omphys_flow")
    [problem] = check(tmp_path, FLOW, physics("heat", "heat", CARRIED), study(STATIONARY)).problems
    assert problem.message == (
        f"study main, step 1: physics heat: {JUMPS} (thermal_contact) cannot read the fields of "
        "other physics solved before it yet (velocity_x through source advection: velocity_x, "
        "velocity_y through source advection: velocity_y); leave the condition out, or mesh the "
        "layer it stands for (ADR 0018, ADR 0020)"
    )
    whole = check(tmp_path, FLOW, physics("heat", "", CARRIED), study(STATIONARY))
    assert whole.ok, whole.problems


# ---------------------------------------------------------------------- monolithic groups


def test_a_field_that_jumps_in_a_monolithic_group(tmp_path: Path) -> None:
    group = physics("heat", "heat", SALT_IN_HEAT) + physics("salt", source=HEAT_IN_SALT)
    [problem] = check(tmp_path, group, study(STATIONARY, strategy="monolithic")).problems
    refusal = (
        f"physics heat: {JUMPS} (thermal_contact) is not solved in a monolithic group yet; use "
        "coupling_strategy: segregated (ADR 0018, ADR 0020)"
    )
    assert problem.message == f"study main, step 1: {refusal}"
    assert problem.location == ("studies", "main", "steps", 0, "physics")
    segregated = check(tmp_path, group, study(STATIONARY, strategy="segregated"))
    assert segregated.ok, segregated.problems
    refused = segregated.model.broken_group_refusal
    groups = (("salt", "heat"),)
    with pytest.raises(SimulationError) as raised:
        _check_broken(segregated.model, "heat", groups, "monolithic")
    assert str(raised.value) == refusal
    assert refused("heat", groups, CouplingStrategy.SEGREGATED) is None
    assert refused("heat", (("salt",), ("heat",)), CouplingStrategy.MONOLITHIC) is None
    assert refused("salt", groups, CouplingStrategy.MONOLITHIC) is None


def test_the_monolithic_strategy_without_a_group(tmp_path: Path) -> None:
    """One physics reads the other and not the reverse: no block to solve together."""
    one_way = physics("heat", "heat", SALT_IN_HEAT) + physics("salt")
    report = check(tmp_path, one_way, study(STATIONARY, strategy="monolithic"))
    assert report.ok, report.problems

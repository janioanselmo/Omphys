"""Refusals that need the whole model, which only the run made (ADR 0020, ADR 0026).

Couplings, state variables, radiation between surfaces and thermal damage on a field that jumps
on an interface, and the rules a physics declares under ``model_rules``. Each refusal is next to
its nearest neighbour, which stays valid. None of these tests needs the solver package.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from importlib.metadata import entry_points
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.application.ports.simulation import SimulationError
from omphys.domain.model import ModelValidationError, SimulationModel
from omphys.domain.physics import Finding, PhysicsSetup, Severity
from omphys.domain.study import Step
from omphys.infrastructure.fenicsx.coupled import _check_broken
from omphys.infrastructure.fenicsx.coupling import load_coupling
from omphys.interfaces.api import validate
from omphys_bio.infrastructure.fenicsx.damage import arrhenius_damage
from omphys_heat.infrastructure.fenicsx.enclosure import radiation_enclosures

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
      thermal_conductivity: 1 W/(m*K)
      diffusivity: 1 m^2/s
      heat_capacity: 1000 J/(kg*K)
      electrical_conductivity: 1 S/m
      youngs_modulus: 1 MPa
      poissons_ratio: 0.3
      thermal_expansion_coefficient: 1e-5 1/K
      blood_perfusion_rate: 0 1/s
      damage_frequency_factor: 1e40 1/s
      damage_activation_energy: 2.5e5 J/mol
physics:
"""
CONTACT = "{type: thermal_contact, boundaries: joint, contact_resistance: 1 m^2*K/W}"
RADIATION = (
    "{type: surface_to_surface, boundaries: high, emissivity: 0.5, ambient_temperature: 300 K}"
)
AMBIENT = RADIATION.replace("surface_to_surface", "radiation")
SOLID = """\
  solid:
    type: solid_mechanics
    boundary_conditions:
      - {type: fixed, boundaries: low}
"""
ELECTRIC = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: low, electric_potential: 1 V}
"""
EXPANSION = """\
couplings:
  stress:
    type: thermal_expansion
    physics: {heat: heat, solid: solid}
    reference_temperature: 293 K
"""
JOULE = """\
couplings:
  power:
    type: joule_heating
    physics: {electric: electric, heat: heat}
"""
DAMAGE = """\
    options: {thermal_damage: arrhenius}
    parameters:
      blood_density: 1000 kg/m^3
      blood_heat_capacity: 4000 J/(kg*K)
      arterial_temperature: 310 K
"""
STATIONARY = "{type: stationary}"
SPAN = "{type: transient, span: {end: 2 s, step: 1 s}}"
JUMPS = "physics heat: a physics with a condition that breaks its field on an interface"


def heat(*conditions: str, kind: str = "heat_transfer", block: str = "") -> str:
    """Return the heat physics, with conditions besides a fixed temperature."""
    held = "{type: temperature, boundaries: low, temperature: 300 K}"
    listed = "".join(f"      - {c}\n" for c in (held, *conditions))
    return (
        f"  heat:\n    type: {kind}\n    initial: {{temperature: 300 K}}\n{block}"
        f"    boundary_conditions:\n{listed}"
    )


def dose(carrier: str) -> str:
    """Return a state variable that some physics carries."""
    return (
        f"state_variables:\n  dose:\n    physics: {carrier}\n    unit: '1'\n"
        "    rate: '1[1/s]*temperature/300[K]'\n    initial: 0\n"
    )


def study(*steps: str) -> str:
    """Return the studies of a model."""
    return "studies:\n  main:\n    steps:\n" + "".join(f"      - {s}\n" for s in steps)


def only(step: str, label: str) -> str:
    """Return a step that solves one physics."""
    return f"{step[:-1]}, physics: {label}}}"


def check(folder: Path, *parts: str) -> Any:
    """Validate a model made of the parts."""
    path = folder / "model.yaml"
    path.write_text(MODEL + "".join(parts), encoding="utf-8")
    return validate(path)


# ----------------------------------------------------------------------------- couplings


def test_every_coupling_declares_what_its_terms_take() -> None:
    """The declaration the validation reads and the attribute the solver reads are the same."""
    found = {ep.name: ep.load() for ep in entry_points(group="omphys.couplings")}
    assert {"joule_heating", "thermal_expansion", "reactions"} <= set(found)
    for name, interface in found.items():
        terms = getattr(load_coupling(name), "supports_contact", False)
        assert interface.supports_contact is terms, name


def _declaring(model: SimulationModel, supports: bool | None) -> SimulationModel:
    """Return the model with its coupling declaring something else."""
    [coupling] = model.couplings
    declared = replace(coupling.interface, supports_contact=supports)
    return replace(model, couplings=(replace(coupling, interface=declared),))


def test_a_coupling_that_does_not_take_a_field_that_jumps(tmp_path: Path) -> None:
    report = check(tmp_path, heat(CONTACT), ELECTRIC, JOULE, study(STATIONARY))
    assert report.ok, report.problems  # declared: it takes it
    refusal = (
        f"{JUMPS} cannot be bound to a joule_heating coupling (power) yet (ADR 0018, ADR 0020)"
    )
    with pytest.raises(ModelValidationError) as raised:
        _declaring(report.model, False)
    assert raised.value.problems == (f"study main, step 1: {refusal}",)
    assert raised.value.paths == (("studies", "main", "steps", 0, "physics"),)
    undeclared = _declaring(report.model, None)  # left to the run, which knows the terms
    assert undeclared.broken_coupling_refusals("heat") == ()
    assert undeclared.broken_coupling_refusals("heat", lambda _: False) == (refusal,)
    assert undeclared.broken_coupling_refusals("electric", lambda _: False) == ()
    _check_broken(undeclared, "heat", (("electric",), ("heat",)), "segregated")


def test_a_coupling_that_reads_the_field_of_an_earlier_step(tmp_path: Path) -> None:
    """Heat solved alone is not in the coupled group, whatever the coupling takes."""
    steps = (only(STATIONARY, "heat"), only(STATIONARY, "solid"))
    report = check(tmp_path, heat(CONTACT), SOLID, EXPANSION, study(*steps))
    assert report.ok, report.problems
    assert _declaring(report.model, False).couplings


# ----------------------------------------------------------------------- state variables


@pytest.mark.parametrize("step", [STATIONARY, SPAN])
@pytest.mark.parametrize("group", ["", ELECTRIC])
def test_state_variables_of_a_field_that_jumps(step: str, group: str, tmp_path: Path) -> None:
    tail = (JOULE if group else "", study(step))
    [problem] = check(tmp_path, heat(CONTACT), group, dose("heat"), *tail).problems
    refusal = (
        f"{JUMPS} (thermal_contact) is not solved with state variables (dose) yet; leave the "
        "condition out (the field is then continuous), or mesh the layer it stands for (ADR 0020)"
    )
    assert problem.message == refusal
    assert problem.location == ("state_variables", "dose")
    assert problem.line is not None
    whole = check(tmp_path, heat(), group, dose("heat"), *tail)
    assert whole.ok, whole.problems


def test_state_variables_of_another_physics(tmp_path: Path) -> None:
    """Carried by the other physics of the group, or by one that no step solves."""
    both = heat(CONTACT) + ELECTRIC
    report = check(tmp_path, both, JOULE, dose("electric"), study(SPAN))
    assert report.ok, report.problems
    report = check(tmp_path, both, dose("heat"), study(only(STATIONARY, "electric")))
    assert report.ok, report.problems
    with pytest.raises(SimulationError, match=r"not solved with state variables \(dose\) yet"):
        _check_broken(report.model, "heat", (("heat",),), "segregated")


# -------------------------------------------------------------- radiation between surfaces


@pytest.mark.parametrize("kind", ["heat_transfer", "bioheat"])
def test_radiation_between_surfaces_of_a_field_that_jumps(kind: str, tmp_path: Path) -> None:
    block = DAMAGE.partition("\n")[2] if kind == "bioheat" else ""
    steps = study(STATIONARY, SPAN)
    [problem] = check(
        tmp_path, heat(CONTACT, RADIATION, kind=kind, block=block), steps
    ).problems  # one message for the two steps
    assert problem.message == (
        "physics heat: study main, step 1: surface_to_surface is not solved with a condition "
        "that breaks the temperature on an interface (thermal_contact) yet; leave that condition "
        "out, or mesh the layer it stands for (ADR 0020, ADR 0022)"
    )
    assert problem.location == ("physics", "heat", "boundary_conditions", 2, "type")
    for allowed in ((RADIATION,), (CONTACT, AMBIENT)):
        report = check(tmp_path, heat(*allowed, kind=kind, block=block), steps)
        assert report.ok, report.problems


SALT = """\
  salt:
    type: species_transport
    initial: {concentration: 0 mol/m^3}
    boundary_conditions:
      - {type: concentration, boundaries: low, concentration: 1 mol/m^3}
"""
READS_SALT = (
    "    sources:\n      - {type: heat_source, power_density: {expression: READ}}\n".replace(
        "READ", "'1[W/mol]*concentration'"
    )
)


@pytest.mark.parametrize(
    ("parts", "steps", "why"),
    [
        ((ELECTRIC, JOULE), (SPAN,), "the step solves it together with electric"),
        (
            (ELECTRIC, JOULE),
            (only(STATIONARY, "electric"), only(STATIONARY, "heat")),
            "a coupling writes into it, or it reads a field solved on other regions",
        ),
        ((READS_SALT, SALT), (STATIONARY,), "the step solves it together with salt"),
    ],
    ids=["together", "coupling", "reads"],
)
def test_radiation_between_surfaces_in_a_coupled_group(
    parts: tuple[str, ...], steps: tuple[str, ...], why: str, tmp_path: Path
) -> None:
    [problem] = check(tmp_path, heat(RADIATION), *parts, study(*steps)).problems
    assert problem.message == (
        f"physics heat: study main, step {len(steps)}: surface_to_surface is not solved in a "
        f"coupled group yet, and {why}; solve it in a step of its own, without a coupling: it "
        "may read the fields of earlier steps solved on the same regions (ADR 0018, ADR 0022)"
    )
    assert problem.location == ("physics", "heat", "boundary_conditions", 1, "type")
    ambient = check(tmp_path, heat(AMBIENT), *parts, study(*steps))
    assert ambient.ok, ambient.problems


def test_radiation_between_surfaces_that_reads_an_earlier_step(tmp_path: Path) -> None:
    apart = study(only(STATIONARY, "salt"), only(STATIONARY, "heat"))
    report = check(tmp_path, heat(RADIATION), READS_SALT, SALT, apart)
    assert report.ok, report.problems
    report = check(tmp_path, heat(RADIATION), SALT, study(STATIONARY))  # neither reads the other
    assert report.ok, report.problems


# ------------------------------------------------------------------------ thermal damage


def test_thermal_damage_of_a_field_that_jumps(tmp_path: Path) -> None:
    tissue = heat(CONTACT, kind="bioheat", block=DAMAGE)
    [problem] = check(tmp_path, tissue, study(STATIONARY, SPAN)).problems
    assert problem.message.startswith("physics heat: study main, step 2: thermal_damage is not")
    assert problem.location == ("physics", "heat", "options", "thermal_damage")
    assert check(tmp_path, tissue, study(STATIONARY)).ok  # it accumulates none
    assert check(tmp_path, heat(kind="bioheat", block=DAMAGE), study(SPAN)).ok


@pytest.mark.parametrize("asked", [radiation_enclosures, arrhenius_damage])
def test_the_solver_says_the_same(asked: Any, tmp_path: Path) -> None:
    """The formulations raise the findings of the rules, before they need the engine."""
    tissue = heat(CONTACT, RADIATION, kind="bioheat", block=DAMAGE)
    apart = check(tmp_path, tissue, ELECTRIC, study(only(STATIONARY, "electric")))
    assert apart.ok, apart.problems  # no step solves the tissue
    setup = apart.model.physics_setup("heat")
    [step] = check(tmp_path, heat(), study(SPAN)).model.studies[0].steps
    found = [f for r in setup.interface.model_rules for f in r(apart.model, setup, step)]
    with pytest.raises(SimulationError) as raised:
        asked(SimpleNamespace(model=apart.model, step=step, store={}), setup, None)
    assert (str(raised.value), raised.value.location) in [(f.message, f.path) for f in found]


# ------------------------------------------------------------------------- the extension


def _with_rule(model: SimulationModel, rule: Any, **changes: Any) -> SimulationModel:
    [setup] = model.physics
    interface = replace(setup.interface, model_rules=[rule])
    return replace(model, physics=(replace(setup, interface=interface),), **changes)


def test_a_rule_of_the_model_reports_each_finding_once(tmp_path: Path) -> None:
    model = check(tmp_path, heat(), study(STATIONARY, STATIONARY)).model
    severity = Severity.WARNING

    def rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
        assert setup in model.physics
        assert any(step in s.steps for s in model.studies)
        yield Finding("odd", ("materials", "m"), severity)

    [finding] = [f for f in _with_rule(model, rule).findings() if "odd" in f.message]
    assert finding.message == "physics heat: study main, step 1: odd"
    assert finding.path == ("materials", "m")  # from the root of the file
    severity = Severity.ERROR
    with pytest.raises(ModelValidationError) as raised:
        _with_rule(model, rule)
    assert raised.value.problems == (finding.message,)
    assert raised.value.paths == (finding.path,)


def test_a_rule_of_the_model_waits_for_a_model_without_errors(tmp_path: Path) -> None:
    model = check(tmp_path, heat(), study(STATIONARY)).model

    def rule(model: SimulationModel, setup: PhysicsSetup, step: Step) -> Iterator[Finding]:
        raise AssertionError  # its references may lead nowhere

    with pytest.raises(ModelValidationError) as raised:
        _with_rule(model, rule, materials=())
    assert raised.value.problems

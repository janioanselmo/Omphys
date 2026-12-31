"""A density that no step reads may be one that could not be read (``PhysicsInterface.may_read``).

The library has it tabulated in the temperature for some materials, and a stationary solid
without weight has no use for it. Every step or source that does read it refuses the table.
"""

from dataclasses import replace

import pytest

from omphys.domain.coupling import CouplingInterface, CouplingRole, CouplingSetup
from omphys.domain.physics import FieldVariable, ParameterSpec
from omphys.domain.shared import Identifier, InvariantViolationError
from omphys.interfaces.api import ValidationReport, validate_text

MODEL = """\
schema_version: 1
name: loaded
geometry:
  space: {space}
  regions: [body]
  boundaries: [held, free]
  source: {{primitive: {primitive}, size: {size}, sides: {{held: xmin, free: xmax}}}}
materials:
  m:
    regions: body
    library: ceramics/alumina_995
    properties: {{youngs_modulus: 370 GPa, poissons_ratio: 0.22}}
physics:
  solid:
    type: {physics}
    boundary_conditions:
      - {{type: fixed, boundaries: held}}
      - {{type: pressure, boundaries: free, pressure: 1 MPa}}
{more}
studies:
  main: {{steps: [{steps}]}}
"""
STATIC = "{type: stationary}"
MARCH = "{type: transient, span: {end: 1 s, step: 0.5 s}}"
MODES = "{type: eigenfrequency, modes: 2}"
WEIGHT = "    sources: [{type: gravity, acceleration_y: -9.81 m/s^2}]"
BODY_FORCE = "    sources: [{type: body_force, force_density_y: 1 N/m^3}]"
HEAT = (
    "  heat:\n    type: heat_transfer\n"
    "    boundary_conditions: [{type: temperature, boundaries: held, temperature: 300 K}]"
)
NOT_SOLVED = "density is tabulated in temperature, which the physics solid does not solve"
VARIES = "density is tabulated in temperature; the physics solid needs it constant"


def _validate(steps: str, more: str = "", *, plate: bool = False) -> ValidationReport:
    text = MODEL.format(
        space="2d" if plate else "3d",
        primitive="rectangle" if plate else "box",
        size="[1 m, 0.1 m]" if plate else "[1 m, 0.1 m, 0.1 m]",
        physics="solid_mechanics_plane_stress" if plate else "solid_mechanics",
        steps=steps,
        more=more,
    )
    return validate_text(text)


@pytest.mark.parametrize("plate", [False, True])
@pytest.mark.parametrize("more", ["", BODY_FORCE])
def test_a_stationary_solid_without_weight_takes_any_density(more: str, plate: bool) -> None:
    report = _validate(f"{STATIC}, {STATIC}", more, plate=plate)
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize("plate", [False, True])
@pytest.mark.parametrize(
    ("steps", "more"),
    [
        (STATIC, WEIGHT),
        (MODES, ""),
        (f"{STATIC}, {MODES}", ""),
        (f"{STATIC}, {{type: eigenfrequency, modes: 2, prestress: previous}}", ""),
        (MARCH, "    dynamics: dynamic"),
        (f"{STATIC}, {MARCH}", "    dynamics: dynamic"),
        (MARCH, ""),  # no inertia, but only a stationary step is certain not to read it
    ],
)
def test_a_density_that_may_be_read_is_still_refused(steps: str, more: str, plate: bool) -> None:
    report = _validate(steps, more, plate=plate)
    assert not report.ok
    assert any(NOT_SOLVED in str(p) for p in report.problems), [str(p) for p in report.problems]


@pytest.mark.parametrize(
    ("steps", "more"),
    [
        (STATIC, f"{WEIGHT}\n{HEAT}"),
        (f"{STATIC}, {{type: eigenfrequency, modes: 2, physics: solid}}", HEAT),
        (MARCH.replace("}}", "}, physics: solid}"), f"    dynamics: dynamic\n{HEAT}"),
    ],
)
def test_with_the_temperature_solved_who_reads_it_refuses_the_table(steps: str, more: str) -> None:
    report = _validate(f"{STATIC}, {steps}", more)
    assert any(VARIES in str(p) for p in report.problems), [str(p) for p in report.problems]


def test_the_properties_that_are_read_are_refused_as_before() -> None:
    text = MODEL.format(
        space="3d",
        primitive="box",
        size="[1 m, 0.1 m, 0.1 m]",
        physics="solid_mechanics",
        steps=STATIC,
        more="",
    )
    report = validate_text(text.replace("youngs_modulus: 370 GPa, ", ""))
    assert [str(p).count("youngs_modulus is tabulated") for p in report.problems] == [1]


def test_a_coupling_that_reads_the_density_needs_its_temperature() -> None:
    model = _validate(STATIC).model
    assert model is not None
    role = CouplingRole(
        Identifier("body"),
        (FieldVariable(Identifier("displacement"), "m"),),
        material_properties=(ParameterSpec(Identifier("density"), "kg/m^3"),),
        residual_unit="N/m^3",
    )
    heavy = CouplingInterface(Identifier("heavy"), (role,), writes=(role.name,))
    coupling = CouplingSetup(Identifier("weight"), heavy, ((role.name, Identifier("solid")),))
    with pytest.raises(InvariantViolationError, match="reads temperature, which no other physics"):
        replace(model, couplings=(coupling,))

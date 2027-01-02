from pathlib import Path

import pytest

from omphys.domain.expressions import Dependence
from omphys.domain.physics import BoundaryConditionKind, Placement
from omphys.domain.shared import InvariantViolationError, Quantity, UnitError
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys_heat import MANIFEST
from omphys_heat.domain import HEAT_TRANSFER


def test_interface_matches_manifest_and_entry_point() -> None:
    assert str(HEAT_TRANSFER.name) in MANIFEST.physics
    assert EntryPointPhysicsCatalog().get("heat_transfer") is HEAT_TRANSFER


def test_variables_conditions_and_properties() -> None:
    assert HEAT_TRANSFER.variable("temperature").si_unit == "K"
    kinds = {str(b.name): b.kind for b in HEAT_TRANSFER.boundary_condition_types}
    assert kinds == {
        "temperature": BoundaryConditionKind.DIRICHLET,
        "heat_flux": BoundaryConditionKind.NEUMANN,
        "total_power": BoundaryConditionKind.NEUMANN,
        "convection": BoundaryConditionKind.ROBIN,
        "radiation": BoundaryConditionKind.ROBIN,
        "surface_to_surface": BoundaryConditionKind.ROBIN,
        "surface_heat_source": BoundaryConditionKind.NEUMANN,
        "thermal_contact": BoundaryConditionKind.CONTACT,
    }
    required = {str(p.name) for p in HEAT_TRANSFER.material_properties if p.required}
    assert required == {"thermal_conductivity"}
    transient = {str(p.name) for p in HEAT_TRANSFER.material_properties if p.needed_by_transient}
    assert transient == {"density", "heat_capacity"}


def test_emissivity_is_bounded() -> None:
    radiation = HEAT_TRANSFER.boundary_condition_type("radiation")
    emissivity = next(p for p in radiation.parameters if str(p.name) == "emissivity")
    emissivity.check(Quantity.dimensionless(0.9))
    assert emissivity.maximum == Quantity.dimensionless(1)


def test_varies_in_follows_adr_0015() -> None:
    space, time, field = Dependence.SPACE, Dependence.TIME, Dependence.FIELD
    declared = {
        (str(kind.name), str(p.name)): p.varies_in
        for kind in (*HEAT_TRANSFER.boundary_condition_types, *HEAT_TRANSFER.source_types)
        for p in kind.parameters
    }
    assert declared == {
        ("temperature", "temperature"): {space, time},
        ("heat_flux", "heat_flux"): {space, time, field},
        ("total_power", "power"): {time},  # a total has no value at a point
        ("heat_source", "power_density"): {space, time, field},
        ("convection", "heat_transfer_coefficient"): {space, time, field},
        ("convection", "external_temperature"): {space, time, field},
        ("radiation", "emissivity"): {space, time, field},
        ("radiation", "ambient_temperature"): {space, time, field},
        # Constant emissivity first (ADR 0022); the enclosure is a name, not a value.
        ("surface_to_surface", "emissivity"): set(),
        ("surface_to_surface", "ambient_temperature"): set(),
        ("surface_to_surface", "enclosure"): set(),
        # On an interface, a value may not depend on the temperature (ADR 0020, rule 6).
        ("surface_heat_source", "heat_flux"): {space, time},
        ("thermal_contact", "contact_resistance"): {space, time},
        # A velocity may read another physics' field, never the temperature (ADR 0040).
        **{("advection", f"velocity_{a}"): {space, time, field} for a in ("x", "y", "z", "r")},
        ("advection", "streamline_stabilization"): set(),
    }
    assert HEAT_TRANSFER.variable("temperature").initial_varies_in == {space}
    assert all(not p.varies_in for p in HEAT_TRANSFER.material_properties)


def test_placements_follow_adr_0020() -> None:
    placements = {str(b.name): b.placement for b in HEAT_TRANSFER.boundary_condition_types}
    assert placements == {
        "temperature": Placement.ANY,
        "heat_flux": Placement.OUTER,
        "total_power": Placement.OUTER,
        "convection": Placement.OUTER,
        "radiation": Placement.OUTER,
        "surface_to_surface": Placement.OUTER,
        "surface_heat_source": Placement.INTERFACE,
        "thermal_contact": Placement.INTERFACE,
    }
    source = HEAT_TRANSFER.boundary_condition_type("surface_heat_source")
    [flux] = source.parameters
    assert str(flux.name) == "heat_flux"
    assert flux.required
    flux.check(Quantity.parse("500 W/m**2"))
    breaking = [str(b.name) for b in HEAT_TRANSFER.boundary_condition_types if b.kind.breaks_field]
    assert breaking == ["thermal_contact"]


def test_thermal_contact_takes_a_positive_resistance() -> None:
    contact = HEAT_TRANSFER.boundary_condition_type("thermal_contact")
    assert contact.kind is BoundaryConditionKind.CONTACT
    [resistance] = contact.parameters
    assert str(resistance.name) == "contact_resistance"
    resistance.check(Quantity.parse("2e-4 m**2*K/W"))
    resistance.check(Quantity.parse("2 K*cm**2/W"))
    with pytest.raises(InvariantViolationError, match="greater than 0"):
        resistance.check(Quantity.parse("0 m**2*K/W"))
    with pytest.raises(UnitError):
        resistance.check(Quantity.parse("2 W/(m**2*K)"))


def test_offers_p1_to_p3() -> None:
    assert HEAT_TRANSFER.degrees == (1, 2, 3)  # each verified by MMS (test_heat_discretization)


PIPE = Path(__file__).parents[3] / "examples" / "thermal" / "pipe_insulation" / "model.yaml"


@pytest.mark.parametrize("degree", [1, 2, 3])
def test_model_file_chooses_an_offered_degree(degree: int, tmp_path: Path) -> None:
    from omphys.interfaces.api import validate

    path = tmp_path / "pipe.yaml"
    text = PIPE.read_text(encoding="utf-8")
    path.write_text(text.replace("degree: 2", f"degree: {degree}"), encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    assert report.model.physics[0].discretization.degree == degree


def test_model_file_with_an_unoffered_degree_is_located(tmp_path: Path) -> None:
    from omphys.interfaces.api import validate

    path = tmp_path / "pipe.yaml"
    lines = PIPE.read_text(encoding="utf-8").splitlines()
    [line] = [n for n, text in enumerate(lines, start=1) if "degree: 2" in text]
    lines[line - 1] = lines[line - 1].replace("degree: 2", "degree: 4")
    path.write_text("\n".join(lines), encoding="utf-8")
    report = validate(path)
    assert [str(p) for p in report.problems] == [
        f"{path}:{line}: physics.heat.discretization.degree: physics heat_transfer does not "
        "offer element degree 4; degrees: 1, 2, 3"
    ]


STEEL_WALL = Path(__file__).parents[3] / "examples" / "thermal" / "steel_wall" / "model.yaml"


@pytest.mark.parametrize(
    ("value", "got"),
    [
        # The tutorial's mistake; it read "got 50 kg/s**3" before the named units.
        ("50 W/m^2", "got 50 W/m^2"),
        ("{expression: '50[W/m^2]'}", "the expression gives W/m^2"),
    ],
)
def test_wrong_dimension_is_reported_in_named_units(value: str, got: str, tmp_path: Path) -> None:
    from omphys.interfaces.api import validate

    text = STEEL_WALL.read_text(encoding="utf-8")
    model = tmp_path / "model.yaml"
    model.write_text(text.replace("50 W/(m^2*K)", value), encoding="utf-8")
    [problem] = validate(model).problems
    assert "heat_transfer_coefficient must have the dimension of 'W/(m**2*K)'" in str(problem)
    assert got in str(problem)


def test_expression_without_its_key_is_a_located_problem(tmp_path: Path) -> None:
    from omphys.interfaces.api import validate

    text = STEEL_WALL.read_text(encoding="utf-8")
    model = tmp_path / "model.yaml"
    model.write_text(text.replace("50 W/(m^2*K)", "'50[W/m^2]'"), encoding="utf-8")
    [problem] = validate(model).problems  # pint's tokenizer error used to escape
    assert "cannot read unit '[W/m^2]'" in str(problem)


def test_thermal_contact_wrong_dimension_names_the_unit() -> None:
    [resistance] = HEAT_TRANSFER.boundary_condition_type("thermal_contact").parameters
    with pytest.raises(UnitError, match=r"got 2 W/\(m\^2\*K\)$"):
        resistance.check(Quantity.parse("2 W/(m**2*K)"))


ADVECTION = """\
schema_version: 1
name: channel
geometry:
  space: {space}
  regions: [fluid, wall]
  boundaries: [inlet, outlet]
  source:
    shapes:
      a: {{primitive: rectangle, size: [1 m, 0.5 m]}}
      b: {{primitive: rectangle, size: [1 m, 0.5 m], origin: [0 m, 0.5 m]}}
    regions: {{fluid: a, wall: b}}
    boundaries: {{inlet: a.ymin, outlet: b.ymax}}
materials:
  m:
    regions: [fluid, wall]
    properties: {{thermal_conductivity: 1 W/(m*K), density: 1 kg/m^3, heat_capacity: 1 J/(kg*K)}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: inlet, temperature: 300 K}}
    sources:
{sources}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


def _advection_problems(tmp_path: Path, sources: list[str], space: str = "2d") -> list[str]:
    from omphys.interfaces.api import validate

    path = tmp_path / "model.yaml"
    entries = "\n".join(f"      - {s}" for s in sources)
    path.write_text(ADVECTION.format(space=space, sources=entries), encoding="utf-8")
    return [str(p) for p in validate(path).problems]


def test_advection_with_a_velocity_in_space_is_valid(tmp_path: Path) -> None:
    velocity = '{type: advection, velocity_x: {expression: "6[m/s]*y*(1[m] - y)/1[m]^2"}}'
    assert _advection_problems(tmp_path, [velocity]) == []
    stabilised = "{type: advection, velocity_z: 1 m/s, streamline_stabilization: 0}"
    assert _advection_problems(tmp_path, [stabilised], "2d_axisymmetric") == []


@pytest.mark.parametrize(
    ("sources", "message"),
    [
        (
            ["{type: advection, velocity_x: 1 m/s}", "{type: advection, velocity_y: 1 m/s}"],
            "at most one advection source, got 2",
        ),
        (["{type: advection, velocity_z: 1 m/s}"], "velocity_z is not a coordinate"),
        (
            ['{type: advection, velocity_x: {expression: "1[m/s]*temperature/300[K]"}}'],
            "may not depend on the temperature",
        ),
        (["{type: advection, velocity_x: 1 K}"], "velocity_x must have the dimension"),
        (
            ["{type: advection, velocity_x: 1 m/s, streamline_stabilization: 3}"],
            "streamline_stabilization",
        ),
    ],
)
def test_advection_mistakes_are_located_problems(
    sources: list[str], message: str, tmp_path: Path
) -> None:
    problems = _advection_problems(tmp_path, sources)
    assert any(message in p for p in problems), problems

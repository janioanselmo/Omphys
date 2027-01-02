from pathlib import Path

import pytest

from omphys.domain.geometry import Space
from omphys.domain.physics import BoundaryConditionKind, FieldRank, Placement
from omphys.domain.shared import InvariantViolationError, Quantity, UnitError
from omphys.infrastructure.plugins import EntryPointPhysicsCatalog
from omphys.interfaces.api import ValidationReport, validate
from omphys_solid import MANIFEST
from omphys_solid.domain import SOLID_MECHANICS, SOLID_MECHANICS_PLANE_STRESS, components

EXAMPLE = Path(__file__).parents[3] / "examples" / "solid" / "cantilever" / "model.yaml"


@pytest.mark.parametrize("interface", [SOLID_MECHANICS, SOLID_MECHANICS_PLANE_STRESS])
def test_interfaces_match_manifest_and_entry_points(interface: object) -> None:
    name = str(interface.name)  # type: ignore[attr-defined]
    assert name in MANIFEST.physics
    assert EntryPointPhysicsCatalog().get(name) is interface


def test_displacement_is_a_vector_in_metres() -> None:
    displacement = SOLID_MECHANICS.variable("displacement")
    assert displacement.rank is FieldRank.VECTOR
    assert displacement.si_symbol == "m"


def test_conditions_sources_and_properties() -> None:
    kinds = {str(b.name): b.kind for b in SOLID_MECHANICS.boundary_condition_types}
    assert kinds == {
        "fixed": BoundaryConditionKind.DIRICHLET,
        "prescribed_displacement": BoundaryConditionKind.DIRICHLET,
        "traction": BoundaryConditionKind.NEUMANN,
        "total_force": BoundaryConditionKind.NEUMANN,
        "pressure": BoundaryConditionKind.NEUMANN,
        "elastic_interface": BoundaryConditionKind.CONTACT,
    }
    assert SOLID_MECHANICS.boundary_condition_type("fixed").placement is Placement.ANY
    displacement = SOLID_MECHANICS.boundary_condition_type("prescribed_displacement")
    names = [str(p.name) for p in displacement.parameters]
    assert names == ["displacement_x", "displacement_y", "displacement_z", "displacement_r"]
    assert not any(p.required for p in displacement.parameters)
    sources = {str(s.name): s for s in SOLID_MECHANICS.source_types}
    assert set(sources) == {"body_force", "gravity"}
    assert sources["body_force"].parameters[0].unit == "N/m**3"
    properties = {str(p.name): p for p in SOLID_MECHANICS.material_properties}
    assert properties["youngs_modulus"].required and properties["poissons_ratio"].required
    assert not properties["density"].required
    assert SOLID_MECHANICS.degrees == (1, 2)
    assert SOLID_MECHANICS_PLANE_STRESS.boundary_condition_types == (
        SOLID_MECHANICS.boundary_condition_types
    )


def test_material_bounds() -> None:
    properties = {str(p.name): p for p in SOLID_MECHANICS.material_properties}
    properties["youngs_modulus"].check(Quantity.of(200, "GPa"))
    properties["poissons_ratio"].check(Quantity.of(0.3, ""))
    with pytest.raises(InvariantViolationError):
        properties["youngs_modulus"].check(Quantity.of(0, "Pa"))
    with pytest.raises(InvariantViolationError):
        properties["poissons_ratio"].check(Quantity.of(0.6, ""))
    with pytest.raises(InvariantViolationError):
        properties["poissons_ratio"].check(Quantity.of(-1, ""))


def test_wrong_dimension_is_reported_in_named_units() -> None:
    properties = {str(p.name): p for p in SOLID_MECHANICS.material_properties}
    with pytest.raises(UnitError, match=r"youngs_modulus must have .*, got 2e\+11 N/m$"):
        properties["youngs_modulus"].check(Quantity.of(200e9, "N/m"))
    force = SOLID_MECHANICS.source_type("body_force").parameters[0]
    with pytest.raises(UnitError, match=r"got 3 Pa$"):
        force.check(Quantity.of(3, "Pa"))


def test_components_follow_the_space() -> None:
    assert components(Space.PLANE) == ("x", "y")
    assert components(Space.SOLID) == ("x", "y", "z")
    assert components(Space.AXISYMMETRIC) == ("r", "z")
    with pytest.raises(InvariantViolationError, match="not 1d"):
        components(Space.LINE)


def test_example_validates() -> None:
    report = validate(EXAMPLE)
    assert report.ok, [str(p) for p in report.problems]


RULES_MODEL = """\
schema_version: 1
name: rules
geometry:
  space: {space}
  regions: [body]
  boundaries: [a, b]
  source: {{primitive: {primitive}, size: {size}, sides: {{a: xmin, b: xmax}}}}
materials:
  m: {{regions: body, properties: {{youngs_modulus: 1 GPa, poissons_ratio: 0.3}}}}
physics:
  solid:
    type: {physics}
    boundary_conditions:
      - {{type: fixed, boundaries: a}}
      - {condition}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

SPACES = {
    "1d": ("interval", "[1 m]"),
    "2d": ("rectangle", "[1 m, 1 m]"),
    "3d": ("box", "[1 m, 1 m, 1 m]"),
    "2d_axisymmetric": ("rectangle", "[1 m, 1 m]"),
}


@pytest.mark.parametrize(
    ("space", "physics", "condition", "problem"),
    [
        ("2d", "solid_mechanics", "{type: traction, boundaries: b, traction_x: 1 Pa}", None),
        (
            "2d",
            "solid_mechanics",
            "{type: traction, boundaries: b, traction_z: 1 Pa}",
            "traction gives traction_z, but the components of a 2d model are x, y",
        ),
        (
            "2d_axisymmetric",
            "solid_mechanics",
            "{type: prescribed_displacement, boundaries: b, displacement_x: 0 m}",
            "the components of a 2d_axisymmetric model are r, z",
        ),
        (
            "3d",
            "solid_mechanics",
            "{type: prescribed_displacement, boundaries: b}",
            "prescribed_displacement gives no component",
        ),
        (
            "3d",
            "solid_mechanics_plane_stress",
            "{type: pressure, boundaries: b, pressure: 1 Pa}",
            "plane stress is for plane 2d models",
        ),
        (
            "1d",
            "solid_mechanics",
            "{type: pressure, boundaries: b, pressure: 1 Pa}",
            "not 1d",
        ),
    ],
)
def test_rules_check_the_space(
    space: str, physics: str, condition: str, problem: str | None, tmp_path: Path
) -> None:
    primitive, size = SPACES[space]
    path = tmp_path / "model.yaml"
    path.write_text(
        RULES_MODEL.format(
            space=space, primitive=primitive, size=size, physics=physics, condition=condition
        ),
        encoding="utf-8",
    )
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, messages
    else:
        assert any(problem in m for m in messages), messages


SUPPORTS_MODEL = """\
schema_version: 1
name: supports
geometry:
  space: {space}
  regions: [body]
  boundaries: [a, b, c]
  source: {{primitive: {primitive}, size: {size}, sides: {{a: xmin, b: xmax, c: ymin}}}}
materials:
  m:
    regions: body
    properties: {{youngs_modulus: 1 GPa, poissons_ratio: 0.3, density: 1000 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
{settings}
    boundary_conditions:
      - {{type: pressure, boundaries: b, pressure: 1 Pa}}
{conditions}
studies:
  main: {{steps: [{step}]}}
{more}
"""
NOTHING = "no condition holds the solid"
STATIC = "{type: stationary}"
MARCH = "{type: transient, span: {end: 1 s, step: 0.5 s}}"
PERIODIC = (
    "constraints:\n  p: {type: periodic, source: a, target: b, translation: [1 m, 0 m], "
    "antiperiodic: true}"
)


@pytest.mark.parametrize(
    ("space", "held", "given", "free"),
    [
        ("2d", [], {}, NOTHING),
        ("2d", ["displacement_x"], {}, "along y, so"),
        ("3d", ["displacement_x", "displacement_y"], {}, "along z, so"),
        ("2d_axisymmetric", [], {}, NOTHING),
        ("2d_axisymmetric", ["displacement_r"], {}, "along z, so"),
        ("2d_axisymmetric", ["displacement_z"], {}, None),
        ("2d", ["displacement_x", "displacement_y"], {}, None),
        ("2d", [], {"step": MARCH}, NOTHING),
        ("2d", [], {"step": MARCH, "settings": "    dynamics: dynamic"}, None),
        ("2d", [], {"step": "{type: eigenfrequency, modes: 3}"}, None),
    ],
)
def test_a_component_without_support_is_refused_without_a_mesh(
    space: str, held: list[str], given: dict[str, str], free: str | None, tmp_path: Path
) -> None:
    """Only where a solve without inertia would certainly be singular."""
    primitive, size = SPACES[space]
    given_values = "".join(f", {h}: 0 m" for h in held)
    line = f"      - {{type: prescribed_displacement, boundaries: c{given_values}}}"
    values = {"step": STATIC, "settings": "", "more": "", **given}
    path = tmp_path / "model.yaml"
    path.write_text(
        SUPPORTS_MODEL.format(
            space=space, primitive=primitive, size=size, conditions=line if held else "", **values
        ).replace("\n\n", "\n"),
        encoding="utf-8",
    )
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if free is None:
        assert report.ok, messages
    else:
        [message] = messages
        assert free in message and "the solve is singular" in message


def test_an_antiperiodic_solid_needs_no_support(tmp_path: Path) -> None:
    """The constraint holds it: the rule looks only at physics that stand alone."""
    path = tmp_path / "model.yaml"
    text = SUPPORTS_MODEL.format(
        space="2d", primitive="rectangle", size="[1 m, 1 m]", conditions="", settings="",
        step=STATIC, more=PERIODIC,
    )  # fmt: skip
    text = text.replace("boundaries: b, pressure", "boundaries: c, pressure")
    path.write_text(text.replace("\n\n", "\n"), encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]


ROLLER = "{type: prescribed_displacement, boundaries: b, displacement_y: 0 m}"


@pytest.mark.parametrize(
    ("load", "problem"),
    [
        ("{type: traction, boundaries: b, traction_x: 1 Pa}", None),
        ("{type: traction, boundaries: b, traction_x: 1 Pa, traction_y: 2 Pa}", None),
        ("{type: pressure, boundaries: b, pressure: 1 Pa}", None),
        ("{type: total_force, boundaries: b, force_y: 1 N}", None),
        (
            "{type: total_force, boundaries: b, force_y: 1 N}\n"
            "      - {type: traction, boundaries: b, traction_y: 1 Pa}",
            "boundary b has total_force and also traction; give the total or the value per unit "
            "area, not both",
        ),
        ("{type: total_force, boundaries: b}", "total_force gives no component"),
        ("{type: total_force, boundaries: b, force_z: 1 N}", "total_force gives force_z"),
        ("{type: total_force, boundaries: b, force_y: 1 Pa}", "force_y must have the dimension"),
        (
            "{type: total_force, boundaries: b, force_y: {expression: '1[N/m] * x'}}",
            "force_y cannot vary in space",
        ),
        ("{type: fixed, boundaries: b}", "has the essential condition"),
        (
            "{type: prescribed_displacement, boundaries: b, displacement_x: 0 m}",
            "prescribed_displacement more than once",
        ),
    ],
)
def test_a_load_may_share_a_boundary_with_a_prescribed_displacement(
    load: str, problem: str | None, tmp_path: Path
) -> None:
    """A loaded roller: a traction or a pressure next to a prescribed component."""
    path = tmp_path / "model.yaml"
    path.write_text(
        RULES_MODEL.format(
            space="2d",
            primitive="rectangle",
            size="[1 m, 1 m]",
            physics="solid_mechanics",
            condition=f"{ROLLER}\n      - {load}",
        ),
        encoding="utf-8",
    )
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, messages
    else:
        assert any(problem in m for m in messages), messages
    for name in ("traction", "total_force", "pressure"):
        assert SOLID_MECHANICS.boundary_condition_type(name).with_essential


DYNAMIC_MODEL = """\
schema_version: 1
name: dynamic
geometry:
  space: 2d
  regions: [body]
  boundaries: [a, b]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{a: xmin, b: xmax}}}}
materials:
  m:
    regions: body
    properties: {{youngs_modulus: 1 GPa, poissons_ratio: 0.3, density: 1000 kg/m^3}}
physics:
  solid:
    type: solid_mechanics
    {settings}
    boundary_conditions:
      - {{type: fixed, boundaries: a}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 1 ms, step: 0.1 ms}}, spectral_radius: 0.9}}
"""


@pytest.mark.parametrize(
    ("settings", "problem"),
    [
        ("dynamics: dynamic", None),
        ("dynamics: quasi_static", None),
        ("damping: {rayleigh: {mass: 1.2 1/s, stiffness: 2e-5 s}}", None),
        ("damping: {rayleigh: {stiffness: 2e-5 s}}", None),
        (
            "damping: {rayleigh: {ratios: [{frequency: 10 Hz, ratio: 0.02}, "
            "{frequency: 100 Hz, ratio: 0.02}]}}",
            None,
        ),
        (
            "damping: {rayleigh: {mass: 1 1/s, ratios: [{frequency: 10 Hz, ratio: 0.02}, "
            "{frequency: 100 Hz, ratio: 0.02}]}}",
            "mass and stiffness coefficients, or two ratios",
        ),
        (
            "damping: {rayleigh: {ratios: [{frequency: 10 Hz, ratio: 0.02}]}}",
            "takes two ratios, got 1",
        ),
        ("damping: {rayleigh: {mass: 1 s}}", "dimension of 1/s"),
        ("dynamics: sometimes", "dynamics"),
    ],
)
def test_dynamics_and_damping_settings(settings: str, problem: str | None, tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(DYNAMIC_MODEL.format(settings=settings), encoding="utf-8")
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, messages
    else:
        assert any(problem in m for m in messages), messages


@pytest.mark.parametrize(
    ("settings", "problem"),
    [
        ("dynamics: dynamic\n    initial: {displacement_y: 1 mm, velocity_x: 2 m/s}", None),
        ("dynamics: dynamic\n    initial: {displacement: 0 m, velocity: 0 m/s}", None),
        (
            "dynamics: dynamic\n    initial:\n"
            '      velocity_y: {expression: "0.1[m/s] * x / 1[m]"}\n'
            '      displacement_x: {expression: "1[mm] * sin(pi * y / 1[m])"}',
            None,
        ),
        (
            "dynamics: dynamic\n    initial: {velocity_z: 1 m/s}",
            "names the component z, but the components of a 2d model are x, y",
        ),
        ("dynamics: dynamic\n    initial: {velocity_x: 1 m}", "dimension of '(m)/s'"),
        ("dynamics: dynamic\n    initial: {speed: 1 m/s}", "no field 'speed'"),
        (
            "dynamics: dynamic\n    initial: {displacement: 0 m, displacement_x: 1 mm}",
            "repeat a component of a vector given whole",
        ),
        (
            'dynamics: dynamic\n    initial:\n      velocity_x: {expression: "1[m/s] * t / 1[s]"}',
            "",
        ),
    ],
)
def test_initial_values_by_component(settings: str, problem: str | None, tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(DYNAMIC_MODEL.format(settings=settings), encoding="utf-8")
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, messages
    else:
        assert messages and any(problem in m for m in messages), messages


def test_velocity_is_the_rate_of_the_displacement() -> None:
    target = SOLID_MECHANICS.initial_target("velocity_r")
    assert (str(target.variable.name), target.rate, target.component) == (
        "displacement",
        True,
        "r",
    )
    assert Quantity.of(1, target.unit).has_dimension_of("m/s")


def test_material_model_options() -> None:
    option = SOLID_MECHANICS.option("material_model")
    assert option.choices == (
        "linear_elastic",
        "saint_venant_kirchhoff",
        "neo_hookean",
        "incompressible_neo_hookean",
    )
    assert option.default == "linear_elastic"
    formulation = SOLID_MECHANICS.option("formulation")
    assert formulation.choices == ("displacement", "mixed")
    assert formulation.default == "displacement"
    plate = SOLID_MECHANICS_PLANE_STRESS.option("material_model")
    assert plate.choices == ("linear_elastic", "saint_venant_kirchhoff", "neo_hookean")
    assert plate.default == "linear_elastic"
    assert [str(o.name) for o in SOLID_MECHANICS_PLANE_STRESS.options] == [
        "material_model",
        "stress_field",
        "pressure_direction",
    ]
    for interface in (SOLID_MECHANICS, SOLID_MECHANICS_PLANE_STRESS):
        stress = interface.option("stress_field")
        assert stress.choices == ("continuous", "discontinuous")
        assert stress.default == "continuous"


OPTIONS_MODEL = """\
schema_version: 1
name: options
geometry:
  space: 2d
  regions: [body]
  boundaries: [a, b]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{a: xmin, b: xmax}}}}
materials:
  m: {{regions: body, properties: {{youngs_modulus: 1 MPa, poissons_ratio: 0.3}}}}
physics:
  solid:
    type: {physics}
    options: {options}
    boundary_conditions:
      - {{type: fixed, boundaries: a}}
      - {{type: pressure, boundaries: b, pressure: 1 kPa}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize(
    ("physics", "options", "problem"),
    [
        ("solid_mechanics", "{}", None),
        ("solid_mechanics", "{material_model: neo_hookean}", None),
        ("solid_mechanics", "{material_model: saint_venant_kirchhoff}", None),
        ("solid_mechanics", "{material_model: linear_elastic}", None),
        (
            "solid_mechanics",
            "{material_model: mooney_rivlin}",
            "option material_model is 'mooney_rivlin'; choose one of linear_elastic, "
            "saint_venant_kirchhoff, neo_hookean, incompressible_neo_hookean",
        ),
        ("solid_mechanics", "{model: neo_hookean}", "has no option model"),
        ("solid_mechanics_plane_stress", "{material_model: neo_hookean}", None),
        ("solid_mechanics_plane_stress", "{material_model: saint_venant_kirchhoff}", None),
        (
            "solid_mechanics_plane_stress",
            "{material_model: incompressible_neo_hookean}",
            "choose one of linear_elastic, saint_venant_kirchhoff, neo_hookean",
        ),
        ("solid_mechanics_plane_stress", "{formulation: mixed}", "has no option formulation"),
    ],
)
def test_material_model_is_chosen_under_options(
    physics: str, options: str, problem: str | None, tmp_path: Path
) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(OPTIONS_MODEL.format(physics=physics, options=options), encoding="utf-8")
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, messages
        assert report.model is not None
        chosen = [str(name) for name, _ in report.model.physics[0].options]
        assert chosen == ([] if options == "{}" else ["material_model"])
    else:
        assert any(problem in m for m in messages), messages
        assert all("options" in p.location for p in report.problems), messages


MIXED_MODEL = """\
schema_version: 1
name: mixed
geometry:
  space: 2d
  regions: [body]
  boundaries: [a, b]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{a: xmin, b: xmax}}}}
materials:
  m: {{regions: body, properties: {{youngs_modulus: 1 MPa, poissons_ratio: {nu}}}}}
physics:
  solid:
    type: solid_mechanics
    options: {options}
    discretization: {{degree: {degree}}}
{dynamics}    boundary_conditions:
      - {{type: fixed, boundaries: a}}
      - {{type: pressure, boundaries: b, pressure: 1 kPa}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""


@pytest.mark.parametrize(
    ("options", "degree", "nu", "dynamics", "problem"),
    [
        ("{formulation: mixed}", 2, 0.5, "", None),
        ("{formulation: mixed}", 2, 0.4999, "", None),
        ("{formulation: mixed}", 2, 0.3, "    dynamics: dynamic\n", None),
        ("{material_model: incompressible_neo_hookean, formulation: mixed}", 2, 0.5, "", None),
        ("{formulation: mixed}", 1, 0.3, "", "set discretization: {degree: 2}, not 1"),
        (
            "{material_model: neo_hookean, formulation: mixed}",
            2,
            0.3,
            "",
            "formulation mixed takes material_model linear_elastic or "
            "incompressible_neo_hookean, not neo_hookean",
        ),
        (
            "{material_model: incompressible_neo_hookean}",
            2,
            0.5,
            "",
            "add formulation: mixed",
        ),
    ],
)
def test_mixed_formulation_rules(
    options: str, degree: int, nu: float, dynamics: str, problem: str | None, tmp_path: Path
) -> None:
    path = tmp_path / "model.yaml"
    text = MIXED_MODEL.format(options=options, degree=degree, nu=nu, dynamics=dynamics)
    path.write_text(text, encoding="utf-8")
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, messages
    else:
        assert any(problem in m for m in messages), messages


SWING = "    dynamics: dynamic\n"
SHAKEN = (
    "      - {{type: prescribed_displacement, boundaries: b, "
    'displacement_x: {{expression: "0.1[m/s]*{0}"}}}}\n'
)


@pytest.mark.parametrize(
    ("options", "settings", "support", "radius", "problem"),
    [
        ("{formulation: mixed}", SWING, "", 1, None),
        ("{formulation: mixed}", SWING, SHAKEN.format("t"), 0.8, None),
        ("{formulation: mixed}", SWING, SHAKEN.format("x*1[s/m]"), 1, None),
        ("{formulation: mixed}", "", SHAKEN.format("t"), 1, None),
        ("{}", SWING, SHAKEN.format("t"), 1, None),
        (
            "{formulation: mixed}",
            SWING,
            SHAKEN.format("t"),
            1,
            "does not take spectral_radius: 1 with a prescribed_displacement that changes in time",
        ),
        (
            "{material_model: incompressible_neo_hookean, formulation: mixed}",
            SWING,
            "",
            1,
            "spectral_radius: 1 with material_model incompressible_neo_hookean",
        ),
        (
            "{formulation: mixed}",
            SWING + "    damping: {rayleigh: {mass: 0.1 1/s, stiffness: 0.1 s}}\n",
            "",
            0.8,
            "does not take a stiffness-proportional damping yet",
        ),
        (
            "{formulation: mixed}",
            SWING + "    damping: {rayleigh: {mass: 0.1 1/s, stiffness: 0 s}}\n",
            "",
            0.8,
            None,
        ),
    ],
)
def test_mixed_formulation_with_inertia(
    options: str, settings: str, support: str, radius: float, problem: str | None, tmp_path: Path
) -> None:
    text = MIXED_MODEL.format(options=options, degree=2, nu=0.4, dynamics=settings)
    text = text.replace("poissons_ratio: 0.4", "poissons_ratio: 0.4, density: 1 kg/m^3")
    text = text.replace("studies:\n", support + "studies:\n")
    step = f"{{type: transient, span: {{end: 1 s, step: 0.1 s}}, spectral_radius: {radius}}}"
    path = tmp_path / "model.yaml"
    path.write_text(text.replace("{type: stationary}", step), encoding="utf-8")
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if problem is None:
        assert report.ok, messages
    else:
        assert any(problem in m for m in messages), messages


MOVED = SHAKEN.format("t")


@pytest.mark.parametrize(
    ("options", "settings", "support", "radius", "warned"),
    [
        ("{formulation: mixed}", SWING, MOVED, 0.8, True),
        ("{formulation: mixed}", SWING, MOVED, 0.5, True),
        (
            "{material_model: incompressible_neo_hookean, formulation: mixed}",
            SWING,
            MOVED,
            0.8,
            True,
        ),
        ("{formulation: mixed}", SWING, "", 0.8, False),  # loads only
        (
            "{material_model: incompressible_neo_hookean, formulation: mixed}",
            SWING,
            "",
            0.8,
            False,
        ),
        ("{formulation: mixed}", SWING, SHAKEN.format("x*1[s/m]"), 0.8, False),
        ("{formulation: mixed}", "", MOVED, 0.8, False),
        ("{}", SWING, MOVED, 0.8, False),
        ("{formulation: mixed}", SWING, MOVED, 1, False),  # refused
    ],
)
def test_the_first_pressures_of_a_mixed_form_with_inertia_are_warned_of(
    options: str, settings: str, support: str, radius: float, warned: bool, tmp_path: Path
) -> None:
    text = MIXED_MODEL.format(options=options, degree=2, nu=0.4, dynamics=settings)
    text = text.replace("poissons_ratio: 0.4", "poissons_ratio: 0.4, density: 1 kg/m^3")
    text = text.replace("studies:\n", support + "studies:\n")
    step = f"{{type: transient, span: {{end: 1 s, step: 0.1 s}}, spectral_radius: {radius}}}"
    path = tmp_path / "model.yaml"
    path.write_text(text.replace("{type: stationary}", step), encoding="utf-8")
    report = validate(path)
    assert report.ok is (radius < 1 or not settings), [str(p) for p in report.problems]
    found = [str(w) for w in report.warnings if "pressure of the first steps" in str(w)]
    assert len(found) == warned, found
    if warned:
        assert "a prescribed_displacement that changes in time" in found[0]


ABSORBED = "the whole load goes into the reaction"
FIXED = "{type: fixed, boundaries: b}\n      - "


@pytest.mark.parametrize(
    ("conditions", "warned"),
    [
        (
            FIXED + "{type: traction, boundaries: b, traction_x: 1 Pa}",
            True,
        ),
        (
            FIXED + "{type: pressure, boundaries: b, pressure: 1 Pa}",
            True,
        ),
        (FIXED + "{type: total_force, boundaries: b, force_x: 1 N}", True),
        (
            "{type: prescribed_displacement, boundaries: b, displacement_x: 0 m, "
            "displacement_y: 0 m}\n      - {type: traction, boundaries: b, traction_y: 1 Pa}",
            True,
        ),
        (f"{ROLLER}\n      - {{type: traction, boundaries: b, traction_x: 1 Pa}}", False),
        ("{type: traction, boundaries: b, traction_x: 1 Pa}", False),
    ],
)
def test_a_load_on_a_clamped_boundary_is_accepted_with_a_warning(
    conditions: str, warned: bool, tmp_path: Path
) -> None:
    """``fixed`` and a load on one boundary: valid, but the load moves nothing."""
    path = tmp_path / "model.yaml"
    path.write_text(
        RULES_MODEL.format(
            space="2d",
            primitive="rectangle",
            size="[1 m, 1 m]",
            physics="solid_mechanics",
            condition=conditions,
        ),
        encoding="utf-8",
    )
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    warnings = [str(w) for w in report.warnings]
    assert any(ABSORBED in w for w in warnings) is warned, warnings


ADAPTIVE_MODEL = """\
schema_version: 1
name: adaptive
geometry:
  space: 2d
  regions: [body]
  boundaries: [low]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{low: ymin}}}}
mesh: {{max_size: 0.5 m, adaptive: {{target_energy_error: 0.1}}}}
materials: {{m: {{regions: body, properties: {{youngs_modulus: 1 Pa, poissons_ratio: 0.3}}}}}}
physics:
  solid:
    type: {type}
    discretization: {{degree: 2}}
    options: {{{options}}}
    boundary_conditions: [{{type: fixed, boundaries: low}}]
studies: {{main: {{steps: [{{type: stationary}}]}}}}
"""


@pytest.mark.parametrize(
    ("physics", "options", "refused"),
    [
        ("solid_mechanics", "", None),
        ("solid_mechanics_plane_stress", "", None),
        ("solid_mechanics", "material_model: neo_hookean", "material_model neo_hookean"),
        (
            "solid_mechanics_plane_stress",
            "material_model: saint_venant_kirchhoff",
            "material_model saint_venant_kirchhoff",
        ),
        ("solid_mechanics", "formulation: mixed", "formulation mixed"),
    ],
)
def test_the_adaptive_mesh_takes_linear_elasticity_only(
    physics: str, options: str, refused: str | None, tmp_path: Path
) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(ADAPTIVE_MODEL.format(type=physics, options=options), encoding="utf-8")
    report = validate(path)
    messages = [str(p) for p in report.problems]
    if refused is None:
        assert report.ok, messages
    else:
        assert any(f"{refused}, whose error estimate was not verified" in m for m in messages)


JOINT_MODEL = """\
schema_version: 1
name: joint
geometry:
  space: 2d
  regions: [left, right]
  boundaries: [start, end]
  interfaces:
    joint: {{between: [left, right]}}
  source: {{mesh: not_read.msh}}
materials:
  m: {{regions: [left, right], properties: {{youngs_modulus: 1 GPa, poissons_ratio: 0.3,
     density: 1000 kg/m^3}}}}
physics:
  solid:
    type: {physics}
    {extra}
    boundary_conditions:
      - {{type: fixed, boundaries: start}}
      - {{type: elastic_interface, boundaries: {where}, {stiffness}}}
studies:
  main: {{steps: [{step}]}}
{more}
"""
STIFF = "normal_stiffness: 1e12 N/m^3, tangential_stiffness: 4e11 N/m^3"
SPAN = "span: {start: 0 s, end: 1 s, step: 0.5 s}"


def _joint(tmp_path: Path, **given: str) -> list[str]:
    """Problems of the model of two regions with an elastic interface (empty if it is valid)."""
    values = {
        "physics": "solid_mechanics",
        "extra": "discretization: {degree: 1}",
        "where": "joint",
        "stiffness": STIFF,
        "step": "{type: stationary}",
        "more": "",
        **given,
    }
    path = tmp_path / "joint.yaml"
    path.write_text(JOINT_MODEL.format(**values), encoding="utf-8")
    report = validate(path)
    assert report.ok == (not report.problems)
    return [str(p) for p in report.problems]


@pytest.mark.parametrize(
    "given",
    [
        {},
        {"physics": "solid_mechanics_plane_stress"},
        {"extra": "discretization: {degree: 2}"},
        {"extra": "options: {stress_field: discontinuous}"},
        {"step": f"{{type: transient, {SPAN}}}"},
        {"stiffness": "normal_stiffness: 1 MPa/mm, tangential_stiffness: 0 N/m^3"},
        {
            "stiffness": 'normal_stiffness: {expression: "1e12[N/m^3]*(1 + y/1[m])"}, '
            "tangential_stiffness: 0 N/m^3"
        },
    ],
)
def test_an_elastic_interface_validates(given: dict[str, str], tmp_path: Path) -> None:
    assert _joint(tmp_path, **given) == []


@pytest.mark.parametrize(
    ("given", "problem"),
    [
        ({"where": "end"}, "elastic_interface"),  # an outer boundary
        ({"stiffness": "normal_stiffness: 1e12 N/m^3"}, "tangential_stiffness"),
        (
            {"stiffness": STIFF.replace("1e12", "0")},
            "normal_stiffness must be greater than 0",
        ),
        ({"stiffness": STIFF.replace("4e11", "-1")}, "tangential_stiffness"),
        ({"stiffness": STIFF.replace("1e12 N/m^3", "1e12 Pa")}, "normal_stiffness"),
        (
            {
                "stiffness": 'normal_stiffness: {expression: "1e12[N/m^3]*displacement_x/1[m]"}, '
                "tangential_stiffness: 0 N/m^3"
            },
            "displacement",
        ),
        (
            {"extra": "options: {material_model: neo_hookean}"},
            "solved with material_model: linear_elastic only, not neo_hookean",
        ),
        (
            {
                "physics": "solid_mechanics_plane_stress",
                "extra": "options: {material_model: saint_venant_kirchhoff}",
            },
            "solved with material_model: linear_elastic only, not saint_venant_kirchhoff",
        ),
        (
            {"extra": "{options: {formulation: mixed}, discretization: {degree: 2}}"},
            "solved with formulation: displacement only, not mixed",
        ),
        (
            {"extra": "dynamics: dynamic", "step": f"{{type: transient, {SPAN}}}"},
            "is not solved with inertia (dynamics: dynamic) yet",
        ),
        (
            {"step": "{type: eigenfrequency, modes: 3}"},
            "solved in stationary and transient steps only",
        ),
        (
            {"step": "{type: stationary}, {type: buckling, modes: 1}"},
            "solved in stationary and transient steps only",
        ),
        (
            {"step": "{type: stationary, solver: {linear_solver: iterative}}"},
            "not solved with linear_solver: iterative yet",
        ),
        ({"more": "mesh: {adaptive: {target_energy_error: 0.01}}"}, "a contact condition"),
        (
            {
                "more": "constraints:\n  cell: {type: periodic, source: start, target: end, "
                "translation: [1 m, 0 m]}"
            },
            "contact condition",
        ),
        (
            {
                "more": 'state_variables:\n  wear: {physics: solid, unit: "1", '
                'initial: 0, rate: "1[1/s]"}'
            },
            "does not take state variables yet",
        ),
    ],
)
def test_what_an_elastic_interface_does_not_take_is_refused(
    given: dict[str, str], problem: str, tmp_path: Path
) -> None:
    if given.get("extra", "").startswith("{"):
        given = {**given, "extra": given["extra"][1:-1].replace("}, ", "}\n    ")}
    problems = _joint(tmp_path, **given)
    assert any(problem in p for p in problems), problems


def test_a_fixed_support_on_the_same_interface_is_refused(tmp_path: Path) -> None:
    problems = _joint(tmp_path, stiffness=STIFF + "}\n      - {type: fixed, boundaries: joint")
    assert any("elastic_interface" in p and "fixed" in p for p in problems), problems


PRESSED = """\
schema_version: 1
name: pressed
geometry:
  space: 2d
  regions: [block]
  boundaries: [base, side]
  source: {{primitive: rectangle, size: [1 m, 1 m], sides: {{base: ymin, side: xmax}}}}
mesh: {{max_size: 0.5 m}}
materials:
  steel:
    regions: block
    properties: {{youngs_modulus: 1 MPa, poissons_ratio: 0.3, density: 1 kg/m^3}}
physics:
  solid:
    type: {physics}
    options: {{{options}}}
    boundary_conditions:
      - {{type: fixed, boundaries: base}}
      - {{type: {load}}}
studies:
  main: {{steps: [{{type: stationary}}, {{type: {step}, modes: 1}}]}}
"""
PRESSURE = "pressure, boundaries: side, pressure: 1 Pa"


@pytest.mark.parametrize("physics", ["solid_mechanics", "solid_mechanics_plane_stress"])
@pytest.mark.parametrize(
    ("step", "load", "said"),
    [
        ("buckling", PRESSURE, "keeps its direction in the load factors"),
        (
            "eigenfrequency, prestress: previous",
            PRESSURE,
            "keeps its direction in the natural frequencies",
        ),
        ("eigenfrequency", PRESSURE, ""),
        ("buckling", "traction, boundaries: side, traction_x: -1 Pa", ""),
    ],
)
def test_a_pressure_in_a_linear_buckling_step_is_warned_of(
    physics: str, step: str, load: str, said: str, tmp_path: Path
) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(
        PRESSED.format(physics=physics, step=step, load=load, options="pressure_direction: fixed"),
        encoding="utf-8",
    )
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    found = [str(w) for w in report.warnings if "keeps its direction" in str(w)]
    assert len(found) == (1 if said else 0), report.warnings
    assert all(said in text and "follows_surface" in text for text in found)


def _pressed(
    folder: Path, options: str, physics: str = "solid_mechanics", step: str = "buckling"
) -> ValidationReport:
    path = folder / "model.yaml"
    text = PRESSED.format(physics=physics, step=step, load=PRESSURE, options=options)
    path.write_text(text, encoding="utf-8")
    return validate(path)


@pytest.mark.parametrize("physics", ["solid_mechanics", "solid_mechanics_plane_stress"])
def test_a_pressure_that_follows_the_surface_has_no_warning(physics: str, tmp_path: Path) -> None:
    report = _pressed(tmp_path, "pressure_direction: follows_surface", physics)
    assert report.ok, [str(p) for p in report.problems]
    assert not [str(w) for w in report.warnings if "direction" in str(w)]


@pytest.mark.parametrize("physics", ["solid_mechanics", "solid_mechanics_plane_stress"])
@pytest.mark.parametrize(
    ("step", "said"),
    [
        ("buckling", "in the load factors"),
        ("eigenfrequency, prestress: previous", "in the natural frequencies"),
    ],
)
def test_the_default_follows_the_surface(
    physics: str, step: str, said: str, tmp_path: Path
) -> None:
    """The validation says which one it is: the results were of the other up to 1.6.2."""
    report = _pressed(tmp_path, "", physics, step)
    assert report.ok, [str(p) for p in report.problems]
    assert not [str(w) for w in report.warnings if "direction" in str(w)]
    [note] = [str(n) for n in report.notes if "turns with the surface" in str(n)]
    assert said in note
    assert "Versions up to 1.6.2 kept its direction" in note and "fixed" in note


def test_modes_without_a_prestress_have_no_note(tmp_path: Path) -> None:
    report = _pressed(tmp_path, "", step="eigenfrequency")
    assert report.ok
    assert not [str(n) for n in report.notes if "turns with the surface" in str(n)]


def test_a_chosen_direction_has_no_note(tmp_path: Path) -> None:
    for choice in ("fixed", "follows_surface"):
        report = _pressed(tmp_path, f"pressure_direction: {choice}")
        assert not [str(n) for n in report.notes if "turns with the surface" in str(n)]


def test_a_hyperelastic_pressure_cannot_keep_its_direction(tmp_path: Path) -> None:
    model = "material_model: neo_hookean"
    report = _pressed(tmp_path, f"{model}, pressure_direction: fixed")
    assert not report.ok
    assert "always follows the surface" in str(report.problems[0])
    for options in (model, f"{model}, pressure_direction: follows_surface"):
        assert _pressed(tmp_path, options).ok


@pytest.mark.parametrize(
    ("options", "said"),
    [
        ("", "automatic"),
        ("material_model: neo_hookean", None),
        (
            "material_model: neo_hookean, pressure_direction: follows_surface",
            "follows_surface",
        ),
    ],
)
def test_the_manifest_leaves_the_default_of_a_hyperelastic_pressure_out(
    options: str, said: str | None, tmp_path: Path
) -> None:
    """``options_used`` goes to the manifest."""
    model = _pressed(tmp_path, options).model
    assert model is not None
    assert model.physics[0].options_used.get("pressure_direction") == said

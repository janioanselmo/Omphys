"""Tests for the model schema, its conversion and the validate_model use case.

Uses in-memory fakes for the reader, the physics catalog and the material library.
"""

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from omphys.application.dto import Problem, to_library_material
from omphys.application.dto.convert import quantity
from omphys.application.dto.schema import MaterialFileDoc
from omphys.application.ports import DocumentError, SourceDocument
from omphys.application.use_cases import validate_model
from omphys.application.use_cases.run_model import _physics_entry
from omphys.domain.geometry import CellShape, Space
from omphys.domain.materials import (
    ConstantModel,
    Extrapolation,
    Material,
    MaterialId,
    Property,
    Reference,
    TabulatedModel,
)
from omphys.domain.physics import (
    BoundaryConditionKind,
    BoundaryConditionType,
    FieldVariable,
    ParameterSpec,
    PhysicsInterface,
    PhysicsOption,
    Placement,
    SourceType,
)
from omphys.domain.results import IntegralOperation, OutputFormat, OutputSettings
from omphys.domain.shared import (
    Identifier,
    InvariantViolationError,
    Quantity,
    UnitError,
    UnknownEntityError,
)
from omphys.domain.study import (
    Buckling,
    Eigenvalue,
    LinearSolver,
    Normalization,
    SolverSettings,
    Stationary,
    TimeScheme,
    Transient,
)


def i(name: str) -> Identifier:
    return Identifier(name)


TOY = PhysicsInterface(
    name=i("toy_heat"),
    degrees=(1, 2),
    adaptive_mesh=True,
    buckling=True,
    variables=(FieldVariable(i("temperature"), "K"),),
    boundary_condition_types=(
        BoundaryConditionType(
            i("temperature"),
            BoundaryConditionKind.DIRICHLET,
            (ParameterSpec(i("temperature"), "K"),),
        ),
        BoundaryConditionType(
            i("convection"),
            BoundaryConditionKind.ROBIN,
            (
                ParameterSpec(
                    i("heat_transfer_coefficient"),
                    "W/(m**2*K)",
                    minimum=Quantity.of(0, "W/(m**2*K)"),
                ),
                ParameterSpec(i("external_temperature"), "K"),
            ),
        ),
        BoundaryConditionType(
            i("surface_heat_source"),
            BoundaryConditionKind.NEUMANN,
            (ParameterSpec(i("heat_flux"), "W/m**2"),),
            placement=Placement.INTERFACE,
        ),
    ),
    source_types=(SourceType(i("heat_source"), (ParameterSpec(i("power_density"), "W/m**3"),)),),
    material_properties=(
        ParameterSpec(i("thermal_conductivity"), "W/(m*K)"),
        ParameterSpec(i("density"), "kg/m**3", required=False, needed_by_transient=True),
    ),
)

COPPER = Material(
    MaterialId("metals/copper"),
    "Copper",
    (
        Property(
            i("thermal_conductivity"), ConstantModel(Quantity.parse("401 W/(m*K)")), i("book")
        ),
    ),
    (Reference(i("book"), "Handbook, 2020."),),
)


class FakeCatalog:
    def names(self) -> tuple[str, ...]:
        return ("toy_heat",)

    def get(self, name: str) -> PhysicsInterface:
        if name != "toy_heat":
            msg = f"unknown physics type {name!r}; installed: toy_heat"
            raise UnknownEntityError(msg)
        return TOY


class FakeLibrary:
    def get(self, material_id: MaterialId) -> Material:
        if str(material_id) != "metals/copper":
            msg = f"unknown material {str(material_id)!r}"
            raise UnknownEntityError(msg)
        return COPPER


class FakeReader:
    def __init__(self, data: Any, lines: dict[tuple[str | int, ...], int] | None = None) -> None:
        self.data = data
        self.lines = lines or {}

    def read(self, path: Path) -> SourceDocument:
        if self.data is None:
            raise DocumentError("cannot read file: missing", str(path))
        return SourceDocument(self.data, str(path), self.lines)


def base() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "name": "slab",
        "geometry": {"space": "3d", "regions": ["slab"], "boundaries": ["hot", "cold"]},
        "materials": {"copper": {"library": "metals/copper", "regions": "slab"}},
        "physics": {
            "heat": {
                "type": "toy_heat",
                "boundary_conditions": [
                    {"type": "temperature", "boundaries": "hot", "temperature": "100 degC"},
                    {
                        "type": "convection",
                        "boundaries": ["cold"],
                        "heat_transfer_coefficient": "25 W/(m^2*K)",
                        "external_temperature": "20 degC",
                    },
                ],
                "sources": [{"type": "heat_source", "power_density": "1 kW/m^3"}],
                "initial": {"temperature": "20 degC"},
            }
        },
        "studies": {"main": {"steps": [{"type": "stationary"}]}},
    }


def run(data: Any, lines: dict[tuple[str | int, ...], int] | None = None):  # type: ignore[no-untyped-def]
    return validate_model(
        Path("model.yaml"), FakeReader(data, lines), FakeCatalog(), FakeLibrary()
    )


def messages(report: Any) -> str:
    return "\n".join(str(p) for p in report.problems)


# ----------------------------------------------------------------- happy path


def test_valid_model() -> None:
    report = run(base())
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    assert model.name == i("slab")
    assert model.geometry.space is Space.SOLID
    assert model.material_of("slab") == COPPER
    heat = model.physics_setup("heat")
    assert heat.boundary_conditions[0].parameters.get("temperature").si_value == pytest.approx(
        373.15
    )
    assert heat.sources[0].parameters.get("power_density").si_value == pytest.approx(1000)
    assert heat.initial_conditions[0].value.si_value == pytest.approx(293.15)
    assert isinstance(model.studies[0].steps[0], Stationary)


def test_full_options() -> None:
    data = base()
    data["mesh"] = {
        "max_size": "5 mm",
        "min_size": "1 mm",
        "geometric_order": 2,
        "cell_shape": "hypercube",
    }
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    data["studies"] = {
        "main": {
            "coupling_strategy": "segregated",
            "steps": [
                {
                    "type": "stationary",
                    "physics": "heat",
                    "solver": {"linear_solver": "iterative"},
                },
                {
                    "type": "transient",
                    "span": {"start": "1 min", "end": "10 min", "step": "5 s"},
                    "scheme": "crank_nicolson",
                    "solver": {"max_iterations": 10},
                    "output_every": 12,
                },
            ],
        }
    }
    report = run(data)
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    assert model.mesh.max_size is not None
    assert model.mesh.max_size.meters == pytest.approx(0.005)
    assert model.mesh.cell_shape is CellShape.HYPERCUBE
    first, second = model.studies[0].steps
    assert isinstance(first, Stationary)
    assert first.solver.linear_solver is LinearSolver.ITERATIVE
    assert isinstance(second, Transient)
    assert second.span.start.si_value == pytest.approx(60)
    assert second.scheme is TimeScheme.CRANK_NICOLSON
    assert second.solver.max_iterations == 10


def test_library_material_with_overrides_and_default_reference() -> None:
    data = base()
    data["materials"]["copper"]["properties"] = {"thermal_conductivity": "390 W/(m*K)"}
    data["materials"]["copper"]["name"] = "Cold-worked copper"
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    material = report.model.material_of("slab")
    assert material is not None
    assert material.name == "Cold-worked copper"
    prop = material.get_property("thermal_conductivity")
    assert prop.model == ConstantModel(Quantity.parse("390 W/(m*K)"))
    assert prop.reference == i("model")
    assert material.get_reference("model").citation == "Value given in model slab."


def test_inline_material_with_table_and_reference() -> None:
    data = base()
    data["materials"] = {
        "alloy": {
            "regions": ["slab"],
            "properties": {
                "thermal_conductivity": {
                    "table": {
                        "temperature": ["300 K", "400 K"],
                        "value": ["10 W/(m*K)", "12 W/(m*K)"],
                    },
                    "valid_for": {"temperature": ["250 K", "450 K"]},
                    "reference": "paper",
                },
                "heat_capacity": {  # no step reads it, so it may refuse extrapolation
                    "table": {
                        "temperature": ["300 K", "400 K"],
                        "value": ["500 J/(kg*K)", "600 J/(kg*K)"],
                    },
                    "extrapolation": "error",
                },
            },
            "references": {"paper": {"citation": "A. Author, 2021.", "doi": "10.1000/xyz"}},
        }
    }
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    material = report.model.material_of("slab")
    assert material is not None
    assert material.id == MaterialId("model/alloy")
    model = material.get_property("thermal_conductivity").model
    assert isinstance(model, TabulatedModel)
    assert model.extrapolation is Extrapolation.CONSTANT
    capacity = material.get_property("heat_capacity").model
    assert isinstance(capacity, TabulatedModel)
    assert capacity.extrapolation is Extrapolation.ERROR
    assert material.get_reference("paper").link == "https://doi.org/10.1000/xyz"


# ----------------------------------------------------------------- problems


def test_unreadable_document() -> None:
    report = run(None)
    assert not report.ok
    assert messages(report) == "model.yaml: cannot read file: missing"


def test_schema_errors_point_to_line_and_field() -> None:
    data = base()
    data["geometry"]["space"] = "4d"
    del data["studies"]
    data["physics"]["heat"]["boundary_conditions"][0].pop("boundaries")
    report = run(
        data, {("geometry", "space"): 4, ("physics", "heat", "boundary_conditions", 0): 9}
    )
    text = messages(report)
    assert (
        "model.yaml:4: geometry.space: Input should be '1d', '2d', '2d_axisymmetric' or '3d'"
        in text
    )
    assert "studies: Field required" in text
    assert "model.yaml:9: physics.heat.boundary_conditions[0].boundaries: Field required" in text


def test_schema_error_inside_a_transient_step_has_a_clean_location() -> None:
    data = base()
    data["studies"]["main"]["steps"] = [{"type": "transient", "span": {"end": "1 s"}}]
    assert "studies.main.steps[0].span.step: Field required" in messages(run(data))


def _eigen(step: dict[str, Any]) -> dict[str, Any]:
    data = base()
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    data["studies"]["main"]["steps"] = [step]
    return data


def test_eigenvalue_step() -> None:
    step = {"type": "eigenvalue", "modes": 3, "around": "2 1/min", "normalization": "max"}
    report = run(_eigen(step))
    assert report.ok, messages(report)
    assert report.model is not None
    [built] = report.model.studies[0].steps
    assert isinstance(built, Eigenvalue)
    assert (built.modes, built.normalization) == (3, Normalization.MAX)
    assert built.target == pytest.approx(2 / 60)
    defaults = run(_eigen({"type": "eigenvalue"}))
    assert defaults.model is not None
    assert defaults.model.studies[0].steps[0] == Eigenvalue()


def test_eigenvalue_step_solver_settings() -> None:
    solver = {
        "tolerance": 1e-8,
        "max_iterations": 200,
        "options": {"eps_ncv": 40, "eps_conv_abs": True, "st_shift": 0.5, "eps_type": "lanczos"},
    }
    report = run(_eigen({"type": "eigenvalue", "solver": solver}))
    assert report.ok, messages(report)
    assert report.model is not None
    [built] = report.model.studies[0].steps
    assert isinstance(built, Eigenvalue)
    assert (built.eigensolver.tolerance, built.eigensolver.max_iterations) == (1e-8, 200)
    assert built.eigensolver.option_map == {
        "eps_ncv": "40",
        "eps_conv_abs": "true",
        "st_shift": "0.5",
        "eps_type": "lanczos",
    }
    assert built.solver == SolverSettings()  # max_iterations is the eigensolver's here


def test_buckling_step_after_a_stationary_one() -> None:
    data = base()
    data["studies"]["main"]["steps"] = [
        {"type": "stationary"},
        {
            "type": "buckling",
            "modes": 3,
            "normalization": "stiffness",
            "solver": {"tolerance": 1e-9},
        },
    ]
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    built = report.model.studies[0].steps[1]
    assert isinstance(built, Buckling)
    assert (built.modes, built.normalization) == (3, Normalization.STIFFNESS)
    assert built.eigensolver.tolerance == 1e-9


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([{"type": "buckling"}], "buckling needs the reference load: physics heat must be solved"),
        ([{"type": "stationary"}, {"type": "buckling", "normalization": "mass"}], "normalization"),
        (
            [{"type": "eigenfrequency", "prestress": "previous"}],
            "prestress: previous needs the prestress state: physics heat must be solved",
        ),
        ([{"type": "eigenfrequency", "damped": True}], "uses the Rayleigh damping"),
        ([{"type": "eigenvalue", "prestress": "none"}], "prestress"),
    ],
)
def test_buckling_and_prestress_problems(steps: list[dict[str, Any]], message: str) -> None:
    data = _eigen(steps[0])
    data["studies"]["main"]["steps"] = steps
    report = run(data)
    assert not report.ok
    assert message in messages(report), messages(report)


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"type": "eigenvalue", "solver": {"tolerance": 2}}, "tolerance must be in"),
        ({"type": "eigenvalue", "solver": {"options": {"-eps_ncv": 4}}}, "leading dash"),
        ({"type": "eigenvalue", "solver": {"options": {"eps_ncv": [4]}}}, "options.eps_ncv"),
        ({"type": "eigenvalue", "modes": 0}, "modes must be a positive integer"),
        ({"type": "eigenvalue", "modes": "3"}, "studies.main.steps[0].modes"),
        ({"type": "eigenvalue", "around": "1 m"}, "eigenvalue around"),
        ({"type": "eigenvalue", "normalization": "l2"}, "normalization"),
        ({"type": "eigenfrequency"}, "use an eigenvalue step for it"),
        ({"type": "eigenfrequency", "around": "-1 Hz"}, "must not be negative"),
        (
            {"type": "eigenvalue", "solver": {"linear_solver": "iterative"}},
            "direct solver",
        ),
    ],
)
def test_eigen_step_problems(step: dict[str, Any], message: str) -> None:
    report = run(_eigen(step))
    assert not report.ok
    assert message in messages(report), messages(report)


def test_eigenvalue_step_needs_the_mass_properties() -> None:
    data = _eigen({"type": "eigenvalue"})
    del data["materials"]["copper"]["properties"]
    assert "lacks density (needed by eigenvalue steps)" in messages(run(data))


def test_coupling_settings_with_the_monolithic_strategy_are_a_located_warning() -> None:
    data = base()
    data["studies"]["main"] = {
        "coupling_strategy": "monolithic",
        "steps": [
            {"type": "stationary", "coupling": {"relaxation": 0.5, "tolerance": 1e-8}},
            {
                "type": "stationary",
                "coupling_strategy": "segregated",
                "coupling": {"tolerance": 1e-8},
            },
            {"type": "stationary", "coupling": {}},
        ],
    }
    lines = {("studies", "main", "steps", 0, "coupling"): 31}
    report = run(data, lines)
    assert report.ok, messages(report)
    (warning,) = report.warnings
    assert warning.location == ("studies", "main", "steps", 0, "coupling")
    assert str(warning) == (
        "model.yaml:31: studies.main.steps[0].coupling: coupling settings (tolerance, "
        "relaxation) are those of the segregated loop; the monolithic strategy (set by the "
        "study) ignores them: its Newton's method follows the step's solver settings"
    )


def test_coupling_settings_of_a_monolithic_step_warn_in_a_segregated_study() -> None:
    data = base()
    data["studies"]["main"]["steps"] = [
        {"type": "stationary"},
        {
            "type": "stationary",
            "coupling_strategy": "monolithic",
            "coupling": {"max_iterations": 5},
        },
    ]
    report = run(data)
    assert report.ok, messages(report)
    (warning,) = report.warnings
    assert warning.location == ("studies", "main", "steps", 1, "coupling")
    assert "coupling settings (max_iterations)" in warning.message
    assert "(set by the step)" in warning.message


def test_coupling_settings_with_the_segregated_strategy_do_not_warn() -> None:
    data = base()
    data["studies"]["main"]["steps"] = [{"type": "stationary", "coupling": {"tolerance": 1e-8}}]
    report = run(data)
    assert report.ok, messages(report)
    assert report.warnings == ()


def _adaptive(adaptive: Any) -> dict[str, Any]:
    data = base()
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    step = {"type": "transient", "span": {"end": "10 min", "step": "1 min"}, "adaptive": adaptive}
    data["studies"]["main"]["steps"] = [step]
    return data


def test_adaptive_transient_step() -> None:
    adaptive = {"tolerance": 1e-4, "initial_step": "1 s", "min_step": "1 ms", "max_step": "30 s"}
    report = run(_adaptive(adaptive))
    assert report.ok, messages(report)
    assert report.model is not None
    [step] = report.model.studies[0].steps
    assert isinstance(step, Transient)
    assert step.adaptive is not None
    assert step.adaptive.tolerance == 1e-4
    assert step.adaptive.initial_step is not None
    assert step.adaptive.initial_step.si_value == pytest.approx(1.0)
    assert step.adaptive.min_step is not None
    assert step.adaptive.min_step.si_value == pytest.approx(1e-3)
    assert step.adaptive.max_step is not None
    assert step.adaptive.max_step.si_value == pytest.approx(30.0)


def test_adaptive_absolute_tolerance_in_the_unit_of_the_field() -> None:
    report = run(_adaptive({"absolute_tolerance": "10 mK"}))
    assert report.ok, messages(report)
    assert report.model is not None
    [step] = report.model.studies[0].steps
    assert isinstance(step, Transient)
    assert step.adaptive is not None
    assert step.adaptive.absolute_tolerance is not None
    assert step.adaptive.absolute_tolerance.si_value == pytest.approx(0.01)


def test_adaptive_defaults_and_fixed_step() -> None:
    report = run(_adaptive({}))
    assert report.ok, messages(report)
    assert report.model is not None
    [step] = report.model.studies[0].steps
    assert isinstance(step, Transient)
    assert step.adaptive is not None
    assert step.adaptive.tolerance == 1e-4
    data = _adaptive({})
    del data["studies"]["main"]["steps"][0]["adaptive"]
    report = run(data)
    assert report.model is not None
    [step] = report.model.studies[0].steps
    assert isinstance(step, Transient)
    assert step.adaptive is None


@pytest.mark.parametrize(
    ("adaptive", "message"),
    [
        ({"tolerance": 2}, "studies.main.steps[0]: tolerance must be in (0, 1)"),
        ({"min_step": "1 m"}, "studies.main.steps[0]: min_step"),
        ({"initial_step": "2 min"}, "adaptive initial_step (120 s) exceeds span.step (60 s)"),
        ({"rtol": 1e-3}, "studies.main.steps[0].adaptive.rtol: Extra inputs are not permitted"),
        (
            {"absolute_tolerance": "1 m"},
            "adaptive absolute_tolerance (1 m) must have the unit of the fields it bounds",
        ),
        ("yes", "studies.main.steps[0].adaptive"),
    ],
)
def test_adaptive_problems_are_located(adaptive: Any, message: str) -> None:
    assert message in messages(run(_adaptive(adaptive)))


@pytest.mark.parametrize("name", ["backtracking", "basic"])
def test_line_search_reaches_the_step(name: str) -> None:
    data = base()
    data["studies"]["main"]["steps"][0]["solver"] = {"line_search": name}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.studies[0].steps[0].solver.line_search.value == name


def test_a_wrong_line_search_is_located() -> None:
    data = base()
    data["studies"]["main"]["steps"][0]["solver"] = {"line_search": "bt"}
    text = messages(run(data))
    assert "studies.main.steps[0]" in text and "solver.line_search" in text
    assert "'backtracking' or 'basic'" in text


def test_schema_rules() -> None:
    data = base()
    data["materials"]["copper"] = {"regions": ["slab"]}
    data["unexpected"] = 1
    text = messages(run(data))
    assert "give a 'library' material or inline 'properties'" in text
    assert "unexpected: Extra inputs are not permitted" in text


def test_conversion_problems_are_collected_with_locations() -> None:
    data = base()
    data["name"] = "not a name"
    data["mesh"] = {"max_size": "5 s"}
    data["physics"]["heat"]["type"] = "toy_heat"
    data["physics"]["heat"]["boundary_conditions"][1]["heat_transfer_coefficient"] = "-1 W/(m^2*K)"
    data["physics"]["heat"]["sources"][0]["power_density"] = ["1", "2"]
    data["physics"]["heat"]["initial"] = {"temperature": "hot"}
    data["materials"]["copper"]["library"] = "metals/coper"
    lines = {
        ("physics", "heat", "boundary_conditions", 1): 12,
        ("physics", "heat", "boundary_conditions", 1, "heat_transfer_coefficient"): 14,
    }
    report = run(data, lines)
    text = messages(report)
    assert report.model is None
    assert "name: invalid identifier 'not a name'" in text
    assert "mesh.max_size: mesh size must have the dimension of 'm'" in text
    assert (  # at the parameter's own line, not the condition's
        "model.yaml:14: physics.heat.boundary_conditions[1].heat_transfer_coefficient: "
        "convection: heat_transfer_coefficient must be at least 0 W/(m**2*K), "
        "got -1 W/(m**2*K)"
    ) in text
    assert (
        "physics.heat.sources[0].power_density: parameter power_density: "
        "expected a value with a unit"
    ) in text
    assert "physics.heat.initial.temperature: cannot read quantity 'hot'" in text
    assert "materials.copper: unknown material 'metals/coper'" in text


def test_unknown_physics_type_lists_installed() -> None:
    data = base()
    data["physics"]["heat"]["type"] = "fluid_flow"
    text = messages(run(data))
    assert "physics.heat.type: unknown physics type 'fluid_flow'; installed: toy_heat" in text


def test_parameter_with_a_wrong_unit_points_to_its_line() -> None:
    data = base()
    data["physics"]["heat"]["boundary_conditions"][0]["temperature"] = "300 m"
    lines = {
        ("physics", "heat", "boundary_conditions", 0): 20,
        ("physics", "heat", "boundary_conditions", 0, "temperature"): 22,
    }
    text = messages(run(data, lines))
    assert "model.yaml:22: physics.heat.boundary_conditions[0].temperature: " in text
    assert "temperature must have the dimension of 'K'" in text


def test_an_unknown_parameter_points_to_its_key() -> None:
    data = base()
    condition = data["physics"]["heat"]["boundary_conditions"][0]
    condition["colour"] = "1 m"
    text = messages(run(data))
    assert "physics.heat.boundary_conditions[0].colour: " in text
    assert "unknown parameters colour" in text


def test_a_missing_parameter_points_to_the_condition() -> None:
    data = base()
    del data["physics"]["heat"]["boundary_conditions"][0]["temperature"]
    text = messages(run(data))
    assert "physics.heat.boundary_conditions[0]: " in text
    assert "missing parameters temperature" in text


def test_unknown_condition_type_points_to_the_type() -> None:
    data = base()
    data["physics"]["heat"]["boundary_conditions"][0]["type"] = "symmetry"
    text = messages(run(data))
    assert (
        "physics.heat.boundary_conditions[0].type: physics toy_heat has no boundary condition"
        in text
    )


def test_cross_reference_problems_come_from_the_model() -> None:
    data = base()
    data["materials"]["copper"]["regions"] = ["slb"]
    data["physics"]["heat"]["boundary_conditions"][0]["boundaries"] = ["hott"]
    lines = {
        ("materials", "copper", "regions"): 7,
        ("physics", "heat", "boundary_conditions", 0, "boundaries"): 12,
        ("physics", "heat"): 9,
    }
    text = messages(run(data, lines))
    assert (
        "model.yaml:7: materials.copper.regions: material assignment copper: unknown region slb; "
        "regions: slab"
    ) in text
    assert (
        "model.yaml:12: physics.heat.boundary_conditions[0].boundaries: physics heat: unknown "
        "boundary hott; boundaries: hot, cold"
    ) in text
    assert "model.yaml:9: physics.heat: physics heat: region slab has no material" in text


def test_unknown_physics_in_a_step_points_to_the_step() -> None:
    data = base()
    data["studies"]["main"]["steps"] = [{"type": "stationary", "physics": ["fluid"]}]
    text = messages(run(data, {("studies", "main", "steps", 0, "physics"): 30}))
    assert (
        "model.yaml:30: studies.main.steps[0].physics: study main, step 1: unknown physics" in text
    )


def test_transient_step_needs_properties_the_materials_lack() -> None:
    data = base()
    data["studies"]["main"]["steps"] = [
        {"type": "transient", "span": {"end": "1 min", "step": "1 s"}}
    ]
    assert messages(run(data)) == (
        "model.yaml: materials.copper.properties.density: study main, step 1: physics heat: "
        "material "
        "metals/copper in region slab lacks density (needed by transient steps)"
    )
    data["materials"]["copper"]["properties"] = {"density": "8960 kg/m^3"}
    report = run(data)
    assert report.ok, messages(report)


def test_physics_level_problem() -> None:
    data = base()
    data["physics"]["heat"]["regions"] = ["slab", "slab"]
    assert "physics.heat: physics heat lists regions more than once: slab" in messages(run(data))


def test_bad_inline_property_and_reference() -> None:
    data = base()
    data["materials"]["copper"] = {
        "regions": "slab",
        "properties": {
            "k": {"table": {"temperature": ["300 K"], "x": ["1 W"], "value": ["1 W"]}},
        },
        "references": {"r": {"citation": "  "}},
    }
    text = messages(run(data))
    assert "materials.copper.properties.k: a table needs exactly one variable" in text
    assert "materials.copper.references.r: reference r needs a citation" in text


def test_value_or_table_is_required() -> None:
    data = base()
    data["materials"]["copper"]["properties"] = {"k": {"reference": "x"}}
    assert "give exactly one of 'value', 'table', 'expression' or 'model'" in messages(run(data))


# ----------------------------------------------------------------- helpers


def test_quantity_reader() -> None:
    assert quantity("5 mm").si_value == pytest.approx(0.005)
    assert quantity(0.5) == Quantity.dimensionless(0.5)
    with pytest.raises(UnitError, match="expected a value with a unit"):
        quantity(True)


def test_problem_formatting() -> None:
    assert str(Problem("bad", ("physics", "heat", "boundary_conditions", 0), 9, "m.yaml")) == (
        "m.yaml:9: physics.heat.boundary_conditions[0]: bad"
    )
    assert str(Problem("whole model")) == "whole model"
    assert Problem("x", ("a", 1, "b")).field == "a[1].b"


def test_library_material_requires_reference_and_range() -> None:
    def doc(**prop: Any) -> MaterialFileDoc:
        return MaterialFileDoc.model_validate(
            {
                "schema_version": 1,
                "id": "metals/copper",
                "name": "Copper",
                "properties": {"thermal_conductivity": {"value": "401 W/(m*K)", **prop}},
                "references": {"book": {"citation": "Handbook, 2020."}},
            }
        )

    good = to_library_material(
        doc(reference="book", valid_for={"temperature": ["250 K", "400 K"]})
    )
    assert good.get_property("thermal_conductivity").valid_for[0].maximum.si_value == 400
    with pytest.raises(InvariantViolationError, match="must cite a reference"):
        to_library_material(doc(valid_for={"temperature": ["250 K", "400 K"]}))
    with pytest.raises(InvariantViolationError, match="validity range"):
        to_library_material(doc(reference="book"))


# ----------------------------------------------------------------- discretization (ADR 0017)


def test_discretization_is_optional_and_defaults_to_p1() -> None:
    report = run(base())
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.physics[0].discretization.degree == 1


def test_discretization_degree_is_read() -> None:
    data = base()
    data["physics"]["heat"]["discretization"] = {"degree": 2}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.physics[0].discretization.degree == 2
    data["physics"]["heat"]["discretization"] = {}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.physics[0].discretization.degree == 1


@pytest.mark.parametrize(
    ("offered", "default"), [((1, 2), 1), ((2, 1), 1), ((3, 2), 2), ((4,), 4)]
)
@pytest.mark.parametrize("block", [None, {}, {"quadrature_degree": 5}])
def test_default_degree_is_the_lowest_where_1_is_not_offered(
    offered: tuple[int, ...],
    default: int,
    block: dict[str, int] | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    toy = replace(TOY, degrees=offered)
    assert toy.default_degree == default
    monkeypatch.setattr(FakeCatalog, "get", lambda self, name: toy)
    data = base()
    if block is not None:
        data["physics"]["heat"]["discretization"] = block
    report = run(data)
    assert report.model is not None, messages(report)
    assert report.model.physics[0].discretization.degree == default


def test_a_physics_may_prefer_another_degree(monkeypatch: pytest.MonkeyPatch) -> None:
    toy = replace(TOY, degrees=(1, 2), preferred_degree=2)
    monkeypatch.setattr(FakeCatalog, "get", lambda self, name: toy)
    data = base()
    for asked, degree in ((None, 2), (1, 1)):
        if asked is not None:
            data["physics"]["heat"]["discretization"] = {"degree": asked}
        report = run(data)
        assert report.model is not None, messages(report)
        assert report.model.physics[0].discretization.degree == degree
    with pytest.raises(InvariantViolationError, match="preferred degree 3 is not offered"):
        replace(TOY, degrees=(1, 2), preferred_degree=3)


def test_a_degree_1_asked_for_is_not_replaced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(FakeCatalog, "get", lambda self, name: replace(TOY, degrees=(2, 3)))
    data = base()
    data["physics"]["heat"]["discretization"] = {"degree": 1}
    assert "does not offer element degree 1; degrees: 2, 3" in messages(run(data))


@pytest.mark.parametrize(
    ("value", "choice"), [(True, "true"), (False, "false"), ("true", "true"), ("false", "false")]
)
def test_flag_options_with_and_without_quotes(
    value: object, choice: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    toy = replace(
        TOY,
        options=(
            PhysicsOption(i("inertia"), ("true", "false"), "true"),
            PhysicsOption(i("model"), ("linear", "cubic"), "linear"),
        ),
    )
    monkeypatch.setattr(FakeCatalog, "get", lambda self, name: toy)
    data = base()
    data["physics"]["heat"]["options"] = {"inertia": value}
    report = run(data)
    assert report.model is not None, messages(report)
    assert report.model.physics[0].option("inertia") == choice
    for bad in (value, 1, 0.5, None):  # a flag is not a choice of ``model``, a number of none
        data["physics"]["heat"]["options"] = {"model": bad}
        assert "physics.heat.options.model" in messages(run(data))


def test_degree_the_physics_does_not_offer_points_to_its_line() -> None:
    data = base()
    data["physics"]["heat"]["discretization"] = {"degree": 3}
    report = run(data, {("physics", "heat", "discretization", "degree"): 17})
    assert report.model is None
    assert messages(report) == (
        "model.yaml:17: physics.heat.discretization.degree: physics toy_heat does not offer "
        "element degree 3; degrees: 1, 2"
    )


@pytest.mark.parametrize(
    ("degree", "message"),
    [
        (0, "physics.heat.discretization.degree: element degree must be at least 1, got 0"),
        ("2", "physics.heat.discretization.degree: Input should be a valid integer"),
        (2.5, "physics.heat.discretization.degree: Input should be a valid integer"),
        (True, "physics.heat.discretization.degree: Input should be a valid integer"),
    ],
)
def test_bad_degrees_are_located(degree: object, message: str) -> None:
    data = base()
    data["physics"]["heat"]["discretization"] = {"degree": degree}
    report = run(data, {("physics", "heat", "discretization", "degree"): 17})
    assert report.model is None
    assert f"model.yaml:17: {message}" in messages(report)


def test_discretization_rejects_unknown_keys() -> None:
    data = base()
    data["physics"]["heat"]["discretization"] = {"degree": 2, "family": "nedelec"}
    text = messages(run(data))
    assert (
        "physics.heat.discretization.family: physics toy_heat has no discretization "
        "setting 'family'; available: degree" in text
    )


def test_json_schema_documents_the_discretization() -> None:
    from omphys.application.dto import ModelDoc

    schema = ModelDoc.model_json_schema()
    degree = schema["$defs"]["DiscretizationDoc"]["properties"]["degree"]
    assert degree["type"] == "integer"
    assert degree["default"] == 1


# ----------------------------------------------------------------- probes (ADR 0019)

ORIGIN = ["0 m", "0 m", "0 m"]
CORNER = ["1 m", "0 m", "0 m"]


def test_probes_are_converted_in_metres() -> None:
    data = base()
    data["probes"] = {
        "centre": {"point": ["10 mm", "1 cm", "0.005 m"]},
        "axis": {
            "line": {
                "from": ["0 mm", "25 mm", "5 mm"],
                "to": ["100 mm", "25 mm", "5 mm"],
                "points": 101,
            }
        },
    }
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    centre, axis = report.model.probes
    assert centre.name == i("centre")
    assert centre.points == (pytest.approx((0.01, 0.01, 0.005)),)
    assert axis.kind == "line"
    assert len(axis.points) == 101
    assert axis.points[-1] == pytest.approx((0.1, 0.025, 0.005))


def test_probe_coordinate_without_a_length_points_to_its_line() -> None:
    data = base()
    data["probes"] = {
        "centre": {"point": ["10 mm", 10, "5 K"]},
        "edge": {"line": {"from": ORIGIN, "to": ["1 s", "0 mm", "0 mm"], "points": 3}},
    }
    lines = {
        ("probes", "centre", "point", 1): 30,
        ("probes", "centre", "point", 2): 30,
        ("probes", "edge", "line", "to", 0): 31,
    }
    report = run(data, lines)
    assert not report.ok
    text = messages(report)
    assert (
        "model.yaml:30: probes.centre.point[1]: probe coordinate must have the dimension of 'm'"
        in text
    )
    assert "model.yaml:30: probes.centre.point[2]: " in text
    assert "model.yaml:31: probes.edge.line.to[0]: " in text


def test_probe_problems_point_to_the_probe() -> None:
    data = base()
    data["probes"] = {"short": {"line": {"from": ORIGIN, "to": CORNER, "points": 1}}}
    lines = {("probes", "flat", "point"): 40, ("probes", "short", "line"): 41}
    text = messages(run(data, lines))
    assert "model.yaml:41: probes.short.line: probe short: a line needs at least 2 points" in text
    # Checked by the model against the space, once every part is valid.
    data["probes"] = {"flat": {"point": ["1 mm", "2 mm"]}}
    assert messages(run(data, lines)) == (
        "model.yaml:40: probes.flat.point: probe flat: a 3d model needs 3 coordinate(s) "
        "(x, y, z), got 2"
    )


def test_probe_schema_rules() -> None:
    data = base()
    data["probes"] = {
        "both": {"point": ORIGIN, "line": {"from": ORIGIN, "to": CORNER, "points": 2}},
        "neither": {},
        "loose": {"line": {"from": ORIGIN, "to": CORNER, "points": "5"}},
    }
    text = messages(run(data))
    assert "probes.both: Value error, give either 'point' or 'line'" in text
    assert "probes.neither: Value error, give either 'point' or 'line'" in text
    assert "probes.loose.line.points: Input should be a valid integer" in text
    data["probes"] = {"bad name": {"point": ORIGIN}}
    assert "probes.bad name: " in messages(run(data))


def test_probe_schema_publishes_from_and_to() -> None:
    from omphys.application.dto.schema import ModelDoc

    line = ModelDoc.model_json_schema()["$defs"]["LineDoc"]
    assert set(line["required"]) == {"from", "to", "points"}


# ----------------------------------------------------------------- interfaces (ADR 0020)


def layered() -> dict[str, Any]:
    """Two regions with an interface ``joint`` from ``block`` into ``plate``."""
    data = base()
    data["geometry"] = {
        "space": "3d",
        "regions": ["plate", "block"],
        "boundaries": ["hot", "cold"],
        "interfaces": {"joint": {"between": ["block", "plate"]}},
    }
    data["materials"]["copper"]["regions"] = ["plate", "block"]
    return data


def test_interfaces_become_oriented_boundaries() -> None:
    data = layered()
    data["physics"]["heat"]["boundary_conditions"].append(
        {"type": "surface_heat_source", "boundaries": "joint", "heat_flux": "500 W/m^2"}
    )
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    geometry = report.model.geometry
    [joint] = geometry.interfaces
    assert joint.name == i("joint")
    assert joint.sides == (i("block"), i("plate"))
    assert not joint.restricted
    assert geometry.boundary_names == (i("hot"), i("cold"), i("joint"))
    heat = report.model.physics_setup("heat")
    assert heat.boundary_conditions[-1].parameters.get("heat_flux").si_value == 500


def test_an_interface_without_conditions_is_perfect_contact() -> None:
    report = run(layered())
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.geometry.interface_names == (i("joint"),)


def test_source_selectors_restrict_interfaces() -> None:
    data = layered()
    data["geometry"]["interfaces"]["edge"] = {"between": ["plate", "block"]}
    data["geometry"]["source"] = {
        "cad": "plate.step",
        "interfaces": {
            "joint": {"box": [["0 mm", "0 mm", "0 mm"], ["20 mm", "20 mm", "10 mm"]]},
            "edge": {"plane": {"x": "20 mm"}},
        },
    }
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert all(b.restricted for b in report.model.geometry.interfaces)


def test_two_interfaces_on_the_same_regions_need_selectors() -> None:  # rule 1
    data = layered()
    data["geometry"]["interfaces"]["edge"] = {"between": ["plate", "block"]}
    data["geometry"]["source"] = {"interfaces": {"joint": {"plane": {"x": "0 mm"}}}}
    lines = {("geometry", "interfaces"): 6}
    text = messages(run(data, lines))
    assert (
        "model.yaml:6: geometry.interfaces: interfaces joint, edge are all between block and "
        "plate: without a selector in geometry.source.interfaces for each, they would take "
        "the same facets"
    ) in text


def test_interface_problems_point_to_the_interface() -> None:
    data = layered()
    data["geometry"]["interfaces"] = {
        "loose": {"between": ["block", "plaet"]},
        "self": {"between": ["block", "block"]},
        "bad name": {"between": ["block", "plate"]},
    }
    lines = {
        ("geometry", "interfaces", "loose"): 7,
        ("geometry", "interfaces", "self"): 8,
    }
    text = messages(run(data, lines))
    assert (
        "model.yaml:7: geometry.interfaces.loose: interface loose is between unknown "
        "region(s) plaet; regions: plate, block"
    ) in text
    assert (
        "model.yaml:8: geometry.interfaces.self: interface self must be between two different "
        "regions, got block twice"
    ) in text
    assert "geometry.interfaces.bad name: invalid identifier 'bad name'" in text


def test_interface_names_share_the_boundary_namespace() -> None:  # rule 2
    data = layered()
    data["geometry"]["interfaces"]["hot"] = {"between": ["plate", "block"]}
    data["geometry"]["source"] = {"interfaces": {"hot": {}, "joint": {}}}
    text = messages(run(data))
    assert "geometry.interfaces: repeated boundary names in geometry: hot" in text
    data = layered()
    data["geometry"]["interfaces"]["block"] = data["geometry"]["interfaces"].pop("joint")
    text = messages(run(data))
    assert "geometry.interfaces.block: names used both as region and boundary: block" in text


@pytest.mark.parametrize(
    ("between", "message"),
    [
        (["block"], "List should have at least 2 items"),
        (["block", "plate", "plate"], "List should have at most 2 items"),
        ("block", "Input should be a valid list"),
    ],
)
def test_between_needs_exactly_two_regions(between: Any, message: str) -> None:
    data = layered()
    data["geometry"]["interfaces"]["joint"]["between"] = between
    assert f"geometry.interfaces.joint.between: {message}" in messages(run(data))


def test_interface_schema_rules() -> None:
    data = layered()
    data["geometry"]["interfaces"]["joint"]["sides"] = ["block", "plate"]
    assert "geometry.interfaces.joint.sides: Extra inputs are not permitted" in messages(run(data))


def test_source_selectors_must_name_declared_interfaces() -> None:
    data = layered()
    data["geometry"]["source"] = {"interfaces": {"joint": {}, "seam": {}, "gap": {}}}
    lines = {("geometry", "source", "interfaces"): 11}
    assert messages(run(data, lines)) == (
        "model.yaml:11: geometry.source.interfaces: undeclared interfaces: gap, seam; "
        "geometry.interfaces: joint"
    )
    data = base()
    data["geometry"]["source"] = {"interfaces": {"seam": {}}}
    assert "undeclared interfaces: seam; geometry.interfaces: none" in messages(run(data))
    data["geometry"]["source"] = {"interfaces": ["seam"]}
    assert messages(run(data)) == (
        "model.yaml: geometry.source.interfaces: expected a mapping of interface names to face "
        "selectors"
    )


def test_interface_conditions_are_placed_by_the_model() -> None:  # rule 3
    data = layered()
    conditions = data["physics"]["heat"]["boundary_conditions"]
    conditions.append(
        {"type": "surface_heat_source", "boundaries": "cold", "heat_flux": "1 W/m^2"}
    )
    conditions[1]["boundaries"] = ["joint"]
    text = messages(run(data))
    assert (
        "physics.heat.boundary_conditions[2].boundaries: physics heat, boundary condition "
        "surface_heat_source: cold is an outer boundary, but this condition applies only to "
        "interfaces between two regions (geometry.interfaces)"
    ) in text
    assert (
        "physics.heat.boundary_conditions[1].boundaries: physics heat, boundary condition "
        "convection: joint is an interface between two regions, but this condition applies "
        "only to outer boundaries"
    ) in text


def test_json_schema_documents_interfaces() -> None:
    from omphys.application.dto import ModelDoc

    schema = ModelDoc.model_json_schema()
    interfaces = schema["$defs"]["GeometryDoc"]["properties"]["interfaces"]
    assert interfaces["additionalProperties"] == {"$ref": "#/$defs/InterfaceDoc"}
    between = schema["$defs"]["InterfaceDoc"]["properties"]["between"]
    assert (between["minItems"], between["maxItems"]) == (2, 2)


# ----------------------------------------------------------------- output formats


def test_output_is_xdmf_unless_the_model_says_otherwise() -> None:
    report = run(base())
    assert report.model is not None
    assert report.model.output == OutputSettings((OutputFormat.XDMF,))


@pytest.mark.parametrize(
    ("formats", "expected"),
    [
        (["xdmf", "vtk"], (OutputFormat.XDMF, OutputFormat.VTK)),
        (["vtk"], (OutputFormat.VTK,)),
        ("vtk", (OutputFormat.VTK,)),  # a single format without brackets
        ([], ()),  # no field files: probes, series and the manifest only
    ],
)
def test_output_formats_are_converted(formats: Any, expected: tuple[OutputFormat, ...]) -> None:
    data = base()
    data["output"] = {"formats": formats}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.output.formats == expected


def test_output_acceleration_on_request() -> None:
    data = base()
    data["output"] = {"acceleration": True}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.output == OutputSettings((OutputFormat.XDMF,), acceleration=True)
    assert not OutputSettings().acceleration


@pytest.mark.parametrize(
    ("given", "expected", "asked", "not_asked"),
    [
        (
            ["temperature", "electric_field_norm"],
            ("temperature", "electric_field_norm"),
            "electric_field_norm",
            "von_mises_stress",
        ),
        ("all", ("all",), "von_mises_stress", None),
    ],
)
def test_output_region_aggregates(
    given: Any, expected: tuple[str, ...], asked: str, not_asked: str | None
) -> None:
    data = base()
    data["output"] = {"region_aggregates": given}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.output.region_aggregates == expected
    assert report.model.output.aggregates(asked)
    if not_asked is not None:
        assert not report.model.output.aggregates(not_asked)
    assert OutputSettings().region_aggregates == ()


def test_output_region_aggregates_problems() -> None:
    data = base()
    data["output"] = {"region_aggregates": ["temperature", "temperature"]}
    assert "output.region_aggregates repeats a field" in messages(run(data))
    data["output"] = {"region_aggregates": "some"}
    assert "output.region_aggregates" in messages(run(data))


def test_output_boundary_series() -> None:
    data = base()
    assert OutputSettings().boundary_series is False
    data["output"] = {"boundary_series": True}
    report = run(data)
    assert report.ok, messages(report)
    assert report.model is not None
    assert report.model.output.boundary_series is True
    data["output"] = {"boundary_series": ["heat_flow"]}
    assert "output.boundary_series" in messages(run(data))


def test_output_region_integrals() -> None:
    data = base()
    data["output"] = {
        "region_integrals": {
            "stored": {"expression": "1[J/(m^3*K)]*temperature"},
            "gradient": {
                "expression": "norm(grad(temperature))",
                "regions": "slab",
                "operation": "mean",
                "physics": "heat",
            },
            "volume": {"expression": "1", "physics": "heat"},
        }
    }
    report = run(data)
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    stored, gradient, volume = model.output.region_integrals
    assert stored.operation is IntegralOperation.INTEGRAL
    assert str(model.integral_physics(stored).label) == "heat"
    assert model.integral_unit(stored) == "J"
    assert gradient.regions == (Identifier("slab"),)
    assert gradient.operation is IntegralOperation.MEAN
    assert model.integral_unit(gradient) == "K/m"
    assert model.integral_unit(volume) == "m^3"


def test_output_region_extremes() -> None:
    data = base()
    data["output"] = {
        "region_integrals": {
            "hottest": {"expression": "temperature", "operation": "max"},
            "steepest": {
                "expression": "norm(grad(temperature))",
                "operation": "min",
                "points_degree": 0,
            },
        }
    }
    report = run(data)
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    hottest, steepest = model.output.region_integrals
    assert hottest.operation is IntegralOperation.MAX
    assert hottest.operation.extreme
    assert hottest.points_degree is None
    assert model.integral_unit(hottest) == "K"
    assert steepest.operation is IntegralOperation.MIN
    assert steepest.points_degree == 0
    assert model.integral_unit(steepest) == "K/m"
    assert not IntegralOperation.MEAN.extreme


@pytest.mark.parametrize(
    ("integral", "message"),
    [
        ({"expression": "1"}, "the expression reads no field; name the physics"),
        ({"expression": "temperature", "physics": "flow"}, "unknown physics 'flow'"),
        (
            {"expression": "temperature", "regions": ["core"]},
            "region integral q: unknown region core",
        ),
        ({"expression": "temperature +"}, "output.region_integrals.q.expression"),
        ({"expression": "temperature + 1[m]"}, "cannot add K and m"),
        ({"expression": "grad(temperature)"}, "the value is a vector"),
        ({"expression": "pressure"}, "unknown variable 'pressure'"),
        ({"expression": "1", "operation": "sum"}, "operation"),
        (
            {"expression": "temperature", "operation": "mean", "points_degree": 2},
            "points_degree applies only to operation max or min",
        ),
        (
            {"expression": "temperature", "operation": "max", "points_degree": -1},
            "points_degree",
        ),
    ],
)
def test_output_region_integral_problems(integral: dict[str, Any], message: str) -> None:
    data = base()
    data["output"] = {"region_integrals": {"q": integral}}
    assert message in messages(run(data))


def test_output_boundary_integrals() -> None:
    data = base()
    boundary = data["geometry"]["boundaries"][0]
    data["output"] = {
        "boundary_integrals": {
            "level": {"expression": "temperature", "boundaries": boundary, "operation": "mean"},
            "total": {"expression": "temperature", "boundaries": [boundary]},
            "area": {"expression": "1", "boundaries": boundary, "physics": "heat"},
            "peak": {
                "expression": "temperature",
                "boundaries": boundary,
                "side": "slab",
                "operation": "max",
                "points_degree": 1,
            },
        }
    }
    report = run(data)
    assert report.ok, messages(report)
    model = report.model
    assert model is not None
    level, total, area, peak = model.output.boundary_integrals
    assert level.boundaries == (Identifier(boundary),)
    assert level.operation is IntegralOperation.MEAN
    assert model.integral_unit(level) == "K"
    assert model.integral_unit(total) == "K*m**2"
    assert model.integral_unit(area) == "m^2"
    assert peak.side == Identifier("slab")
    assert peak.points_degree == 1
    assert model.boundary_integrals_of(model.physics_setup("heat")) == (level, total, area, peak)


@pytest.mark.parametrize(
    ("integral", "message"),
    [
        ({"expression": "temperature"}, "output.boundary_integrals.q.boundaries"),
        (
            {"expression": "temperature", "boundaries": []},
            "output.boundary_integrals.q.boundaries",
        ),
        ({"expression": "temperature", "boundaries": "nowhere"}, "unknown boundary nowhere"),
        (
            {"expression": "1", "boundaries": "FACE"},
            "boundary integral q: the expression reads",
        ),
        ({"expression": "temperature +", "boundaries": "FACE"}, "boundary_integrals.q.expression"),
        ({"expression": "grad(temperature)", "boundaries": "FACE"}, "the value is a vector"),
        (
            {"expression": "temperature", "boundaries": "FACE", "side": "core"},
            "side core is not a region of physics heat",
        ),
        (
            {"expression": "temperature", "boundaries": "FACE", "points_degree": 1},
            "points_degree applies only to operation max or min",
        ),
        ({"expression": "temperature", "boundaries": ["FACE", "FACE"]}, "a boundary repeats"),
    ],
)
def test_output_boundary_integral_problems(integral: dict[str, Any], message: str) -> None:
    data = base()
    face = data["geometry"]["boundaries"][0]
    given = integral.get("boundaries")
    if given is not None:
        named = [
            face if b == "FACE" else b for b in ([given] if isinstance(given, str) else given)
        ]
        integral = {**integral, "boundaries": named}
    data["output"] = {"boundary_integrals": {"q": integral}}
    assert message in messages(run(data))


def test_two_integrals_of_one_name() -> None:
    data = base()
    face = data["geometry"]["boundaries"][0]
    data["output"] = {
        "region_integrals": {"q": {"expression": "temperature"}},
        "boundary_integrals": {"q": {"expression": "temperature", "boundaries": face}},
    }
    assert "two integrals have the name q" in messages(run(data))


def test_output_problems_point_to_the_formats() -> None:
    data = base()
    data["output"] = {"formats": ["vtk", "vtk"]}
    lines = {("output", "formats"): 50}
    assert messages(run(data, lines)) == (
        "model.yaml:50: output.formats: output repeats the format vtk"
    )
    data["output"] = {"formats": ["vtu"]}
    assert "output.formats[0]: Input should be 'xdmf' or 'vtk'" in messages(run(data))
    data["output"] = {"format": "vtk"}
    assert "output.format: Extra inputs are not permitted" in messages(run(data))


# ------------------------------------------------------------------- bodies (ADR 0049)


@pytest.fixture
def with_bodies(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    toy = replace(TOY, bodies="The pull on each body.")
    monkeypatch.setattr(FakeCatalog, "get", lambda self, name: toy)
    return base()


def test_bodies_are_read_and_recorded(with_bodies: dict[str, Any]) -> None:
    region = with_bodies["geometry"]["regions"][0]
    with_bodies["physics"]["heat"]["bodies"] = {"lump": [region], region: region}
    report = run(with_bodies)
    assert report.model is not None, messages(report)
    setup = report.model.physics[0]
    assert [str(b.name) for b in setup.bodies] == ["lump", region]
    assert setup.bodies[1].regions == (Identifier(region),)  # one name without a list
    assert _physics_entry(setup)["bodies"] == {"lump": [region], region: [region]}


@pytest.mark.parametrize(
    ("bodies", "message"),
    [
        ({"lump": ["nowhere"]}, "physics.heat.bodies.lump: physics heat: unknown region nowhere"),
        ({"lump": []}, "physics.heat.bodies.lump: body lump needs at least one region"),
        ({"a b": ["x"]}, "physics.heat.bodies.a b"),
    ],
)
def test_errors_point_to_the_body(
    with_bodies: dict[str, Any], bodies: dict[str, Any], message: str
) -> None:
    with_bodies["physics"]["heat"]["bodies"] = bodies
    report = run(with_bodies)
    assert report.model is None
    assert message in messages(report)


def test_a_body_may_not_take_the_name_of_another_region(with_bodies: dict[str, Any]) -> None:
    first = with_bodies["geometry"]["regions"][0]
    with_bodies["geometry"]["regions"] = [*with_bodies["geometry"]["regions"], "extra"]
    with_bodies["physics"]["heat"]["bodies"] = {"extra": [first]}
    assert "body extra has the name of a region but is not that region alone" in messages(
        run(with_bodies)
    )


def test_a_physics_without_bodies_refuses_the_block() -> None:
    data = base()
    data["physics"]["heat"]["bodies"] = {"lump": data["geometry"]["regions"][0]}
    assert "toy_heat reports nothing per body" in messages(run(data))


# ----------------------------------------------------------------- mesh.optimize


def _optimized(value: bool, **geometry: Any) -> dict[str, Any]:
    data = base()
    data["geometry"].update(geometry)
    data["mesh"] = {"optimize": value}
    return data


def test_mesh_optimize_reaches_the_model_and_is_off_by_default() -> None:
    model = run(_optimized(True)).model
    assert model is not None and model.mesh.optimize
    model = run(base()).model
    assert model is not None and not model.mesh.optimize


@pytest.mark.parametrize(
    ("geometry", "message"),
    [
        ({"space": "2d"}, "a 2d model has none"),
        ({"space": "1d"}, "a 1d model has none"),
        ({"source": {"mesh": "part.msh"}}, "does not apply to a ready-made mesh"),
    ],
)
def test_mesh_optimize_is_refused_where_it_does_nothing(
    geometry: dict[str, Any], message: str
) -> None:
    report = run(_optimized(True, **geometry))
    [problem] = [p for p in report.problems if p.location == ("mesh", "optimize")]
    assert message in problem.message
    assert not [
        p for p in run(_optimized(False, **geometry)).problems if p.location[:1] == ("mesh",)
    ]

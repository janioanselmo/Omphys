"""The Omphys analysis objects (bioheat, pde), ExtraYaml and the engine's modules (ADR 0039).

Without FreeCAD: the objects are made on fake ``Fem::ConstraintPython`` objects
(their proxies add the catalog's properties), the translator reads them like
FEM objects, and the YAML it writes goes through Omphys's own validation when
Omphys and its modules are installed (the repository's environment).
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from omphys_freecad import catalog, check, extra_yaml, objects, tasks
from omphys_freecad.results import manifest_summary
from omphys_freecad.runner import RunnerConfig
from omphys_freecad.translator import Translation, translate
from omphys_freecad.values import setting_value
from omphys_freecad.yamlio import dump_yaml

ROOT = Path(__file__).resolve().parents[3]


class _Obj:
    """What the proxies use of a ``Fem::ConstraintPython``."""

    def __init__(self, name: str) -> None:
        self.Name = name
        self.Label = name
        self.TypeId = "Fem::ConstraintPython"
        self.References: list[Any] = []
        self.PropertiesList: list[str] = []
        self.modes: dict[str, int] = {}

    def addProperty(self, kind: str, name: str, group: str, doc: str) -> None:  # noqa: N802
        self.PropertiesList.append(name)

    def setEditorMode(self, name: str, mode: int) -> None:  # noqa: N802
        self.modes[name] = mode


def physics(kind: str, name: str = "", **values: Any) -> Any:
    obj = _Obj(name or f"Omphys{kind.capitalize()}")
    objects.PhysicsProxy(obj, kind)
    for key, value in values.items():
        setattr(obj, key, value)
    return obj


def boundary(name: str, refs: list[Any], **values: Any) -> Any:
    obj = _Obj(name)
    objects.BoundaryProxy(obj)
    obj.References = refs
    for key, value in values.items():
        setattr(obj, key, value)
    return obj


BLOOD = {
    "BloodDensity": "1050 kg/m^3",
    "BloodHeatCapacity": "3617 J/(kg*K)",
    "ArterialTemperature": "37 degC",
    "BloodPerfusionRate": "5e-4 1/s",
}


def _bioheat(fc: Any, *extra: Any, solver: Any = None, **values: Any) -> Translation:
    box = fc.Part()
    members = [
        fc.mesh(box),
        fc.material(),
        fc.temperature("Skin", [(box, ("Face1",))], 307.15),
        physics("bioheat", **{**BLOOD, **values}),
        *extra,
    ]
    return translate(members, solver or fc.solver())


# ---------------------------------------------------------------------- objects


def test_physics_object_has_the_catalog_properties() -> None:
    obj = physics("bioheat")
    assert obj.Proxy.Type == objects.PHYSICS_TYPE == "Fem::OmphysPhysics"
    assert obj.PhysicsType == "bioheat"
    assert obj.modes == {"PhysicsType": 1}  # read-only in the property editor
    for setting in catalog.settings("bioheat"):
        assert setting.property in obj.PropertiesList
    assert obj.ThermalDamage == "none"
    assert obj.DamageField == "nodal"
    assert obj.BloodDensity == ""


def test_pde_object_starts_with_a_dimensionless_coefficient_form() -> None:
    obj = physics("pde")
    assert (obj.Form, obj.Field, obj.Unit, obj.SourceUnit) == ("coefficient", "u", "1", "1")
    assert {"Diffusion", "Flux", "Storage", "InitialValue"} <= set(obj.PropertiesList)


def test_restoring_adds_only_missing_properties() -> None:
    obj = physics("bioheat", BloodDensity="1000 kg/m^3")
    obj.PropertiesList.remove("MetabolicHeat")
    obj.Proxy.onDocumentRestored(obj)
    assert obj.PropertiesList.count("MetabolicHeat") == 1
    assert obj.BloodDensity == "1000 kg/m^3"


def test_unknown_physics_type_is_refused() -> None:
    with pytest.raises(ValueError, match="unknown Omphys physics"):
        objects.PhysicsProxy(_Obj("X"), "plasma")


def test_boundary_object_defaults_to_dirichlet() -> None:
    obj = boundary("Left", [])
    assert obj.Proxy.Type == objects.BOUNDARY_TYPE
    assert obj.Kind == "dirichlet"
    assert obj.Physics is None


def test_catalog_is_up_to_date() -> None:
    pytest.importorskip("omphys_bio")
    pytest.importorskip("omphys_pde")
    path = ROOT / "scripts" / "freecad_catalog.py"
    spec = importlib.util.spec_from_file_location("omphys_freecad_catalog_tool", path)
    assert spec is not None and spec.loader is not None
    tool = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = tool
    spec.loader.exec_module(tool)
    assert tool.main(["--check"]) == 0, "run: uv run python scripts/freecad_catalog.py"


# ---------------------------------------------------------------------- values


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("", None),
        ("  ", None),
        ("2", 2.0),
        ("-1.5e-3", -1.5e-3),
        ("1050 kg/m^3", "1050 kg/m^3"),
        ("37 degC", "37 degC"),
        ("5e-4 1/s", "5e-4 1/s"),
        ("0.0005 1/s", "0.0005 1/s"),
        ("3617 J/(kg*K)", "3617 J/(kg*K)"),
        ("300 + 10*x[1/m]", {"expression": "300 + 10*x[1/m]"}),
        ("2*x", {"expression": "2*x"}),
        ("1e5[W/m^3]*(1 - x/0.1[m])", {"expression": "1e5[W/m^3]*(1 - x/0.1[m])"}),
        ("[1 m/s, 0 m/s]", ["1 m/s", "0 m/s"]),
        ("[[1, 0], [0, 2]]", [[1.0, 0.0], [0.0, 2.0]]),
        (
            "[-50*diff(u, x), f(y, z)]",
            [{"expression": "-50*diff(u, x)"}, {"expression": "f(y, z)"}],
        ),
    ],
)
def test_setting_values(text: str, value: Any) -> None:
    assert setting_value(text) == value


# ---------------------------------------------------------------------- bioheat


def test_a_bioheat_object_turns_the_heat_physics_into_pennes(fc: Any) -> None:
    result = _bioheat(fc, MetabolicHeat="700 W/m^3")
    assert result.ok, result.errors
    assert result.physics == ("bioheat",)
    assert result.modules == (("bio", "bioheat"),)
    assert result.describe() == "Omphys physics: bioheat (bioheat)"
    document = result.model["physics"]["bioheat"]
    assert document["type"] == "bioheat"
    assert document["parameters"] == {
        "blood_density": "1050 kg/m^3",
        "blood_heat_capacity": "3617 J/(kg*K)",
        "arterial_temperature": "37 degC",
    }
    assert "options" not in document  # the defaults are not written
    assert document["boundary_conditions"] == [
        {"type": "temperature", "boundaries": ["Skin"], "temperature": "307.15 K"}
    ]
    properties = result.model["materials"]["MaterialSolid"]["properties"]
    assert properties["blood_perfusion_rate"] == "5e-4 1/s"
    assert properties["metabolic_heat"] == "700 W/m^3"
    assert properties["thermal_conductivity"] == "237 W/m/K"


def test_a_missing_blood_parameter_is_an_error(fc: Any) -> None:
    result = _bioheat(fc, ArterialTemperature="")
    assert any("ArterialTemperature is required" in e for e in result.errors)


def test_the_material_card_overrides_the_tissue_value(fc: Any) -> None:
    box = fc.Part(count=2)
    muscle = fc.material("Muscle", [(box, ("Solid1",))])
    fat = fc.material("Fat", [(box, ("Solid2",))])
    fat.Material = {**fat.Material, "BloodPerfusionRate": "1e-4 1/s"}
    muscle.Material = {**muscle.Material, "metabolic_heat": "500 W/m^3"}
    result = translate([fc.mesh(box), muscle, fat, physics("bioheat", **BLOOD)], fc.solver())
    assert result.ok, result.errors
    materials = result.model["materials"]
    assert materials["Fat"]["properties"]["blood_perfusion_rate"] == "1e-4 1/s"
    assert materials["Muscle"]["properties"]["blood_perfusion_rate"] == "5e-4 1/s"
    assert materials["Muscle"]["properties"]["metabolic_heat"] == "500 W/m^3"
    assert "metabolic_heat" not in materials["Fat"]["properties"]


def test_a_tissue_without_perfusion_is_an_error(fc: Any) -> None:
    result = _bioheat(fc, BloodPerfusionRate="")
    assert any("has no blood_perfusion_rate" in e for e in result.errors)


def test_damage_and_sar_with_the_physics_on_some_materials(fc: Any) -> None:
    box = fc.Part(count=2)
    tumour = fc.material("Tumour", [(box, ("Solid1",))])
    rest = fc.material(
        "Rest", [(box, ("Solid2",))], card={"Name": "Steel", "ThermalConductivity": "50 W/m/K"}
    )
    tissue = physics(
        "bioheat",
        **BLOOD,
        ThermalDamage="arrhenius",
        DamageFrequencyFactor="3.1e98 1/s",
        DamageActivationEnergy="628 kJ/mol",
        SpecificAbsorptionRate="20 W/kg",
    )
    tissue.References = [(box, ("Solid1",))]
    result = translate([fc.mesh(box), tumour, rest, tissue], fc.solver())
    assert result.ok, result.errors
    document = result.model["physics"]["bioheat"]
    assert document["regions"] == ["Tumour"]
    assert document["options"] == {"thermal_damage": "arrhenius"}
    assert document["sources"] == [
        {
            "type": "specific_absorption_rate",
            "regions": ["Tumour"],
            "specific_absorption_rate": "20 W/kg",
        }
    ]
    properties = result.model["materials"]["Tumour"]["properties"]
    assert properties["density"] == "2700 kg/m^3"  # the SAR needs it
    assert properties["damage_frequency_factor"] == "3.1e98 1/s"
    assert "blood_perfusion_rate" not in result.model["materials"]["Rest"]["properties"]


def test_a_bad_option_is_an_error(fc: Any) -> None:
    result = _bioheat(fc, ThermalDamage="lethal")
    assert any("ThermalDamage 'lethal'" in e for e in result.errors)


def test_two_bioheat_objects_are_an_error(fc: Any) -> None:
    result = _bioheat(fc, physics("bioheat", "Second", **BLOOD))
    assert any("Only one bioheat physics" in e for e in result.errors)


def test_bioheat_is_the_heat_physics_of_joule_heating(fc: Any) -> None:
    box = fc.Part()
    material = fc.material()
    material.Material = {**material.Material, "ElectricalConductivity": "0.5 S/m"}
    members = [
        fc.mesh(box),
        material,
        fc.temperature("Skin", [(box, ("Face3",))], 310.15),
        fc.potential("Electrode", [(box, ("Face1",))], 10.0),
        fc.potential("Ground", [(box, ("Face2",))], 0.0),
        physics("bioheat", **BLOOD),
    ]
    result = translate(members, fc.solver())
    assert result.ok, result.errors
    assert result.physics == ("bioheat", "electric")
    assert result.model["couplings"]["joule"]["physics"] == {
        "electric": "electric",
        "heat": "bioheat",
    }


def test_bioheat_is_ignored_when_the_solver_forces_another_physics(fc: Any) -> None:
    result = _bioheat(fc, fc.fixed("Fixed", []), solver=fc.solver(Physics="solid"))
    assert "bioheat" not in result.model["physics"]
    assert result.modules == ()


# ---------------------------------------------------------------------- pde


def _pde(fc: Any, *extra: Any, solver: Any = None, **values: Any) -> Translation:
    box = fc.Part()
    given = {
        "Unit": "K",
        "SourceUnit": "W/m^3",
        "Diffusion": "50 W/(m*K)",
        "Source": "1e5 W/m^3",
        **values,
    }
    poisson = physics("pde", "Poisson", **given)
    members = [
        fc.mesh(box),
        poisson,
        boundary("Left", [(box, ("Face1",))], Value="0 K"),
        boundary("Right", [(box, ("Face2",))], Kind="flux", Value="1000 W/m^2"),
        *extra,
    ]
    return translate(members, solver or fc.solver())


def test_a_pde_object_writes_its_equation_and_conditions(fc: Any) -> None:
    result = _pde(fc)
    assert result.ok, result.errors
    assert result.physics == ("Poisson",)
    assert result.modules == (("pde", "pde"),)
    assert "materials" not in result.model  # a pde alone needs none
    assert result.model["geometry"]["regions"] == ["domain"]
    assert result.groups[0].remaining  # the region takes every solid
    assert result.model["physics"]["Poisson"] == {
        "type": "pde",
        "equation": {
            "form": "coefficient",
            "field": "u",
            "unit": "K",
            "source_unit": "W/m^3",
            "coefficients": {"diffusion": "50 W/(m*K)", "source": "1e5 W/m^3"},
        },
        "boundary_conditions": [
            {"type": "dirichlet", "boundaries": ["Left"], "u": "0 K"},
            {"type": "flux", "boundaries": ["Right"], "flux": "1000 W/m^2"},
        ],
    }


def test_the_general_form_takes_a_flux_vector_and_warns_on_other_forms(fc: Any) -> None:
    result = _pde(
        fc,
        Form="general",
        Diffusion="",
        Convection="[1 m/s, 0, 0]",
        Flux="[-50[W/(m*K)]*diff(u, x), -50[W/(m*K)]*diff(u, y), -50[W/(m*K)]*diff(u, z)]",
    )
    assert result.ok, result.errors
    coefficients = result.model["physics"]["Poisson"]["equation"]["coefficients"]
    assert coefficients["flux"][0] == {"expression": "-50[W/(m*K)]*diff(u, x)"}
    assert "convection" not in coefficients
    assert any("Convection belongs to the coefficient form" in w for w in result.warnings)


def test_a_transient_pde_writes_its_initial_value(fc: Any) -> None:
    result = _pde(fc, InitialValue="300 K", Damping="1e6 J/(m^3*K)")
    assert result.model["physics"]["Poisson"]["initial"] == {"u": "300 K"}


def test_with_two_pdes_a_condition_must_name_its_physics(fc: Any) -> None:
    result = _pde(fc, physics("pde", "Other", Diffusion="1"))
    assert any("several pde physics" in e for e in result.errors)


def test_a_condition_linked_to_its_physics(fc: Any) -> None:
    box = fc.Part()
    first = physics("pde", "First", Diffusion="1", Field="a")
    second = physics("pde", "Second", Diffusion="1", Field="b")
    members = [
        fc.mesh(box),
        first,
        second,
        boundary("A0", [(box, ("Face1",))], Value="1", Physics=first),
        boundary("B0", [(box, ("Face2",))], Value="2", Physics=second),
    ]
    result = translate(members, fc.solver())
    assert result.ok, result.errors
    assert result.model["physics"]["First"]["boundary_conditions"][0]["a"] == 1.0
    assert result.model["physics"]["Second"]["boundary_conditions"][0]["b"] == 2.0


def test_a_dirichlet_condition_needs_a_value(fc: Any) -> None:
    box = fc.Part()
    members = [fc.mesh(box), physics("pde", Diffusion="1"), boundary("L", [(box, ("Face1",))])]
    result = translate(members, fc.solver())
    assert any("needs a Value" in e for e in result.errors)


def test_a_condition_without_a_pde_is_ignored(fc: Any) -> None:
    box = fc.Part()
    members = [fc.mesh(box), fc.material(), boundary("L", [(box, ("Face1",))], Value="1")]
    result = translate(members, fc.solver())
    assert result.ok
    assert any("needs a pde physics" in w for w in result.warnings)
    assert "L" not in result.model["geometry"].get("boundaries", [])


def test_a_pde_with_heat_transfer_and_a_taken_label(fc: Any) -> None:
    result = _pde(fc, fc.material(), fc.temperature("Hot", [(fc.Part(), ("Face3",))]))
    assert result.physics == ("heat", "Poisson")
    clash = _pde(
        fc,
        physics("pde", "heat", Diffusion="1", Field="w"),
        fc.material(),
        fc.temperature("Hot", [(fc.Part(), ("Face3",))]),
    )
    assert any("'heat' is taken" in e for e in clash.errors)


# ---------------------------------------------------------------------- ExtraYaml


def test_extra_yaml_merges_into_the_model(fc: Any) -> None:
    solver = fc.solver(
        ExtraYaml=[
            "probes:",
            "  middle: {point: [50 mm, 10 mm, 10 mm]}",
            "physics:",
            "  bioheat: {options: {damage_field: cellwise}}",
            "output: null",
        ]
    )
    result = _bioheat(fc, solver=solver)
    assert result.ok, result.errors
    assert result.model["probes"] == {"middle": {"point": ["50 mm", "10 mm", "10 mm"]}}
    assert result.model["physics"]["bioheat"]["options"] == {"damage_field": "cellwise"}
    assert result.model["physics"]["bioheat"]["type"] == "bioheat"  # kept
    assert "output" not in result.model
    assert result.extra == ("probes", "physics.bioheat.options", "output (removed)")
    assert "ExtraYaml: probes" in result.describe()


def test_extra_yaml_may_add_a_module_physics(fc: Any) -> None:
    box = fc.Part()
    extra = ["physics: {w: {type: pde, equation: {field: w, coefficients: {diffusion: 1}}}}"]
    result = translate([fc.mesh(box), fc.material()], fc.solver(ExtraYaml=extra))
    assert result.modules == (("pde", "pde"),)


def test_extra_yaml_that_is_not_a_mapping_is_an_error(fc: Any) -> None:
    result = _bioheat(fc, solver=fc.solver(ExtraYaml=["- a list"]))
    assert any("Solver ExtraYaml: expected a mapping" in e for e in result.errors)
    broken = _bioheat(fc, solver=fc.solver(ExtraYaml=["probes: [a"]))
    assert any("not valid YAML" in e for e in broken.errors)


def test_extra_yaml_without_pyyaml_reads_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "yaml", None)
    assert extra_yaml.parse('{"probes": {"p": {"point": ["0 m"]}}}') == {
        "probes": {"p": {"point": ["0 m"]}}
    }
    with pytest.raises(extra_yaml.ExtraYamlError, match="must be JSON"):
        extra_yaml.parse("probes: {}")


# ---------------------------------------------------------------------- Omphys validates


def test_omphys_accepts_the_bioheat_and_pde_models(fc: Any, tmp_path: Path) -> None:
    api = pytest.importorskip("omphys.interfaces.api")
    pytest.importorskip("omphys_bio")
    pytest.importorskip("omphys_pde")
    transient = fc.solver(AnalysisType="Transient", EndTime="600 s", TimeStep="60 s")
    cases = {
        "bioheat": _bioheat(
            fc,
            fc.initial(310.15),
            solver=transient,
            ThermalDamage="arrhenius",
            DamageFrequencyFactor="3.1e98 1/s",
            DamageActivationEnergy="628 kJ/mol",
            SpecificAbsorptionRate="10 W/kg",
            MetabolicHeat="700 W/m^3",
        ),
        "coefficient": _pde(fc),
        "general": _pde(
            fc,
            Form="general",
            Diffusion="",
            Flux="[-50[W/(m*K)]*diff(u, x), -50[W/(m*K)]*diff(u, y), -50[W/(m*K)]*diff(u, z)]",
        ),
    }
    for name, result in cases.items():
        assert result.ok, (name, result.errors)
        report = api.validate_text(dump_yaml(result.model), tmp_path, origin=name)
        assert report.ok, (name, [str(p) for p in report.problems])


# ---------------------------------------------------------------------- the engine's modules

MODULES_OUTPUT = """\
ok  electric       0.1.0      physics      Electric currents in conductors
ok  heat           0.1.0      physics      Heat transfer
ok  pde            0.1.0      physics      A scalar PDE
Physics interfaces:
    electric_currents              solves electric_potential [V]
    heat_transfer                  solves temperature [K]
    pde                            configured by the model (equation block)
Coupling interfaces:
    joule_heating                  Joule (resistive) heating
      role heat: a physics that solves temperature [K]
"""


def test_engine_physics_reads_omphys_modules() -> None:
    lines = MODULES_OUTPUT.splitlines()
    assert check.engine_physics(lines) == {"electric_currents", "heat_transfer", "pde"}
    assert check.missing_modules((("pde", "pde"),), lines) == []
    (error,) = check.missing_modules((("bio", "bioheat"),), lines)
    assert "has no physics bioheat (module bio, package omphys-bio)" in error
    assert "with Omphys 1.0.0" in error


class _Process:
    def __init__(self, lines: list[str], code: int = 0) -> None:
        self.stdout = iter(lines)
        self.returncode = code
        self.pid = 1

    def wait(self, timeout: float | None = None) -> int:
        return self.returncode

    def poll(self) -> int:
        return self.returncode

    def terminate(self) -> None:
        pass

    def kill(self) -> None:
        pass


def _check_task(fc: Any, tmp_path: Path, members: list[Any]) -> Any:
    solver = fc.solver()
    analysis = SimpleNamespace(Label="Tissue", Group=[*members, solver])
    solver.getParentGroup = lambda: analysis
    task = tasks.Check()
    task.solver = solver
    task.directory = str(tmp_path)
    task.run()
    return task


def _engine(monkeypatch: pytest.MonkeyPatch, output: str, code: int = 0) -> list[Any]:
    commands: list[Any] = []

    def fake(command: list[str], **kwargs: Any) -> _Process:
        commands.append(command)
        return _Process([line + "\n" for line in output.splitlines()], code)

    monkeypatch.setattr(subprocess, "Popen", fake)
    monkeypatch.setattr(tasks, "runner_settings", lambda: (RunnerConfig(mode="native"), None))
    return commands


def test_check_fails_when_the_engine_lacks_bio(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = _engine(monkeypatch, MODULES_OUTPUT)
    box = fc.Part()
    task = _check_task(fc, tmp_path, [fc.mesh(box), fc.material(), physics("bioheat", **BLOOD)])
    assert task.failed
    assert commands == [["omphys", "modules"]]
    status = "".join(task.status)
    assert "Error: the Omphys engine has no physics bioheat" in status


def test_check_passes_when_the_engine_has_bio(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = MODULES_OUTPUT.replace(
        "    electric_currents", "    bioheat   solves temperature [K]\n    electric_currents"
    )
    _engine(monkeypatch, output)
    box = fc.Part()
    task = _check_task(fc, tmp_path, [fc.mesh(box), fc.material(), physics("bioheat", **BLOOD)])
    assert not task.failed, "".join(task.status)


def test_check_does_not_ask_the_engine_without_module_physics(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = _engine(monkeypatch, "")
    box = fc.Part()
    task = _check_task(fc, tmp_path, [fc.mesh(box), fc.material()])
    assert not task.failed
    assert commands == []


def test_check_goes_on_when_omphys_modules_does_not_answer(
    fc: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _engine(monkeypatch, "boom", code=2)
    box = fc.Part()
    task = _check_task(fc, tmp_path, [fc.mesh(box), physics("pde", Diffusion="1")])
    assert not task.failed
    assert "did not answer" in "".join(task.status)


# ---------------------------------------------------------------------- the run summary


def test_the_summary_shows_the_lesion_volume_at_the_last_instant() -> None:
    entries = [
        {
            "physics": "bioheat",
            "name": "lesion_volume",
            "unit": "m**3",
            "region": region,
            "value": value,
            "time": time,
            "study": "main",
            "step": 0,
        }
        for time, values in ((60.0, (0.0, 0.0)), (600.0, (4e-5, 4e-5)))
        for region, value in zip(("MaterialSolid", None), values, strict=True)
    ]
    text = manifest_summary({"region_quantities": entries})
    assert "Region quantities" in text
    assert "bioheat.lesion_volume in MaterialSolid: 4e-05 m**3 (main, step 0, t = 600 s)" in text
    assert "bioheat.lesion_volume in all regions: 4e-05 m**3" in text
    assert "t = 60 s" not in text


def test_the_object_commands_follow_check_engine_in_the_solve_menu() -> None:
    from omphys_freecad import commands, object_commands

    entries = object_commands.ObjectsManipulator().modifyMenuBar()
    assert [e["insert"] for e in entries] == list(object_commands.COMMANDS)
    assert entries[0]["menuItem"] == commands.CHECK_COMMAND_NAME
    assert [e["menuItem"] for e in entries[1:]] == list(object_commands.COMMANDS)[:-1]
    resources = object_commands.AddBioheatCommand().GetResources()
    assert resources["MenuText"] == "Omphys physics: bioheat"


def test_the_weak_form_writes_its_terms(fc: Any, tmp_path: Path) -> None:
    weak = "[-50[W/(m*K)]*inner(grad(u), grad(test(u))), 1e5[W/m^3]*test(u)]"
    result = _pde(fc, Form="weak", Diffusion="", Source="", Weak=weak)
    assert result.ok, result.errors
    equation = result.model["physics"]["Poisson"]["equation"]
    assert equation["weak"] == [
        {"expression": "-50[W/(m*K)]*inner(grad(u), grad(test(u)))"},
        {"expression": "1e5[W/m^3]*test(u)"},
    ]
    assert equation["coefficients"] == {}
    missing = _pde(fc, Form="weak", Diffusion="", Source="")
    assert any("the weak form needs Weak" in e for e in missing.errors)
    ignored = _pde(fc, Weak=weak)
    assert any("Weak belongs to the weak form" in w for w in ignored.warnings)
    api = pytest.importorskip("omphys.interfaces.api")
    pytest.importorskip("omphys_pde")
    report = api.validate_text(dump_yaml(result.model), tmp_path, origin="weak")
    assert report.ok, [str(p) for p in report.problems]


@pytest.mark.parametrize(
    ("more", "warned"),
    [
        ("", True),
        (", discretization: {quadrature_degree: 4}", True),
        (", discretization: {degree: 1}", False),
    ],
)
def test_a_solid_of_extra_yaml_without_a_degree_is_warned_of(
    fc: Any, more: str, warned: bool
) -> None:
    extra = [f"physics: {{pad: {{type: solid_mechanics{more}}}}}"]
    result = _bioheat(fc, solver=fc.solver(ExtraYaml=extra))
    said = [text for text in result.warnings if "ExtraYaml: the solid pad" in text]
    assert bool(said) is warned
    assert all("has 2" in text and "it had 1" in text for text in said)


def test_extra_yaml_that_says_its_own_version_is_not_warned_of(fc: Any) -> None:
    extra = ["schema_version: 1", "physics: {pad: {type: solid_mechanics}}"]
    result = _bioheat(fc, solver=fc.solver(ExtraYaml=extra))
    assert not any("ExtraYaml: the solid" in text for text in result.warnings)

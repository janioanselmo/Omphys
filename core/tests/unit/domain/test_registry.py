import pytest

from omphys.domain.modules import ModuleKind, ModuleManifest, ModuleRegistry
from omphys.domain.shared import InvariantViolationError


def manifest(name: str, kind: ModuleKind, *depends_on: str) -> ModuleManifest:
    return ModuleManifest(
        name=name,
        version="0.1.0",
        kind=kind,
        core_compatibility=">=0.1",
        depends_on=depends_on,
    )


HEAT = manifest("heat", ModuleKind.PHYSICS)
ELECTRIC = manifest("electric", ModuleKind.PHYSICS)
MULTIPHYSICS = manifest("multiphysics", ModuleKind.COUPLING, "heat", "electric")
BIO = manifest("bio", ModuleKind.APPLICATION, "heat", "multiphysics")


def registry_with(*manifests: ModuleManifest) -> ModuleRegistry:
    registry = ModuleRegistry()
    for item in manifests:
        registry.register(item)
    return registry


def test_register_and_get() -> None:
    registry = registry_with(HEAT)
    assert "heat" in registry
    assert len(registry) == 1
    assert registry.get("heat") is HEAT


def test_modules_are_sorted_by_name() -> None:
    registry = registry_with(HEAT, BIO, ELECTRIC, MULTIPHYSICS)
    assert [m.name for m in registry.modules] == ["bio", "electric", "heat", "multiphysics"]


def test_rejects_duplicate_names() -> None:
    registry = registry_with(HEAT)
    with pytest.raises(InvariantViolationError, match="already registered"):
        registry.register(HEAT)


def test_consistent_dependencies_have_no_problems() -> None:
    assert registry_with(HEAT, ELECTRIC, MULTIPHYSICS, BIO).dependency_problems() == []


def test_reports_missing_dependency() -> None:
    problems = registry_with(HEAT, MULTIPHYSICS).dependency_problems()
    assert len(problems) == 1
    assert problems[0].module == "multiphysics"
    assert "'electric'" in problems[0].message


def test_coupling_cannot_depend_on_application() -> None:
    bad = manifest("joule", ModuleKind.COUPLING, "bio")
    problems = registry_with(HEAT, ELECTRIC, MULTIPHYSICS, BIO, bad).dependency_problems()
    assert [(p.module, "application module" in p.message) for p in problems] == [("joule", True)]


def test_application_cannot_depend_on_application() -> None:
    other = manifest("oncology", ModuleKind.APPLICATION, "bio")
    problems = registry_with(HEAT, ELECTRIC, MULTIPHYSICS, BIO, other).dependency_problems()
    assert [p.module for p in problems] == ["oncology"]

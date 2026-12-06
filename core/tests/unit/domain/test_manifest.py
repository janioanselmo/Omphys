import pytest

from omphys.domain.modules import ModuleKind, ModuleManifest
from omphys.domain.shared import InvariantViolationError


def make(**overrides: object) -> ModuleManifest:
    fields: dict[str, object] = {
        "name": "heat",
        "version": "0.1.0",
        "kind": ModuleKind.PHYSICS,
        "core_compatibility": ">=0.1,<0.2",
    }
    fields.update(overrides)
    return ModuleManifest(**fields)  # type: ignore[arg-type]


def test_valid_manifest() -> None:
    manifest = make(physics=("heat_transfer",))
    assert manifest.name == "heat"
    assert manifest.physics == ("heat_transfer",)


@pytest.mark.parametrize("name", ["", "Heat", "1heat", "heat-transfer", "heat transfer"])
def test_rejects_bad_names(name: str) -> None:
    with pytest.raises(InvariantViolationError, match="invalid module name"):
        make(name=name)


@pytest.mark.parametrize("version", ["1", "1.0", "v1.0.0", "one"])
def test_rejects_bad_versions(version: str) -> None:
    with pytest.raises(InvariantViolationError, match="invalid version"):
        make(version=version)


@pytest.mark.parametrize("version", ["0.1.0", "1.2.3rc1", "1.2.3-dev.4", "1.2.3+local"])
def test_accepts_semver_like_versions(version: str) -> None:
    assert make(version=version).version == version


def test_requires_core_compatibility() -> None:
    with pytest.raises(InvariantViolationError, match="core_compatibility"):
        make(core_compatibility="  ")


def test_physics_module_cannot_depend_on_modules() -> None:
    with pytest.raises(InvariantViolationError, match="must not depend"):
        make(depends_on=("electric",))


def test_cannot_depend_on_itself() -> None:
    with pytest.raises(InvariantViolationError, match="itself"):
        make(name="bio", kind=ModuleKind.APPLICATION, depends_on=("bio",))


def test_rejects_duplicate_dependencies() -> None:
    with pytest.raises(InvariantViolationError, match="more than once"):
        make(name="bio", kind=ModuleKind.APPLICATION, depends_on=("heat", "heat"))


def test_manifest_is_immutable() -> None:
    manifest = make()
    with pytest.raises(AttributeError):
        manifest.name = "other"  # type: ignore[misc]

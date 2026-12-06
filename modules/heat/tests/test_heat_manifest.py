from importlib.metadata import entry_points

from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules
from omphys_heat import MANIFEST


def test_manifest_describes_a_physics_module() -> None:
    assert MANIFEST.name == "heat"
    assert MANIFEST.kind is ModuleKind.PHYSICS
    assert "heat_transfer" in MANIFEST.physics


def test_entry_point_is_published() -> None:
    names = {ep.name for ep in entry_points(group="omphys.modules")}
    assert "heat" in names


def test_core_sees_the_module_without_problems() -> None:
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["heat"].ok, statuses["heat"].problems

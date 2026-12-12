from importlib.metadata import entry_points

from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules
from omphys_electric import MANIFEST


def test_manifest_describes_a_physics_module() -> None:
    assert MANIFEST.name == "electric"
    assert MANIFEST.kind is ModuleKind.PHYSICS
    assert MANIFEST.physics == ("electric_currents", "electrostatics")
    assert not MANIFEST.depends_on


def test_entry_point_is_published() -> None:
    names = {ep.name for ep in entry_points(group="omphys.modules")}
    assert "electric" in names


def test_core_sees_the_module_without_problems() -> None:
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["electric"].ok, statuses["electric"].problems

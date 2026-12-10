from importlib.metadata import entry_points

from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules
from omphys_bio import MANIFEST


def test_manifest_describes_an_application_module_on_heat() -> None:
    assert MANIFEST.name == "bio"
    assert MANIFEST.kind is ModuleKind.APPLICATION
    assert MANIFEST.physics == ("bioheat",)
    assert MANIFEST.depends_on == ("heat",)


def test_entry_points_are_published() -> None:
    assert "bio" in {ep.name for ep in entry_points(group="omphys.modules")}
    assert "bioheat" in {ep.name for ep in entry_points(group="omphys.physics")}
    assert "bioheat" in {ep.name for ep in entry_points(group="omphys.fenicsx")}


def test_core_sees_the_module_without_problems() -> None:
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["bio"].ok, statuses["bio"].problems

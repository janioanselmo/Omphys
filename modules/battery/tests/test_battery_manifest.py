from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules
from omphys_battery import MANIFEST, __version__


def test_manifest_describes_an_application_on_heat() -> None:
    assert MANIFEST.name == "battery"
    assert MANIFEST.kind is ModuleKind.APPLICATION
    assert MANIFEST.version == __version__
    assert MANIFEST.depends_on == ("heat",)


def test_core_sees_the_module_without_problems() -> None:
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["battery"].ok, statuses["battery"].problems

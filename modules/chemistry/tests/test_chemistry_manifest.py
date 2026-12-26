from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules
from omphys_chemistry import MANIFEST, __version__


def test_manifest_describes_a_coupling_module() -> None:
    assert MANIFEST.name == "chemistry"
    assert MANIFEST.kind is ModuleKind.COUPLING
    assert MANIFEST.version == __version__
    assert MANIFEST.couplings == ("reactions",)
    assert MANIFEST.depends_on == ("species", "heat")


def test_core_sees_the_module_without_problems() -> None:
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["chemistry"].ok, statuses["chemistry"].problems

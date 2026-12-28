from importlib.metadata import entry_points

from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules
from omphys_rf import MANIFEST


def test_manifest_describes_a_physics_module() -> None:
    assert MANIFEST.name == "rf"
    assert MANIFEST.kind is ModuleKind.PHYSICS
    assert MANIFEST.physics == ("electromagnetic_waves", "cavity_modes")
    assert not MANIFEST.depends_on


def test_core_sees_the_module_without_problems() -> None:
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["rf"].ok, statuses["rf"].problems


def test_formulation_is_published_without_the_engine() -> None:
    from omphys_rf.infrastructure.fenicsx import WAVES_FENICSX

    [ep] = [
        ep for ep in entry_points(group="omphys.fenicsx") if ep.name == "electromagnetic_waves"
    ]
    assert ep.load() is WAVES_FENICSX

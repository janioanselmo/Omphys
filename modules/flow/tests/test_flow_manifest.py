from importlib.metadata import entry_points

from omphys.domain.modules import ModuleKind
from omphys.interfaces.api import installed_modules
from omphys_flow import MANIFEST


def test_manifest_describes_a_physics_module() -> None:
    assert MANIFEST.name == "flow"
    assert MANIFEST.kind is ModuleKind.PHYSICS
    assert MANIFEST.physics == ("laminar_flow",)
    assert not MANIFEST.depends_on


def test_core_sees_the_module_without_problems() -> None:
    statuses = {s.manifest.name: s for s in installed_modules().statuses if s.manifest}
    assert statuses["flow"].ok, statuses["flow"].problems


def test_formulation_is_published_without_the_engine() -> None:
    from omphys_flow.infrastructure.fenicsx import FLOW_FENICSX

    [ep] = [ep for ep in entry_points(group="omphys.fenicsx") if ep.name == "laminar_flow"]
    assert ep.load() is FLOW_FENICSX
    assert FLOW_FENICSX.supports_axisymmetric

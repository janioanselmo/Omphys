from dataclasses import dataclass, field

from omphys.application.ports import DiscoveredModule
from omphys.application.use_cases import list_modules
from omphys.domain.modules import ModuleKind, ModuleManifest


def manifest(name: str, kind: ModuleKind = ModuleKind.PHYSICS, *deps: str) -> ModuleManifest:
    return ModuleManifest(
        name=name, version="0.1.0", kind=kind, core_compatibility=">=0.1", depends_on=deps
    )


@dataclass
class FakeSource:
    found: list[DiscoveredModule] = field(default_factory=list)

    def discover(self) -> list[DiscoveredModule]:
        return self.found


def test_empty_source() -> None:
    report = list_modules(FakeSource())
    assert report.statuses == ()
    assert report.ok


def test_lists_modules_sorted_and_ok() -> None:
    source = FakeSource(
        [DiscoveredModule("b", manifest("solid")), DiscoveredModule("a", manifest("heat"))]
    )
    report = list_modules(source)
    assert [s.manifest.name for s in report.statuses if s.manifest] == ["heat", "solid"]
    assert report.ok


def test_failed_load_is_reported_last() -> None:
    source = FakeSource(
        [
            DiscoveredModule("broken = x:y", None, ("failed to load: boom",)),
            DiscoveredModule("a", manifest("heat")),
        ]
    )
    report = list_modules(source)
    assert [s.origin for s in report.statuses] == ["a", "broken = x:y"]
    assert not report.statuses[-1].ok
    assert not report.ok


def test_dependency_and_source_problems_are_merged() -> None:
    bio = manifest("bio", ModuleKind.APPLICATION, "heat")
    source = FakeSource([DiscoveredModule("bio-ep", bio, ("requires core >=9",))])
    (status,) = list_modules(source).statuses
    assert status.problems == (
        "requires core >=9",
        "requires module 'heat', which is not installed",
    )
    assert not status.ok


def test_duplicate_module_name_is_reported() -> None:
    source = FakeSource(
        [DiscoveredModule("one", manifest("heat")), DiscoveredModule("two", manifest("heat"))]
    )
    report = list_modules(source)
    assert [s.ok for s in report.statuses] == [True, False]
    assert "already registered" in report.statuses[1].problems[0]

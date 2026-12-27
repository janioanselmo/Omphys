from dataclasses import dataclass, field

from omphys.application.ports import DiscoveredModule
from omphys.application.use_cases import list_interfaces, list_modules
from omphys.domain.cosimulation import CoSimulationType
from omphys.domain.coupling import CouplingInterface, CouplingRole, RoleField
from omphys.domain.modules import ModuleKind, ModuleManifest
from omphys.domain.physics import FieldVariable, PhysicsInterface
from omphys.domain.shared import Identifier, UnknownEntityError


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


# ----------------------------------------------------------------------------- interfaces


@dataclass
class FakeCatalog:
    """A physics or coupling catalog: loaded interfaces, and names that fail to load."""

    loaded: dict[str, object] = field(default_factory=dict)
    broken: tuple[str, ...] = ()

    def names(self) -> tuple[str, ...]:
        return tuple(sorted([*self.loaded, *self.broken]))

    def get(self, name: str):  # type: ignore[no-untyped-def]
        if name in self.broken:
            raise UnknownEntityError(f"{name!r} failed to load")
        return self.loaded[name]


def _physics(name: str) -> PhysicsInterface:
    return PhysicsInterface(Identifier(name), (FieldVariable(Identifier("temperature"), "K"),))


def _coupling() -> CouplingInterface:
    return CouplingInterface(
        Identifier("joule_heating"),
        (
            CouplingRole(Identifier("electric"), (FieldVariable(Identifier("phi"), "V"),)),
            CouplingRole(
                Identifier("heat"),
                (FieldVariable(Identifier("temperature"), "K"),),
                residual_unit="W/m^3",
            ),
        ),
        writes=(Identifier("heat"),),
        reads=(RoleField(Identifier("electric"), Identifier("phi")),),
    )


def test_interfaces_lists_physics_and_couplings() -> None:
    physics = FakeCatalog({"heat_transfer": _physics("heat_transfer")})
    couplings = FakeCatalog({"joule_heating": _coupling()})
    report = list_interfaces(physics, couplings)  # type: ignore[arg-type]
    assert [str(p.name) for p in report.physics] == ["heat_transfer"]
    assert [str(c.name) for c in report.couplings] == ["joule_heating"]
    assert report.ok


def test_interfaces_report_one_problem_per_broken_entry_point() -> None:
    physics = FakeCatalog({"heat_transfer": _physics("heat_transfer")}, ("broken",))
    couplings = FakeCatalog({}, ("bad_coupling",))
    report = list_interfaces(physics, couplings)  # type: ignore[arg-type]
    assert [str(p.name) for p in report.physics] == ["heat_transfer"]
    assert report.couplings == ()
    assert report.problems == ("'broken' failed to load", "'bad_coupling' failed to load")
    assert not report.ok


def test_the_kinds_of_co_simulation_are_listed_too() -> None:
    class Kinds:
        def cosimulation_names(self) -> tuple[str, ...]:
            return ("bad", "good")

        def cosimulation(self, name: str) -> CoSimulationType:
            if name == "bad":
                raise UnknownEntityError("'bad' failed to load")
            return CoSimulationType(name, dict)

    empty = FakeCatalog({}, ())
    report = list_interfaces(empty, empty, Kinds())  # type: ignore[arg-type]
    assert [kind.name for kind in report.co_simulations] == ["good"]
    assert report.problems == ("'bad' failed to load",)

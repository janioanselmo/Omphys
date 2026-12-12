"""Benchmark cases, checks and tolerances (ADR 0047) and the manifest's ``benchmarks`` entry."""

from __future__ import annotations

import pytest

from omphys.domain.benchmarks import BenchmarkCase, CaseKind, Check, Tolerance
from omphys.domain.modules import ModuleKind, ModuleManifest
from omphys.domain.shared import InvariantViolationError, Quantity


def _check(name: str = "t", **changes: object) -> Check:
    values: dict[str, object] = {
        "name": name,
        "table": "probes",
        "where": (("probe", "centre"),),
        "key": "value",
        "tolerance": Tolerance(absolute=1e-3),
        "expected": Quantity.parse("300 K"),
    }
    values.update(changes)
    return Check(**values)  # type: ignore[arg-type]


def test_tolerance_adds_its_absolute_and_relative_parts() -> None:
    tolerance = Tolerance(absolute=0.1, relative=0.01)
    assert tolerance.bound(-20.0) == pytest.approx(0.3)
    assert tolerance.accepts(20.29, 20.0)
    assert not tolerance.accepts(20.31, 20.0)


@pytest.mark.parametrize("parts", [(0.0, 0.0), (-1.0, 0.0), (0.0, -0.1)])
def test_tolerance_must_be_positive_somewhere(parts: tuple[float, float]) -> None:
    with pytest.raises(InvariantViolationError):
        Tolerance(*parts)


def test_check_matches_an_entry_with_every_key() -> None:
    check = _check(where=(("probe", "centre"), ("study", "steady")))
    assert check.matches({"probe": "centre", "study": "steady", "value": 1.0})
    assert not check.matches({"probe": "centre", "study": "warm_up"})
    assert not check.matches({"probe": "centre"})
    assert check.describe() == "probes[probe=centre, study=steady].value"


def test_check_selects_a_total_with_none() -> None:
    check = _check(table="region_quantities", where=(("region", None),))
    assert check.matches({"region": None, "value": 1.0})
    assert "region=total" in check.describe()


def test_check_needs_a_known_table_and_one_reference() -> None:
    with pytest.raises(InvariantViolationError, match="unknown table"):
        _check(table="nodes")
    with pytest.raises(InvariantViolationError, match="either"):
        _check(expected_from="t_ref")
    with pytest.raises(InvariantViolationError, match="either"):
        _check(expected=None)
    with pytest.raises(InvariantViolationError, match="invalid check name"):
        _check(name="two words")


def test_run_case_needs_checks_and_convergence_case_none() -> None:
    with pytest.raises(InvariantViolationError, match="at least one check"):
        BenchmarkCase("a", "a.yaml")
    with pytest.raises(InvariantViolationError, match="rates"):
        BenchmarkCase("a", "a.yaml", CaseKind.CONVERGENCE, checks=(_check(),))
    assert BenchmarkCase("a", "a.yaml", CaseKind.CONVERGENCE).rate_tolerance == 0.25


def test_case_rejects_repeated_checks_and_reference_values_without_a_file() -> None:
    with pytest.raises(InvariantViolationError, match="same name"):
        BenchmarkCase("a", "a.yaml", checks=(_check(), _check()))
    private = _check(expected=None, expected_from="t_ref")
    with pytest.raises(InvariantViolationError, match="reference"):
        BenchmarkCase("a", "a.yaml", checks=(private,))
    case = BenchmarkCase("a", "a.yaml", checks=(private,), reference="ref.local.yaml")
    assert case.reference == "ref.local.yaml"


def test_module_manifest_names_its_benchmarks_file() -> None:
    manifest = ModuleManifest(
        "heat", "0.1.0", ModuleKind.PHYSICS, ">=0.1", benchmarks="omphys_heat:b/benchmarks.yaml"
    )
    assert manifest.benchmarks == "omphys_heat:b/benchmarks.yaml"
    with pytest.raises(InvariantViolationError, match="benchmarks"):
        ModuleManifest("heat", "0.1.0", ModuleKind.PHYSICS, ">=0.1", benchmarks="b.yaml")

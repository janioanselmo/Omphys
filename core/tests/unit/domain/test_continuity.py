"""Continuity groups for fields that jump across contact interfaces (ADR 0020, J2)."""

from __future__ import annotations

import pytest

from omphys.domain.geometry import check_contact_separates, continuity_groups
from omphys.domain.physics import ParameterSpec
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity


def ids(*names: str) -> tuple[Identifier, ...]:
    return tuple(Identifier(n) for n in names)


def pair(a: str, b: str) -> tuple[Identifier, Identifier]:
    return Identifier(a), Identifier(b)


def test_regions_without_links_are_groups_of_their_own() -> None:
    assert continuity_groups(ids("a", "b", "c"), []) == (ids("a"), ids("b"), ids("c"))


def test_links_join_regions_transitively_in_model_order() -> None:
    groups = continuity_groups(ids("a", "b", "c", "d"), [pair("d", "b"), pair("b", "a")])
    assert groups == (ids("a", "b", "d"), ids("c"))


def test_groups_are_ordered_by_their_first_region() -> None:
    groups = continuity_groups(ids("a", "b", "c", "d"), [pair("b", "d"), pair("c", "a")])
    assert groups == (ids("a", "c"), ids("b", "d"))


def test_repeated_links_self_links_and_strangers_are_ignored() -> None:
    links = [pair("a", "a"), pair("a", "x"), pair("b", "a"), pair("a", "b")]
    assert continuity_groups(ids("a", "b"), links) == (ids("a", "b"),)


def test_repeated_regions_are_refused() -> None:
    with pytest.raises(InvariantViolationError, match="more than once"):
        continuity_groups(ids("a", "a"), [])


def test_contact_between_groups_passes() -> None:
    groups = (ids("a", "c"), ids("b"))
    check_contact_separates(groups, [(Identifier("joint"), *pair("a", "b"))])


def test_contact_inside_a_group_is_refused_with_the_group() -> None:
    groups = (ids("a", "b", "c"),)
    with pytest.raises(InvariantViolationError, match=r"joint: regions a and b .* a, b, c"):
        check_contact_separates(groups, [(Identifier("joint"), *pair("a", "b"))])


def test_exclusive_minimum_refuses_the_bound_itself() -> None:
    spec = ParameterSpec(
        Identifier("r"), "m**2*K/W", minimum=Quantity.of(0, "m**2*K/W"), exclusive_minimum=True
    )
    spec.check(Quantity.of(1e-4, "m**2*K/W"))
    with pytest.raises(InvariantViolationError, match="greater than 0"):
        spec.check(Quantity.of(0, "m**2*K/W"))
    inclusive = ParameterSpec(Identifier("r"), "m**2*K/W", minimum=Quantity.of(0, "m**2*K/W"))
    inclusive.check(Quantity.of(0, "m**2*K/W"))

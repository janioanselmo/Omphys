"""Continuity groups: regions joined without crossing a contact interface (ADR 0020, J2).

A field that may jump across some interfaces (a contact resistance) is solved
with one space per *continuity group*: a set of regions connected through
faces where the field is continuous. Two regions are joined when they share at
least one face that is not on a contact interface; the groups are the
connected components of that relation. Which regions share such faces is known
only from the mesh (an interface may take only part of the faces between its
regions), so the caller gives the joined pairs; this module is pure Python.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from omphys.domain.shared import Identifier, InvariantViolationError


def continuity_groups(
    regions: Sequence[Identifier], joined: Iterable[tuple[Identifier, Identifier]]
) -> tuple[tuple[Identifier, ...], ...]:
    """Group regions into the connected components of the ``joined`` pairs.

    Parameters
    ----------
    regions : sequence of Identifier
        Every region of the field, in the model's order; unique.
    joined : iterable of (Identifier, Identifier)
        Pairs of regions that share a face where the field is continuous.
        Pairs with a region outside ``regions`` or a region with itself are
        ignored.

    Returns
    -------
    tuple of tuple of Identifier
        The groups, each in the order of ``regions``, ordered by their first
        region. A region joined to nothing is a group on its own.

    Raises
    ------
    InvariantViolationError
        If ``regions`` repeats a name.
    """
    order = {region: index for index, region in enumerate(regions)}
    if len(order) != len(regions):
        msg = "continuity groups: a region is listed more than once"
        raise InvariantViolationError(msg)
    parent = list(range(len(regions)))

    def root(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    for first, second in joined:
        if first not in order or second not in order or first == second:
            continue
        a, b = root(order[first]), root(order[second])
        if a != b:
            parent[max(a, b)] = min(a, b)
    groups: dict[int, list[Identifier]] = {}
    for region in regions:
        groups.setdefault(root(order[region]), []).append(region)
    return tuple(tuple(group) for _, group in sorted(groups.items()))


def check_contact_separates(
    groups: Sequence[Sequence[Identifier]],
    contacts: Iterable[tuple[Identifier, Identifier, Identifier]],
) -> None:
    """Raise unless every contact interface has its two sides in different groups.

    A contact interface whose regions also share continuous faces (directly,
    through a part of their common faces left out of the interface, or
    through other regions) would separate nothing: the field is continuous
    around it, so no jump can form.

    Parameters
    ----------
    groups : sequence of sequence of Identifier
        The continuity groups (see :func:`continuity_groups`).
    contacts : iterable of (Identifier, Identifier, Identifier)
        Each contact interface: its name, first region and second region.

    Raises
    ------
    InvariantViolationError
        Naming the first such interface and the group of its regions.
    """
    group_of = {region: index for index, group in enumerate(groups) for region in group}
    for name, first, second in contacts:
        if group_of.get(first) is not None and group_of.get(first) == group_of.get(second):
            together = ", ".join(str(r) for r in groups[group_of[first]])
            msg = (
                f"contact interface {name}: regions {first} and {second} also share faces "
                f"where the field is continuous (continuity group: {together}), so it cannot "
                "jump across the interface; the interface must take every face between the "
                "two regions, and any other path between them must cross a contact interface"
            )
            raise InvariantViolationError(msg)

"""Coupled groups: the strongly connected components of the dependence graph, in solve order.

The nodes are the physics of a study step; an edge ``A -> B`` says that A needs
a field solved by B (through a coupling term, a material table or an
expression, ADR 0018). Physics that need each other, directly or through
others, form a **coupled group**, solved together (segregated or monolithic);
the groups are solved in topological order, so a group comes after every group
it needs. With sigma(T) in electric currents and the Joule source in heat, electric
and heat are one group; with a constant sigma they split, and electric is solved
first.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping, Sequence


def coupled_groups[N: Hashable](
    nodes: Sequence[N], needs: Mapping[N, Iterable[N]]
) -> tuple[tuple[N, ...], ...]:
    """Return the coupled groups of a dependence graph, in the order they must be solved.

    Parameters
    ----------
    nodes : sequence
        The physics, in their preferred order (that of the step's ``physics``
        list, then of the model); it breaks every tie.
    needs : mapping
        For each node, the nodes it needs. Nodes outside ``nodes`` and a node
        needing itself are ignored.

    Returns
    -------
    tuple of tuple
        The groups (strongly connected components), each in node order; every
        group comes after the groups it needs and, among the groups ready at
        the same time, the one with the earliest node comes first.
    """
    order = {node: index for index, node in enumerate(nodes)}
    edges = {
        node: sorted(
            {m for m in needs.get(node, ()) if m in order and m != node},
            key=order.__getitem__,
        )
        for node in nodes
    }
    components = _strongly_connected(nodes, edges)
    owner = {node: index for index, group in enumerate(components) for node in group}
    requires: list[set[int]] = [set() for _ in components]
    for node, targets in edges.items():
        for target in targets:
            if owner[target] != owner[node]:
                requires[owner[node]].add(owner[target])
    first = [min(order[node] for node in group) for group in components]
    done: set[int] = set()
    result: list[tuple[N, ...]] = []
    while len(done) < len(components):
        ready = [i for i in range(len(components)) if i not in done and requires[i] <= done]
        chosen = min(ready, key=lambda i: first[i])
        done.add(chosen)
        result.append(tuple(sorted(components[chosen], key=order.__getitem__)))
    return tuple(result)


def _strongly_connected[N: Hashable](
    nodes: Sequence[N], edges: Mapping[N, Sequence[N]]
) -> list[list[N]]:
    """Tarjan's algorithm, iterative (no recursion limit)."""
    index: dict[N, int] = {}
    low: dict[N, int] = {}
    stack: list[N] = []
    on_stack: set[N] = set()
    components: list[list[N]] = []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        work: list[tuple[N, int]] = [(root, 0)]
        while work:
            node, position = work.pop()
            if position == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            targets = edges[node]
            if position < len(targets):
                work.append((node, position + 1))
                target = targets[position]
                if target not in index:
                    work.append((target, 0))
                elif target in on_stack:
                    low[node] = min(low[node], index[target])
                continue
            if work:  # propagate to the parent once every child is done
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: list[N] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(component)
    return components

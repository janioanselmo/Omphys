"""Which ``sweep.results`` can match no result, before anything is solved (ADR 0031).

The full names of the results are only known after a run. What each one starts with is known from
the model: its kind, a probe and a physics, which is enough to find a misspelt pattern.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import cache

from omphys.application.dto.convert import Problem
from omphys.domain.model import SimulationModel
from omphys.domain.sweep import Sweep

MESH_RESULTS = ("mesh.cells", "mesh.vertices")
KINDS = ("boundary", "region", "total", "field", "mode")
"""First word of the results of a physics (:func:`~.sweep_model.scalar_results`)."""


def idle_results(model: SimulationModel, sweep: Sweep) -> Iterator[Problem]:
    """Warn of each pattern of ``sweep.results`` that no result of the model can match.

    Parameters
    ----------
    model : SimulationModel
        The valid model.
    sweep : Sweep
        Its sweep.

    Yields
    ------
    Problem
        At the pattern. A pattern with ``[...]`` is not looked at.
    """
    labels = [*(str(p.label) for p in model.physics), *(str(c.label) for c in model.couplings)]
    probes = [str(probe.name) for probe in model.probes]
    known = [
        *(f"probe.{probe}.{label}.*" for probe in probes for label in labels),
        *(f"{kind}.{label}.*" for kind in KINDS for label in labels),
        *MESH_RESULTS,
    ]
    for index, pattern in enumerate(sweep.results):
        if "[" in pattern or any(can_meet(pattern, name) for name in known):
            continue
        yield Problem(
            f"{pattern!r} matches no result of this model, so the table would not have it; a "
            "result is named probe.<probe>.<physics>.<field> or boundary, region, total, field "
            f"or mode.<physics>.<name>; physics: {', '.join(labels)}; probes: "
            f"{', '.join(probes) or 'none'}",
            ("sweep", "results", index),
        )


def can_meet(first: str, second: str) -> bool:
    """Whether some text matches both of two patterns with ``*`` and ``?``.

    Examples
    --------
    >>> can_meet("probe.*.max", "probe.tip.*")
    True
    >>> can_meet("prob.*", "probe.tip.*")
    False
    """

    @cache
    def meet(i: int, j: int) -> bool:
        a, b = first[i : i + 1], second[j : j + 1]
        if not a and not b:
            return True
        if a == "*":
            return meet(i + 1, j) or (b != "" and meet(i, j + 1))
        if b == "*":
            return meet(i, j + 1) or (a != "" and meet(i + 1, j))
        return a != "" and b != "" and (a == b or "?" in (a, b)) and meet(i + 1, j + 1)

    return meet(0, 0)

"""Which state variables may exchange with a field (ADR 0042, note of 23/12/2026)."""

from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest

from omphys.domain.expressions import Expression
from omphys.infrastructure.fenicsx.user_state import _may_exchange


@dataclass
class _Physics:
    interface: Any
    quasi_static: bool
    sources: tuple[Expression, ...]


@pytest.mark.parametrize(
    ("rate", "read", "quasi_static", "material", "expected"),
    [
        ("2*u - 3*bound", "3*bound - 2*u", False, "1", True),
        ("2*u - 3*bound", "1", False, "1 + bound", True),
        ("2*u - 3*bound", "2*u", False, "1", False),  # nothing reads the variable
        ("2*t - 3*bound", "3*bound", False, "1", False),  # the field does not drive it
        ("diff(u, x) - bound", "3*bound", False, "1", False),  # only its gradient does
        ("2*u - 3*bound", "3*bound", True, "1 + bound", False),  # no field stores anything
    ],
)
def test_which_variables_may_exchange(
    rate: str, read: str, quasi_static: bool, material: str, expected: bool
) -> None:
    state = SimpleNamespace(name="bound", rate=Expression.parse(rate))
    interface = SimpleNamespace(variables=(SimpleNamespace(name="u"),))
    model: Any = SimpleNamespace(
        state_variables=(state,),
        physics=(_Physics(interface, quasi_static, (Expression.parse(read),)),),
        materials=({"conductivity": Expression.parse(material)},),
        couplings=(),
    )
    assert _may_exchange(model, state) is expected  # type: ignore[arg-type]

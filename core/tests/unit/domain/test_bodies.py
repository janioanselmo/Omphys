"""Bodies: named groups of a physics' regions (ADR 0049), with a toy physics."""

from __future__ import annotations

import pytest

from omphys.domain.physics import Body, FieldVariable, PhysicsInterface, PhysicsSetup
from omphys.domain.shared import Identifier, InvariantViolationError

i = Identifier
FIELD = FieldVariable(i("temperature"), "K")
PLAIN = PhysicsInterface(i("plain"), (FIELD,))
TOY = PhysicsInterface(i("toy"), (FIELD,), bodies="The pull on each body.")
PARTICLE = Body(i("particle"), (i("core"), i("coat")))


def test_a_body_needs_regions_without_repeats() -> None:
    assert PARTICLE.regions == (i("core"), i("coat"))
    with pytest.raises(InvariantViolationError, match="body b needs at least one region"):
        Body(i("b"), ())
    with pytest.raises(InvariantViolationError, match="body b lists a region more than once"):
        Body(i("b"), (i("core"), i("core")))


def test_a_setup_keeps_its_bodies_and_names_their_regions() -> None:
    assert PhysicsSetup(i("t"), TOY).bodies == ()
    core = Body(i("core"), (i("core"),))
    setup = PhysicsSetup(i("t"), TOY, bodies=(PARTICLE, core))  # they may share regions
    assert setup.bodies == (PARTICLE, core)
    assert setup.referenced_regions == (i("coat"), i("core"))


def test_a_setup_refuses_bodies_without_use_repeated_or_outside_its_regions() -> None:
    with pytest.raises(InvariantViolationError, match="plain reports nothing per body"):
        PhysicsSetup(i("t"), PLAIN, bodies=(PARTICLE,))
    with pytest.raises(InvariantViolationError, match="lists bodies more than once: particle"):
        PhysicsSetup(i("t"), TOY, bodies=(PARTICLE, PARTICLE))
    with pytest.raises(InvariantViolationError, match="body particle: regions coat are outside"):
        PhysicsSetup(i("t"), TOY, regions=(i("core"), i("air")), bodies=(PARTICLE,))

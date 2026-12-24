"""Bodies: named groups of a physics' regions, each reported as one (ADR 0049).

A physics may give a result for a body as a whole, such as the electrostatic force on a
coated particle, which is made of two regions. Which regions belong together is the model's
to say: a physics that reports something per body describes it in
:attr:`PhysicsInterface.bodies <omphys.domain.physics.PhysicsInterface.bodies>`, and the
model lists them under the physics' ``bodies`` block, ``{particle: [core, coating]}``.
"""

from __future__ import annotations

from dataclasses import dataclass

from omphys.domain.shared import Identifier, InvariantViolationError


@dataclass(frozen=True, slots=True)
class Body:
    """A named group of regions that a physics reports as one body.

    Parameters
    ----------
    name : Identifier
        Name of the body, under which its results are reported.
    regions : tuple of Identifier
        Its regions, at least one, without repeats. Two bodies may share regions (a
        particle, and its core alone).

    Raises
    ------
    InvariantViolationError
        If there is no region, or one repeats.
    """

    name: Identifier
    regions: tuple[Identifier, ...]

    def __post_init__(self) -> None:
        """Check the regions."""
        object.__setattr__(self, "regions", tuple(self.regions))
        if not self.regions:
            msg = f"body {self.name} needs at least one region"
            raise InvariantViolationError(msg)
        if len(set(self.regions)) != len(self.regions):
            msg = f"body {self.name} lists a region more than once"
            raise InvariantViolationError(msg)


__all__ = ["Body"]

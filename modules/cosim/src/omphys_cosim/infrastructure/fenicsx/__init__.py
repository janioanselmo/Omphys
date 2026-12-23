"""The preCICE participant, as the core's time march sees it (ADR 0053).

dolfinx, numpy and the coupling library are imported inside the functions, so the module
installs, and ``omphys validate`` works, without them.
"""

from omphys_cosim.infrastructure.fenicsx.participant import PreciceParticipant

__all__ = ["PreciceParticipant"]

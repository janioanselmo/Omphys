"""The cell as the core's time march sees it (ADR 0053, 0065).

dolfinx and the solver of the cell are imported inside the functions, so the module
installs, and ``omphys validate`` works, without them.
"""

from omphys_battery.infrastructure.fenicsx.participant import CellParticipant

__all__ = ["CellParticipant"]

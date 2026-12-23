"""FEniCSx weak form of laminar flow, published in the ``omphys.fenicsx`` entry-point group."""

from omphys_flow.infrastructure.fenicsx.formulation import (
    FLOW_FENICSX,
    FlowFenicsxFormulation,
)

__all__ = ["FLOW_FENICSX", "FlowFenicsxFormulation"]

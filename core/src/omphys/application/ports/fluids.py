"""Port for sources of real-fluid properties (ADR 0059)."""

from __future__ import annotations

from typing import Protocol

from omphys.domain.materials import Reference
from omphys.domain.shared import DomainError, Quantity

FLUID_PROPERTIES = {
    "thermal_conductivity": "W/(m*K)",
    "density": "kg/m^3",
    "heat_capacity": "J/(kg*K)",
    "dynamic_viscosity": "Pa*s",
}
"""Properties a source is asked for, with the SI unit their values are in."""


class FluidPropertyError(DomainError):
    """Raised when the properties of a fluid cannot be given in the state asked for."""


class IsobaricFluid(Protocol):
    """One fluid at one pressure, a function of the temperature. Every number is in SI."""

    @property
    def name(self) -> str:
        """The source's own name of the fluid, whatever alias was asked for."""
        ...

    @property
    def source(self) -> str:
        """The program behind the values and its version, e.g. ``CoolProp 8.1.0``."""
        ...

    @property
    def temperature_limits(self) -> tuple[float, float]:
        """Lowest (freezing included, when known) and highest temperature of the formulation."""
        ...

    @property
    def freezing_known(self) -> bool:
        """Whether the lowest temperature accounts for freezing at this pressure."""
        ...

    @property
    def saturation(self) -> tuple[float, float] | None:
        """Bubble and dew temperatures (equal for a pure fluid); ``None`` above critical."""
        ...

    @property
    def critical_point(self) -> tuple[float, float]:
        """Critical temperature and density."""
        ...

    def evaluate(self, name: str, temperature: float) -> float:
        """Value of a property of :data:`FLUID_PROPERTIES`.

        Raises
        ------
        FluidPropertyError
            If the source cannot give it there.
        """
        ...

    def reference(self, name: str) -> Reference | None:
        """Publication of the equation behind a property; ``None`` if the source has none."""
        ...


class FluidPropertySource(Protocol):
    """A library of real-fluid properties."""

    def fluid(self, name: str, pressure: Quantity) -> IsobaricFluid:
        """Return a fluid at a pressure.

        Raises
        ------
        FluidPropertyError
            If the source is not installed, does not know the fluid, or the
            pressure is beyond the fluid's formulation.
        """
        ...

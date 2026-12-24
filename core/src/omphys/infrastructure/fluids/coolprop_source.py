"""``FluidPropertySource`` adapter: CoolProp's Helmholtz equations of state (ADR 0059).

CoolProp (MIT licence, ADR 0050 class 1) is optional and imported inside the
functions. It works in SI (K, Pa, kg/m^3, J/(kg K), W/(m K), Pa s), as the port does.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from omphys.application.ports.fluids import FluidPropertyError
from omphys.domain.materials import Reference
from omphys.domain.shared import Quantity, did_you_mean
from omphys.infrastructure.fluids.bibliography import reference

# Not conda: conda-forge builds coolprop with a newer fmt than dolfinx 0.11 accepts (24/12/2026).
INSTALL_HINT = 'real-fluid properties need CoolProp: pip install "omphys[fluids]"'

COOLPROP_PAPER = (
    "I. H. Bell, J. Wronski, S. Quoilin, V. Lemort, Ind. Eng. Chem. Res. 53(6), 2498-2508, "
    "2014, doi:10.1021/ie4033999"
)
"""The citation CoolProp's authors ask for."""

FLUID_PAGE = "http://www.coolprop.org/fluid_properties/fluids/{name}.html"

_OUTPUTS = {
    "thermal_conductivity": ("conductivity", "CONDUCTIVITY"),
    "density": ("rhomass", "EOS"),
    "heat_capacity": ("cpmass", "EOS"),
    "dynamic_viscosity": ("viscosity", "VISCOSITY"),
}
"""Method of the state and kind of bibliography entry of each property."""


class CoolPropFluid:
    """One fluid at one pressure (an ``IsobaricFluid``)."""

    def __init__(self, library: Any, version: str, name: str, pressure: Quantity) -> None:
        """Build the state; ``name`` is CoolProp's own."""
        self._library = library
        self._pressure = pressure
        self._p = pressure.to("Pa")
        self._state = library.AbstractState("HEOS", name)
        self.name = name
        self.source = f"CoolProp {version}"
        highest = self._state.pmax()
        if self._p > highest:
            msg = f"{self.source} gives {name} up to {highest:g} Pa, asked for {pressure}"
            raise FluidPropertyError(msg)
        self.critical_point = (
            float(self._state.T_critical()),
            float(self._state.rhomass_critical()),
        )
        self.saturation = self._saturation()
        melting = self._melting()
        self.freezing_known = melting is not None
        lowest = float(self._state.Tmin()) if melting is None else melting
        self.temperature_limits = (lowest, float(self._state.Tmax()))

    def _saturation(self) -> tuple[float, float] | None:
        """Bubble and dew temperatures; ``None`` above the critical pressure.

        Below the triple-point pressure there is no liquid: the fluid is a gas
        over its whole range, which is what a saturation at the lowest
        temperature would say, so ``(0, 0)`` stands for it.
        """
        if self._p >= self._state.p_critical():
            return None
        library = self._library
        if self._p < self._triple_pressure():
            return (0.0, 0.0)
        try:
            self._state.update(library.PQ_INPUTS, self._p, 0.0)
            bubble = float(self._state.T())
            self._state.update(library.PQ_INPUTS, self._p, 1.0)
            return (bubble, float(self._state.T()))
        except ValueError as error:
            msg = f"{self.source}: no saturation temperature of {self.name}: {error}"
            raise FluidPropertyError(msg) from error

    def _triple_pressure(self) -> float:
        return float(self._state.trivial_keyed_output(self._library.iP_triple))

    def _melting(self) -> float | None:
        """Melting temperature at the pressure; ``None`` if CoolProp cannot tell."""
        if not self._state.has_melting_line() or self._p < self._triple_pressure():
            return None
        library = self._library
        try:
            return float(self._state.melting_line(library.iT, library.iP, self._p))
        except ValueError:  # the pressure is outside the melting curve's own range
            return None

    def evaluate(self, name: str, temperature: float) -> float:
        """Value of a property, in SI."""
        try:
            self._state.update(self._library.PT_INPUTS, self._p, temperature)
            return float(getattr(self._state, _OUTPUTS[name][0])())
        except ValueError as error:
            msg = (
                f"{self.source} cannot give the {name} of {self.name} at {temperature:.10g} K "
                f"and {self._pressure}: {error}"
            )
            raise FluidPropertyError(msg) from error

    def reference(self, name: str) -> Reference | None:
        """Publication behind a property, with CoolProp's own citation."""
        keys = self._library.get_BibTeXKey(self.name, _OUTPUTS[name][1])
        if not keys:
            return None
        return reference(
            _bibliography(),
            keys,
            f"Evaluated at {self._p:.10g} Pa with {self.source} ({COOLPROP_PAPER}).",
            FLUID_PAGE.format(name=self.name),
        )


def _bibliography() -> str:
    """CoolProp's bibliography, installed with it (empty if a build leaves it out)."""
    import CoolProp

    path = Path(CoolProp.__file__).parent / "CoolPropBibTeXLibrary.bib"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


class CoolPropSource:
    """Pure and pseudo-pure fluids of CoolProp (``FluidPropertySource``)."""

    def fluid(self, name: str, pressure: Quantity) -> CoolPropFluid:
        """Return a fluid, by CoolProp's name or one of its aliases, at a pressure."""
        try:
            import CoolProp
            import CoolProp.CoolProp
        except ImportError as error:
            raise FluidPropertyError(INSTALL_HINT) from error
        library = CoolProp.CoolProp
        try:
            own_name = str(library.AbstractState("HEOS", name).name())
        except ValueError as error:  # unknown, or a mixture
            known = library.get_global_param_string("FluidsList").split(",")
            hint = did_you_mean(name, known) or (
                "the names are listed at http://www.coolprop.org/fluid_properties/PurePseudoPure.html"
            )
            msg = f"CoolProp has no pure or pseudo-pure fluid {name!r}; {hint}"
            raise FluidPropertyError(msg) from error
        return CoolPropFluid(library, CoolProp.__version__, own_name, pressure)

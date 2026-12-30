"""The units that a person may read and write each quantity in, by the SI unit of the quantity.

A :class:`Family` has the few units of everyday use, which a unit box shows first, and the rest,
under headings. No conversion factor is written here: pint has them, and a test compares each with
a published value. A name that means more than one unit in books has a note (:data:`NOTES`) that
says which one it is here.

Quantities are told by the unit in which the model's schema and the results give them, not by the
dimension: a stiffness and a force density are both in N/m^3, a frequency is not a rate. Angular
speeds are offered nowhere: for pint ``60 rpm`` is 6.28 1/s, an angle over a time, and not 1 Hz.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from omphys_gui.model.language import later, tr


class System(StrEnum):
    """What is offered first and shown, where nothing was chosen for a quantity."""

    EVERYDAY = "everyday"
    """°C, mm, MPa: SI and what is used with it, by the size of the value."""
    PURE = "si"
    """The SI unit of each quantity, as the files of the results have it."""
    IMPERIAL = "imperial"
    """°F, in, psi."""


Ladder = tuple[tuple[float, str], ...]
"""Units with the least size, in SI, that each is chosen for by itself; the last takes the rest."""


@dataclass(frozen=True, slots=True)
class Family:
    """The units of one quantity.

    Parameters
    ----------
    first : tuple of str
        Those shown at once, in the order of use; the SI unit is one of them.
    metric : tuple of str, optional
        Other metric ones.
    other : tuple of str, optional
        Imperial and technical ones, the first of them first where imperial units are wanted.
    everyday : Ladder, optional
        What results are shown in by themselves; the SI unit when omitted.
    imperial : Ladder, optional
        The same, where imperial units are wanted; the first of ``other`` when omitted.
    """

    first: tuple[str, ...]
    metric: tuple[str, ...] = ()
    other: tuple[str, ...] = ()
    everyday: Ladder = ()
    imperial: Ladder = ()

    @property
    def units(self) -> tuple[str, ...]:
        """Every unit of the quantity."""
        return (*self.first, *self.metric, *self.other)


METRIC = later("Metric")
OTHER = later("Imperial and technical")


def _family(
    first: str,
    metric: str = "",
    other: str = "",
    everyday: Ladder = (),
    imperial: Ladder = (),
) -> Family:
    return Family(
        tuple(first.split()), tuple(metric.split()), tuple(other.split()), everyday, imperial
    )


FAMILIES: Mapping[str, Family] = {
    "K": _family("degC K", "", "degF degR", ((0, "degC"),), ((0, "degF"),)),
    "m": _family(
        "mm cm m um",
        "nm km",
        "in ft thou yd mile",
        ((1, "m"), (1e-4, "mm"), (0, "um")),
        ((0.3048, "ft"), (0, "in")),
    ),
    "m^2": _family("mm^2 cm^2 m^2 um^2", "km^2 darcy millidarcy", "in^2 ft^2"),
    "m^3": _family("L mL m^3 mm^3", "cm^3 uL", "in^3 ft^3 gallon"),
    "s": _family("s ms min h", "us ns day year"),
    "kg": _family("kg g mg", "ug tonne", "lb oz"),
    "Pa": _family(
        "MPa kPa Pa GPa bar",
        "hPa mbar N/mm^2",
        "psi ksi atm mmHg torr kgf/cm^2 inHg inH2O cmH2O",
        ((1e6, "MPa"), (1e3, "kPa"), (0, "Pa")),
        ((6894757.0, "ksi"), (0, "psi")),
    ),
    "N": _family("N kN mN", "MN uN dyn", "lbf kgf", ((1e3, "kN"), (0, "N"))),
    "N/m": _family("N/m kN/m N/mm", "mN/m", "lbf/in lbf/ft kgf/m"),
    "N/m^2": _family("N/m^2 kN/m^2 Pa kPa MPa", "N/mm^2 bar", "psi ksi kgf/cm^2"),
    "N/m^3": _family("N/m^3 kN/m^3 MN/m^3", "N/mm^3 GN/m^3", "lbf/ft^3 lbf/in^3 kgf/m^3"),
    "N*m": _family("N*m kN*m N*mm", "mN*m", "ft*lbf in*lbf kgf*m"),
    "J": _family("J kJ Wh kWh", "mJ MJ", "BTU cal kcal ft*lbf eV"),
    "J/m": _family("J/m kJ/m", "", "BTU/ft"),
    "J/m^2": _family("J/m^2 kJ/m^2 J/cm^2", "", "BTU/ft^2"),
    "J/m^3": _family("J/m^3 kJ/m^3 MJ/m^3", "J/cm^3", "BTU/ft^3"),
    "W": _family(
        "W mW kW",
        "uW MW",
        "BTU/h hp metric_horsepower kcal/h",
        ((1e3, "kW"), (1, "W"), (0, "mW")),
    ),
    "W/m": _family("W/m kW/m W/cm", "mW/m", "BTU/(h*ft)", ((1e3, "kW/m"), (0, "W/m"))),
    "W/m^2": _family(
        "W/m^2 kW/m^2 W/cm^2",
        "mW/cm^2 W/mm^2 MW/m^2",
        "BTU/(h*ft^2) kcal/(h*m^2)",
        ((1e3, "kW/m^2"), (0, "W/m^2")),
    ),
    "W/m^3": _family(
        "W/m^3 kW/m^3 MW/m^3 W/cm^3",
        "mW/cm^3",
        "BTU/(h*ft^3)",
        ((1e6, "MW/m^3"), (1e3, "kW/m^3"), (0, "W/m^3")),
    ),
    "W/kg": _family("W/kg mW/g mW/kg", "kW/kg", "BTU/(h*lb)"),
    "W/(m*K)": _family(
        "W/(m*K) mW/(m*K) W/(cm*K)", "W/(m*degC)", "BTU/(h*ft*degF) kcal/(h*m*degC)"
    ),
    "W/(m^2*K)": _family(
        "W/(m^2*K) kW/(m^2*K) W/(cm^2*K)", "W/(m^2*degC)", "BTU/(h*ft^2*degF) kcal/(h*m^2*degC)"
    ),
    "m^2*K/W": _family("m^2*K/W cm^2*K/W mm^2*K/W", "", "ft^2*h*degF/BTU"),
    "J/(kg*K)": _family("J/(kg*K) kJ/(kg*K) J/(g*K)", "J/(kg*degC)", "BTU/(lb*degF) cal/(g*degC)"),
    "1/K": _family("1/K 1/degC ppm/K", "", "1/degF"),
    "J/mol": _family("kJ/mol J/mol", "", "kcal/mol cal/mol"),
    "J/kg": _family("J/kg kJ/kg", "MJ/kg", "BTU/lb kcal/kg"),
    "kg/m^3": _family("kg/m^3 g/cm^3 kg/L g/L", "", "lb/ft^3 lb/in^3"),
    "Pa*s": _family("Pa*s mPa*s cP", "uPa*s poise", "lb/(ft*s)"),
    "m^2/s": _family("m^2/s mm^2/s cm^2/s", "um^2/s cSt stokes", "ft^2/s ft^2/h"),
    "m/s": _family(
        "m/s mm/s cm/s km/h",
        "um/s m/min",
        "ft/s ft/min mile/h",
        ((0.1, "m/s"), (1e-4, "mm/s"), (0, "um/s")),
    ),
    "m/s^2": _family("m/s^2 cm/s^2 g_0", "mm/s^2", "ft/s^2 in/s^2"),
    "m^3/s": _family("L/min m^3/h L/s m^3/s", "mL/min mL/h uL/min", "gallon/min ft^3/min"),
    "kg/s": _family("kg/s g/s kg/h", "g/min tonne/h", "lb/s lb/h"),
    "V": _family("V mV kV", "uV MV", "", ((1e3, "kV"), (1, "V"), (0, "mV"))),
    "A": _family("A mA kA", "uA nA", "", ((1e3, "kA"), (1, "A"), (0, "mA"))),
    "A/m": _family("A/m kA/m A/cm", "mA/m"),
    "V/m": _family(
        "V/m kV/m V/cm kV/cm",
        "V/mm kV/mm MV/m V/um mV/m",
        "",
        ((1e5, "kV/cm"), (1e3, "kV/m"), (0, "V/m")),
        ((1e5, "kV/cm"), (1e3, "kV/m"), (0, "V/m")),
    ),
    "A/m^2": _family(
        "A/m^2 A/cm^2 mA/cm^2 A/mm^2", "uA/cm^2 kA/m^2 MA/m^2", "A/in^2", ((0, "A/m^2"),)
    ),
    "A/m^3": _family("A/m^3 A/cm^3 mA/cm^3", "A/mm^3"),
    "C": _family("C mC uC nC", "pC mAh Ah"),
    "C/m": _family("C/m uC/m nC/m", "pC/m"),
    "C/m^2": _family("C/m^2 mC/m^2 uC/cm^2", "uC/m^2 nC/m^2"),
    "C/m^3": _family("C/m^3 mC/m^3 uC/cm^3", "uC/m^3 nC/m^3"),
    "F": _family("F uF nF pF", "mF fF"),
    "F/m": _family("F/m nF/m pF/m", "uF/m pF/cm"),
    "S": _family("S mS uS", "kS nS"),
    "S/m": _family("S/m mS/cm uS/cm MS/m", "mS/m S/cm S/mm"),
    "ohm": _family("ohm mohm kohm Mohm", "uohm"),
    "ohm*m": _family("ohm*m ohm*cm ohm*mm^2/m", "uohm*cm nohm*m"),
    "ohm*m^2": _family("ohm*m^2 ohm*cm^2 mohm*cm^2", "ohm*mm^2"),
    "Hz": _family(
        "Hz kHz MHz GHz",
        "mHz THz",
        "",
        ((1e9, "GHz"), (1e6, "MHz"), (1e3, "kHz"), (0, "Hz")),
    ),
    "1/s": _family("1/s 1/min 1/h", "1/ms 1/day"),
    "1/s^2": _family("1/s^2"),
    "mol": _family("mol mmol umol", "nmol kmol"),
    "mol/m^3": _family("mol/m^3 mol/L mmol/L umol/L", "nmol/L mol/cm^3 kmol/m^3"),
    "mol/s": _family("mol/s mmol/s mol/h", "umol/s mol/min kmol/h"),
    "mol/(m*s)": _family("mol/(m*s) mmol/(m*s)", "umol/(m*s)"),
    "mol/(m^2*s)": _family("mol/(m^2*s) mmol/(m^2*s) umol/(m^2*s)", "mol/(cm^2*s) mol/(m^2*h)"),
    "mol/(m^3*s)": _family(
        "mol/(m^3*s) mmol/(L*s) mol/(L*s) mol/(m^3*h)", "umol/(L*s) mmol/(L*min) mol/(L*h)"
    ),
    "m^3/(mol*s)": _family("m^3/(mol*s) L/(mol*s)", "L/(mmol*s) cm^3/(mol*s) L/(mol*min)"),
    "rad": _family("deg rad", "mrad turn", "arcminute arcsecond"),
}  # fmt: skip
"""The units of each quantity, by its SI unit as the forms write it (:func:`.display_unit`)."""

NOTES: Mapping[str, str] = {
    "BTU": later("ISO, 1055.056 J"),
    "BTU/h": later("with the BTU of 1055.056 J"),
    "cal": later("thermochemical, 4.184 J"),
    "kcal": later("thermochemical, 4184 J"),
    "hp": later("mechanical, 745.7 W"),
    "metric_horsepower": later("cv, 735.5 W"),
    "mmHg": later("133.322 Pa"),
    "inHg": later("at 0 \N{DEGREE SIGN}C"),
    "inH2O": later("at 4 \N{DEGREE SIGN}C"),
    "gallon": later("US, 3.785 L"),
    "gallon/min": later("US gallon, 3.785 L"),
    "tonne": later("metric, 1000 kg"),
    "mile": later("1609.344 m"),
    "thou": later("0.001 in"),
    "year": later("365.25 days"),
    "g_0": later("gravity, 9.80665 m/s^2"),
    "Mohm": later("mega, 1e6 ohm"),
    "mohm": later("milli, 0.001 ohm"),
}
"""Which unit a name is, where books use it for more than one or it says little."""


def note(unit: str) -> str:
    """Return which unit a name is, in the language in use; empty where it is clear."""
    if unit in NOTES:
        return tr(NOTES[unit])
    for name in ("BTU", "kcal", "cal"):
        if re.search(rf"\b{name}\b", unit):
            return f"{name}: {tr(NOTES[name])}"
    return ""


def family(si_unit: str) -> Family | None:
    """Return the units of the quantity that has this SI unit; ``None`` for one not known.

    Examples
    --------
    >>> family("W/(m**2*K)").first
    ('W/(m^2*K)', 'kW/(m^2*K)', 'W/(cm^2*K)')
    >>> family("") is None
    True
    """
    return FAMILIES.get(si_unit.replace("**", "^"))

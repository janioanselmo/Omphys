"""Find the heat capacity that a measured discharge needs for the heat of a model (README.md).

    python heat_balance.py [--parameters ORegan2022]

``surface.csv`` gives the heat over the heat capacity, dT/dt + (T - T_end) / tau, with the time
constant ``tau`` of the cooling after the discharge. PyBaMM gives the heat at the measured
temperature. Their ratio is the heat capacity; it is constant if the model has the right heat.
Needs PyBaMM; no FEM engine.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
KELVIN = 273.15
INSTANTS = (600, 1200, 1800, 2400, 3000, 3600, 4200, 4800, 5200)  # s


def integral(time: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Return the running integral of values in time (trapezoids)."""
    return np.r_[0.0, np.cumsum((values[1:] + values[:-1]) / 2 * np.diff(time))]


def cooling(time: np.ndarray, surface: np.ndarray) -> tuple[float, float]:
    """Return the time constant of a rest, in s, and the temperature it goes to, in degC."""
    end = float(surface[time >= time[-1] - 300].mean())
    left = (surface - end) / (surface[0] - end)
    fit = (left > 0.15) & (left < 0.9)
    return float(-1 / np.polyfit(time[fit], np.log(left[fit]), 1)[0]), end


def modelled(
    name: str, time: np.ndarray, surface: np.ndarray, current: float, rest_voltage: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return the time, the voltage and the heat (J) of the cell at the measured temperature."""
    import pybamm

    pybamm.telemetry.disable()
    values = pybamm.ParameterValues(name)
    kelvin = surface + KELVIN
    values["Ambient temperature [K]"] = lambda y, z, t: pybamm.Interpolant(time, kelvin, t)
    values["Initial temperature [K]"] = kelvin[0]
    values["Current function [A]"] = current
    model = pybamm.lithium_ion.DFN(
        {"thermal": "isothermal", "calculate heat source for isothermal models": "true"}
    )
    solution = pybamm.Simulation(model, parameter_values=values).solve(
        np.arange(0, time[-1] + 1, 20.0), initial_soc=f"{rest_voltage:.4f} V"
    )
    instants = solution["Time [s]"].entries
    heat = integral(instants, solution["Total heating [W]"].entries)
    return instants, solution["Voltage [V]"].entries, heat


def main() -> None:
    """Print the heat and the heat capacity it means, along the discharge."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parameters", default="ORegan2022")
    name = parser.parse_args().parameters
    time, current, voltage, surface = np.loadtxt(
        HERE / "surface.csv", delimiter=",", skiprows=1, unpack=True
    )
    on, after = current > 1, (time > 0) & (current < 1)
    tau, end = cooling(time[after], surface[after])
    t, v, s = time[on], voltage[on], surface[on]
    rise = s - s[0] + integral(t, s - end) / tau  # K, the heat over the heat capacity
    mean = float(current[on].mean())
    t_model, v_model, heat = modelled(name, t, s, mean, float(voltage[time < 0].mean()))
    # The same heat with the measured voltage: what the model gives too much or too little.
    corrected = heat + mean * integral(t_model, v_model - np.interp(t_model, t, v))
    print(f"{name}: {mean:.3f} A, time constant {tau:.0f} s, towards {end:.2f} degC")
    print(f"ends at {t_model[-1]:.0f} s, measured {t[-1]:.0f} s")
    print("time [s]  voltage - measured [mV]  heat [J]  C [J/K]  C, measured voltage [J/K]")
    for x in (*(i for i in INSTANTS if i < t_model[-1]), t_model[-1]):
        over = 1000 * (np.interp(x, t_model, v_model) - np.interp(x, t, v))
        q, fixed = np.interp(x, t_model, heat), np.interp(x, t_model, corrected)
        k = np.interp(x, t, rise)
        print(f"{x:8.0f}  {over:23.0f}  {q:8.0f}  {q / k:7.1f}  {fixed / k:25.1f}")


if __name__ == "__main__":
    main()

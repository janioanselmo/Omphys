r"""Specific absorption rate in ``bioheat`` (ADR 0032 item 5.3), through ``omphys run``.

- **Uniform SAR, closed form.** A slab with the surface at a fixed temperature and
  the core insulated: with :math:`h_v = \omega_b \rho_b c_b`, :math:`m^2 = h_v / k`,
  :math:`T_{eq} = T_a + (Q_{met} + \rho\,SAR) / h_v` and
  :math:`\theta_0 = T_s - T_{eq}`, :math:`T = T_{eq} + \theta_0 \cosh(m(L - x)) /
  \cosh(mL)` (P2, to 1e-5 K).
- **Same as a power density.** A SAR varying in space and one reading the
  temperature (Newton's path) give the temperature of the ``heat_source`` with
  :math:`\rho\,SAR`, to round-off.
- **SAR of Joule heating.** A slab between 10 V and ground, constant
  :math:`\sigma`: :math:`V` is linear, so the derived field
  ``specific_absorption_rate`` is :math:`\sigma (V_0/L)^2 / \rho` exactly, and
  :math:`\int \rho\,SAR\,dx` equals the coupling's ``joule_power``. Without a constant
  density the field is left out, with a note, and the temperature is the same.

Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K, OMEGA, Q_MET = 0.5, 5.0e-4, 700.0  # W/(m*K), 1/s, W/m^3
RHO_B, C_B, T_A = 1050.0, 3617.0, 310.15  # kg/m^3, J/(kg*K), K
RHO = 1090.0  # kg/m^3 of the tissue
H_V = OMEGA * RHO_B * C_B
M = math.sqrt(H_V / K)
SKIN = 34.0 + 273.15
SAR = 4.0  # W/kg: 4360 W/m^3, against 700 W/m^3 of metabolism
SIGMA, V_0 = 0.2, 10.0  # S/m, V
LENGTH = 0.02  # m

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [muscle]
  boundaries: [skin, core]
  source: {{primitive: interval, size: [0.02 m], sides: {{skin: xmin, core: xmax}}}}
mesh: {{max_size: 5e-4 m}}
materials:
  muscle:
    regions: muscle
    properties:
      thermal_conductivity: 0.5 W/(m*K)
      density: 1090 kg/m^3
      heat_capacity: 3421 J/(kg*K)
      blood_perfusion_rate: 5e-4 1/s
      metabolic_heat: 700 W/m^3
      electrical_conductivity: 0.2 S/m
physics:
  tissue:
    type: bioheat
    discretization: {{degree: 2}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
    boundary_conditions:
      - {{type: temperature, boundaries: skin, temperature: 34 degC}}
{sources}{extra}studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  across: {{line: {{from: [0 m], to: [0.02 m], points: 41}}}}
"""


def _sources(*items: str) -> str:
    return "    sources:\n" + "".join(f"      - {item}\n" for item in items) if items else ""


def _run(
    write_model: Callable[[str, str], Path], shared_dir: Path, name: str, text: str
) -> tuple[Path, Any]:
    out = shared_dir / name
    report = run(write_model(name, text), out)
    assert report.ok, [str(p) for p in report.problems]
    return out, report


def _profile(
    probe_rows: Callable[[Path], list[dict[str, str]]], out: Path
) -> list[tuple[float, float]]:
    rows = probe_rows(out / "main_tissue_probes.csv")
    return sorted(
        (float(r["x [m]"]), float(r["temperature [K]"])) for r in rows if r["probe"] == "across"
    )


def test_uniform_sar_against_the_closed_form(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    source = "{type: specific_absorption_rate, regions: muscle, specific_absorption_rate: 4 W/kg}"
    out, _ = _run(
        write_model,
        shared_dir,
        "sar_uniform",
        MODEL.format(name="sar_uniform", sources=_sources(source), extra=""),
    )
    t_eq = T_A + (Q_MET + RHO * SAR) / H_V
    theta_0 = SKIN - t_eq
    worst = max(
        abs(t - (t_eq + theta_0 * math.cosh(M * (LENGTH - x)) / math.cosh(M * LENGTH)))
        for x, t in _profile(probe_rows, out)
    )
    print(f"uniform SAR: T_eq {t_eq:.6f} K; max |T - exact| {worst:.2e} K")
    assert RHO * SAR > 5 * Q_MET  # the SAR dominates the equilibrium
    assert worst < 1e-5


@pytest.mark.parametrize(
    ("sar", "power"),
    [
        (
            '{expression: "4[W/kg]*(1 + sin(pi*x/0.02[m]))"}',
            '{expression: "4360[W/m^3]*(1 + sin(pi*x/0.02[m]))"}',
        ),
        (
            '{expression: "4[W/kg]*temperature/310[K]"}',
            '{expression: "4360[W/m^3]*temperature/310[K]"}',
        ),
    ],
    ids=["space", "temperature"],
)
def test_sar_is_rho_times_a_power_density(
    sar: str,
    power: str,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    name = "sar_space" if "sin" in sar else "sar_temperature"
    sources = _sources(f"{{type: specific_absorption_rate, specific_absorption_rate: {sar}}}")
    out, _ = _run(
        write_model, shared_dir, name, MODEL.format(name=name, sources=sources, extra="")
    )
    reference = _sources(f"{{type: heat_source, power_density: {power}}}")
    out_ref, _ = _run(
        write_model,
        shared_dir,
        f"{name}_ref",
        MODEL.format(name=f"{name}_ref", sources=reference, extra=""),
    )
    pairs = zip(_profile(probe_rows, out), _profile(probe_rows, out_ref), strict=True)
    worst = max(abs(a[1] - b[1]) for a, b in pairs)
    print(f"{name}: max |T_SAR - T_heat_source| {worst:.2e} K")
    assert worst < 1e-9


JOULE = """\
  electric:
    type: electric_currents
    boundary_conditions:
      - {type: electric_potential, boundaries: skin, electric_potential: 10 V}
      - {type: ground, boundaries: core}
couplings:
  joule:
    type: joule_heating
    physics: {electric: electric, heat: tissue}
"""


def test_sar_of_joule_heating(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    out, report = _run(
        write_model,
        shared_dir,
        "sar_joule",
        MODEL.format(name="sar_joule", sources="", extra=JOULE),
    )
    exact = SIGMA * (V_0 / LENGTH) ** 2 / RHO  # W/kg
    [entry] = [e for e in report.manifest["fields"] if e["name"] == "specific_absorption_rate"]
    print(f"Joule SAR: {entry['min']:.12g} .. {entry['max']:.12g} W/kg, exact {exact:.12g}")
    assert entry["unit"] == "W/kg"
    assert entry["min"] == pytest.approx(exact, rel=1e-9)
    assert entry["max"] == pytest.approx(exact, rel=1e-9)
    assert (out / "main_tissue_specific_absorption_rate.xdmf").exists()
    [coupling] = report.result.info["coupling"]
    power = {q["region"]: q["value"] for q in coupling["quantities"] if q["name"] == "joule_power"}
    assert power[None] == pytest.approx(RHO * exact * LENGTH, rel=1e-9)  # W/m^2 in 1D


@pytest.mark.parametrize(
    "density", [None, '{expression: "1090[kg/m^3]*(1 + x/1[m])"}'], ids=["none", "varies"]
)
def test_joule_heating_does_not_need_the_density(
    density: str | None,
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    text = MODEL.format(name="sar_density", sources="", extra=JOULE)
    given = "      density: 1090 kg/m^3\n"
    assert given in text
    other = text.replace(given, f"      density: {density}\n" if density else "")
    reference, _ = _run(write_model, shared_dir, "sar_reference", text)
    out, report = _run(write_model, shared_dir, "sar_density", other)
    assert "specific_absorption_rate" not in {f["name"] for f in report.manifest["fields"]}
    [note] = [n for n in report.manifest["engine"]["notes"] if "specific_absorption_rate" in n]
    assert "constant density" in note
    assert note.endswith("there is none in muscle")
    assert _profile(probe_rows, out) == _profile(probe_rows, reference)

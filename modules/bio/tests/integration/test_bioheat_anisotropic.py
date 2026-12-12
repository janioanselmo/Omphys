r"""Pennes bioheat with an anisotropic tissue conductivity (ADR 0048), through ``omphys run``.

``bioheat`` takes the properties of ``heat_transfer`` by composition, so
``thermal_conductivity`` accepts ``principal`` values and an ``orientation``
(ADR 0048, table of decision 1). A muscle-like slab of length :math:`L` (the skin
at :math:`x = 0` held at :math:`T_s`, the core :math:`x = L` insulated), whose
fibres make 30 deg with the normal :math:`x` (principal values 0.5 along and 0.2
W/(m K) across them): with :math:`h_v = \omega_b \rho_b c_b`,
:math:`T_{eq} = T_a + Q_{met}/h_v` and :math:`\theta = T - T_{eq}`, the
temperature depends on :math:`x` only and

.. math::

    \theta = \theta_0 \frac{\cosh(m (L - x))}{\cosh(m L)}, \qquad
    m^2 = \frac{h_v}{K_{xx}},

the 1D closed form of ``test_bioheat_analytic`` with the normal conductivity
:math:`K_{xx} = 0.5 \cos^2 30^\circ + 0.2 \sin^2 30^\circ`. Insulation at the core,
:math:`n \cdot K \nabla T = K_{xx} \partial_x T = 0`, holds; on the y faces the
flux has the transverse part, given as the inward flux
:math:`\pm K_{yx} \partial_x T` (an expression of x). P2: the temperature on a
line, and the heat flow out through the skin,
:math:`-K_{xx} \theta_0 m \tanh(mL) H`, and through the y faces,
:math:`\pm K_{yx} \theta_0 (1 - 1/\cosh(mL))`, against the closed forms.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

OMEGA, Q_MET = 5.0e-4, 700.0  # 1/s, W/m^3
RHO_B, C_B, T_A = 1050.0, 3617.0, 310.15  # kg/m^3, J/(kg*K), K
H_V = OMEGA * RHO_B * C_B  # W/(m^3*K)
T_EQ = T_A + Q_MET / H_V  # K
COS, SIN = math.cos(math.radians(30)), math.sin(math.radians(30))
K_XX = 0.5 * COS**2 + 0.2 * SIN**2  # W/(m*K)
K_YX = 0.3 * COS * SIN  # W/(m*K)
M = math.sqrt(H_V / K_XX)  # 1/m
LENGTH, HEIGHT = 0.03, 0.01  # m
T_S = 306.15  # K (33 degC)
THETA_0 = T_S - T_EQ  # K

MODEL = """\
schema_version: 1
name: aniso_tissue
geometry:
  space: 2d
  regions: [muscle]
  boundaries: [skin, core, top, bottom]
  source:
    primitive: rectangle
    size: [{length!r} m, {height!r} m]
    sides: {{skin: xmin, core: xmax, top: ymax, bottom: ymin}}
mesh: {{max_size: 0.5 mm}}
materials:
  muscle:
    regions: muscle
    orientation: {{angle: 30 deg}}
    properties:
      thermal_conductivity: {{principal: ["0.5 W/(m*K)", "0.2 W/(m*K)"]}}
      density: 1090 kg/m^3
      heat_capacity: 3421 J/(kg*K)
      blood_perfusion_rate: 5e-4 1/s
      metabolic_heat: 700 W/m^3
physics:
  tissue:
    type: bioheat
    discretization: {{degree: 2}}
    parameters:
      blood_density: 1050 kg/m^3
      blood_heat_capacity: 3617 J/(kg*K)
      arterial_temperature: 37 degC
    boundary_conditions:
      - {{type: temperature, boundaries: skin, temperature: 33 degC}}
      - {{type: heat_flux, boundaries: core, heat_flux: 0 W/m^2}}
      - type: heat_flux
        boundaries: top
        heat_flux: {{expression: "{top}"}}
      - type: heat_flux
        boundaries: bottom
        heat_flux: {{expression: "{bottom}"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  across: {{line: {{from: [0 m, 4 mm], to: [{length!r} m, 6 mm], points: 31}}}}
"""


def _sinh_flux(scale: float) -> str:
    """``scale * sinh(m (L - x))`` in W/m^2, written with ``exp``."""
    u = f"{M!r}*({LENGTH!r} - x/1[m])"
    return f"{scale / 2!r}*(exp({u}) - exp(-{u}))*1[W/m^2]"


def _exact(x: float) -> float:
    return T_EQ + THETA_0 * math.cosh(M * (LENGTH - x)) / math.cosh(M * LENGTH)


def test_rotated_muscle_slab_uses_the_normal_conductivity(
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
    probe_rows: Callable[[Path], list[dict[str, str]]],
) -> None:
    # Inward flux on the top face: (K grad T)_y = K_yx dT/dx
    # = -K_yx theta0 m sinh(m(L - x))/cosh(mL).
    scale = -K_YX * THETA_0 * M / math.cosh(M * LENGTH)
    text = MODEL.format(
        length=LENGTH, height=HEIGHT, top=_sinh_flux(scale), bottom=_sinh_flux(-scale)
    )
    out = shared_dir / "aniso_tissue"
    report = run(write_model("aniso_tissue", text), out)
    assert report.ok, [str(p) for p in report.problems]

    rows = probe_rows(out / "main_tissue_probes.csv")
    assert len(rows) == 31
    for row in rows:
        assert float(row["temperature [K]"]) == pytest.approx(
            _exact(float(row["x [m]"])), abs=1e-5
        )

    flows = {
        e["boundary"]: e["value"]
        for e in report.manifest["boundary_quantities"]
        if e["name"] == "heat_flow"
    }
    skin = -K_XX * THETA_0 * M * math.tanh(M * LENGTH) * HEIGHT
    side = K_YX * THETA_0 * (1 - 1 / math.cosh(M * LENGTH))  # out through the top, W/m
    assert flows["skin"] == pytest.approx(skin, rel=1e-5)
    assert flows["core"] == pytest.approx(0.0, abs=1e-6 * abs(skin))
    assert flows["top"] == pytest.approx(side, rel=1e-5)
    assert flows["bottom"] == pytest.approx(-side, rel=1e-5)
    entry = report.manifest["anisotropic_materials"]["muscle"]["thermal_conductivity"]
    assert entry["matrix_si"][0][0] == pytest.approx(K_XX)
    assert entry["matrix_si"][0][1] == pytest.approx(K_YX)

r"""Perfusion that the damage reduces, in tissue with a contact resistance (ADR 0020, ADR 0032).

A stationary step accumulates no damage, so :math:`f(\Omega) = 1` and the temperature is that
of the undamaged perfusion. Two slabs of tissue, joined by a contact resistance :math:`R_c`, a
fixed temperature at each end, with :math:`\theta = T - T_a`:

.. math::

    k \theta_i'' = h_i \theta_i, \quad h_i = \omega_i \rho_b c_b, \qquad
    -k \theta_1' = -k \theta_2' = (\theta_1 - \theta_2) / R_c \text{ at the joint.}

With :math:`m_i = \sqrt{h_i / k}` and :math:`g_i = k m_i`, the temperatures of the two sides of
the joint solve a 2 x 2 linear system. The damage field is built on the sub-mesh of each slab;
with the cells of the whole mesh the run stopped with an ``IndexError``. A slab may also have
no damage parameters at all. Each check holds under ``mpirun -n 2``.
"""

from __future__ import annotations

from collections.abc import Callable
from math import cosh, sinh, sqrt
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K = 0.5  # W/(m*K)
RHO_B, C_B, T_A = 1050.0, 3617.0, 310.15  # kg/m^3, J/(kg*K), K
OMEGA = (5.0e-3, 2.0e-3)  # 1/s
LENGTH = 0.01  # m, each slab
R_C = 0.02  # m^2*K/W, about the resistance of a slab
HOT, COLD = 30.0, 5.0  # K above T_a, at the ends

MODEL = """\
schema_version: 1
name: joined
geometry:
  space: 1d
  regions: [first, second]
  boundaries: [left, right]
  interfaces: {{joint: {{between: [first, second]}}}}
  source:
    shapes:
      a: {{primitive: interval, size: [{length!r} m]}}
      b: {{primitive: interval, size: [{length!r} m], origin: [{length!r} m]}}
    regions: {{first: a, second: b}}
    boundaries: {{left: a.xmin, right: b.xmax}}
mesh: {{max_size: {size!r} m}}
materials:
  one: {{regions: first, properties: {{blood_perfusion_rate: {omega[0]!r} 1/s, {tissue}}}}}
  two: {{regions: second, properties: {{blood_perfusion_rate: {omega[1]!r} 1/s, {second}}}}}
physics:
  bio:
    type: bioheat
    discretization: {{degree: 2}}
    options: {{thermal_damage: arrhenius, {options}}}
    parameters:
      blood_density: {rho_b!r} kg/m^3
      blood_heat_capacity: {c_b!r} J/(kg*K)
      arterial_temperature: {t_a!r} K
    boundary_conditions:
      - {{type: temperature, boundaries: left, temperature: {hot!r} K}}
      - {{type: temperature, boundaries: right, temperature: {cold!r} K}}
      - {{type: thermal_contact, boundaries: joint, contact_resistance: {r_c!r} m^2*K/W}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
PLAIN = f"thermal_conductivity: {K} W/(m*K)"
TISSUE = f"{PLAIN}, damage_frequency_factor: 2.0e30 1/s, damage_activation_energy: 2.0e5 J/mol"


def _exact() -> tuple[float, float]:
    """Heat flux through the joint and into the left end, in W/m^2."""
    m = [sqrt(w * RHO_B * C_B / K) for w in OMEGA]
    g = [K * x for x in m]
    c, s = [cosh(x * LENGTH) for x in m], [sinh(x * LENGTH) for x in m]
    # Flux at the joint out of slab 1, g1 (HOT - a c1) / s1; into slab 2, g2 (b c2 - COLD) / s2;
    # both are (a - b) / R_C, a and b the two sides of the joint
    a11, a12, b1 = g[0] * c[0] / s[0] + 1 / R_C, -1 / R_C, g[0] * HOT / s[0]
    a21, a22, b2 = -1 / R_C, g[1] * c[1] / s[1] + 1 / R_C, g[1] * COLD / s[1]
    det = a11 * a22 - a12 * a21
    a, b = (b1 * a22 - a12 * b2) / det, (a11 * b2 - a21 * b1) / det
    return (a - b) / R_C, g[0] * (HOT * c[0] - a) / s[0]


@pytest.mark.parametrize(
    ("options", "second"),
    [
        ("perfusion_damage: exponential", TISSUE),
        ("perfusion_damage: stasis", TISSUE),
        ("perfusion_damage: exponential, damage_field: cellwise", TISSUE),
        ("perfusion_damage: exponential", PLAIN),
        ("perfusion_damage: none", PLAIN),
    ],
    ids=["exponential", "stasis", "cellwise", "one_slab", "no_feedback_one_slab"],
)
def test_a_stationary_step_has_the_undamaged_perfusion_on_both_sides(
    options: str, second: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    text = MODEL.format(
        length=LENGTH,
        size=LENGTH / 40,
        omega=OMEGA,
        tissue=TISSUE,
        second=second,
        options=options,
        rho_b=RHO_B,
        c_b=C_B,
        t_a=T_A,
        hot=T_A + HOT,
        cold=T_A + COLD,
        r_c=R_C,
    )
    report = run(write_model("joined", text), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    flows = {
        q["boundary"]: q["value"]
        for q in report.manifest["boundary_quantities"]
        if q["name"] == "heat_flow" and q.get("from") != "second"  # out of the first slab
    }
    joint, entering = _exact()
    print(f"joint {flows['joint'] / joint - 1:.2e}, left {-flows['left'] / entering - 1:.2e}")
    assert flows["joint"] == pytest.approx(joint, rel=1e-7)
    assert -flows["left"] == pytest.approx(entering, rel=1e-7)

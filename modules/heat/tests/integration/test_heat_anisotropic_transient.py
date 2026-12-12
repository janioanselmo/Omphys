r"""Transient rotated slab (ADR 0048, verification 2): erfc with the normal conductivity.

A semi-infinite solid :math:`x > 0` whose face :math:`x = 0` is held at
:math:`T_s` from a uniform :math:`T_0` heats as

.. math::

    T = T_0 + (T_s - T_0)\,\mathrm{erfc}\!\left(\frac{x}{2\sqrt{\alpha (t + \tau)}}\right),
    \qquad \alpha = \frac{k_{nn}}{\rho c_p},

with time counted from :math:`-\tau` (so the start is smooth). The material is
orthotropic, principal values 10 and 1 W/(m K) rotated by 30 deg from the
slab's normal :math:`x`: the temperature depends on :math:`x` only, and then
:math:`\nabla \cdot (K \nabla T) = K_{xx} \partial_{xx} T`, so the diffusivity is
that of the normal direction, :math:`k_{nn} = n \cdot K n = K_{xx}` (7.75 W/(m K),
neither principal value). The flux :math:`-K \nabla T` has the transverse part
:math:`-K_{yx} \partial_x T`, which the test gives on the y faces (inward flux
:math:`\pm K_{yx} \partial_x T`, in UFL through the context's time) so the strip
of height 0.1 m stands for the whole slab; the far face, at 6.7 diffusion lengths,
is held at :math:`T_0`.

The conductivity, density and heat capacity come from the model file, the faces'
temperatures too; the backend's ``integrate`` advances the formulation's forms.
P2 on a mesh fine enough for the time error to dominate: the L2 error at
:math:`t` = 1000 s converges at order 1 with backward Euler and 2 with
Crank-Nicolson.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.domain.shared import Identifier
from omphys.domain.study import Transient
from omphys.infrastructure.fenicsx import FenicsxContext, integrate
from omphys.infrastructure.gmsh.primitives import GmshPrimitiveMesher
from omphys.interfaces.api import validate
from omphys_heat.infrastructure.fenicsx import HeatFenicsxFormulation

pytestmark = pytest.mark.integration

COS, SIN = math.cos(math.radians(30)), math.sin(math.radians(30))
K_XX = 10 * COS**2 + SIN**2  # W/(m*K): k_nn along the slab's normal
K_YX = 9 * COS * SIN  # W/(m*K)
RHO_C = 1.0e6  # J/(m^3*K)
ALPHA = K_XX / RHO_C  # m^2/s
TAU, END = 1000.0, 1000.0  # s
T_0, T_S = 300.0, 400.0  # K
LENGTH = 1.0  # m: LENGTH / sqrt(alpha (TAU + END)) = 8, erfc(4) = 1.5e-8

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [slab]
  boundaries: [face, far, sides]
  source:
    primitive: rectangle
    size: [{length!r} m, 0.1 m]
    sides: {{face: xmin, far: xmax, sides: [ymin, ymax]}}
mesh: {{max_size: 0.0125 m}}
materials:
  ply:
    regions: slab
    orientation: {{angle: 30 deg}}
    properties:
      thermal_conductivity: {{principal: ["10 W/(m*K)", "1 W/(m*K)"]}}
      density: 1000 kg/m^3
      heat_capacity: 1000 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: temperature, boundaries: face, temperature: {t_s!r} K}}
      - {{type: temperature, boundaries: far, temperature: {t_0!r} K}}
      - {{type: heat_flux, boundaries: sides, heat_flux: 0 W/m^2}}
    initial: {{temperature: {t_0!r} K}}
studies:
  main:
    steps:
      - {{type: transient, scheme: {scheme}, span: {{end: {end!r} s, step: {dt!r} s}}}}
"""


def _exact(x: Any, t: Any) -> Any:
    """The erfc profile at time ``t`` (s, counted from the smooth start), in K."""
    import ufl

    return T_0 + (T_S - T_0) * (1 - ufl.erf(x[0] / (2 * ufl.sqrt(ALPHA * (t + TAU)))))


def _error(path: Path) -> float:
    """Integrate the model of ``path`` with P2; return the L2 error at the end (K m)."""
    import numpy as np
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    report = validate(path)
    assert report.model is not None and report.document is not None, report.problems
    model = report.model
    mesh = GmshPrimitiveMesher().mesh(model, report.document.geometry.source, path.parent)
    setup = model.physics[0]
    step = model.studies[0].steps[0]
    assert isinstance(step, Transient)
    context = FenicsxContext(model, mesh, setup, step)
    formulation = HeatFenicsxFormulation(2)
    forms = formulation.stationary(context, setup)
    mass = formulation.mass(context, setup, forms.space)
    assert mass is not None

    domain = context.mesh
    x = ufl.SpatialCoordinate(domain)
    exact = _exact(x, context.time)
    conductivity = ufl.as_matrix([[K_XX, K_YX], [K_YX, SIN**2 * 10 + COS**2]])
    inward = ufl.dot(conductivity * ufl.grad(exact), ufl.FacetNormal(domain))
    v = ufl.TestFunction(forms.space)
    forms.L = forms.L + inward * v * context.ds([Identifier("sides")])

    state = fem.Function(forms.space)
    context.time.value = 0.0
    state.interpolate(fem.Expression(exact, forms.space.element.interpolation_points))
    options = {"ksp_type": "preonly", "pc_type": "lu"}
    integrate(context, forms, mass, state, step, options, f"aniso_erfc_{path.stem}_")
    assert float(context.time.value) == pytest.approx(END)

    dx = ufl.dx(domain=domain, metadata={"quadrature_degree": 8})
    local = fem.assemble_scalar(fem.form((state - exact) ** 2 * dx))
    return float(np.sqrt(domain.comm.allreduce(local, op=MPI.SUM)))


@pytest.mark.parametrize(
    ("scheme", "expected"), [("backward_euler", 1.0), ("crank_nicolson", 2.0)]
)
def test_rotated_slab_follows_erfc_with_the_normal_conductivity(
    scheme: str, expected: float, write_model: Callable[[str, str], Path]
) -> None:
    import numpy as np

    steps = (200.0, 100.0, 50.0)
    errors = []
    for dt in steps:
        name = f"erfc_{scheme}_{int(dt)}"
        text = MODEL.format(
            name=name, length=LENGTH, t_s=T_S, t_0=T_0, scheme=scheme, end=END, dt=dt
        )
        errors.append(_error(write_model(name, text)))
    rate = np.polyfit(np.log(steps), np.log(errors), 1)[0]
    print(f"erfc {scheme}: errors {errors}, rate {rate:.2f}")
    assert rate == pytest.approx(expected, abs=0.15), (rate, errors)

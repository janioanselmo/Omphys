r"""Absorbing boundaries and walls of a real metal against closed solutions (ADR 0072).

A mode of a guide is plane waves at one angle from the axis, :math:`\cos \theta = \beta / k`, so
an absorbing end shows the reflection at that angle, the frequency choosing it.
"""

from __future__ import annotations

import cmath
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from omphys.interfaces.api import run, sweep
from omphys_rf.domain.constants import EPS_0, LIGHT_SPEED, MU_0, surface_resistance

pytestmark = pytest.mark.integration

Write = Callable[[str, str], Path]
A, B, L = 22.86e-3, 10.16e-3, 0.03

GUIDE = f"""\
schema_version: 1
name: guide
geometry:
  space: 3d
  regions: [guide]
  boundaries: [inlet, outlet, walls]
  source:
    primitive: box
    size: [{L} m, {A} m, {B} m]
    sides: {{inlet: xmin, outlet: xmax, walls: [ymin, ymax, zmin, zmax]}}
mesh: {{max_size: SIZE}}
materials:
  air: {{regions: guide, properties: {{relative_permittivity: 1}}}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: FREQUENCY}}
    boundary_conditions:
      - {{WALLS, boundaries: walls}}
      - {{type: port, boundaries: inlet, number: 1, incident_power: 1 W}}
      - {{OUTLET, boundaries: outlet}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
PEC, OUT = "type: perfect_electric_conductor", "type: port, number: 2"


def _guide(frequency: float, walls: str = PEC, outlet: str = OUT, size: str = "4.5 mm") -> str:
    text = GUIDE.replace("SIZE", size).replace("FREQUENCY", f"{frequency} Hz")
    return text.replace("WALLS", walls).replace("OUTLET", outlet)


def _run(write_model: Write, name: str, text: str) -> tuple[dict[str, float], list[str]]:
    """Run a model; return its quantities (``name`` or ``name.boundary``) and its notes."""
    path = write_model(name, text)
    report = run(path, path.parent / name)
    assert report.ok, [str(p) for p in report.problems]
    manifest: dict[str, Any] = report.manifest
    found = {q["name"]: q["value"] for q in manifest.get("region_quantities", [])}
    for q in manifest.get("boundary_quantities", []):
        found[f"{q['name']}.{q['boundary']}"] = q["value"]
    return found, manifest["engine"]["notes"]


def _numbers(frequency: float) -> tuple[float, float]:
    """k and beta of TE10 in air."""
    k = 2 * math.pi * frequency / LIGHT_SPEED
    return k, math.sqrt(k**2 - (math.pi / A) ** 2)


@pytest.mark.parametrize(
    ("frequency", "angle"), [(7e9, 69.5), (8e9, 55.0), (10e9, 41.0), (13e9, 30.3)]
)
def test_the_reflection_of_an_absorbing_end(
    frequency: float, angle: float, write_model: Write
) -> None:
    """TE10: the electric field is across the plane of incidence."""
    k, beta = _numbers(frequency)
    cosine = beta / k
    assert math.degrees(math.acos(cosine)) == pytest.approx(angle, abs=0.1)
    text = _guide(frequency, outlet="type: absorbing", size="3 mm")
    found, notes = _run(write_model, f"end{frequency:.0f}", text)
    s11 = complex(found["s_11_real"], found["s_11_imag"])
    exact = -(1 - cosine) / (1 + cosine) * cmath.exp(-2j * beta * L)
    print(f"{angle} degrees: S11 {s11}, exact {exact}")
    assert abs(s11 - exact) < 5e-3
    # what does not come back leaves, by construction
    left = 1 - abs(s11) ** 2 - found["port_1_other_modes"]
    assert found["outgoing_power.outlet"] == pytest.approx(left, rel=1e-6)
    assert "outgoing_power.walls" not in found
    said = [n for n in notes if "absorbing boundary outlet" in n]
    if abs(exact) ** 2 < 0.01:
        assert not said
    else:
        assert len(said) == 1
        assert f"arrives at about {angle:.0f} degrees" in said[0]


@pytest.mark.parametrize("layer", [False, True])
def test_a_wave_with_the_magnetic_field_across_the_plane(layer: bool, write_model: Write) -> None:
    """TM11 of a square guide, from a current along the axis: the other polarisation.

    With an absorbing end, and with a matched layer of 12 mm in its place.

    The axial field between the current and the end is A e^(-j beta x) + B e^(+j beta x).
    """
    side, length, frequency = 0.03, 0.03, 10e9
    text = f"""\
schema_version: 1
name: tm
geometry:
  space: 3d
  regions: [source, guide]
  boundaries: [metal, outlet]
  source:
    shapes:
      s: {{primitive: box, size: [5 mm, {side} m, {side} m], origin: [-5 mm, 0 m, 0 m]}}
      g: {{primitive: box, size: [{length} m, {side} m, {side} m]}}
    regions: {{source: s, guide: g}}
    boundaries:
      metal: [s.xmin, s.ymin, s.ymax, s.zmin, s.zmax, g.ymin, g.ymax, g.zmin, g.zmax]
      outlet: g.xmax
mesh: {{max_size: 3 mm}}
materials:
  air: {{regions: [source, guide], properties: {{relative_permittivity: 1}}}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: {frequency} Hz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: metal}}
      - {{type: absorbing, boundaries: outlet}}
    sources:
      - type: current_density
        regions: source
        current_density_real_x:
          {{expression: "1e3[A/m^2]*sin(pi*y/{side}[m])*sin(pi*z/{side}[m])"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  axis:
    line:
      from: [2 mm, {side / 2} m, {side / 2} m]
      to: [{length - 0.002} m, {side / 2} m, {side / 2} m]
      points: 14
"""
    import numpy as np
    from mpi4py import MPI

    if layer:
        for old, new in (
            ("regions: [source, guide]\n  bound", "regions: [source, guide, end]\n  bound"),
            (
                "    regions: {source: s",
                f"      e: {{primitive: box, size: [12 mm, {side} m, {side} m], "
                f"origin: [{length} m, 0 m, 0 m]}}\n    regions: {{end: e, source: s",
            ),
            ("g.zmin, g.zmax]", "g.zmin, g.zmax, e.ymin, e.ymax, e.zmin, e.zmax]"),
            ("outlet: g.xmax", "outlet: e.xmax"),
            ("air: {regions: [source, guide]", "air: {regions: [source, guide, end]"),
            ("type: absorbing", "type: perfect_electric_conductor"),
            ("    sources:\n", "    sources:\n      - {type: matched_layer, regions: end}\n"),
        ):
            assert text.count(old) == 1, old
            text = text.replace(old, new)
    _, notes = _run(write_model, "tm", text)
    path = write_model("tm", text).parent / "tm"
    fitted = None
    if MPI.COMM_WORLD.rank == 0:
        values = []
        for name in ("main_waves_probes.csv", "main_waves_electric_field_imag_probes.csv"):
            rows = np.genfromtxt(path / name, delimiter=",", names=True, dtype=None)
            values.append((rows["x_m"], rows[rows.dtype.names[6]]))
        x, field = values[0][0], values[0][1] + 1j * values[1][1]
        k = 2 * math.pi * frequency / LIGHT_SPEED
        beta = math.sqrt(k**2 - 2 * (math.pi / side) ** 2)
        waves = np.exp(np.outer(x, [-1j * beta, 1j * beta]))
        fitted = np.linalg.lstsq(waves, field, rcond=None)[0], beta / k, beta
    (out, back), cosine, beta = MPI.COMM_WORLD.bcast(fitted, root=0)
    ratio = back / out * cmath.exp(2j * beta * length)
    exact = (1 - cosine) / (1 + cosine)
    angle = math.degrees(math.acos(cosine))
    print(f"TM at {angle:.1f} degrees: {ratio}, exact {exact} (of the magnetic field)")
    if layer:
        assert abs(ratio) < 5e-3
        return
    assert abs(ratio) == pytest.approx(exact, abs=5e-3)
    # the normal field converges from above: 48 degrees with cells of 5 mm, 46 with 3 mm
    (said,) = [n for n in notes if "absorbing boundary outlet" in n]
    assert float(said.split("arrives at about ")[1].split()[0]) == pytest.approx(angle, abs=1.6)


def test_the_power_out_is_the_flux_of_the_field(
    write_model: Write, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In a medium with losses, against Re(E x H*)/2 with H from the curl of E."""
    import ufl
    from dolfinx import fem
    from mpi4py import MPI

    from omphys_rf.infrastructure.fenicsx import WavesFenicsxFormulation

    reported = WavesFenicsxFormulation.boundary_quantities
    flux: list[float] = []

    def spied(self: Any, context: Any, setup: Any, u: Any) -> Any:
        real, imag = u
        n = ufl.FacetNormal(context.mesh)
        cross = ufl.cross(imag, ufl.curl(real)) - ufl.cross(real, ufl.curl(imag))
        omega = 2 * math.pi * 10e9
        form = context.form(ufl.dot(cross, n) / (2 * omega * MU_0) * context.ds(["outlet"]))
        flux.append(context.mesh.comm.allreduce(fem.assemble_scalar(form), op=MPI.SUM))
        return reported(self, context, setup, u)

    monkeypatch.setattr(WavesFenicsxFormulation, "boundary_quantities", spied)
    eps, loss, current = 3.0, 1.0, 1e3
    text = f"""\
schema_version: 1
name: lossy
geometry:
  space: 3d
  regions: [source, medium]
  boundaries: [back, outlet, plates, sides]
  source:
    shapes:
      s: {{primitive: box, size: [2 mm, 3 mm, 3 mm], origin: [-2 mm, 0 mm, 0 mm]}}
      m: {{primitive: box, size: [8 mm, 3 mm, 3 mm]}}
    regions: {{source: s, medium: m}}
    boundaries:
      back: s.xmin
      outlet: m.xmax
      plates: [s.zmin, s.zmax, m.zmin, m.zmax]
      sides: [s.ymin, s.ymax, m.ymin, m.ymax]
mesh: {{max_size: 1.5 mm}}
materials:
  lossy:
    regions: [source, medium]
    properties: {{relative_permittivity: {eps}, dielectric_loss: {loss}}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: 10 GHz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: plates}}
      - {{type: perfect_magnetic_conductor, boundaries: [back, sides]}}
      - {{type: absorbing, boundaries: outlet}}
    sources:
      - {{type: current_density, regions: source, current_density_real_z: {current} A/m^2}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""
    found, notes = _run(write_model, "lossy", text)
    # a sheet of current J dx' and its image in the magnetic wall, over the thickness t
    k = 2 * math.pi * 10e9 / LIGHT_SPEED * cmath.sqrt(eps - 1j * loss)
    eta = 2 * math.pi * 10e9 * MU_0 / k
    t, d = 2e-3, 8e-3
    field = -eta * current * cmath.sin(k * t) / k * cmath.exp(-1j * k * (t + d))
    exact = (1 / eta).real / 2 * abs(field) ** 2 * 9e-6
    power = found["outgoing_power.outlet"]
    print(f"outgoing {power}, flux of the curl {flux[-1]}, exact {exact}")
    assert power == pytest.approx(exact, rel=5e-3)
    assert flux[-1] == pytest.approx(exact, rel=2e-2)
    assert not [n for n in notes if "absorbing boundary" in n]  # at a right angle


def _attenuation(conductivity: float, frequency: float, permeability: float = 1) -> float:
    """Attenuation of TE10 in air, in Np/m, to first order in the losses of the walls."""
    k, beta = _numbers(frequency)
    resistance = surface_resistance(2 * math.pi * frequency, conductivity, permeability)
    eta = math.sqrt(MU_0 / EPS_0)
    return resistance * (2 * B * math.pi**2 + A**3 * k**2) / (A**3 * B * beta * k * eta)


@pytest.mark.parametrize(("conductivity", "permeability"), [(5.8e7, 1), (1e4, 1), (4e7, 100)])
def test_the_attenuation_of_a_guide_of_real_metal(
    conductivity: float, permeability: float, write_model: Write
) -> None:
    walls = f"type: surface_impedance, electrical_conductivity: {conductivity} S/m"
    if permeability != 1:
        walls += f", relative_permeability: {permeability}"
    found, notes = _run(write_model, f"metal{conductivity:.0f}", _guide(10e9, walls, size="3 mm"))
    lost = 2 * _attenuation(conductivity, 10e9, permeability) * L
    power = found["wall_dissipated_power.walls"]
    print(
        f"{conductivity} S/m, mu_r {permeability}: lost {power}, exact {1 - math.exp(-lost)}, S11 "
        f"{found['s_11_modulus']}, S21 {found['s_21_modulus']}, other modes "
        f"{found['port_1_other_modes'] + found['port_2_other_modes']}"
    )
    assert power == pytest.approx(1 - math.exp(-lost), rel=2e-2)
    # the ports take the mode of a guide without losses
    assert found["s_21_modulus"] == pytest.approx(math.exp(-lost / 2), abs=1e-3)
    assert found["s_11_modulus"] < 3e-3
    total = power + sum(found[f"port_{i}_other_modes"] for i in (1, 2))
    total += found["s_11_modulus"] ** 2 + found["s_21_modulus"] ** 2
    assert total == pytest.approx(1, abs=1e-6)  # by construction
    (wall,) = [n for n in notes if "wall walls: skin depth" in n]
    assert "smallest cell" not in wall
    ports = [n for n in notes if "the port may reflect up to" in n]
    assert len(ports) == (2 if conductivity == 1e4 else 0)


def test_a_model_with_both(write_model: Write) -> None:
    """A guide of a poor metal with an open end: the powers of a port and both boundaries."""
    walls = "type: surface_impedance, electrical_conductivity: 1e4 S/m"
    text = _guide(10e9, walls, "type: absorbing")
    found, _ = _run(write_model, "both", text)
    total = found["s_11_modulus"] ** 2 + found["port_1_other_modes"]
    total += found["wall_dissipated_power.walls"] + found["outgoing_power.outlet"]
    assert total == pytest.approx(1, abs=1e-6)
    assert found["wall_dissipated_power.walls"] > 0.03


def test_an_absorbing_boundary_of_a_medium_that_varies_along_it(write_model: Write) -> None:
    r"""The impedance is that of each point: a field made for it, from a current in the volume.

    :math:`k(y) = k_0 (1.8 + 0.4 \cos(\pi y / b))` and :math:`E_z = e^{-j k(y) x^2 / 2 l}`, which
    has no slope at x = 0 and leaves with :math:`-j k(y)` at x = l.
    """
    length, width, height, frequency = 9e-3, 9e-3, 3e-3, 10e9
    omega = 2 * math.pi * frequency
    k0 = omega / LIGHT_SPEED
    index = f"(1.8 + 0.4*cos(pi*y/{width}[m]))"
    k, g = f"{k0}[1/m]*{index}", f"(x^2/{2 * length}[m])"
    slope = f"({-0.4 * k0 * math.pi / width}[1/m^2]*sin(pi*y/{width}[m]))"
    bend = f"({-0.4 * k0 * (math.pi / width) ** 2}[1/m^3]*cos(pi*y/{width}[m]))"
    # E_xx + E_yy + k^2 E = (p - j q) e^(-j angle), and J is that over j w mu_0
    p = f"(({k})^2 - ({k}*x/{length}[m])^2 - ({slope}*{g})^2)"
    q = f"({k}/{length}[m] + {bend}*{g})"
    angle = f"({k}*{g})"
    size = f"{1 / (omega * MU_0)}[A/V*m]*1[V/m]"
    real = f"-{size}*({p}*sin({angle}) + {q}*cos({angle}))"
    imag = f"-{size}*({p}*cos({angle}) - {q}*sin({angle}))"
    text = f"""\
schema_version: 1
name: graded
geometry:
  space: 3d
  regions: [medium]
  boundaries: [back, outlet, plates, sides]
  source:
    primitive: box
    size: [{length} m, {width} m, {height} m]
    sides: {{back: xmin, outlet: xmax, sides: [ymin, ymax], plates: [zmin, zmax]}}
mesh: {{max_size: 1.5 mm}}
materials:
  graded:
    regions: medium
    properties: {{relative_permittivity: {{expression: "{index}^2"}}}}
physics:
  waves:
    type: electromagnetic_waves
    parameters: {{frequency: {frequency} Hz}}
    boundary_conditions:
      - {{type: perfect_electric_conductor, boundaries: plates}}
      - {{type: perfect_magnetic_conductor, boundaries: [back, sides]}}
      - {{type: absorbing, boundaries: outlet}}
    sources:
      - type: current_density
        regions: medium
        current_density_real_z: {{expression: "{real}"}}
        current_density_imag_z: {{expression: "{imag}"}}
studies:
  main: {{steps: [{{type: stationary}}]}}
probes:
  low: {{point: [{length} m, {0.1 * width} m, {height / 2} m]}}
  high: {{point: [{length} m, {0.9 * width} m, {height / 2} m]}}
"""
    import csv

    from mpi4py import MPI

    found, _ = _run(write_model, "graded", text)
    folder = write_model("graded", text).parent / "graded"
    power = found["outgoing_power.outlet"]
    exact = 1.8 * k0 * width * height / (2 * omega * MU_0)
    print(f"outgoing {power}, exact {exact}")
    assert power == pytest.approx(exact, rel=1e-3)
    if MPI.COMM_WORLD.rank:
        return
    parts = []
    for name in ("main_waves_probes.csv", "main_waves_electric_field_imag_probes.csv"):
        with (folder / name).open(encoding="utf-8", newline="") as stream:
            header, *rows = csv.reader(stream)
        axial = header.index("z [m]") + 3  # after the place, the components x, y and z
        spot = header.index("probe")
        parts.append({row[spot]: float(row[axial]) for row in rows})
    for name, y in (("low", 0.1), ("high", 0.9)):
        value = complex(parts[0][name], parts[1][name])
        wave = cmath.exp(-0.5j * k0 * (1.8 + 0.4 * math.cos(math.pi * y)) * length)
        print(f"{name}: {value}, exact {wave}")
        assert abs(value - wave) < 2e-3


def test_a_sweep_with_a_wall_and_an_open_end(write_model: Write) -> None:
    """The frequency changes the impedance of both: each row is its own closed value."""
    import csv

    from mpi4py import MPI

    if MPI.COMM_WORLD.size > 1:
        return  # the sweep starts its own processes
    walls = "type: surface_impedance, electrical_conductivity: 5.8e7 S/m"
    text = _guide(1, walls, "type: absorbing").replace("1 Hz", "$f")
    text = text.replace("mesh: {", "parameters: {f: 10 GHz}\nmesh: {", 1)
    names = ["s_11_modulus", "port_1_other_modes"]
    wanted = [f"total.waves.{name}" for name in names]
    wanted += [
        "boundary.waves.wall_dissipated_power.walls",
        "boundary.waves.outgoing_power.outlet",
    ]
    text += f"sweep:\n  parameters: {{f: [8 GHz, 13 GHz]}}\n  results: [{', '.join(wanted)}]\n"
    path = write_model("sweep", text)
    folder = path.parent / "sweep"
    assert sweep(path, folder).ok
    with (folder / "sweep.csv").open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 2
    for frequency, row in zip((8e9, 13e9), rows, strict=True):
        values = {name.split(" [")[0]: value for name, value in row.items()}
        k, beta = _numbers(frequency)
        exact = (k - beta) / (k + beta)
        decay = _attenuation(5.8e7, frequency)
        # the wave goes down the guide and comes back; a little power per length of each
        lost = (1 - math.exp(-2 * decay * L)) * (1 + exact**2)
        size = float(values["total.waves.s_11_modulus"])
        taken = float(values["boundary.waves.wall_dissipated_power.walls"])
        print(f"{frequency}: S11 {size}, exact {exact}; walls {taken}, about {lost}")
        assert size == pytest.approx(exact, abs=5e-3)
        assert taken == pytest.approx(lost, rel=0.05)
        out = float(values["boundary.waves.outgoing_power.outlet"])
        other = float(values["total.waves.port_1_other_modes"])
        assert size**2 + taken + out + other == pytest.approx(1, abs=1e-6)


def test_the_notes_where_the_estimates_fail(write_model: Write) -> None:
    """A guide below its cut-off, where no angle exists, and a skin depth near the cells."""
    walls, wall = PEC, "type: surface_impedance, electrical_conductivity: 100 S/m"
    text = _guide(5e9, walls, "type: absorbing", size="6 mm").replace(
        "type: port, boundaries: inlet, number: 1, incident_power: 1 W",
        f"{wall}, boundaries: inlet",
    )
    text = text.replace(
        "studies:\n",
        "    sources:\n      - {type: current_density, regions: guide, "
        "current_density_real_z: {expression: "
        f'"1[A/m^2]*sin(pi*y/{A}[m])"}}}}\nstudies:\n',
    )
    _, notes = _run(write_model, "cutoff", text)
    (said,) = [n for n in notes if "absorbing boundary outlet" in n]
    assert "not that of a wave that leaves" in said and "degrees" not in said
    (said,) = [n for n in notes if "wall inlet: skin depth" in n]
    assert "less than 20 skin depths" in said

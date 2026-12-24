r"""Two Omphys processes, coupled through preCICE, against one Omphys run of the whole.

A slab of two materials, hot on the left and cooled on the right, is cut at the joint. The
left half takes the temperature of the joint and gives the flow through it; the right half
does the opposite (or both exchange both, Robin-Robin). On meshes that match at the joint,
with backward Euler and an implicit coupling, the two halves solve the discrete problem of
the whole, so the difference is the tolerance of the coupling and not that of the mesh.

These tests need preCICE and its Python bindings (marker ``cosim``) and run in the
co-simulation job. They start the two runs themselves, so they are not run under mpirun.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import subprocess
import sys
import textwrap
from collections.abc import Mapping
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("dolfinx")
pytest.importorskip("precice")

pytestmark = [pytest.mark.integration, pytest.mark.cosim]

LIMIT = 300
"""Longest time a pair of runs may take, in s."""

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 1d
  regions: [{regions}]
  boundaries: [{boundaries}]
  source: {{primitive: interval, {size}, sides: {{{sides}}}}}
mesh: {{max_size: 0.5 mm}}
materials:
{materials}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
    initial: {{temperature: 300 K}}
studies:
  main:
    steps:
      - {{type: transient, span: {{end: 40 s, step: {step} s}}}}
probes:
{probes}
{block}
"""

MATERIALS = {
    "a": ("{thermal_conductivity: 15 W/(m*K), density: 8000 kg/m^3, heat_capacity: 500 J/(kg*K)}"),
    "b": ("{thermal_conductivity: 40 W/(m*K), density: 2700 kg/m^3, heat_capacity: 900 J/(kg*K)}"),
}

HOT = "{type: temperature, boundaries: hot, temperature: 380 K}"
COOLED = (
    "{type: convection, boundaries: cold, heat_transfer_coefficient: 2000 W/(m^2*K), "
    "external_temperature: 290 K}"
)

READ_T = "Temperature: {name: T_in, unit: K}"
READ_Q = "Heat-Flux: {name: q_in, unit: W/m^2}"


def _materials(regions: str) -> str:
    return "\n".join(
        f"  m{r}: {{regions: {r}, properties: {MATERIALS[r]}}}" for r in regions.split(", ")
    )


def _model(
    name: str,
    regions: str,
    conditions: list[str],
    probes: Mapping[str, str],
    block: str = "",
    step: float = 2.0,
) -> str:
    """Write the model of the whole slab (20 mm) or of one half (10 mm)."""
    left = regions.startswith("a")
    halves = {"a, b": ("hot", "cold"), "a": ("hot", "joint"), "b": ("joint", "cold")}
    ends = halves[regions]
    if regions == "a, b":
        size = "layers: {a: 10 mm, b: 10 mm}"
    else:
        origin = "0 mm" if left else "10 mm"
        size = f"size: [10 mm], origin: [{origin}]"
    return MODEL.format(
        name=name,
        regions=regions,
        boundaries=", ".join(ends),
        size=size,
        sides=f"{ends[0]}: xmin, {ends[1]}: xmax",
        materials=_materials(regions),
        conditions="\n".join(f"      - {c}" for c in conditions),
        probes="\n".join(f"  {k}: {{point: [{v}]}}" for k, v in probes.items()),
        step=step,
        block=block,
    )


def _block(participant: str, read: list[str], write: list[str]) -> str:
    text = f"""\
        co_simulation:
          type: precice
          participant: {participant}
          configuration: ../precice-config.xml
          study: main
          interfaces:
            joint:
              mesh: {participant}-Mesh
              physics: heat
              read: {{{", ".join(read)}}}
              write: {{{", ".join(write)}}}
        """
    return textwrap.dedent(text)


def _configuration(
    scheme: str, window: float, gives: Mapping[str, list[str]], constant: bool = False
) -> str:
    """Write a preCICE configuration for participants Left and Right.

    ``gives`` has the data each one writes, on its own mesh. ``constant`` relaxes with a
    fixed factor instead of the quasi-Newton acceleration.
    """
    other = {"Left": "Right", "Right": "Left"}
    data = sorted({d for names in gives.values() for d in names})
    lines = ["<precice-configuration>"]
    lines += [f'<data:scalar name="{d}" />' for d in data]
    for name in gives:
        lines.append(f'<mesh name="{name}-Mesh" dimensions="2">')
        lines += [f'<use-data name="{d}" />' for d in data]
        lines.append("</mesh>")
    for name, written in gives.items():
        read = gives[other[name]]
        lines.append(f'<participant name="{name}">')
        lines.append(f'<provide-mesh name="{name}-Mesh" />')
        lines.append(f'<receive-mesh name="{other[name]}-Mesh" from="{other[name]}" />')
        lines += [f'<write-data name="{d}" mesh="{name}-Mesh" />' for d in written]
        lines += [f'<read-data name="{d}" mesh="{name}-Mesh" />' for d in read]
        lines.append(
            '<mapping:nearest-neighbor direction="read" constraint="consistent" '
            f'from="{other[name]}-Mesh" to="{name}-Mesh" />'
        )
        lines.append("</participant>")
    lines.append('<m2n:sockets acceptor="Left" connector="Right" exchange-directory=".." />')
    lines.append(f"<coupling-scheme:{scheme}>")
    lines.append('<participants first="Left" second="Right" />')
    lines.append(f'<max-time value="40" /><time-window-size value="{window}" />')
    exchanges = [(d, name) for name, written in gives.items() for d in written]
    implicit = scheme.endswith("implicit")
    for d, name in exchanges:
        # The joint starts at the uniform initial temperature, which is not zero.
        start = ' initialize="true"' if d == "Temperature" else ""
        lines.append(
            f'<exchange data="{d}" mesh="{name}-Mesh" from="{name}" to="{other[name]}"{start} />'
        )
    if implicit:
        lines.append('<max-iterations value="60" />')
        lines += [
            f'<relative-convergence-measure limit="1e-9" data="{d}" mesh="{name}-Mesh" />'
            for d, name in exchanges
        ]
        accelerated = [(d, n) for d, n in exchanges if n == "Right" or "parallel" in scheme]
    if implicit and constant:
        lines.append('<acceleration:constant><relaxation value="0.5" /></acceleration:constant>')
    elif implicit:
        lines.append("<acceleration:IQN-ILS>")
        lines += [f'<data name="{d}" mesh="{n}-Mesh" />' for d, n in accelerated]
        lines.append(
            '<initial-relaxation value="0.5" /><max-used-iterations value="20" />'
            '<time-windows-reused value="2" /><filter type="QR2" limit="1e-6" />'
        )
        lines.append("</acceleration:IQN-ILS>")
    lines += [f"</coupling-scheme:{scheme}>", "</precice-configuration>", ""]
    return "\n".join(lines)


def _environment() -> dict[str, str]:
    """Return the environment of a run, without that of an MPI launcher around the tests."""
    drop = ("PMI", "PMIX", "HYDRA", "MPI_")
    return {k: v for k, v in os.environ.items() if not k.startswith(drop)}


def _command(model: Path, processes: int) -> list[str]:
    launch = ["mpirun", "-n", str(processes)] if processes > 1 else []
    run = [sys.executable, "-m", "omphys", "run", model.name, "--output", "results"]
    return [*launch, *run]


def _run(folder: Path, models: Mapping[str, str], processes: int = 1) -> dict[str, Path]:
    """Run the models at the same time, each in its folder; return their results."""
    started: dict[str, subprocess.Popen[str]] = {}
    logs = {}
    try:
        for name, text in models.items():
            place = folder / name
            place.mkdir()
            (place / "model.yaml").write_text(text, encoding="utf-8")
            logs[name] = place / "run.log"
            with logs[name].open("w", encoding="utf-8") as log:
                started[name] = subprocess.Popen(
                    _command(place / "model.yaml", processes),
                    cwd=folder / name,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    env=_environment(),
                    text=True,
                )
        for name, process in started.items():
            try:
                code = process.wait(LIMIT)
            except subprocess.TimeoutExpired:
                code = -1
            said = "\n".join(
                f"{n}:\n{p.read_text(encoding='utf-8')[-3000:]}" for n, p in logs.items()
            )
            assert code == 0, f"{name} ended with {code}\n{said}"
    finally:
        for process in started.values():
            if process.poll() is None:
                process.kill()
    return {name: folder / name / "results" for name in models}


def _probes(results: Path) -> dict[str, dict[float, float]]:
    """Read the temperature of each probe by instant."""
    found: dict[str, dict[float, float]] = {}
    [path] = results.rglob("*_probes.csv")
    with path.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            time = next(float(v) for k, v in row.items() if k.startswith("time"))
            value = next(float(v) for k, v in row.items() if k.startswith("temperature"))
            found.setdefault(row["probe"], {})[time] = value
    return found


def _manifest(results: Path) -> dict[str, Any]:
    [path] = results.rglob("manifest.json")
    entry: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return entry


def _entry(manifest: Mapping[str, Any]) -> dict[str, Any]:
    entry: dict[str, Any] = manifest["engine"]["co_simulation"]
    return entry


LEFT = {"in_a": "4 mm", "joint_a": "10 mm"}
RIGHT = {"joint_b": "10 mm", "in_b": "16 mm"}


def _exchange(kind: str) -> tuple[dict[str, list[str]], str, str, str, str]:
    """Return what each half gives, and the conditions and blocks of both."""
    flux = "Heat-Flux: {flux: heat_flow, density: true}"
    if kind == "dirichlet-neumann":
        # Right needs the flow into it, which is the flow out of Left.
        return (
            {"Left": ["Heat-Flux"], "Right": ["Temperature"]},
            "{type: temperature, boundaries: joint, temperature: {expression: T_in}}",
            "{type: heat_flux, boundaries: joint, heat_flux: {expression: q_in}}",
            _block("Left", [READ_T], [flux]),
            _block("Right", [READ_Q], ["Temperature: {field: temperature}"]),
        )
    robin = (
        "{{type: convection, boundaries: joint, heat_transfer_coefficient: 3000 W/(m^2*K), "
        'external_temperature: {{expression: "T_in + q_in/(3000[W/(m^2*K)])"}}}}'
    ).format()
    out = {
        "Left": ["Heat-Flux-Left: {flux: heat_flow, density: true}"],
        "Right": ["Heat-Flux-Right: {flux: heat_flow, density: true}"],
    }
    for name in out:
        out[name].append(f"Temperature-{name}: {{field: temperature}}")

    def reads(name: str) -> list[str]:
        return [
            f"Heat-Flux-{name}: {{name: q_in, unit: W/m^2}}",
            f"Temperature-{name}: {{name: T_in, unit: K}}",
        ]

    return (
        {n: [f"Heat-Flux-{n}", f"Temperature-{n}"] for n in out},
        robin,
        robin,
        _block("Left", reads("Right"), out["Left"]),
        _block("Right", reads("Left"), out["Right"]),
    )


def _difference(whole: Path, halves: Mapping[str, Path]) -> float:
    """Largest difference of the halves from the whole, over the 80 K the slab heats by."""
    reference = _probes(whole)
    worst = 0.0
    for results in halves.values():
        for probe, values in _probes(results).items():
            expected = reference[probe]
            common = [t for t in values if any(abs(t - s) < 1e-9 for s in expected)]
            assert len(common) >= 21
            for t in common:
                [s] = [s for s in expected if abs(t - s) < 1e-9]
                worst = max(worst, abs(values[t] - expected[s]))
    return worst / 80.0


def _compare(
    folder: Path,
    scheme: str,
    kind: str = "dirichlet-neumann",
    window: float = 2.0,
    step: float = 2.0,
    constant: bool = False,
) -> tuple[float, dict[str, Path]]:
    gives, at_left, at_right, left, right = _exchange(kind)
    options: dict[str, Any] = {"step": step}
    folder.mkdir(exist_ok=True)
    (folder / "precice-config.xml").write_text(
        _configuration(scheme, window, gives, constant), encoding="utf-8"
    )
    whole = _model("whole", "a, b", [HOT, COOLED], {**LEFT, **RIGHT}, **options)
    reference = _run(folder, {"whole": whole})["whole"]
    halves = _run(
        folder,
        {
            "left": _model("left", "a", [HOT, at_left], LEFT, left, **options),
            "right": _model("right", "b", [COOLED, at_right], RIGHT, right, **options),
        },
    )
    return _difference(reference, halves), halves


@pytest.mark.parametrize("kind", ["dirichlet-neumann", "robin-robin"])
@pytest.mark.parametrize("scheme", ["serial-implicit", "parallel-implicit"])
def test_implicit_halves_solve_the_whole(kind: str, scheme: str, tmp_path: Path) -> None:
    difference, halves = _compare(tmp_path / "case", scheme, kind)
    entry = _entry(_manifest(halves["left"]))
    print(f"{kind}, {scheme}: {difference:.1e}, {entry['iterations_mean']} iterations")
    assert difference < 1e-7
    assert entry["implicit"] is True
    assert entry["windows"] == 20
    assert entry["iterations"] > 20


def test_explicit_halves_approach_the_whole_with_the_window(tmp_path: Path) -> None:
    """The error of a serial explicit coupling is that of data one window old."""
    errors = [
        _compare(tmp_path / f"w{window}", "serial-explicit", window=window, step=window)[0]
        for window in (2.0, 1.0, 0.5)
    ]
    print("explicit, windows of 2, 1 and 0.5 s:", [f"{e:.1e}" for e in errors])
    assert errors[0] < 0.1
    assert errors[1] < 0.75 * errors[0]
    assert errors[2] < 0.75 * errors[1]


def test_steps_shorter_than_the_window_and_the_manifest(tmp_path: Path) -> None:
    """Four steps per window: preCICE interpolates the data in time inside it."""
    case = tmp_path / "case"
    difference, halves = _compare(case, "serial-implicit", window=4.0, step=1.0, constant=True)
    print(f"subcycling: {difference:.1e}")
    assert difference < 1e-7
    manifest = _manifest(halves["right"])
    entry = _entry(manifest)
    assert entry["type"] == "precice"
    assert entry["participant"] == "Right"
    assert entry["coupling_library"].startswith("preCICE 3.")
    assert (
        entry["configuration_sha256"]
        == hashlib.sha256((case / "precice-config.xml").read_bytes()).hexdigest()
    )
    assert entry["interfaces"] == [
        {
            "name": "joint",
            "mesh": "Right-Mesh",
            "boundaries": ["joint"],
            "vertices": 1,
            "read": [{"data": "Heat-Flux", "name": "q_in", "unit": "W/m^2"}],
            "write": [{"data": "Temperature", "source": "temperature"}],
        }
    ]
    assert entry["windows_at_max_iterations"] == 0
    assert entry["coupling_library_time_s"] >= 0
    assert list(halves["right"].rglob("precice-Right-iterations.log"))
    assert "omphys-cosim" in json.dumps(manifest)


def test_a_window_that_does_not_converge_is_said(tmp_path: Path) -> None:
    """The library accepts a window after ``max-iterations``; the run must not hide it."""
    gives, at_left, at_right, left, right = _exchange("dirichlet-neumann")
    text = _configuration("serial-implicit", 2.0, gives, constant=True)
    text = text.replace('<max-iterations value="60" />', '<max-iterations value="2" />')
    (tmp_path / "precice-config.xml").write_text(text, encoding="utf-8")
    halves = _run(
        tmp_path,
        {
            "left": _model("left", "a", [HOT, at_left], LEFT, left),
            "right": _model("right", "b", [COOLED, at_right], RIGHT, right),
        },
    )
    for name, results in halves.items():
        assert _entry(_manifest(results))["windows_at_max_iterations"] == 20
        said = (tmp_path / name / "run.log").read_text(encoding="utf-8")
        assert "used all the 2 iterations" in " ".join(said.split())


def test_a_configuration_that_does_not_fit_stops_before_the_coupling(tmp_path: Path) -> None:
    gives, at_left, _, left, _ = _exchange("dirichlet-neumann")
    text = _configuration("serial-implicit", 2.0, gives).replace("Left-Mesh", "Other-Mesh")
    (tmp_path / "precice-config.xml").write_text(text, encoding="utf-8")
    place = tmp_path / "left"
    place.mkdir()
    (place / "model.yaml").write_text(
        _model("left", "a", [HOT, at_left], LEFT, left), encoding="utf-8"
    )
    done = subprocess.run(
        _command(place / "model.yaml", 1),
        cwd=place,
        capture_output=True,
        text=True,
        timeout=LIMIT,
        env=_environment(),
        check=False,
    )
    said = " ".join((done.stdout + done.stderr).split())
    assert done.returncode != 0
    assert "provides no mesh 'Left-Mesh'" in said
    assert "Other-Mesh" in said


MANUFACTURED = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [half]
  boundaries: [outer, joint]
  source:
    primitive: rectangle
    size: [1 m, 1 m]
    origin: [{origin} m, 0 m]
    sides: {{outer: [{outer}, ymin, ymax], joint: {joint}}}
mesh: {{max_size: {size} m}}
materials:
  unit:
    regions: half
    properties:
      thermal_conductivity: 1 W/(m*K)
      density: 1 kg/m^3
      heat_capacity: 1 J/(kg*K)
physics:
  heat:
    type: heat_transfer
    discretization: {{degree: 2}}
    boundary_conditions:
      - {condition}
      - {{type: temperature, boundaries: outer, temperature: {{expression: "{exact}"}}}}
    sources:
      # rho c dT/dt - k lap T = 1.2 - 2 - 2*3
      - {{type: heat_source, regions: half, power_density: -6.8 W/m^3}}
    initial: {{temperature: {{expression: "{start}"}}}}
studies:
  main: {{steps: [{{type: transient, span: {{end: 1 s, step: 0.1 s}}}}]}}
probes:
  low: {{point: [1 m, 0.25 m]}}
  middle: {{point: [1 m, 0.5 m]}}
  inside: {{point: [{inside} m, 0.3 m]}}
{block}
"""

SPACE = "300[K] + 1[K/m^2]*x^2 + 3[K/m^2]*y^2"


@pytest.mark.parametrize("processes", [1, 2])
def test_partitioned_heat_conduction(processes: int, tmp_path: Path) -> None:
    """The manufactured problem of preCICE's tutorial, ``T = 300 + x^2 + 3 y^2 + 1.2 t``.

    Quadratic elements and backward Euler hold it exactly, on any mesh, so what is left is
    the tolerance of the coupling. The halves have different cells inside and the same
    nodes on the joint.
    """
    gives, at_left, at_right, left, right = _exchange("dirichlet-neumann")
    configuration = _configuration("serial-implicit", 0.1, gives)
    (tmp_path / "precice-config.xml").write_text(
        configuration.replace('<max-time value="40" />', '<max-time value="1" />'),
        encoding="utf-8",
    )
    exact = SPACE + " + 1.2[K/s]*t"
    common = {"exact": exact, "start": SPACE, "size": "0.25"}
    models = {
        "left": MANUFACTURED.format(
            name="left", origin=0, outer="xmin", joint="xmax", condition=at_left, inside=0.6,
            block=left, **common,
        ),
        "right": MANUFACTURED.format(
            name="right", origin=1, outer="xmax", joint="xmin", condition=at_right, inside=1.7,
            block=right, **common,
        ),
    }  # fmt: skip
    halves = _run(tmp_path, models, processes)
    worst = 0.0
    for name, results in halves.items():
        x = {"left": 0.6, "right": 1.7}[name]
        for probe, (px, py) in {"low": (1, 0.25), "middle": (1, 0.5), "inside": (x, 0.3)}.items():
            values = _probes(results)[probe]
            assert len(values) == 11
            for t, value in values.items():
                worst = max(worst, abs(value - (300 + px**2 + 3 * py**2 + 1.2 * t)))
    print(f"{processes} processes each: largest error {worst:.1e} K")
    assert worst < 1e-5
    entry = _entry(_manifest(halves["left"]))
    assert entry["interfaces"][0]["vertices"] == 9


BAR = """\
schema_version: 1
name: {name}
geometry:
  space: {space}
  regions: [half]
  boundaries: [end, joint, bottom{more}]
  source:
    primitive: {primitive}
    size: [{length} m, {cross}]
    origin: [{origin} m, 0 m{zero}]
    sides: {{end: {end}, joint: {joint}, bottom: ymin{back}}}
mesh: {{max_size: {size} m}}
materials:
  m: {{regions: half, properties: {{youngs_modulus: {young} GPa, poissons_ratio: {poisson}}}}}
physics:
  solid:
    type: {physics}
    dynamics: quasi_static
    boundary_conditions:
      - {{type: prescribed_displacement, boundaries: bottom, displacement_y: 0 m}}
{conditions}
studies:
  main: {{steps: [{{type: transient, span: {{end: 1 s, step: 0.25 s}}}}]}}
probes:
  inside: {{point: [{probe}]}}
co_simulation:
  type: precice
  participant: {participant}
  configuration: ../precice-config.xml
  study: main
  interfaces:
    joint:
      mesh: {participant}-Mesh
      physics: solid
      {exchange}
"""


def _bar_configuration(dimensions: int, nodal: bool) -> str:
    """Write the configuration of the bar: Left gives the force, Right the displacement.

    A force per node goes through a conservative mapping between equal meshes; a traction
    and the displacement through a radial basis one, exact for linear data on any meshes.
    Only read-consistent and write-conservative mappings work with parallel participants.
    """

    def mapping(direction: str, source: str, target: str, constraint: str) -> str:
        ends = f'direction="{direction}" from="{source}" to="{target}" constraint="{constraint}"'
        if nodal:
            return f"<mapping:nearest-neighbor {ends} />"
        return (
            f'<mapping:rbf-global-direct {ends} x-dead="true">'
            "<basis-function:thin-plate-splines /></mapping:rbf-global-direct>"
        )

    if nodal:
        to_right = mapping("write", "Left-Mesh", "Right-Mesh", "conservative")
        at_left, at_right, force_mesh = to_right, "", "Right-Mesh"
    else:
        to_right = mapping("read", "Left-Mesh", "Right-Mesh", "consistent")
        receive = '<receive-mesh name="Left-Mesh" from="Left" />'
        at_left, at_right, force_mesh = "", receive + to_right, "Left-Mesh"
    use = '<use-data name="Force" /><use-data name="Displacement" />'
    return f"""\
<precice-configuration>
<data:vector name="Force" /><data:vector name="Displacement" />
<mesh name="Left-Mesh" dimensions="{dimensions}">{use}</mesh>
<mesh name="Right-Mesh" dimensions="{dimensions}">{use}</mesh>
<participant name="Left">
  <provide-mesh name="Left-Mesh" /><receive-mesh name="Right-Mesh" from="Right" />
  <write-data name="Force" mesh="Left-Mesh" />
  <read-data name="Displacement" mesh="Left-Mesh" />
  {at_left}
  {mapping("read", "Right-Mesh", "Left-Mesh", "consistent")}
</participant>
<participant name="Right">
  <provide-mesh name="Right-Mesh" />
  <write-data name="Displacement" mesh="Right-Mesh" />
  <read-data name="Force" mesh="Right-Mesh" />
  {at_right}
</participant>
<m2n:sockets acceptor="Left" connector="Right" exchange-directory=".." />
<coupling-scheme:serial-implicit>
  <participants first="Left" second="Right" />
  <max-time value="1" /><time-window-size value="0.25" />
  <exchange data="Force" mesh="{force_mesh}" from="Left" to="Right" />
  <exchange data="Displacement" mesh="Right-Mesh" from="Right" to="Left" />
  <max-iterations value="60" />
  <relative-convergence-measure limit="1e-9" data="Force" mesh="{force_mesh}" />
  <relative-convergence-measure limit="1e-9" data="Displacement" mesh="Right-Mesh" />
  <acceleration:constant><relaxation value="0.7" /></acceleration:constant>
</coupling-scheme:serial-implicit>
</precice-configuration>
"""


@pytest.mark.parametrize(
    ("space", "nodal", "processes"),
    [("2d", False, 1), ("2d", True, 1), ("3d", False, 1), ("2d", True, 2), ("3d", False, 2)],
)
def test_two_halves_of_a_bar(space: str, nodal: bool, processes: int, tmp_path: Path) -> None:
    """Vector data: a bar of two materials stretched at a steady rate, cut at the joint.

    The stress is uniaxial and the displacement linear in each half (``nu / E`` is the same),
    so P1 elements hold it exactly, on meshes that match (force per node) or not (traction).
    """
    # The softer half takes the displacement: the other way round the iterations diverge.
    young = {"left": 70.0, "right": 200.0}  # GPa
    contraction = 0.3 / 200e9  # nu / E, 1/Pa
    lengths = {"left": 0.6, "right": 0.4}  # m
    plane = space == "2d"
    axes = ("x", "y") if plane else ("x", "y", "z")
    solid = {} if plane else {"more": ", back", "zero": ", 0 m", "back": ", back: zmin"}
    text = {"more": "", "zero": "", "back": "", **solid}
    sizes = {"left": "0.05", "right": "0.05" if nodal else "0.07"}
    given = ", ".join(f"displacement_{a}: {{expression: u_{a}}}" for a in axes)
    # reaction_force is what the joint does to Left: the opposite acts on Right.
    pulled = ", ".join(f'traction_{a}: {{expression: "-t_{a}"}}' for a in axes)
    unit, per = "Pa", "nodal" if nodal else "density"
    conditions = {
        "left": [
            "{type: prescribed_displacement, boundaries: end, displacement_x: 0 m}",
            f"{{type: prescribed_displacement, boundaries: joint, {given}}}",
        ],
        "right": [
            "{type: prescribed_displacement, boundaries: end, "
            'displacement_x: {expression: "1[mm/s]*t"}}',
            f"{{type: traction, boundaries: joint, {pulled}}}",
        ],
    }
    exchange = {
        "left": (
            "read: {Displacement: {name: u, unit: m, vector: true}}\n"
            f"      write: {{Force: {{flux: reaction_force, {per}: true}}}}"
        ),
        "right": (
            f"read: {{Force: {{name: t, unit: {unit}, vector: true"
            f"{', nodal: true' if nodal else ''}}}}}\n"
            "      write: {Displacement: {field: displacement}}"
        ),
    }
    if not plane:
        for found in conditions.values():
            found.append("{type: prescribed_displacement, boundaries: back, displacement_z: 0 m}")
    at = {"left": (0.35, 0.13, 0.04), "right": (0.75, 0.07, 0.06)}
    models = {
        name: BAR.format(
            name=name,
            space=space,
            primitive="rectangle" if plane else "box",
            physics="solid_mechanics_plane_stress" if plane else "solid_mechanics",
            length=lengths[name],
            cross="0.2 m" if plane else "0.2 m, 0.1 m",
            origin=0 if name == "left" else 0.6,
            end="xmin" if name == "left" else "xmax",
            joint="xmax" if name == "left" else "xmin",
            size=sizes[name],
            young=young[name],
            poisson=contraction * young[name] * 1e9,
            conditions="\n".join(f"      - {c}" for c in conditions[name]),
            probe=", ".join(f"{v} m" for v in at[name][: len(axes)]),
            participant=name.capitalize(),
            exchange=exchange[name],
            **text,
        )
        for name in lengths
    }
    (tmp_path / "precice-config.xml").write_text(
        _bar_configuration(len(axes), nodal), encoding="utf-8"
    )
    halves = _run(tmp_path, models, processes)
    compliance = sum(lengths[n] / (young[n] * 1e9) for n in lengths)  # m/Pa
    worst = 0.0
    for name, results in halves.items():
        [path] = results.rglob("main_solid_probes.csv")
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        assert len(rows) == 5
        x, *cross = at[name][: len(axes)]
        for row in rows:
            stress = 1e-3 * float(row["time [s]"]) / compliance
            along = x / 70e9 if name == "left" else 0.6 / 70e9 + (x - 0.6) / 200e9
            expected = [stress * along, *(-contraction * stress * c for c in cross)]
            for i, value in enumerate(expected):
                worst = max(worst, abs(float(row[f"displacement[{i}] [m]"]) - value))
    entry = _entry(_manifest(halves["right"]))
    mean = entry["iterations_mean"]
    print(f"{space}, {per}, {processes} each: {worst / 1e-3:.1e} of 1 mm, {mean} iterations")
    assert worst < 1e-8 * 1e-3
    assert entry["windows_at_max_iterations"] == 0
    [interface] = entry["interfaces"]
    assert interface["read"][0]["vector"] is True


VIBRATION = """\
schema_version: 1
name: {name}
geometry:
  space: 2d
  regions: [{regions}]
  boundaries: [{boundaries}]
  source:
    shapes:
{shapes}
    regions: {{{sources}}}
    boundaries: {{{sides}}}
mesh: {{max_size: 0.1 m}}
materials:
{materials}
physics:
  solid:
    type: solid_mechanics
    dynamics: dynamic
    options: {{material_model: {model}}}
    damping: {{rayleigh: {{mass: 1 1/s, stiffness: 1e-4 s}}}}
    boundary_conditions:
{conditions}
studies:
  main:
    steps:
      - type: transient
        span: {{end: 0.1 s, step: {step} s}}
        spectral_radius: {radius}
        solver: {{absolute_tolerance: 1e-9}}  # of some 100 N/m; see test_the_halves_tend...
probes:
{probes}
{block}
"""

HALVES = {
    "soft": ("[0.6 m, 0.2 m], origin: [0 m, 0 m]", "1 MPa", "1000 kg/m^3"),
    "stiff": ("[0.4 m, 0.2 m], origin: [0.6 m, 0 m]", "4 MPa", "3000 kg/m^3"),
}
PLACES = {"soft": "[0.3 m, 0.1 m]", "stiff": "[1 m, 0.1 m]"}


def _vibration(
    name: str,
    sides: Mapping[str, str],
    conditions: list[str],
    radius: float,
    model: str,
    step: float,
    block: str = "",
) -> str:
    """Write the model of the whole bar or of one of its halves."""
    parts = [name] if name in HALVES else list(HALVES)
    shapes, materials = [], []
    for part in parts:
        size, young, density = HALVES[part]
        shapes.append(f"      {part}_box: {{primitive: rectangle, size: {size}}}")
        materials.append(
            f"  m_{part}: {{regions: {part}, properties: {{youngs_modulus: {young}, "
            f"poissons_ratio: 0.3, density: {density}}}}}"
        )
    return VIBRATION.format(
        name=name,
        regions=", ".join(parts),
        boundaries=", ".join(sides),
        shapes="\n".join(shapes),
        sources=", ".join(f"{p}: {p}_box" for p in parts),
        sides=", ".join(f"{k}: [{v}]" for k, v in sides.items()),
        materials="\n".join(materials),
        model=model,
        conditions="\n".join(f"      - {c}" for c in conditions),
        radius=radius,
        step=step,
        probes="\n".join(f"  {p}: {{point: {PLACES[p]}}}" for p in parts),
        block=block,
    )


def _displacements(results: Path) -> dict[tuple[str, float], tuple[float, float]]:
    """Read the displacement (m) by probe and instant."""
    [path] = results.rglob("main_solid_probes.csv")
    with path.open(encoding="utf-8", newline="") as stream:
        return {
            (row["probe"], round(float(row["time [s]"]), 9)): (
                float(row["displacement[0] [m]"]),
                float(row["displacement[1] [m]"]),
            )
            for row in csv.DictReader(stream)
        }


def _cut_in_two(folder: Path, model: str, radius: float, step: float, processes: int = 1) -> float:
    """Solve the vibrating bar whole and in two halves; return their largest difference.

    A bar of two materials pulled at one end by a varying traction. The mesh of the whole is
    that of the halves, region by region. The difference is relative to the largest
    displacement, over the instants and the probes.
    """
    folder.mkdir(exist_ok=True)
    fixed = "{type: fixed, boundaries: end}"
    pulled = '{type: traction, boundaries: tip, traction_x: {expression: "4[kPa]*sin(60*t/1[s])"}}'
    outer = {"end": "soft_box.xmin", "tip": "stiff_box.xmax"}
    block = """\
co_simulation:
  type: precice
  participant: {participant}
  configuration: ../precice-config.xml
  study: main
  interfaces:
    joint:
      mesh: {participant}-Mesh
      physics: solid
      {exchange}
"""
    soft = block.format(
        participant="Left",
        exchange="read: {Displacement: {name: u, unit: m, vector: true}}\n"
        "      write: {Force: {flux: reaction_force, nodal: true}}",
    )
    stiff = block.format(
        participant="Right",
        exchange="read: {Force: {name: f, unit: Pa, vector: true, nodal: true}}\n"
        "      write: {Displacement: {field: displacement}}",
    )
    given = ", ".join(f"displacement_{a}: {{expression: u_{a}}}" for a in "xy")
    taken = ", ".join(f'traction_{a}: {{expression: "-f_{a}"}}' for a in "xy")
    text = _bar_configuration(2, nodal=True)
    text = text.replace('<max-time value="1" />', '<max-time value="0.1" />')
    text = text.replace('size value="0.25"', f'size value="{step}"')
    # From rest, the first windows move the interface by some 1e-11 m: a relative measure
    # alone would ask there for less than Newton's absolute tolerance leaves. These limits
    # are some 1e-11 of the largest force (800 N/m) and displacement (2.3 mm); preCICE
    # takes 1e-14 or less for zero and refuses it.
    for data, limit in (("Force", 1e-8), ("Displacement", 1e-13)):
        relative = f'<relative-convergence-measure limit="1e-9" data="{data}"'
        assert relative in text
        either = (
            f'<absolute-or-relative-convergence-measure abs-limit="{limit}" rel-limit="1e-9" '
            f'data="{data}"'
        )
        text = text.replace(relative, either)
    (folder / "precice-config.xml").write_text(text, encoding="utf-8")
    whole = _run(
        folder, {"whole": _vibration("whole", outer, [fixed, pulled], radius, model, step)}
    )
    halves = _run(
        folder,
        {
            "soft": _vibration(
                "soft",
                {"end": outer["end"], "joint": "soft_box.xmax"},
                [fixed, f"{{type: prescribed_displacement, boundaries: joint, {given}}}"],
                radius,
                model,
                step,
                soft,
            ),
            "stiff": _vibration(
                "stiff",
                {"joint": "stiff_box.xmin", "tip": outer["tip"]},
                [pulled, f"{{type: traction, boundaries: joint, {taken}}}"],
                radius,
                model,
                step,
                stiff,
            ),
        },
        processes,
    )
    expected = _displacements(whole["whole"])
    size = max(abs(x) for x, _ in expected.values())
    found = {k: v for results in halves.values() for k, v in _displacements(results).items()}
    assert found.keys() == expected.keys()
    assert len(found) == 2 * (round(0.1 / step) + 1)
    worst = max(abs(a - b) for k in found for a, b in zip(found[k], expected[k], strict=True))
    entry = _entry(_manifest(halves["stiff"]))
    print(
        f"vibration, {model}, rho_inf {radius}, step {step * 1e3} ms, {processes} each: "
        f"{worst / size:.1e} of {size * 1e3:.2f} mm, {entry['iterations_mean']} iterations"
    )
    assert entry["windows_at_max_iterations"] == 0
    assert entry["windows"] == round(0.1 / step)
    return worst / size


@pytest.mark.parametrize("processes", [1, 2])
def test_two_halves_of_a_vibrating_bar(processes: int, tmp_path: Path) -> None:
    """With ``rho_inf = 1`` a linear bar cut in two solves the discrete problem of the whole."""
    assert _cut_in_two(tmp_path, "linear_elastic", 1.0, 5e-3, processes) < 1e-9


@pytest.mark.parametrize(
    ("model", "radius"), [("linear_elastic", 0.8), ("saint_venant_kirchhoff", 1.0)]
)
def test_the_halves_tend_to_the_whole_with_the_step(
    model: str, radius: float, tmp_path: Path
) -> None:
    """Otherwise the force of the end of the step is what the scheme balances to second order.

    With the shortest step the first window moves the interface by some 1e-11 m. The strain
    is then so close to round-off that the relative residual of the hyperelastic solid never
    falls to its tolerance, and Newton's method needs an absolute one.
    """
    steps = (5e-3, 2.5e-3, 1.25e-3)
    found = [_cut_in_two(tmp_path / f"{s}", model, radius, s) for s in steps]
    orders = [math.log2(a / b) for a, b in pairwise(found)]
    print(f"{model}, rho_inf {radius}: orders {', '.join(f'{o:.2f}' for o in orders)}")
    assert found[0] < 1e-3
    # The difference is a dt^2 + b dt^3 + ...: the order tends to 2 as the step falls, so the
    # last one is judged; before it, only that the difference falls.
    assert found == sorted(found, reverse=True)
    assert orders[-1] > 1.7

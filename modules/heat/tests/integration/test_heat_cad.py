"""CAD geometry (STEP, BREP) end to end: name mapping, selectors, units and errors (RF-31).

The layered plate is 1D in effect (heat flux in through z = 0, fixed
temperature at z = 3 mm, insulated sides), so the temperature is piecewise
linear and P1 is nodally exact: T_max = T_cold + q (L1/k1 + L2/k2). It checks
that each region got its own material and that millimetres became metres.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import cad_entities, run

pytestmark = pytest.mark.integration

Box = tuple[str, tuple[float, float, float], tuple[float, float, float]]
LAYERS: list[Box] = [
    ("Plate", (0, 0, 0), (10, 10, 1)),
    ("Insulation", (0, 0, 1), (10, 10, 2)),
]

MODEL = """\
schema_version: 1
name: {name}
geometry:
  space: 3d
  regions: [{regions}]
  boundaries: [heated, cooled]
  source:
{source}
mesh: {{max_size: 2 mm}}
materials:
{materials}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
      - {{type: heat_flux, boundaries: heated, heat_flux: 1000 W/m^2}}
      - {{type: temperature, boundaries: cooled, temperature: 300 K}}
studies:
  main: {{steps: [{{type: stationary}}]}}
"""

TWO_MATERIALS = """\
  metal: {regions: plate, properties: {thermal_conductivity: 400 W/(m*K)}}
  foam: {regions: insulation, properties: {thermal_conductivity: 0.04 W/(m*K)}}"""


def _model(name: str, source: str, regions: str = "plate, insulation") -> str:
    materials = (
        TWO_MATERIALS
        if "insulation" in regions
        else f"  m: {{regions: {regions}, properties: {{thermal_conductivity: 1 W/(m*K)}}}}"
    )
    indented = "\n".join(f"    {line}" for line in source.strip().splitlines())
    return MODEL.format(name=name, regions=regions, source=indented, materials=materials)


LAYERED_SOURCE = """\
cad: {cad}
regions:
  plate: Plate
  insulation: {{box: [[0 m, 0 m, 1 mm], [10 mm, 10 mm, 3 mm]]}}
boundaries:
  heated: {{plane: {{z: 0 m}}}}
  cooled: {{plane: {{z: 3 mm}}}}
"""


def test_layered_plate_from_step(
    step_file: Callable[[str, list[Box]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("layers", LAYERS)
    model = _model("layers", LAYERED_SOURCE.format(cad=cad.name))
    report = run(write_model("layers", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]

    [field] = report.result.fields if report.result else []
    expected = 300 + 1000 * (0.001 / 400 + 0.002 / 0.04)
    assert field.minimum == pytest.approx(300, rel=1e-12)
    assert field.maximum == pytest.approx(expected, rel=1e-9)

    geometry = report.manifest["geometry"]
    assert geometry["source"] == "cad"
    assert len(geometry["sha256"]) == 64
    plate, insulation = geometry["regions"]["plate"], geometry["regions"]["insulation"]
    assert plate["cad_names"] == ["Plate"]
    assert plate["volume_m3"] == pytest.approx(1e-7, rel=1e-6)
    assert insulation["cad_names"] == ["Insulation"]
    assert insulation["volume_m3"] == pytest.approx(2e-7, rel=1e-6)
    for boundary in ("heated", "cooled"):
        assert geometry["boundaries"][boundary]["faces"] == 1
        assert geometry["boundaries"][boundary]["area_m2"] == pytest.approx(1e-4, rel=1e-6)
    assert geometry["unselected_outer_faces"] == 8  # the four sides of each layer


def test_regions_default_to_cad_names(
    step_file: Callable[[str, list[Box]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("named", [("plate", *LAYERS[0][1:]), ("insulation", *LAYERS[1][1:])])
    source = f"""\
cad: {cad.name}
boundaries:
  heated: {{box: [[0 m, 0 m, 0 m], [10 mm, 10 mm, 0 m]]}}
  cooled: {{plane: {{z: 3 mm}}}}
"""
    report = run(write_model("named", _model("named", source)), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(300 + 1000 * (0.001 / 400 + 0.002 / 0.04), rel=1e-9)


def test_single_unnamed_solid_is_the_single_region(
    step_file: Callable[[str, list[Box]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("block", [("", (0, 0, 0), (10, 10, 4))])
    source = f"""\
cad: {cad.name}
boundaries:
  heated: {{plane: {{z: 0 m}}}}
  cooled: {{plane: {{z: 4 mm}}}}
"""
    report = run(write_model("block", _model("block", source, "block")), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    assert field.maximum == pytest.approx(300 + 1000 * 0.004 / 1, rel=1e-9)
    assert report.manifest["geometry"]["regions"]["block"]["selector"] == "(all solids)"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            ("[[0 m, 0 m, 1 mm], [10 mm, 10 mm, 3 mm]]", "[[50 mm, 0 m, 0 m], [60 mm, 1 m, 1 m]]"),
            "region insulation: no CAD",
        ),
        (("cooled: {plane: {z: 3 mm}}", "cooled: {plane: {z: 1 mm}}"), "between two solids"),
        (("cooled: {plane: {z: 3 mm}}", "cooled: {plane: {z: 5 mm}}"), "boundary cooled: no CAD"),
        (("plate: Plate", "plate: [Plate, Insulation]"), "in both regions"),
        (("cad: layers.step", "cad: missing.step"), "file not found"),
        (("cad: layers.step", "cad: layers.obj"), "unknown CAD format"),
        (("cad: layers.step", "cad: layers.step\nunit: mm"), "only for BREP"),
    ],
)
def test_mapping_problems_are_reported(
    change: tuple[str, str],
    message: str,
    step_file: Callable[[str, list[Box]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    step_file("layers", LAYERS)
    source = LAYERED_SOURCE.format(cad="layers.step").replace(*change)
    report = run(write_model("bad", _model("bad", source)), shared_dir / "out")
    assert not report.ok
    [problem] = report.problems
    assert problem.location[:2] == ("geometry", "source")
    assert problem.line is not None
    assert message in str(problem)


def test_solid_without_region_is_reported(
    step_file: Callable[[str, list[Box]], Path],
    write_model: Callable[[str, str], Path],
    shared_dir: Path,
) -> None:
    cad = step_file("layers", LAYERS)
    source = f"""\
cad: {cad.name}
regions: {{plate: Plate}}
boundaries:
  heated: {{plane: {{z: 0 m}}}}
  cooled: {{plane: {{z: 1 mm}}}}
"""
    report = run(write_model("partial", _model("partial", source, "plate")), shared_dir / "out")
    [problem] = report.problems
    assert "CAD solids without a region: Insulation" in str(problem)


def test_cad_entities_and_brep_unit(
    step_file: Callable[[str, list[Box]], Path], shared_dir: Path
) -> None:
    import gmsh
    from mpi4py import MPI

    step = step_file("inventory", LAYERS)
    brep = shared_dir / "inventory.brep"
    if MPI.COMM_WORLD.rank == 0:
        gmsh.initialize()
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setString("Geometry.OCCTargetUnit", "MM")
            gmsh.model.occ.addBox(0, 0, 0, 10, 10, 1)
            gmsh.model.occ.synchronize()
            gmsh.write(str(brep))
        finally:
            gmsh.finalize()
    MPI.COMM_WORLD.barrier()

    entities = cad_entities(step)
    solids = [e for e in entities if e.dim == 3]
    assert [e.name for e in solids] == ["Plate", "Insulation"]
    assert sum(e.size for e in solids) == pytest.approx(3e-7, rel=1e-6)
    assert len([e for e in entities if e.dim == 2]) == 11  # the shared face once
    assert max(e.high[2] for e in entities) == pytest.approx(0.003, abs=1e-6)

    [solid] = [e for e in cad_entities(brep, "mm") if e.dim == 3]
    assert solid.size == pytest.approx(1e-7, rel=1e-6)

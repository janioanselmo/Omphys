"""``omphys run`` on heat models with closed-form solutions (1D, 2D and 3D).

The solutions are linear (or, with a source, nodally exact for P1 in 1D), so
the computed extremes must match the analytical ones to solver precision.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from omphys.interfaces.api import run

pytestmark = pytest.mark.integration

K = 14.9  # W/(m*K)
L = 0.1  # m
C = 273.15

WALL = """\
schema_version: 1
name: wall_{space}
geometry:
  space: {space}
  regions: [wall]
  boundaries: [hot_face, cooled_face]
  source:
    primitive: {primitive}
    size: {size}
    sides: {{hot_face: xmin, cooled_face: xmax}}
mesh: {{max_size: {max_size}}}
materials:
  steel: {{regions: wall, properties: {{thermal_conductivity: {k} W/(m*K)}}}}
physics:
  heat:
    type: heat_transfer
    boundary_conditions:
{conditions}
{sources}studies:
  steady: {{steps: [{{type: stationary}}]}}
"""

GEOMETRIES = {
    "1d": ("interval", "[10 cm]", "1 cm"),
    "2d": ("rectangle", "[10 cm, 4 cm]", "1 cm"),
    "3d": ("box", "[10 cm, 4 cm, 4 cm]", "2 cm"),
}


def _wall(space: str, conditions: list[str], sources: str = "") -> str:
    primitive, size, max_size = GEOMETRIES[space]
    text = WALL.format(
        space=space,
        primitive=primitive,
        size=size,
        max_size=max_size,
        k=K,
        conditions="\n".join(f"      - {c}" for c in conditions),
        sources=sources,
    )
    return text


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_temperature_and_convection(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    t0, h, t_ext = 200.0, 50.0, 20.0
    model = _wall(
        space,
        [
            "{type: temperature, boundaries: hot_face, temperature: 200 degC}",
            "{type: convection, boundaries: cooled_face, heat_transfer_coefficient: "
            "50 W/(m^2*K), external_temperature: 20 degC}",
        ],
    )
    out = shared_dir / "out"
    report = run(write_model(f"wall_{space}", model), out)
    assert report.ok, [str(p) for p in report.problems]

    q = (t0 - t_ext) / (L / K + 1 / h)
    [field] = report.result.fields if report.result else []
    assert field.unit == "K"
    assert field.maximum == pytest.approx(t0 + C, rel=1e-10)
    assert field.minimum == pytest.approx(t_ext + q / h + C, rel=1e-9)

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["fields"][0]["min"] == field.minimum
    assert all(Path(f).is_file() for f in manifest["files"])
    assert {Path(f).suffix for f in manifest["files"]} == {".xdmf", ".h5"}


def test_heat_flux_and_convection(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    q, h, t_ext = 5000.0, 50.0, 20.0
    model = _wall(
        "1d",
        [
            "{type: heat_flux, boundaries: hot_face, heat_flux: 5000 W/m^2}",
            "{type: convection, boundaries: cooled_face, heat_transfer_coefficient: "
            "50 W/(m^2*K), external_temperature: 20 degC}",
        ],
    )
    report = run(write_model("flux", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    cooled = t_ext + q / h
    assert field.minimum == pytest.approx(cooled + C, rel=1e-9)
    assert field.maximum == pytest.approx(cooled + q * L / K + C, rel=1e-9)


def test_heat_source_between_fixed_temperatures(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    power = 1.0e5  # W/m^3
    model = _wall(
        "1d",
        [
            "{type: temperature, boundaries: hot_face, temperature: 20 degC}",
            "{type: temperature, boundaries: cooled_face, temperature: 20 degC}",
        ],
        "    sources:\n      - {type: heat_source, regions: wall, power_density: 1e5 W/m^3}\n",
    )
    report = run(write_model("source", model), shared_dir / "out")
    assert report.ok, [str(p) for p in report.problems]
    [field] = report.result.fields if report.result else []
    # T(x) = T0 + Q x (L - x) / (2 k); the mesh has a node at x = L/2 (10 equal cells).
    assert field.minimum == pytest.approx(20 + C, rel=1e-10)
    assert field.maximum == pytest.approx(20 + C + power * L**2 / (8 * K), rel=1e-9)


def test_manifest_records_the_versions_and_commits_used(
    write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    import omphys

    model = _wall(
        "1d",
        [
            "{type: temperature, boundaries: hot_face, temperature: 100 degC}",
            "{type: temperature, boundaries: cooled_face, temperature: 0 degC}",
        ],
    )
    out = shared_dir / "provenance"
    report = run(write_model("provenance", model), out)
    assert report.ok, [str(p) for p in report.problems]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    provenance = manifest["provenance"]
    assert provenance["core"]["distribution"] == "omphys"
    assert provenance["core"]["version"] == omphys.__version__ == manifest["omphys_version"]
    [heat] = provenance["modules"]
    assert heat["distribution"] == "omphys-heat"
    assert heat["provides"] == ["heat_transfer"]
    for entry in (provenance["core"], heat):
        if "commit" in entry:  # from a checkout or a git install; never required
            assert len(entry["commit"]) == 40
            assert int(entry["commit"], 16) >= 0


@pytest.mark.parametrize("space", ["1d", "2d", "3d"])
def test_manifest_records_the_mesh_quality(
    space: str, write_model: Callable[[str, str], Path], shared_dir: Path
) -> None:
    model = _wall(
        space,
        [
            "{type: temperature, boundaries: hot_face, temperature: 100 degC}",
            "{type: temperature, boundaries: cooled_face, temperature: 0 degC}",
        ],
    )
    out = shared_dir / f"quality_{space}"
    report = run(write_model(f"quality_{space}", model), out)
    assert report.ok, [str(p) for p in report.problems]
    mesh = json.loads((out / "manifest.json").read_text(encoding="utf-8"))["mesh"]
    if space == "1d":  # segments are always ideal: no report
        assert "quality" not in mesh
        return
    quality = mesh["quality"]
    assert quality["elements"] == mesh["cells"]  # measured before distribution
    assert quality["below_threshold"] == 0 and quality["inverted"] == 0
    assert 0.1 < quality["sicn"]["min"] <= quality["sicn"]["mean"] <= 1.0
    assert list(quality["regions"]) == ["wall"]

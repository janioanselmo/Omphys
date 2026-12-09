"""Surface-to-surface radiation: domain, model file and ``omphys validate`` (ADR 0022, PR 3).

Unit tests (no FEM engine): the YAML files are read by the real reader, so every
problem is checked with its file, line and field.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from omphys.application.use_cases.run_model import _unsolved_conditions
from omphys.domain.physics import SettingsError
from omphys.domain.shared import Identifier, InvariantViolationError, Quantity
from omphys.interfaces.api import validate
from omphys_heat.domain import HEAT_TRANSFER
from omphys_heat.domain.surface_to_surface import (
    DEFAULT_ENCLOSURE,
    VIEW_FACTOR_METHODS,
    PatchKind,
    SurfaceToSurfaceSettings,
    check_closure,
    check_patch_count,
    enclosures,
    read_settings,
)

OVEN = """\
schema_version: 1
name: oven
geometry:
  space: {space}
  regions: [box]
  boundaries: [heater, walls, load, door]
materials:
  steel:
    regions: box
    properties: {{thermal_conductivity: 16 W/(m*K)}}
physics:
  heat:
    type: heat_transfer
    discretization:
      degree: 2
{settings}    boundary_conditions:
      - type: surface_to_surface
        boundaries: [heater]
        emissivity: 0.9
        enclosure: oven
      - type: surface_to_surface
        boundaries: [walls, load]
        emissivity: 0.6
        enclosure: oven
      - type: surface_to_surface
        boundaries: [door]
        emissivity: 0.1
        enclosure: oven
        ambient_temperature: 20 degC
      - {{type: temperature, boundaries: heater, temperature: 800 degC}}
{extra}studies:
  main:
    steps: [{{type: stationary}}]
"""


def write(
    tmp_path: Path,
    *,
    space: str = "2d",
    settings: str = "",
    extra: str = "",
    replace: tuple[str, str] | None = None,
) -> Path:
    """Write the oven model; ``settings`` go under ``discretization``, ``extra`` after the BCs."""
    block = textwrap.indent(textwrap.dedent(settings), " " * 6) if settings else ""
    more = textwrap.indent(textwrap.dedent(extra), " " * 6) if extra else ""
    text = OVEN.format(space=space, settings=block, extra=more)
    if replace is not None:
        assert replace[0] in text
        text = text.replace(*replace)
    path = tmp_path / "oven.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def problems(path: Path) -> list[str]:
    return [str(p) for p in validate(path).problems]


def line_of(path: Path, text: str, start: int = 1) -> int:
    """1-based number of the first line containing ``text``, from line ``start``."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return next(n for n, line in enumerate(lines, 1) if n >= start and text in line)


# ----------------------------------------------------------------- the model file


def test_the_adr_example_validates_with_a_summary(tmp_path: Path) -> None:
    path = write(tmp_path)
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    [setup] = report.model.physics
    [oven] = enclosures(setup)
    assert oven.name == Identifier("oven")
    assert oven.closed == (Identifier("heater"), Identifier("walls"), Identifier("load"))
    assert oven.open == (Identifier("door"),)
    assert oven.surfaces[3].ambient_temperature == Quantity.parse("20 degC")
    assert oven.surfaces[0].emissivity == Quantity.dimensionless(0.9)
    notes = [n.message for n in report.notes]
    assert notes[0] == (
        "physics heat: enclosure oven, 4 surfaces: closed: heater, walls, load; "
        "open to the ambient: door"
    )
    assert "one patch per facet (at most 20000 per enclosure)" in notes[1]
    assert "view factors auto with 16 rays" in notes[1]
    assert "cache next to the results" in notes[1]
    assert report.warnings == ()
    # The note points to the first condition of the enclosure.
    assert report.notes[0].line == line_of(path, "- type: surface_to_surface")


def test_without_enclosure_the_physics_has_one(tmp_path: Path) -> None:
    path = write(tmp_path, replace=("        enclosure: oven\n", ""))  # every one
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    [default] = enclosures(report.model.physics[0])
    assert default.name == DEFAULT_ENCLOSURE
    assert len(default.surfaces) == 4
    assert "enclosure default, 4 surfaces" in report.notes[0].message


def test_named_and_unnamed_enclosures_are_apart(tmp_path: Path) -> None:
    path = write(
        tmp_path, replace=("emissivity: 0.9\n        enclosure: oven\n", "emissivity: 0.9\n")
    )
    report = validate(path)
    assert report.model is not None
    names = [e.name for e in enclosures(report.model.physics[0])]
    assert names == [DEFAULT_ENCLOSURE, Identifier("oven")]
    assert len(report.warnings) == 1  # the default enclosure has one surface


def test_settings_default_and_are_read(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        settings="""\
        surface_to_surface:
          view_factors: hybrid
          rays: 32
          patches: {size: 5 mm}
          max_patches: 5000
          closure_tolerance: 0.01
          cache: {directory: ../shared-cache}
        """,
    )
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    assert report.model is not None
    settings = report.model.physics[0].discretization.section("surface_to_surface")
    assert settings == SurfaceToSurfaceSettings(
        view_factors="hybrid",
        rays=32,
        patches=PatchKind.SIZE,
        patch_size=Quantity.parse("5 mm"),
        max_patches=5000,
        closure_tolerance=0.01,
        cache=True,
        cache_directory="../shared-cache",
    )
    assert report.model.physics[0].discretization.degree == 2
    assert "cache in ../shared-cache" in report.notes[-1].message
    assert "checked to 99%" in report.notes[-1].message


def test_an_empty_block_keeps_the_defaults() -> None:
    assert read_settings(None) == SurfaceToSurfaceSettings()
    assert read_settings({}) == SurfaceToSurfaceSettings()
    lumped = read_settings({"patches": "boundaries", "cache": False})
    assert lumped.patches is PatchKind.BOUNDARIES
    assert not lumped.cache


@pytest.mark.parametrize(
    ("setting", "key", "message"),
    [
        ("rays: 0", "rays", "rays must be at least 1, got 0"),
        ("rays: 2.5", "rays", "rays must be a whole number"),
        ("max_patches: 0", "max_patches", "max_patches must be at least 1"),
        ("view_factors: hemicube", "view_factors", "hemicube is not available yet"),
        ("view_factors: magic", "view_factors", "must be auto, unobstructed or hybrid"),
        ("patches: cells", "patches", "patches must be facets, boundaries or {size: 5 mm}"),
        ("patches: {size: -5 mm}", "patches.size", "patch size must be positive"),
        ("patches: {size: 5 s}", "patches.size", "patch size must be a length"),
        ("patches: {size: 5}", "patches.size", "length with its unit"),
        ("patches: {area: 5 mm}", "patches.area", "the only key is size"),
        ("closure_tolerance: 1.5", "closure_tolerance", "between 0 and 1"),
        ("cache: {directory: 5}", "cache.directory", "cache directory must be a path"),
        ("cache: maybe", "cache", "cache must be true, false or {directory: path}"),
        ("method: auto", "method", "unknown setting 'method'; accepted: view_factors"),
    ],
)
def test_bad_settings_are_located(tmp_path: Path, setting: str, key: str, message: str) -> None:
    path = write(tmp_path, settings=f"surface_to_surface:\n  {setting}\n")
    [problem] = problems(path)
    line = line_of(path, setting.split(":")[0] + ":", line_of(path, "surface_to_surface:"))
    field = f"physics.heat.discretization.surface_to_surface.{key}"
    assert problem.startswith(f"{path}:{line}: {field}: "), problem
    assert message in problem


def test_an_unknown_discretization_block_is_located(tmp_path: Path) -> None:
    path = write(tmp_path, settings="radiosity: {}\n")
    [problem] = problems(path)
    line = line_of(path, "radiosity:")
    assert problem == (
        f"{path}:{line}: physics.heat.discretization.radiosity: physics heat_transfer has no "
        "discretization setting 'radiosity'; available: degree, surface_to_surface"
    )


def test_settings_without_a_condition_are_ignored_with_a_warning(tmp_path: Path) -> None:
    path = write(tmp_path, settings="surface_to_surface: {rays: 8}\n")
    text = path.read_text(encoding="utf-8")
    start = text.index("    boundary_conditions:")
    end = text.index("studies:")
    fixed = (
        "    boundary_conditions:\n"
        "      - {type: temperature, boundaries: heater, temperature: 1 K}\n"
    )
    path.write_text(text[:start] + fixed + text[end:], encoding="utf-8")
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    [warning] = report.warnings
    assert "no boundary condition is surface_to_surface; the settings are ignored" in str(warning)
    assert warning.line == line_of(path, "surface_to_surface: {rays: 8}")


# ----------------------------------------------------------------- the condition


def test_emissivity_is_checked_at_its_line(tmp_path: Path) -> None:
    path = write(tmp_path, replace=("emissivity: 0.6", "emissivity: 1.2"))
    [problem] = problems(path)
    line = line_of(path, "emissivity: 1.2")
    assert problem == (
        f"{path}:{line}: physics.heat.boundary_conditions[1].emissivity: surface_to_surface: "
        "emissivity must be at most 1, got 1.2"
    )


def test_emissivity_is_a_constant_for_now(tmp_path: Path) -> None:
    path = write(tmp_path, replace=("emissivity: 0.6", "emissivity: {expression: '0.5 + x/1[m]'}"))
    [problem] = problems(path)
    assert "boundary_conditions[1].emissivity" in problem
    assert "must be a constant value" in problem


def test_ambient_temperature_is_a_temperature(tmp_path: Path) -> None:
    path = write(tmp_path, replace=("ambient_temperature: 20 degC", "ambient_temperature: 20 W"))
    [problem] = problems(path)
    line = line_of(path, "ambient_temperature: 20 W")
    assert problem.startswith(
        f"{path}:{line}: physics.heat.boundary_conditions[2].ambient_temperature: "
    )
    assert "must have the dimension of 'K'" in problem


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("enclosure: 5", "parameter enclosure: expected a name"),
        ("enclosure: '2 ovens'", "invalid identifier '2 ovens'"),
        ("enclosure: [a, b]", "parameter enclosure: expected a name"),
    ],
)
def test_the_enclosure_is_a_name(tmp_path: Path, value: str, message: str) -> None:
    path = write(
        tmp_path,
        replace=("emissivity: 0.6\n        enclosure: oven", f"emissivity: 0.6\n        {value}"),
    )
    [problem] = problems(path)
    line = line_of(path, value)
    assert problem.startswith(f"{path}:{line}: physics.heat.boundary_conditions[1].enclosure: ")
    assert message in problem


def test_enclosure_is_not_accepted_by_other_conditions(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        replace=(
            "temperature: 800 degC}",
            "temperature: 800 degC, enclosure: oven}",
        ),
    )
    [problem] = problems(path)
    assert "boundary_conditions[3]" in problem


def test_radiation_and_surface_to_surface_never_share_a_boundary(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        extra="""\
        - type: radiation
          boundaries: [door]
          emissivity: 0.1
          ambient_temperature: 20 degC
        """,
    )
    [problem] = problems(path)
    line = line_of(path, "boundaries: [door]")
    assert problem == (
        f"{path}:{line}: physics.heat.boundary_conditions[2].boundaries: physics heat: "
        "boundary door has both radiation and surface_to_surface, which would count its "
        "radiation twice; remove radiation (give the surface_to_surface condition "
        "ambient_temperature if it also sees the outside)"
    )


def test_convection_and_heat_flux_may_share_a_radiating_boundary(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        extra="""\
        - type: convection
          boundaries: [walls]
          heat_transfer_coefficient: 5 W/(m^2*K)
          external_temperature: 20 degC
        - {type: heat_flux, boundaries: load, heat_flux: -100 W/m^2}
        """,
    )
    assert validate(path).ok, problems(path)


def test_a_boundary_in_two_enclosures_is_refused(tmp_path: Path) -> None:
    path = write(tmp_path, replace=("boundaries: [door]", "boundaries: [door, walls]"))
    [problem] = problems(path)
    assert "boundary walls gets surface_to_surface more than once" in problem


def test_an_enclosure_with_one_surface_is_a_warning(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        replace=(
            "emissivity: 0.1\n        enclosure: oven",
            "emissivity: 0.1\n        enclosure: porch",
        ),
    )
    report = validate(path)
    assert report.ok, [str(p) for p in report.problems]
    [warning] = report.warnings
    assert warning.message == (
        "physics heat: enclosure porch has a single surface, door: it can only see itself "
        "(a concave surface); add the surfaces it faces to the same enclosure"
    )
    assert warning.field == "physics.heat.boundary_conditions[2].enclosure"
    assert warning.line == line_of(path, "enclosure: porch")
    assert "enclosure porch, 1 surface: open to the ambient: door" in [
        n.message.removeprefix("physics heat: ") for n in report.notes
    ]


def test_refused_in_1d(tmp_path: Path) -> None:
    path = write(tmp_path, space="1d")
    found = problems(path)
    assert len(found) == 3
    line = line_of(path, "- type: surface_to_surface")
    assert found[0] == (
        f"{path}:{line}: physics.heat.boundary_conditions[0].type: physics heat: "
        "surface_to_surface is not available in 1D models: the two end points face away from "
        "each other (use radiation to the ambient instead)"
    )


@pytest.mark.parametrize("space", ["2d", "2d_axisymmetric", "3d"])
def test_accepted_in_2d_axisymmetric_and_3d(tmp_path: Path, space: str) -> None:
    assert validate(write(tmp_path, space=space)).ok


def test_refused_on_an_interface(tmp_path: Path) -> None:
    path = write(tmp_path)
    text = (
        path.read_text(encoding="utf-8")
        .replace(
            "regions: [box]\n",
            "regions: [box, lid]\n  interfaces: {seam: {between: [box, lid]}}\n",
        )
        .replace("regions: box\n", "regions: [box, lid]\n")
        .replace("boundaries: [door]", "boundaries: [seam]")
    )
    path.write_text(text, encoding="utf-8")
    [problem] = problems(path)
    assert "boundary_conditions[2].boundaries" in problem
    assert "seam" in problem


# ----------------------------------------------------------------- omphys run


def test_the_cli_prints_the_enclosures(tmp_path: Path) -> None:
    from typer.testing import CliRunner

    from omphys.interfaces.cli.main import app

    result = CliRunner().invoke(app, ["validate", str(write(tmp_path))])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[1] == (
        "    physics heat: enclosure oven, 4 surfaces: closed: heater, walls, load; "
        "open to the ambient: door"
    )
    assert lines[2].startswith("    physics heat: surface_to_surface: one patch per facet")


def test_run_refuses_it_until_pr_4(tmp_path: Path) -> None:
    report = validate(write(tmp_path))
    assert report.model is not None
    [refused] = _unsolved_conditions(report.model)  # once, at the first condition
    assert refused.field == "physics.heat.boundary_conditions[0]"
    assert refused.message == (
        "physics heat: boundary condition surface_to_surface cannot be solved yet: "
        "surface-to-surface radiation is validated but not yet solved (ADR 0022 PR 4)"
    )


def test_run_reports_the_refusal_before_meshing(tmp_path: Path) -> None:
    from omphys.interfaces.api import run

    report = run(write(tmp_path), tmp_path / "out")
    assert not report.ok
    assert report.mesh is None
    assert "ADR 0022 PR 4" in report.problems[0].message
    assert not (tmp_path / "out").exists()


# ----------------------------------------------------------------- run-time checks


def test_patch_limit_points_to_agglomeration() -> None:
    settings = SurfaceToSurfaceSettings()
    check_patch_count(Identifier("oven"), 20_000, settings)
    with pytest.raises(InvariantViolationError) as error:
        check_patch_count(Identifier("oven"), 30_000, settings)
    message = str(error.value)
    assert "enclosure oven has 30000 patches, more than the limit of 20000" in message
    assert "7.2 GB" in message
    assert "patches: {size: ...}" in message


def test_closure_check_at_98_percent() -> None:
    settings = SurfaceToSurfaceSettings()
    check_closure(Identifier("door"), Identifier("oven"), 0.981, settings)
    with pytest.raises(InvariantViolationError) as error:
        check_closure(Identifier("door"), Identifier("oven"), 0.92, settings)
    assert str(error.value).startswith(
        "surface door of enclosure oven sees 8% of the outside, more than the 2% allowed"
    )
    assert "ambient_temperature" in str(error.value)


def test_settings_reject_inconsistent_values_directly() -> None:
    with pytest.raises(SettingsError) as error:
        SurfaceToSurfaceSettings(patches=PatchKind.SIZE)
    assert error.value.path == ("patches",)
    with pytest.raises(SettingsError):
        SurfaceToSurfaceSettings(cache=False, cache_directory="/tmp/cache")


def test_methods_match_the_view_factor_code() -> None:
    pytest.importorskip("numpy")
    from omphys_heat.infrastructure.radiation.view_factors import METHODS

    assert VIEW_FACTOR_METHODS == METHODS


def test_the_interface_declares_the_section_and_the_rule() -> None:
    section = HEAT_TRANSFER.discretization_section("surface_to_surface")
    assert section.read is read_settings
    s2s = HEAT_TRANSFER.boundary_condition_type("surface_to_surface")
    enclosure = next(p for p in s2s.parameters if str(p.name) == "enclosure")
    assert enclosure.is_identifier
    assert not enclosure.required
    assert s2s.unsolved

"""``omphys migrate`` and reading older files, end to end (ADR 0056).

The chains here go one version beyond the present ones, to a version that exists in these tests
alone: a model had ``mesh.size`` for ``mesh.max_size``, and a material ``title`` for ``name``.
The real steps of the models are in ``test_schema_2.py``.
"""

from __future__ import annotations

import json
import os
import re
import sys
import warnings
from collections.abc import MutableMapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest
import yaml
from typer.testing import CliRunner

from omphys.application.dto.migration import (
    CORE_CHAIN,
    CORE_SCHEMA_VERSION,
    MATERIAL_SCHEMA_VERSION,
    MigrationChain,
    Migrator,
    SchemaMigrations,
    check_examples,
    rename_key,
)
from omphys.application.dto.schema import GeometryOnlyDoc, MaterialFileDoc, ModelDoc
from omphys.application.ports.simulation import MeshedGeometry, SolveResult
from omphys.application.use_cases.run_model import run_model
from omphys.infrastructure.io.manifest import JsonManifestWriter
from omphys.infrastructure.material_db import yaml_library
from omphys.infrastructure.plugins.physics_catalog import EntryPointPhysicsCatalog
from omphys.interfaces import api, documents
from omphys.interfaces.cli.main import app

runner = CliRunner()
# The package has a function of the same name.
validate_module = sys.modules["omphys.application.use_cases.validate_model"]
ROOT = Path(__file__).parents[4]

OLD = """\
# A plate, by hand. Ação: 5 µm

schema_version: 2   # the version
name: "plate"       # quoted
parameters:
    L: 10 cm        # the side
mesh:               # how fine
    # the largest cell
    size: 2 cm      # coarse
geometry:
    space: 2d
    regions: [plate]
    boundaries: [left, right]
    source: {primitive: rectangle, size: [$L, $L], sides: {left: xmin, right: xmax}}

materials:
    steel: {regions: plate, properties: {thermal_conductivity: 16 W/(m*K)}}  # typical
physics:
    heat:
        type: heat_transfer
        boundary_conditions:
          - {type: temperature, boundaries: [left], temperature: 100 degC}
          # the cold side
          - {type: temperature, boundaries: [right], temperature: 0 degC}
studies:
    main: {steps: [{type: stationary}]}
# the end
"""
NEW = OLD.replace("schema_version: 2", "schema_version: 3").replace(
    "    size: 2 cm      #",
    "    max_size: 2 cm  #",  # the comment keeps its column
)
OLD_MATERIAL = """\
schema_version: 1
id: metals/demo   # its path
title: Demo metal
properties:
  thermal_conductivity:
    value: 400 W/(m*K)
    valid_for: {temperature: [250 K, 450 K]}
    reference: k
references:
  k: {citation: A handbook}
"""


def _rename_size(document: MutableMapping[str, Any]) -> list[str]:
    mesh = document.get("mesh")
    if mesh and "size" in mesh:
        rename_key(mesh, "size", "max_size")
        return ["mesh.size is now mesh.max_size"]
    return []


def _rename_title(document: MutableMapping[str, Any]) -> list[str]:
    if "title" in document:
        rename_key(document, "title", "name")
    return []


RENAME = Migrator(
    "core",
    2,
    "mesh.size renamed",
    _rename_size,
    (({"mesh": {"size": 1, "a": 2}}, {"mesh": {"max_size": 1, "a": 2}}),),
)
TITLE = Migrator("material", 1, "title renamed", _rename_title)
NEXT = SchemaMigrations(
    MigrationChain("core", 3, (*CORE_CHAIN.migrators, RENAME)),
    MigrationChain("material", 2, (TITLE,)),
)


class NextModelDoc(ModelDoc):
    schema_version: Literal[3]  # type: ignore[assignment]


class NextGeometryOnlyDoc(GeometryOnlyDoc):
    schema_version: Literal[3]  # type: ignore[assignment]


class NextMaterialFileDoc(MaterialFileDoc):
    schema_version: Literal[2]  # type: ignore[assignment]


@pytest.fixture
def next_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """What raising the schema by one version changes: the chains and the shapes."""
    monkeypatch.setattr(documents, "schema_migrations", lambda: NEXT)
    monkeypatch.setattr(api, "schema_migrations", lambda: NEXT)
    monkeypatch.setattr(validate_module, "ModelDoc", NextModelDoc)
    monkeypatch.setattr(validate_module, "GeometryOnlyDoc", NextGeometryOnlyDoc)
    monkeypatch.setattr(yaml_library, "MaterialFileDoc", NextMaterialFileDoc)


@pytest.fixture
def old(tmp_path: Path) -> Path:
    path = tmp_path / "model.yaml"
    path.write_bytes(OLD.encode())
    return path


def _migrate(*arguments: object) -> tuple[int, str]:
    result = runner.invoke(app, ["migrate", *map(str, arguments)])
    assert result.exception is None or isinstance(result.exception, SystemExit)
    return result.exit_code, result.output


def _name(path: Path) -> str:
    return path.parent.name


def _files(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


# ---------------------------------------------------------------- the present versions


def test_the_shapes_are_of_the_current_versions() -> None:
    for document, current in (
        (ModelDoc, CORE_SCHEMA_VERSION),
        (GeometryOnlyDoc, CORE_SCHEMA_VERSION),
        (MaterialFileDoc, MATERIAL_SCHEMA_VERSION),
    ):
        assert document.model_fields["schema_version"].annotation == Literal[current]


@pytest.mark.parametrize("options", [[], ["--check"], ["--diff"], ["-o", "out.yaml"]])
def test_a_current_file_is_not_touched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, options: list[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "model.yaml"
    path.write_bytes(NEW.replace("schema_version: 3", "schema_version: 2").encode())
    before = path.read_bytes(), path.stat().st_mtime_ns
    code, output = _migrate(path, *options)
    assert code == 0
    assert "already current (schema version 2), not touched" in output
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    assert _files(tmp_path) == ["model.yaml"]


def test_a_current_file_validates_without_a_new_warning(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_text(NEW.replace("schema_version: 3", "schema_version: 2"), encoding="utf-8")
    report = api.validate(path)
    assert report.ok
    assert report.warnings == ()
    assert [(r.scope, r.read, r.current) for r in report.migrations] == [("core", 2, 2)]


def test_every_file_of_the_repository_is_current() -> None:
    models = sorted((ROOT / "examples").rglob("model.yaml"))
    materials = sorted((ROOT / "data" / "materials").rglob("*.yaml"))
    assert models
    assert materials
    code, output = _migrate("--check", *models, *materials)
    assert code == 0, output
    assert output.count("already current") == len(models) + len(materials)


def test_a_newer_file_is_refused_by_validate_and_migrate(tmp_path: Path) -> None:
    path = tmp_path / "model.yaml"
    path.write_bytes(NEW.encode())
    validated = runner.invoke(app, ["validate", str(path)])
    code, output = _migrate(path)
    assert validated.exit_code == code == 1
    for text in (validated.output, output):
        assert "written for version 3 of this schema by a newer Omphys" in text
        assert f"{path}:3: schema_version" in text
    assert path.read_bytes() == NEW.encode()


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("name: x\n", "not a model or material file"),
        ("schema_version: one\n", "not a model or material file"),
        ("- 1\n", "not a model or material file"),
        ("a: [\n", "invalid YAML"),
        ("a: 1\na: 2\n", "appears twice"),
    ],
)
def test_other_files_are_refused(tmp_path: Path, text: str, message: str) -> None:
    path = tmp_path / "file.yaml"
    path.write_text(text, encoding="utf-8")
    code, output = _migrate("--check", path)
    assert code == 1
    assert message in output


def test_missing_and_not_utf8_files_are_refused(tmp_path: Path) -> None:
    latin = tmp_path / "latin.yaml"
    latin.write_bytes("name: ação\n".encode("latin-1"))
    code, output = _migrate(latin, tmp_path / "none.yaml")
    assert code == 1
    assert "not a UTF-8 file" in output
    assert "cannot read file" in output


# ---------------------------------------------------------------- with the next version


def test_the_examples_of_the_migrator() -> None:
    assert check_examples(RENAME) == []


@pytest.mark.usefixtures("next_version")
def test_migrate_keeps_comments_order_and_layout(old: Path) -> None:
    code, output = _migrate(old)
    assert code == 0, output
    assert old.read_bytes().decode() == NEW  # nothing else changed
    backup = old.with_name("model.yaml.bak")
    assert backup.read_bytes() == OLD.encode()
    assert _files(old.parent) == ["model.yaml", "model.yaml.bak"]
    assert "schema version 2 -> 3" in output
    assert "mesh.size is now mesh.max_size" in output
    assert "comment not kept" not in output
    assert api.validate(old).ok
    assert _migrate("--check", old)[0] == 0


@pytest.mark.usefixtures("next_version")
@pytest.mark.parametrize("bom", ["", "\ufeff"])
@pytest.mark.parametrize("end", ["\n", "\r\n"])
@pytest.mark.parametrize("last", ["\n", ""])
def test_migrate_keeps_line_ends_and_encoding(old: Path, bom: str, end: str, last: str) -> None:
    def encoded(text: str) -> bytes:
        return (bom + (text.removesuffix("\n") + last).replace("\n", end)).encode()

    old.write_bytes(encoded(OLD))
    code, output = _migrate(old, "--no-backup")
    assert code == 0, output
    assert old.read_bytes() == encoded(NEW)


@pytest.mark.usefixtures("next_version")
def test_migrate_keeps_a_document_start(old: Path) -> None:
    old.write_text("---\n" + OLD, encoding="utf-8")
    assert _migrate(old)[0] == 0
    assert old.read_text(encoding="utf-8") == "---\n" + NEW


@pytest.mark.usefixtures("next_version")
def test_no_backup(old: Path) -> None:
    assert _migrate(old, "--no-backup")[0] == 0
    assert _files(old.parent) == ["model.yaml"]


@pytest.mark.usefixtures("next_version")
def test_an_existing_backup_is_not_overwritten(old: Path) -> None:
    backup = old.with_name("model.yaml.bak")
    backup.write_text("precious", encoding="utf-8")
    code, output = _migrate(old)
    assert code == 1
    assert "exists already" in output
    assert backup.read_text(encoding="utf-8") == "precious"
    assert old.read_bytes() == OLD.encode()
    assert _files(old.parent) == ["model.yaml", "model.yaml.bak"]


@pytest.mark.usefixtures("next_version")
def test_check_writes_nothing(old: Path) -> None:
    code, output = _migrate("--check", old)
    assert code == 1
    assert "needs migration (schema version 2 -> 3)" in output
    assert old.read_bytes() == OLD.encode()
    assert _files(old.parent) == ["model.yaml"]


@pytest.mark.usefixtures("next_version")
def test_diff_writes_nothing(old: Path) -> None:
    code, output = _migrate("--diff", old)
    assert code == 0
    assert "-    size: 2 cm      # coarse" in output
    assert "+    max_size: 2 cm  # coarse" in output
    changed = [line for line in output.splitlines() if re.match(r"[-+](?![-+])", line)]
    assert len(changed) == 4  # the version and the key, before and after
    assert old.read_bytes() == OLD.encode()
    assert _migrate("--diff", "--check", old)[0] == 1


@pytest.mark.usefixtures("next_version")
def test_output_leaves_the_original(old: Path) -> None:
    out = old.with_name("new.yaml")
    assert _migrate(old, "-o", out)[0] == 0
    assert out.read_bytes() == NEW.encode()
    assert old.read_bytes() == OLD.encode()
    assert _files(old.parent) == ["model.yaml", "new.yaml"]


@pytest.mark.usefixtures("next_version")
def test_output_misuses_are_refused(old: Path) -> None:
    other = old.with_name("other.yaml")
    other.write_bytes(OLD.encode())
    out = old.with_name("new.yaml")
    assert "one input file" in _migrate(old, other, "-o", out)[1]
    assert "write none" in _migrate(old, "--check", "-o", out)[1]
    code, output = _migrate(old, "-o", old)
    assert code == 1
    assert "the output is the input file" in output
    assert old.read_bytes() == other.read_bytes() == OLD.encode()
    assert not out.exists()


@pytest.mark.usefixtures("next_version")
def test_several_files_with_one_that_does_not_validate(old: Path) -> None:
    wrong = old.with_name("wrong.yaml")
    text = OLD.replace("regions: plate", "regions: plat")
    wrong.write_text(text, encoding="utf-8")
    code, output = _migrate(wrong, old)
    assert code == 1
    assert "not migrated, nothing written" in output
    assert "plat" in output
    assert wrong.read_text(encoding="utf-8") == text
    assert old.read_bytes() == NEW.encode()  # the others are still migrated
    assert _files(old.parent) == ["model.yaml", "model.yaml.bak", "wrong.yaml"]


@pytest.mark.usefixtures("next_version")
def test_a_failed_write_leaves_the_file_as_it_was(
    old: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(self: Path, target: Path) -> Path:
        raise PermissionError(13, "in use")

    monkeypatch.setattr(Path, "replace", refuse)
    code, output = _migrate(old)
    assert code == 1
    assert "cannot write" in output
    assert old.read_bytes() == OLD.encode()
    assert _files(old.parent) == ["model.yaml"]


@pytest.mark.usefixtures("next_version")
@pytest.mark.skipif(os.name == "nt", reason="POSIX permissions")
def test_the_permissions_stay(old: Path) -> None:
    old.chmod(0o640)
    assert _migrate(old)[0] == 0
    assert old.stat().st_mode & 0o777 == 0o640


def test_a_rewrite_with_other_values_is_not_written(
    old: Path, next_version: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Wrong:
        def rewrite(self, text: str, change: object, *, apart: bool = False) -> str:
            return NEW.replace("2 cm", "3 cm")

    monkeypatch.setattr(api, "RuamelRewriter", Wrong)
    code, output = _migrate(old)
    assert code == 1
    assert "would not have the values" in output
    assert old.read_bytes() == OLD.encode()


def test_the_comment_of_a_removed_key_is_named(
    old: Path, next_version: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    def drop(document: MutableMapping[str, Any]) -> list[str]:
        del document["mesh"]["size"]
        document["mesh"]["max_size"] = "1 cm"
        return []

    step = Migrator("core", 2, "size removed", drop)
    chain = MigrationChain("core", 3, (*CORE_CHAIN.migrators, step))
    monkeypatch.setattr(api, "schema_migrations", lambda: SchemaMigrations(chain))
    code, output = _migrate(old)
    assert code == 0, output
    assert "comment not kept: # coarse" in output


@pytest.mark.usefixtures("next_version")
def test_a_material_file_has_its_own_chain(tmp_path: Path) -> None:
    path = tmp_path / "materials" / "metals" / "demo.yaml"
    path.parent.mkdir(parents=True)
    path.write_text(OLD_MATERIAL, encoding="utf-8")
    model = tmp_path / "model.yaml"
    text = NEW.replace("properties: {th", "library: metals/demo, properties: {th")
    model.write_text(text, encoding="utf-8")
    with pytest.warns(UserWarning, match="written for schema version 1, read as version 2"):
        report = api.validate(model)
    assert report.ok, report.problems
    assert _migrate(path)[0] == 0
    expected = OLD_MATERIAL.replace("version: 1", "version: 2").replace("title:", "name:")
    assert path.read_text(encoding="utf-8") == expected
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert api.validate(model).ok
    path.write_text(OLD_MATERIAL.replace("reference: k", "reference: x"), encoding="utf-8")
    code, output = _migrate(path, "--no-backup")
    assert code == 1
    assert "nothing written" in output


@pytest.mark.usefixtures("next_version")
def test_validate_reads_an_old_file_with_a_warning(old: Path) -> None:
    result = runner.invoke(app, ["validate", str(old)])
    assert result.exit_code == 0, result.output
    assert f"warning: {old}:3: schema_version: written for schema version 2" in result.output
    assert f"run `omphys migrate {old}`" in result.output
    assert "mesh.size is now mesh.max_size" in result.output
    assert old.read_bytes() == OLD.encode()
    # An error elsewhere has the line of the file as written, and the warning stays.
    old.write_text(OLD.replace("regions: plate", "regions: plat"), encoding="utf-8")
    result = runner.invoke(app, ["validate", str(old)])
    assert result.exit_code == 1
    line = 1 + OLD[: OLD.index("    steel:")].count("\n")
    assert f"{old}:{line}: materials.steel" in result.output
    assert "read as version 3" in result.output


@pytest.mark.usefixtures("next_version")
def test_parameters_and_texts_are_read_from_the_migrated_model(old: Path) -> None:
    report = api.validate(old, parameters={"L": "20 cm"})
    assert report.ok
    assert report.parameters[0].value.si_value == pytest.approx(0.2)
    assert len(api.validate_text(OLD).warnings) == 1


@pytest.mark.usefixtures("next_version")
def test_run_strict_refuses_an_old_file(old: Path) -> None:
    strict = runner.invoke(app, ["run", "--strict", str(old)])
    assert strict.exit_code == 1
    assert f"{old}:3: schema_version" in strict.output
    assert "--strict refuses" in strict.output
    old.write_bytes(NEW.encode())
    assert api.document_reader(strict=True).read(old).data["schema_version"] == 3


@pytest.mark.usefixtures("next_version")
def test_the_manifest_records_the_versions(old: Path, tmp_path: Path) -> None:
    class Engine:
        def mesh(self, *_: object) -> MeshedGeometry:
            return MeshedGeometry(None, {}, {}, cells=1, vertices=3)

        def solve(self, *_: object) -> SolveResult:
            return SolveResult((), (), {})

    def versions() -> dict[str, Any]:
        run_model(
            old,
            tmp_path / "out",
            reader=documents.document_reader(),
            catalog=EntryPointPhysicsCatalog(),
            materials=yaml_library.YamlMaterialLibrary(()),
            mesher=Engine(),
            solver=Engine(),
            manifest_writer=JsonManifestWriter(),
            core_version="9.9.9",
            clock=lambda: datetime(2026, 12, 26, tzinfo=UTC),
        )
        written = json.loads((tmp_path / "out" / "manifest.json").read_text(encoding="utf-8"))
        entry: dict[str, Any] = written["model"]
        return entry

    first = versions()
    assert first["schema_version"] == {"read": 2, "used": 3}
    assert _migrate(old)[0] == 0
    second = versions()
    assert second["schema_version"] == {"read": 3, "used": 3}
    assert first["sha256"] == second["sha256"]  # the same model: a sweep resumes


# ---------------------------------------------------------------- ruamel.yaml against PyYAML


@pytest.mark.usefixtures("next_version")
@pytest.mark.parametrize("path", sorted((ROOT / "examples").rglob("model.yaml")), ids=_name)
def test_the_examples_survive_a_rewrite(path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A migration of every example, as at the next version, keeps its values and comments."""
    monkeypatch.chdir(ROOT)  # its data/materials
    report = api.migrate(path, write=False)
    assert report.ok, [str(p) for p in report.problems]
    assert report.needed
    assert report.lost_comments == ()
    before, after = yaml.safe_load(report.before), yaml.safe_load(report.after)
    assert after.pop("schema_version") == before.pop("schema_version") + 1
    assert list(after) == list(before)
    assert after == before

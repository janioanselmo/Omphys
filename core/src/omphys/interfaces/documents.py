"""How this installation reads model and material files: with every migrator (ADR 0056)."""

from __future__ import annotations

from omphys import __version__
from omphys.application.dto.migration import SchemaMigrations
from omphys.application.use_cases.migrating_reader import MigratingReader
from omphys.infrastructure.io.yaml_reader import YamlDocumentReader
from omphys.infrastructure.plugins.entry_points import EntryPointModuleSource
from omphys.infrastructure.plugins.migrations import EntryPointModuleSchemas


def module_schemas() -> EntryPointModuleSchemas:
    """Return the schema versions and migrators of the installed modules."""
    return EntryPointModuleSchemas(EntryPointModuleSource(core_version=__version__))


def schema_migrations() -> SchemaMigrations:
    """Return the chains of the core and of the installed modules."""
    return SchemaMigrations(modules=module_schemas())


def document_reader(*, strict: bool = False) -> MigratingReader:
    """Return a YAML reader that migrates older files, or refuses them when ``strict``."""
    return MigratingReader(YamlDocumentReader(), schema_migrations(), strict=strict)
